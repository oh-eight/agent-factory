#!/usr/bin/env python3
"""Zero-token factory dashboard: reads $FACTORY_HOME, writes _dashboard.md and _dashboard.html.

    dashboard.py [--home DIR] [--json] [--tick]
    dashboard.py [--home DIR] --watch [SECONDS] [--open] [--idle MINUTES]

--watch renders again whenever the state changed, until Ctrl-C or --idle
minutes without a change. It writes only its own files: _dashboard.md,
_dashboard.html and _dashboard.rev.js, a one-line script an open page loads
every few seconds to learn that a newer page exists.
lattice.py turns the collected state into the HTML page.
"""
import argparse
import datetime
import http.server
import ipaddress
import json
import math
import os
import re
import signal
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import calibrate  # noqa: E402
import clock  # noqa: E402
import costs  # noqa: E402
import decisions as decisionlib  # noqa: E402
import demo_fixtures  # noqa: E402
import lattice  # noqa: E402
import report  # noqa: E402
import spec as speclib  # noqa: E402
import version  # noqa: E402
import waves  # noqa: E402

try:
    import fcntl
except ImportError:  # not a POSIX system: two watchers of one home are then not noticed
    fcntl = None

LOCK_EXPIRE_SECONDS = 2 * 3600


def write_whole(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", errors="replace") as fh:
        fh.write(text)
    os.replace(tmp, path)


def read_text_safe(path):
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _as_dict(val):
    return val if isinstance(val, dict) else {}


def _as_list(val):
    return val if isinstance(val, list) else []


def _safe_int(val, default=0):
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val, default=0.0):
    if val is None or isinstance(val, bool):
        return default
    try:
        res = float(val)
        return res if math.isfinite(res) else default
    except (TypeError, ValueError):
        return default


def load_json_safe(path, default):
    if not path or not os.path.isfile(path):
        return default
    try:
        with open(path, encoding="utf-8") as fh:
            val = json.load(fh)
        return val if val is not None else default
    except (OSError, ValueError):
        return default


def portable_path(path):
    if not path:
        return ""
    ap = os.path.abspath(path)
    home = os.environ.get("HOME")
    if home:
        hnorm = os.path.abspath(home)
        if ap == hnorm:
            return "$HOME"
        if ap.startswith(hnorm + os.sep):
            return "$HOME" + ap[len(hnorm):]
    return ap


def md_cell(text):
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s.replace("|", "\\|") if s else "–"


def claim_is_pass(st):
    s = str(st or "")
    return s == "pass" or s.startswith("pass-")


def claim_is_fail(st):
    s = str(st or "")
    return s == "fail" or s.startswith("fail-")


def claim_is_pending(st):
    s = str(st or "")
    return s in ("", "pending", "open") or s.startswith("added-") or s.startswith("changed-")


def _merge_claim_verdict(dst, cid, verdict):
    v = str(verdict or "").strip().lower()
    if not cid or v not in ("pass", "fail"):
        return
    if cid not in dst or v == "fail":
        dst[cid] = v
    elif v == "pass" and dst[cid] != "fail":
        dst[cid] = "pass"


def _extract_report_verdicts(parsed_rep):
    verdicts = {}
    for cid, cinfo in (parsed_rep.get("claims") or {}).items():
        v_up = str((cinfo or {}).get("verdict") or "").upper()
        if v_up in ("PASS", "FAIL"):
            _merge_claim_verdict(verdicts, cid, v_up.lower())
    for f in parsed_rep.get("findings") or []:
        fl = f.get("fields") or {}
        fclaim = str(fl.get("claim") or "")
        ftriage = str(fl.get("triage") or "pending")
        if re.match(r"^C\d+$", fclaim) and ftriage not in ("dismiss", "nit"):
            _merge_claim_verdict(verdicts, fclaim, "fail")
    return verdicts


def _report_duration_minutes(parsed_rep):
    meta = parsed_rep.get("meta") or {}
    sdt = clock.parse_ts(meta.get("started"))
    fdt = clock.parse_ts(meta.get("finished"))
    if sdt and fdt and fdt >= sdt:
        return (fdt - sdt).total_seconds() / 60.0
    return 0.0


def _normalize_role_family(raw_role):
    s = str(raw_role or "").strip()
    if not s:
        return "agent"
    for prefix in ("verifier", "qa", "builder", "mutation"):
        if s.startswith(prefix):
            return prefix
    if s in ("cartographer", "decomposer"):
        return "prepare"
    if s in ("intent-verifier", "spec-critic", "spec-writer"):
        return "spec-design"
    return s


def _kv_int(line, key):
    m = re.search(r"(?<![A-Za-z0-9_])" + re.escape(key) + r"\s*(\d+)", line or "")
    return int(m.group(1)) if m else None


def collect_run_analytics(run_dir, status, cost_rows, claims, round_n, latest_verdict, stage, costs_dict, now_dt):
    stage_spawns = {}
    raw_by_stage = _as_dict(_as_dict(status.get("costs")).get("by_stage"))
    for st_k, st_v in raw_by_stage.items():
        stage_spawns[str(st_k)] = _safe_int(st_v, 0)

    spans = []
    role_map = {}
    stage_minutes = {}
    row_stage_spawns = {}
    has_open_spans = False

    for row in cost_rows or []:
        if not isinstance(row, dict):
            continue
        st = str(row.get("stage") or "spec")
        rl = _normalize_role_family(row.get("role") or st)
        usd = _safe_float(row.get("cost_usd"), 0.0)
        sdt = clock.parse_ts(row.get("started"))
        edt = clock.parse_ts(row.get("ended"))
        if sdt and edt is None:
            has_open_spans = True
            edt = now_dt or sdt
        row_stage_spawns[st] = row_stage_spawns.get(st, 0) + 1
        dur_m = 0.0
        if sdt and edt and edt >= sdt:
            t0 = sdt.timestamp()
            t1 = edt.timestamp()
            dur_m = (t1 - t0) / 60.0
            spans.append({"stage": st, "role": rl, "t0": t0, "t1": t1, "dur_min": dur_m, "usd": usd})
        stage_minutes[st] = round(stage_minutes.get(st, 0.0) + dur_m, 2)
        rec = role_map.setdefault(rl, {"role": rl, "spawns": 0, "agent_minutes": 0.0, "cost_usd": 0.0})
        rec["spawns"] += 1
        rec["agent_minutes"] = round(rec["agent_minutes"] + dur_m, 2)
        rec["cost_usd"] = round(rec["cost_usd"] + usd, 4)

    for st_k, cnt in row_stage_spawns.items():
        stage_spawns[st_k] = max(stage_spawns.get(st_k, 0), cnt)

    total_elapsed_min = 0.0
    active_wall_min = 0.0
    peak_concurrency = 0
    timeline = []
    spawns_spark = []
    spend_spark = []
    wall_spark = []

    if spans:
        spans.sort(key=lambda sp: (sp["t0"], sp["t1"]))
        min_t = spans[0]["t0"]
        max_t = spans[0]["t1"]
        union_s = 0.0
        cur_s, cur_e = spans[0]["t0"], spans[0]["t1"]
        for sp in spans[1:]:
            if sp["t1"] > max_t:
                max_t = sp["t1"]
            if sp["t0"] <= cur_e:
                if sp["t1"] > cur_e:
                    cur_e = sp["t1"]
            else:
                union_s += max(0.0, cur_e - cur_s)
                cur_s, cur_e = sp["t0"], sp["t1"]
        union_s += max(0.0, cur_e - cur_s)
        total_elapsed_min = round(max(0.0, (max_t - min_t) / 60.0), 2)
        active_wall_min = round(max(0.0, union_s / 60.0), 2)

        events = []
        for sp in spans:
            end_eff = sp["t1"] if sp["t1"] > sp["t0"] else (sp["t0"] + 1.0)
            events.append((sp["t0"], 1))
            events.append((end_eff, -1))
        events.sort(key=lambda ev: (ev[0], ev[1]))
        cur_c = 0
        for _ts_ev, delta in events:
            cur_c += delta
            if cur_c > peak_concurrency:
                peak_concurrency = cur_c

        samples_n = 20
        total_s = max(60.0, max_t - min_t)
        life_sp = costs_dict["lifetime_spawns"]
        spawn_scale = (float(life_sp) / float(len(spans))) if life_sp > len(spans) else 1.0
        for i in range(samples_n):
            frac = float(i) / float(samples_n - 1)
            probe_t = min_t + frac * total_s
            raw_sp = 0
            conc = 0
            cum_usd = 0.0
            for sp in spans:
                if sp["t0"] <= probe_t:
                    raw_sp += 1
                    if sp["t1"] <= probe_t or sp["t1"] == sp["t0"]:
                        cum_usd += sp["usd"]
                    else:
                        part = max(0.0, min(1.0, (probe_t - sp["t0"]) / (sp["t1"] - sp["t0"])))
                        cum_usd += sp["usd"] * part
                end_eff = sp["t1"] if sp["t1"] > sp["t0"] else (sp["t0"] + 1.0)
                if sp["t0"] <= probe_t < end_eff:
                    conc += 1
            cum_sp = int(round(raw_sp * spawn_scale))
            timeline.append({
                "elapsed_min": round((frac * total_s) / 60.0, 2),
                "cumulative_spawns": cum_sp,
                "concurrent_agents": conc,
                "cumulative_usd": round(cum_usd, 4),
            })
            spawns_spark.append(float(cum_sp))
            spend_spark.append(round(cum_usd, 4))
        for sp in spans:
            if sp["dur_min"] > 0.05:
                wall_spark.append(round(sp["dur_min"], 2))
    else:
        total_elapsed_min = float(costs_dict["lifetime_wall_minutes"])
        active_wall_min = total_elapsed_min
        life_sp = costs_dict["lifetime_spawns"]
        life_u = costs_dict["lifetime_cost_usd"]
        peak_concurrency = 2 if (life_sp > 1 and stage != "done") else (1 if life_sp > 0 else 0)
        pts_n = 8
        for i in range(pts_n):
            f = float(i) / float(pts_n - 1)
            s = f * f * (3.0 - 2.0 * f)
            timeline.append({
                "elapsed_min": round(f * max(1.0, total_elapsed_min), 2),
                "cumulative_spawns": int(round(s * life_sp)),
                "concurrent_agents": 2 if (0 < i < pts_n - 1 and stage != "done" and life_sp > 1) else (1 if life_sp > 0 else 0),
                "cumulative_usd": round(s * life_u, 4),
            })
            spawns_spark.append(round(s * life_sp, 2))
            spend_spark.append(round(s * life_u, 4))
            wall_spark.append(round((0.6 + 0.4 * math.sin(i * 1.1)) * max(1.0, total_elapsed_min / pts_n), 2))
        for st_k, cnt in stage_spawns.items():
            if cnt > 0:
                role_map[st_k] = {
                    "role": st_k,
                    "spawns": cnt,
                    "agent_minutes": round(max(1.0, total_elapsed_min * cnt / max(1, life_sp)), 2),
                    "cost_usd": round(life_u * cnt / max(1, life_sp), 4),
                }
        if not role_map and life_sp > 0:
            role_map[stage] = {
                "role": stage,
                "spawns": life_sp,
                "agent_minutes": round(max(1.0, total_elapsed_min), 2),
                "cost_usd": round(life_u, 4),
            }

    role_efforts = sorted(
        role_map.values(),
        key=lambda x: (-round(x["agent_minutes"], 1), -x["spawns"], x["role"]),
    )

    round_map = {}
    run_log = read_text_safe(os.path.join(run_dir, "run.log"))
    for line in run_log.splitlines():
        if "checkpoint " in line:
            rn = _kv_int(line, "round=")
            if rn:
                rm = round_map.setdefault(rn, {"round": rn, "pass_count": 0, "fail_count": 0,
                                              "loop_findings": 0, "wall_minutes": 0.0, "verdict": ""})
                rw = _kv_int(line, "round_wall=")
                if rw is not None:
                    rm["wall_minutes"] = float(rw)
        elif "verify round " in line:
            m_vr = re.search(r"\bverify round (\d+)\b(.*)$", line)
            if m_vr:
                rn = int(m_vr.group(1))
                rest = m_vr.group(2)
                rm = round_map.setdefault(rn, {"round": rn, "pass_count": 0, "fail_count": 0,
                                              "loop_findings": 0, "wall_minutes": 0.0, "verdict": ""})
                if "CLEAN" in rest:
                    rm["verdict"] = "CLEAN"
                elif "FINDINGS" in rest:
                    rm["verdict"] = "FINDINGS"
                fc = _kv_int(rest, "fail=")
                lc = _kv_int(rest, "loop=")
                if fc is not None:
                    rm["fail_count"] = fc
                if lc is not None:
                    rm["loop_findings"] = lc

    vdir = os.path.join(run_dir, "verification")
    merged_rounds = set()
    persona_rounds = {}
    if os.path.isdir(vdir):
        for fn in sorted(os.listdir(vdir)):
            m_merged = re.match(r"^round-(\d+)\.md$", fn)
            m_persona = re.match(r"^round-(\d+)-(.+)\.md$", fn)
            if not m_merged and not m_persona:
                continue
            rtext = read_text_safe(os.path.join(vdir, fn))
            if not rtext:
                continue
            prep = report.parse_report(rtext)
            dur_r = _report_duration_minutes(prep)
            verdicts = _extract_report_verdicts(prep)
            cov = prep.get("coverage") or ""
            if m_merged:
                rn = int(m_merged.group(1))
                merged_rounds.add(rn)
                rm = round_map.setdefault(rn, {"round": rn, "pass_count": 0, "fail_count": 0,
                                              "loop_findings": 0, "wall_minutes": 0.0, "verdict": ""})
                if prep["meta"].get("verdict"):
                    rm["verdict"] = prep["meta"]["verdict"]
                pc = _kv_int(cov, "pass:")
                fc = _kv_int(cov, "fail:")
                if pc is not None:
                    rm["pass_count"] = pc
                if fc is not None:
                    rm["fail_count"] = fc
                if rm["pass_count"] == 0 and rm["fail_count"] == 0 and verdicts:
                    rm["pass_count"] = sum(1 for v in verdicts.values() if v == "pass")
                    rm["fail_count"] = sum(1 for v in verdicts.values() if v == "fail")
                if rm["loop_findings"] == 0 and prep.get("findings"):
                    rm["loop_findings"] = len(prep["findings"])
                if rm["wall_minutes"] <= 0.01 and dur_r > 0:
                    rm["wall_minutes"] = round(dur_r, 2)
            else:
                rn = int(m_persona.group(1))
                agg = persona_rounds.setdefault(rn, {"verdicts": {}, "pass": 0, "fail": 0, "findings": 0, "dur": 0.0})
                for cid, cv in verdicts.items():
                    _merge_claim_verdict(agg["verdicts"], cid, cv)
                pc = _kv_int(cov, "pass:")
                fc = _kv_int(cov, "fail:")
                if pc is not None:
                    agg["pass"] += pc
                if fc is not None:
                    agg["fail"] += fc
                agg["findings"] += len(prep.get("findings") or [])
                if dur_r > agg["dur"]:
                    agg["dur"] = dur_r

    for rn, agg in sorted(persona_rounds.items()):
        if rn in merged_rounds:
            continue
        rm = round_map.setdefault(rn, {"round": rn, "pass_count": 0, "fail_count": 0,
                                      "loop_findings": 0, "wall_minutes": 0.0, "verdict": ""})
        if agg["verdicts"]:
            rm["pass_count"] = sum(1 for v in agg["verdicts"].values() if v == "pass")
            rm["fail_count"] = sum(1 for v in agg["verdicts"].values() if v == "fail")
        else:
            rm["pass_count"] = agg["pass"]
            rm["fail_count"] = agg["fail"]
        rm["loop_findings"] = max(rm["loop_findings"], agg["findings"])
        if not rm["verdict"]:
            rm["verdict"] = "FINDINGS" if (rm["fail_count"] > 0 or rm["loop_findings"] > 0) else "ACTIVE"
        if rm["wall_minutes"] <= 0.01 and agg["dur"] > 0:
            rm["wall_minutes"] = round(agg["dur"], 2)

    live_claims = [c for c in claims if c.get("live")]
    live_n = len(live_claims)
    pass_n = sum(1 for c in live_claims if claim_is_pass(c.get("status")))

    if not round_map and round_n >= 1:
        eff_w = active_wall_min if active_wall_min > 0 else total_elapsed_min
        for k in range(1, round_n + 1):
            if k < round_n:
                fc = max(1, round_n - k)
                pc = max(0, live_n - fc)
                verd = "FINDINGS"
            else:
                pc = max(1, live_n) if latest_verdict == "CLEAN" else pass_n
                fc = 0 if latest_verdict == "CLEAN" else max(0, live_n - pass_n)
                verd = latest_verdict or ""
            round_map[k] = {
                "round": k,
                "pass_count": pc,
                "fail_count": fc,
                "loop_findings": fc,
                "wall_minutes": round(max(1.0, eff_w / float(round_n)), 2),
                "verdict": verd,
            }

    rounds_out = []
    pass_rate_spark = []
    prior_wall = 0.0
    eff_w = active_wall_min if active_wall_min > 0 else total_elapsed_min
    for rn in sorted(round_map):
        rm = round_map[rn]
        if rm["pass_count"] == 0 and rm["fail_count"] == 0 and live_n > 0:
            if rm["verdict"] == "CLEAN":
                rm["pass_count"] = live_n
            elif rm["verdict"] in ("", "ACTIVE"):
                rm["pass_count"] = pass_n
                rm["verdict"] = "ACTIVE"
        if rm["wall_minutes"] <= 0.01:
            rm["wall_minutes"] = round(max(1.0, eff_w - prior_wall), 2)
        prior_wall += rm["wall_minutes"]
        tot = rm["pass_count"] + rm["fail_count"]
        rate = (float(rm["pass_count"]) * 100.0 / float(tot)) if tot > 0 else (100.0 if rm["verdict"] == "CLEAN" else 50.0)
        pass_rate_spark.append(round(rate, 1))
        rounds_out.append(rm)

    return {
        "total_elapsed_min": total_elapsed_min,
        "active_wall_min": active_wall_min,
        "peak_concurrency": peak_concurrency,
        "has_open_spans": has_open_spans,
        "stage_spawns": stage_spawns,
        "stage_minutes": stage_minutes,
        "timeline": timeline,
        "role_efforts": role_efforts,
        "rounds": rounds_out,
        "spend_spark": spend_spark,
        "spawns_spark": spawns_spark,
        "wall_spark": wall_spark,
        "pass_rate_spark": pass_rate_spark,
    }


def parse_profile_md(text, now_dt):
    info = {"name": None, "generated": None, "harness": None, "gaps": [], "stale_days": None}
    if not text:
        return info
    m_name = re.search(r"^#\s*Profile:\s*(.+?)(?:\s+#.*)?$", text, re.M)
    if m_name:
        info["name"] = m_name.group(1).strip()
    m_gen = re.search(r"\bgenerated:\s*(\S+)", text)
    if m_gen:
        info["generated"] = m_gen.group(1).strip()
        gdt = clock.parse_ts(info["generated"])
        if gdt and now_dt and now_dt > gdt:
            days = int((now_dt - gdt).total_seconds() // 86400)
            if days > 30:
                info["stale_days"] = days
    m_har = re.search(r"\bharness:\s*([A-Za-z0-9_-]+)", text)
    if m_har:
        info["harness"] = m_har.group(1).strip()
    secs = speclib.sections(text)
    for line in secs.get("Gaps", []):
        s = re.sub(r"^[-*]\s*", "", line.strip()).strip()
        if s and s.lower() not in ("none", "none.", "(none)"):
            info["gaps"].append(s)
    return info


def extract_escalation_question(text):
    if not text or not text.strip():
        return ""
    secs = speclib.sections(text)
    for sec_name, lines in secs.items():
        if "question" in sec_name.lower() or "unblock" in sec_name.lower():
            body = " ".join(re.sub(r"^[-*]\s*", "", l.strip()) for l in lines if l.strip())
            if body:
                return body[:220]
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip() and not p.strip().startswith("#")]
    for p in reversed(paras):
        clean = re.sub(r"\s+", " ", re.sub(r"^[-*]\s*", "", p)).strip()
        if "?" in clean:
            return clean[:220]
    if paras:
        return re.sub(r"\s+", " ", paras[-1]).strip()[:220]
    return ""


def parse_lessons(home_dir, config, last_view, seen_lessons=None):
    learned = []
    seen = set(seen_lessons or [])
    idx_text = read_text_safe(os.path.join(home_dir, "_lessons", "INDEX.md"))
    cutoff = (last_view or "")[:10] if last_view else ""
    had_index_entries = False
    if idx_text:
        secs = speclib.sections(idx_text)
        for sec in ("Applied", "PRs"):
            for line in secs.get(sec, []):
                s = re.sub(r"^[-*]\s*", "", line.strip()).strip()
                if not s:
                    continue
                had_index_entries = True
                dm = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(.+)$", s)
                if dm:
                    dt_str, rest = dm.group(1), dm.group(2).strip()
                    entry = rest if sec == "Applied" else ("draft PR: " + rest)
                    if cutoff and dt_str < cutoff:
                        continue
                    if entry in seen:
                        continue
                    learned.append(entry)
                elif not cutoff and s not in seen:
                    learned.append(s)
    cfg_learned = config.get("_learned")
    if isinstance(cfg_learned, dict) and not learned and not had_index_entries:
        for k, v in sorted(cfg_learned.items()):
            entry = "%s (%s)" % (k, v)
            if entry not in seen:
                learned.append(entry)
    return learned[:10]


def _squash(text):
    """`auto_merge`, `auto merge` and `auto-merge` name the same config key."""
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def _said_no_default(val):
    return val is None or val is False or str(val).strip().lower() in ("", "none", "null", "no default", "n/a")


def read_pending_question(raw, front_door, run_keys=()):
    """One `pending_questions[]` entry in the shape of config-schema.md, whichever version wrote it; None when empty.

    `command` always works: it is the entry's own command with a `<a|b>`
    placeholder filled in when only one other answer is left, or one built from
    the key and the options.
    """
    if not isinstance(raw, dict):
        text = md_line(raw)
        return {"key": "config", "ts": "", "question": text, "options": [], "default_taken": None, "note": "",
                "command": "%s config <answer>" % front_door} if text else None
    key = md_line(raw.get("key") or raw.get("id") or "config")
    question = md_line(raw.get("question") or raw.get("text"))
    if not question:
        return None
    default = next((raw[k] for k in ("default_taken", "guess", "default") if k in raw), None)
    note = ""
    m = re.search(r"\s*\(?\bDefault(?: taken)?:\s*(.+?)\)?\s*$", question, re.I)
    if m:
        said = m.group(1).strip()
        value = re.split(r"[,;(]|\.(?:\s|$)|\s-\s", said, maxsplit=1)[0].strip()
        question = question[:m.start()].strip() or question
        if _said_no_default(default):
            default, note = value, said[len(value):].strip(" ,;.()-")
    default = None if _said_no_default(default) else ("yes" if default is True else md_line(default))
    options = [md_line("yes" if o is True else "no" if o is False else o) for o in _as_list(raw.get("options"))]
    command = md_line(raw.get("change") or raw.get("resume"))
    slot = re.search(r"<([^<>|]+(?:\|[^<>|]+)+)>", command)
    if slot and not options:
        options = [o.strip() for o in slot.group(1).split("|")]
    others = [o for o in options if o.lower() != (default or "").lower()]
    answer = others[0] if default and len(others) == 1 else "<%s>" % "|".join(others or ["value"])
    if key in run_keys:
        command = command or '%s %s "<answer>"' % (front_door, key)
    elif slot:
        command = command[:slot.start()] + answer + command[slot.end():]
    elif not command:
        command = "%s config %s %s" % (front_door, key, answer)
    return {"key": key, "ts": md_line(raw.get("ts")), "question": question, "options": options,
            "default_taken": default, "note": note, "command": command}


def md_line(val):
    """One line of text safe to write as UTF-8; "" for None and for anything that is not a scalar."""
    return "" if val is None or isinstance(val, (dict, list)) else decisionlib.clean(val)


STAGE_NODE = {"config": "intake", "gated": "spur", "escalated": "spur", "stopped": "spur", "incident": "sentinel"}


def _decision_nodes(row, packages, slices):
    """The graph nodes a decision belongs to."""
    nodes = ["stage:" + STAGE_NODE.get(row["stage"], row["stage"])] if row["stage"] else []
    if row["topic"] in ("gate", "escalation"):
        nodes.append("stage:spur")
    if row["ref"] in packages:
        nodes.append("wave:" + row["ref"])
    if row["ref"] in slices:
        nodes.append("slice:" + row["ref"])
    elif row["stage"] == "nurse":
        nodes += ["slice:" + s for s in slices]
    return sorted(set(nodes), key=nodes.index)


def _finish_decision(row, change=None):
    """Add what the dashboard shows about a decision: a mark and the command that changes it."""
    row.setdefault("derived", False)
    row["mark"] = ("gap" if row["kind"] == "gap" else "none" if row["kind"] == "none"
                   else "promise" if row["topic"] == "bounds" and row["by"] != "human"
                   else "assumption" if row["assumed"] else "default" if row["by"] == "default" else "")
    if row["kind"] != "decision" or row["superseded_by"]:
        row["change"] = None
    elif not row["change"] and row["mark"]:
        row["change"] = change
    return row


def _derived(question, choice, stage, by, **kw):
    row = {k: None for k in ("id", "round", "role", "why", "change", "ref", "topic", "supersedes", "superseded_by")}
    row.update({"ts": "", "alternatives": [], "assumed": False, "kind": "decision", "question": question,
                "choice": choice, "stage": stage, "by": by, "derived": True})
    row.update(kw)
    return row


def older_decisions(run_dir, status, logged):
    """What status.json and intake.md say about a run whose ledger is missing or has no line on a topic."""
    topics = {r["topic"] for r in logged if r["kind"] in ("decision", "none")}
    history = [h for h in _as_list(status.get("history")) if isinstance(h, dict)]
    out = []
    if "assumptions" not in topics and not any(r["assumed"] for r in logged):
        for line in speclib.sections(read_text_safe(os.path.join(run_dir, "intake.md"))).get("Assumptions", []):
            m = re.match(r"^\s*[-*]\s+(.+)$", line)
            text = md_line(m.group(1)) if m else ""
            if text and not re.match(r"^\(?none\b", text, re.I):
                out.append(_derived("Assumed at intake", text, "intake", "agent", topic="assumptions", assumed=True))
    size = md_line(_as_dict(status.get("ticket")).get("size"))
    if size and "size" not in topics:
        out.append(_derived("Ticket size?", size, "prepare", "agent", topic="size"))
    if "light" not in topics:
        for h in history:
            m = re.match(r"^light (on|off)(?:: (.+))?$", md_line(h.get("event")))
            if m:
                out.append(_derived("Light or full run?", "light" if m.group(1) == "on" else "full", "prepare", "script",
                                    role="light.py", topic="light", ts=md_line(h.get("ts")), why=m.group(2)))
    if not any(r["by"] == "human" for r in logged):
        applied = {md_line(h.get("event")).partition("applied: ")[2]: md_line(h.get("ts")) for h in history}
        for text in map(md_line, _as_list(status.get("instructions"))):
            if text:
                out.append(_derived("Instruction from a person", text, "", "human", ts=applied.get(text, "")))
    return out


def collect_decisions(run_dir, status, front_door, key, packages, slices):
    """Every decision of a run in the order it was taken; reminders (kind `asked`) are left out."""
    logged, problems = decisionlib.read(run_dir)
    open_run = status.get("stage") not in ("done", "learn")
    rows = [r for r in logged if r["kind"] != "asked"]
    for r in rows + older_decisions(run_dir, status, logged):
        r["nodes"] = _decision_nodes(r, packages, slices)
        about = r["id"] if r["id"] else re.sub(r'["`]', "'", r["choice"][:60]).rstrip(" .")
        _finish_decision(r, '%s %s "%s: <what you want instead>"' % (front_door, key, about) if open_run else None)
        if r["derived"]:
            # Older facts carry no order of their own: put them before the first later line, or first when undated.
            at = next((i for i, o in enumerate(rows) if not r["ts"] or (o["ts"] and o["ts"] > r["ts"])), len(rows))
            while not r["ts"] and at < len(rows) and rows[at]["derived"] and not rows[at]["ts"]:
                at += 1
            rows.insert(at, r)
    return rows, len(problems)


def collect_home_decisions(home_dir, pending, front_door):
    """What bootstrap and `config` decided, plus defaults only `pending_questions[]` knows about."""
    rows = [r for r in decisionlib.read(home_dir)[0] if r["kind"] == "decision"]
    known = {_squash(r["ref"]) for r in rows if r["ref"]}
    by_key = {_squash(p["key"]): p for p in pending}
    for r in rows:
        p = by_key.get(_squash(r["ref"] or ""))
        _finish_decision(r, p["command"] if p else
                         "%s config %s <value>" % (front_door, r["ref"]) if r["ref"] else None)
    for p in pending:
        if p["default_taken"] is not None and _squash(p["key"]) not in known:
            rows.append(_finish_decision(_derived(
                p["question"], p["default_taken"], "config", "default", ref=p["key"], ts=p["ts"],
                alternatives=[o for o in p["options"] if o.lower() != p["default_taken"].lower()],
                why=p["note"] or None, change=p["command"])))
    return rows


def to_review(rows):
    """Standing defaults, assumptions and gaps: what a person may want to look at."""
    return [r for r in rows if r["mark"] in ("default", "assumption", "gap", "promise") and not r["superseded_by"]]


def collect_epics(home_dir, runs_by_key, front_door):
    epics_dir = os.path.join(home_dir, "_epics")
    if not os.path.isdir(epics_dir):
        return [], []
    epics, epic_needs = [], []
    for name in sorted(os.listdir(epics_dir)):
        if name.startswith("."):
            continue
        edir = os.path.join(epics_dir, name)
        if not os.path.isdir(edir):
            continue
        estatus = _as_dict(load_json_safe(os.path.join(edir, "status.json"), {}))
        graph = _as_dict(load_json_safe(os.path.join(edir, "graph.json"), {}))
        if not estatus and not graph:
            continue
        ekey = str(estatus.get("key") or graph.get("epic") or name)
        nodes = _as_list(graph.get("nodes"))
        done = ready = running = blocked = gated = 0
        for nd in nodes:
            if not isinstance(nd, dict):
                continue
            nkey = str(nd.get("key") or "")
            child_run = runs_by_key.get(nkey)
            cstage = child_run["stage"] if child_run else None
            nst = str(nd.get("status") or "open").lower()
            if nst == "done" or cstage == "done":
                done += 1
            elif cstage in ("gated", "escalated") or (nd.get("gate_on_ready") and nd.get("ready")):
                gated += 1
            elif cstage and cstage not in ("done", "stopped"):
                running += 1
            elif nd.get("ready") is True:
                ready += 1
            else:
                blocked += 1
        ep_ticket = _as_dict(estatus.get("ticket"))
        epics.append({
            "key": ekey,
            "stage": estatus.get("stage") or "planned",
            "summary": (ep_ticket.get("summary") or ""),
            "done": done,
            "ready": ready,
            "running": running,
            "blocked": blocked,
            "gated": gated,
            "decisions": collect_decisions(edir, estatus, front_door, ekey, (), ())[0],
        })
        if estatus.get("stage") == "gated" or estatus.get("pending_gate"):
            pg = estatus.get("pending_gate") or "ticket"
            epic_needs.append({
                "key": ekey,
                "waiting_on": "gate %s" % pg,
                "question": "Epic plan ready (%s). Proceed?" % (ep_ticket.get("summary") or ekey),
                "resume_cmd": "%s %s go" % (front_door, ekey),
            })
    return epics, epic_needs


def collect_run(key, run_dir, config, front_door, now_str, now_dt):
    status = load_json_safe(os.path.join(run_dir, "status.json"), None)
    if not isinstance(status, dict):
        return None
    rkey = str(status.get("key") or key)
    stage = str(status.get("stage") or "prepare")
    mode = str(status.get("mode") or "code")
    round_n = max(1, _safe_int(status.get("round"), 1))
    lane = status.get("lane")

    dec = clock.decide_state(run_dir, status, config, now_str=now_str, no_fetch=True)

    # Spec claims
    spec_path = os.path.join(run_dir, "spec.md")
    spec_text = read_text_safe(spec_path)
    parsed_claims = speclib.parse_claims(spec_text) if spec_text else []
    claims = []
    stakes = speclib.run_stakes(run_dir, [c for c in parsed_claims if c.get("live")], status, config)
    for c in parsed_claims:
        fl = c.get("fields") or {}
        ctype = fl.get("type", "")
        kind, why = speclib.origin_of(c)
        claims.append({
            "id": c["id"],
            "title": c.get("title", ""),
            "live": bool(c.get("live")),
            "type": ctype,
            "status": fl.get("status", "pending"),
            "stakes": stakes.get(c["id"], "") if fl.get("stakes") or stakes.get(c["id"]) != "high" else "high, not given",
            "origin": "%s%s" % (kind, " (%s)" % why if why else "") if kind else "",
            "drop": "%s drop %s" % (speclib.front_door(run_dir), c["id"]) if kind == "added" and c.get("live") else None,
            "bounds": fl.get("bounds", ""),
            "expect": fl.get("expect", ""),
        })

    raw_rigor = (
        _as_dict(status.get("overrides")).get("rigor")
        or status.get("rigor")
        or config.get("rigor")
        or "auto"
    )
    rigor = report.resolve_rigor(str(raw_rigor), status, "high" in stakes.values())

    # Costs & budgets
    budget = costs.effective_budget(status, config)
    cost_rows = costs.read_rows(os.path.join(run_dir, "costs.json"))
    costs_obj = status.get("costs") if isinstance(status.get("costs"), dict) else {}
    life_spawns, life_wall, life_usd = costs.lifetime_totals(run_dir, cost_rows, costs_obj)
    base_spawns = int(costs_obj.get("baseline_spawns", 0) or 0)
    base_wall = int(costs_obj.get("baseline_wall_minutes", 0) or 0)
    base_usd = float(costs_obj.get("baseline_cost_usd", 0.0) or 0.0)
    base_rounds = int(costs_obj.get("baseline_rounds", 0) or 0)
    rebased = any(costs_obj.get(k) for k in ("baseline_spawns", "baseline_wall_minutes", "baseline_cost_usd", "baseline_rounds"))

    by_iso = {"subagent": 0, "subsession": 0, "same-session": 0}
    raw_by_iso = costs_obj.get("by_isolation") if isinstance(costs_obj.get("by_isolation"), dict) else {}
    for k_iso in by_iso:
        by_iso[k_iso] = int(raw_by_iso.get(k_iso, 0) or 0)
    if cost_rows:
        row_iso = {"subagent": 0, "subsession": 0, "same-session": 0}
        for r in cost_rows:
            ik = r.get("isolation") or "subagent"
            if ik in row_iso:
                row_iso[ik] += 1
        for k_iso in by_iso:
            by_iso[k_iso] = max(by_iso[k_iso], row_iso[k_iso])

    win_spawns = max(0, life_spawns - base_spawns)
    win_wall = max(0, life_wall - base_wall)
    win_usd = round(max(0.0, life_usd - base_usd), 6)
    win_rounds = max(1, round_n - base_rounds) if stage not in ("done",) else max(0, round_n - base_rounds)

    # Waves
    waves_doc = load_json_safe(os.path.join(run_dir, "waves.json"), None)
    wave_pkgs = []
    wave_summary = None
    if isinstance(waves_doc, dict) and isinstance(waves_doc.get("packages"), list):
        for p in waves_doc["packages"]:
            if isinstance(p, dict) and p.get("id"):
                wave_pkgs.append({
                    "id": str(p.get("id")),
                    "title": str(p.get("title") or ""),
                    "parallel_group": _safe_int(p.get("parallel_group"), 0),
                    "depends_on": list(_as_list(p.get("depends_on"))),
                    "status": str(p.get("status") or "pending"),
                    "files": list(_as_list(p.get("files"))),
                    "claims": list(_as_list(p.get("claims"))),
                    "branch": p.get("branch"),
                })
        if wave_pkgs:
            nxt = waves.compute_next({"packages": wave_pkgs})
            wave_summary = {
                "total": len(wave_pkgs),
                "done": len(nxt["done"]),
                "running": nxt["running"],
                "ready": nxt["ready_ids"],
                "failed": nxt["failed"],
                "all_done": nxt["all_done"],
            }

    # Stacked PR slices & split plan
    slices_doc = load_json_safe(os.path.join(run_dir, "slices.json"), None)
    split_plan = load_json_safe(os.path.join(run_dir, "split-plan.json"), None)
    slices_list = []
    for s in clock.extract_stack_items(slices_doc):
        if isinstance(s, dict) and s.get("id"):
            slices_list.append({
                "id": str(s.get("id")),
                "title": str(s.get("title") or ""),
                "branch": str(s.get("branch") or ""),
                "base_branch": str(s.get("base_branch") or ""),
                "pr_number": s.get("pr_number"),
                "pr_url": s.get("pr_url"),
                "state": str(s.get("state") or "pending"),
                "owners": list(_as_list(s.get("owners"))),
                "reviewers": list(_as_list(s.get("reviewers"))),
                "files": list(_as_list(s.get("files"))),
            })

    # Verification ledger & latest round report
    vdir = os.path.join(run_dir, "verification")
    ledger_raw = load_json_safe(os.path.join(vdir, "ledger.json"), {})
    ledger_items = []
    if isinstance(ledger_raw, dict):
        for fp, entry in ledger_raw.items():
            if isinstance(entry, dict):
                ledger_items.append({
                    "fingerprint": str(fp),
                    "claim": entry.get("claim") or "spec",
                    "rounds": list(entry.get("rounds") or []),
                    "status": str(entry.get("status") or "open"),
                    "ticket": entry.get("ticket"),
                })

    latest_verdict = verdict_round = None
    latest_coverage = ""
    latest_isolation = None
    round_findings = []
    if os.path.isdir(vdir):
        rnums = []
        active_persona_files = []
        for fn in sorted(os.listdir(vdir)):
            m = re.match(r"^round-(\d+)\.md$", fn)
            if m:
                rnums.append(int(m.group(1)))
                continue
            mp = re.match(r"^round-(\d+)-(.+)\.md$", fn)
            if mp and int(mp.group(1)) == round_n:
                active_persona_files.append(os.path.join(vdir, fn))
        if rnums:
            ln = verdict_round = max(rnums)
            rtext = read_text_safe(os.path.join(vdir, "round-%d.md" % ln))
            if rtext:
                parsed_rep = report.parse_report(rtext)
                latest_verdict = parsed_rep["meta"].get("verdict")
                latest_isolation = parsed_rep["meta"].get("isolation")
                latest_coverage = parsed_rep.get("coverage") or ""
                for f in parsed_rep.get("findings") or []:
                    fl = f.get("fields") or {}
                    round_findings.append({
                        "id": f["id"],
                        "fingerprint": f["fp"],
                        "claim": fl.get("claim", "spec"),
                        "severity": fl.get("severity", ""),
                        "stakes": fl.get("stakes", ""),
                        "category": fl.get("category", ""),
                        "triage": fl.get("triage", "pending"),
                        "observed": fl.get("observed", ""),
                    })
                if ln >= round_n:
                    m_verdicts = _extract_report_verdicts(parsed_rep)
                    for c in claims:
                        if c["live"] and claim_is_pending(c["status"]) and c["id"] in m_verdicts:
                            c["status"] = m_verdicts[c["id"]]

        if (verdict_round or 0) < round_n and active_persona_files:
            live_verdicts = {}
            live_findings = []
            seen_fps = set()
            persona_count = 0
            for ppath in active_persona_files:
                ptext = read_text_safe(ppath)
                if not ptext:
                    continue
                persona_count += 1
                prep = report.parse_report(ptext)
                if not latest_isolation and prep["meta"].get("isolation"):
                    latest_isolation = prep["meta"].get("isolation")
                for cid, cv in _extract_report_verdicts(prep).items():
                    _merge_claim_verdict(live_verdicts, cid, cv)
                for f in prep.get("findings") or []:
                    fkey = f["fp"] or f["id"]
                    if not fkey or fkey not in seen_fps:
                        if fkey:
                            seen_fps.add(fkey)
                        fl = f.get("fields") or {}
                        live_findings.append({
                            "id": f["id"],
                            "fingerprint": f["fp"],
                            "claim": fl.get("claim", "spec"),
                            "severity": fl.get("severity", ""),
                            "stakes": fl.get("stakes", ""),
                            "category": fl.get("category", ""),
                            "triage": fl.get("triage", "pending"),
                            "observed": fl.get("observed", ""),
                        })
            for c in claims:
                if c["live"] and claim_is_pending(c["status"]) and c["id"] in live_verdicts:
                    c["status"] = live_verdicts[c["id"]]
            if live_findings:
                round_findings = live_findings
            if persona_count > 0:
                pc = sum(1 for v in live_verdicts.values() if v == "pass")
                fc = sum(1 for v in live_verdicts.values() if v == "fail")
                latest_coverage = "claims: %d  pass: %d  fail: %d  personas: %d reporting" % (
                    pc + fc, pc, fc, persona_count
                )

    problems, limits = report.leftovers(report.at(run_dir, verdict_round)) if verdict_round else ([], [])

    # Escalation, sanity & thinness
    esc_text = read_text_safe(os.path.join(run_dir, "escalation.md"))
    esc_question = extract_escalation_question(esc_text)
    sanity_text = read_text_safe(os.path.join(run_dir, "sanity.md"))
    sanity_same_session = bool(re.search(r"\bcontext:\s*same-session\b", sanity_text))
    thinness_raw = (
        load_json_safe(os.path.join(run_dir, "refine", "thinness.json"), None)
        or load_json_safe(os.path.join(run_dir, "thinness.json"), None)
    )
    thinness_summary = None
    if isinstance(thinness_raw, dict) and thinness_raw:
        thinness_summary = {
            "ready": bool(thinness_raw.get("ready")),
            "ac_count": _safe_int(thinness_raw.get("ac_count"), 0),
            "blocking_failed": [str(x) for x in _as_list(thinness_raw.get("blocking_failed"))],
        }
    refined = (
        os.path.isfile(os.path.join(run_dir, "refine.md"))
        or os.path.isfile(os.path.join(run_dir, "refine", "gaps.md"))
        or os.path.isfile(os.path.join(run_dir, "refine", "transcript.md"))
        or thinness_summary is not None
    )

    # Lock & resumability
    lock_obj = _as_dict(status.get("lock"))
    lock_owner = lock_obj.get("owner")
    lock_since = lock_obj.get("since")
    lock_expired = False
    if lock_owner and lock_since and now_dt:
        ldt = clock.parse_ts(lock_since)
        if ldt and (now_dt - ldt).total_seconds() > LOCK_EXPIRE_SECONDS:
            lock_expired = True

    resumable_reason = None
    if dec["action"] in ("resume", "resume_from_escalation"):
        resumable_reason = dec["reason"]
    elif stage in ("stopped", "gated", "escalated") and dec["action"] == "advance":
        resumable_reason = dec["reason"]
    elif lock_expired and stage not in ("done", "incident", "stopped", "gated", "escalated"):
        resumable_reason = "lock expired (%s since %s)" % (lock_owner, lock_since)

    pr_obj = _as_dict(status.get("pr"))
    nurse_obj = _as_dict(status.get("nurse"))
    review_obj = _as_dict(status.get("review"))
    sanity_obj = _as_dict(status.get("sanity"))
    sentinel_obj = _as_dict(status.get("sentinel"))
    ticket_obj = _as_dict(status.get("ticket"))
    repo_obj = _as_dict(status.get("repo"))
    history = _as_list(status.get("history"))
    last_hist = history[-1] if history and isinstance(history[-1], dict) else {}

    # Multi-env rollout & soak progress
    envs_cfg = clock.normalize_sentinel_environments(status, config)
    rollout_dec = _as_dict(dec.get("rollout"))
    rollout_summary = None
    if envs_cfg:
        stages_map = _as_dict(sentinel_obj.get("stages"))
        pills = []
        env_items = []
        settled_count = 0
        progress_units = 0.0
        for ecfg in envs_cfg:
            ename = ecfg["name"]
            soak_m = _safe_float(ecfg.get("soak_minutes"), 120.0)
            recheck_m = _safe_float(ecfg.get("recheck_minutes"), 30.0)
            est = _as_dict(stages_map.get(ename))
            is_settled = (
                stage in ("learn", "done")
                or rollout_dec.get("phase") == "complete"
                or clock.is_env_settled(ecfg, est, now_dt)
            )
            rem_e = None
            if is_settled:
                settled_count += 1
                progress_units += 1.0
                if est.get("skipped") is True:
                    estate = "skipped"
                    lbl = "%s: skipped" % ename
                elif stage == "sentinel" and rollout_dec.get("phase") == "recheck" and rollout_dec.get("env") == ename:
                    estate = "recheck"
                    lbl = "%s: recheck" % ename
                else:
                    estate = "healthy"
                    lbl = "%s: healthy" % ename
            else:
                live_dt = clock.parse_ts(est.get("live_at"))
                if live_dt is not None and now_dt is not None:
                    soak_end = live_dt + datetime.timedelta(minutes=soak_m)
                    if now_dt < soak_end:
                        rem_e = max(1, int(math.ceil((soak_end - now_dt).total_seconds() / 60.0)))
                        estate = "soak"
                        lbl = "%s: soak (%dm)" % (ename, rem_e)
                        if soak_m > 0:
                            progress_units += max(0.0, min(0.95, (soak_m - rem_e) / soak_m))
                    else:
                        estate = "check"
                        lbl = "%s: check" % ename
                        progress_units += 0.95
                elif live_dt is not None:
                    estate = "soak"
                    lbl = "%s: soak" % ename
                else:
                    estate = "release"
                    lbl = "%s: release" % ename
            pills.append(lbl)
            env_items.append({
                "name": ename,
                "state": estate,
                "label": lbl,
                "soak_minutes": soak_m,
                "recheck_minutes": recheck_m,
                "remaining_minutes": rem_e,
                "live_at": est.get("live_at") if isinstance(est.get("live_at"), str) else None,
                "version": str(est["version"]) if est.get("version") is not None else None,
                "last_checked_at": est.get("last_checked_at") if isinstance(est.get("last_checked_at"), str) else None,
                "passes": _safe_int(est.get("passes"), 0),
                "healthy": False if est.get("skipped") is True else bool(est.get("healthy") or is_settled),
                "skipped": bool(est.get("skipped") is True),
                "soak_settled": bool(is_settled),
            })
        total_envs = len(env_items)
        first_unsettled = next((e for e in env_items if not e["soak_settled"]), None)
        rollout_pct = 100 if settled_count == total_envs else max(
            0, min(99, int(round(progress_units * 100.0 / max(1, total_envs))))
        )
        rollout_summary = {
            "phase": rollout_dec.get("phase") or ("complete" if first_unsettled is None else first_unsettled["state"]),
            "active_env": rollout_dec.get("env") or (first_unsettled["name"] if first_unsettled is not None else None),
            "frontier_env": rollout_dec.get("frontier_env"),
            "settled_count": settled_count,
            "total": total_envs,
            "pct": rollout_pct,
            "summary": " -> ".join(pills),
            "environments": env_items,
        }

    soak_doc = load_json_safe(os.path.join(vdir, "soak.json"), None)
    soak_info = _as_dict(dec.get("soak"))
    cfg_sen = _as_dict(config.get("sentinel"))
    cfg_window = _safe_float(cfg_sen.get("window_minutes"), 120.0) if "window_minutes" in cfg_sen else 120.0
    if isinstance(soak_doc, dict):
        wait_m = _safe_float(soak_doc["wait_minutes"], cfg_window) if soak_doc.get("wait_minutes") is not None else cfg_window
        raw_rem = soak_info.get("remaining_minutes")
        rem_m = _safe_float(raw_rem, 0.0 if soak_doc.get("settled") else wait_m) if raw_rem is not None else (
            0.0 if soak_doc.get("settled") else wait_m
        )
        settled_flag = bool(soak_doc.get("settled"))
        if settled_flag or wait_m <= 0:
            pct = 100 if (settled_flag or rem_m <= 0) else 0
        else:
            pct = max(0, min(100, int(round((wait_m - rem_m) * 100.0 / max(1.0, wait_m)))))
        soak_summary = {"wait_minutes": wait_m, "remaining_minutes": rem_m, "settled": settled_flag, "pct": pct}
    elif rollout_summary is not None:
        soak_summary = {
            "wait_minutes": sum(e["soak_minutes"] for e in rollout_summary["environments"]),
            "remaining_minutes": _safe_float(soak_info.get("remaining_minutes"), 0.0),
            "settled": rollout_summary["settled_count"] == rollout_summary["total"],
            "pct": rollout_summary["pct"],
        }
    elif soak_info:
        wait_m = cfg_window
        raw_rem = soak_info.get("remaining_minutes")
        rem_m = _safe_float(raw_rem, 0.0)
        settled_flag = bool(soak_info.get("settled"))
        pct = 100 if settled_flag else max(0, min(100, int(round((wait_m - rem_m) * 100.0 / max(1.0, wait_m)))))
        soak_summary = {"wait_minutes": wait_m, "remaining_minutes": rem_m, "settled": settled_flag, "pct": pct}
    else:
        soak_summary = None

    # Pain points summary (from <RUN>/pain_points.json when present)
    pp_raw = load_json_safe(os.path.join(run_dir, "pain_points.json"), None)
    pain_points_summary = None
    if isinstance(pp_raw, dict):
        strong_list = [x for x in _as_list(pp_raw.get("strong_signals")) if isinstance(x, dict)]
        soft_list = [x for x in _as_list(pp_raw.get("soft_signals")) if isinstance(x, dict)]
        rec_list = [x for x in _as_list(pp_raw.get("recurring_fingerprints")) if isinstance(x, dict)]
        sum_list = []
        for sm in _as_list(pp_raw.get("summaries")):
            if isinstance(sm, dict):
                sum_list.append({
                    "fingerprint": str(sm.get("fingerprint") or ""),
                    "category": str(sm.get("category") or ""),
                    "signature": str(sm.get("signature") or ""),
                    "strong": bool(sm.get("strong")),
                    "count": _safe_int(sm.get("count"), 0),
                    "runs": [str(x) for x in _as_list(sm.get("runs"))],
                    "sample_details": [str(x) for x in _as_list(sm.get("sample_details"))[:3]],
                })
        imp_raw = pp_raw.get("improvement_for")
        pain_points_summary = {
            "should_run_retrospector": bool(pp_raw.get("should_run_retrospector")),
            "is_improvement_run": bool(pp_raw.get("is_improvement_run")),
            "improvement_for": str(imp_raw) if imp_raw is not None else None,
            "reason": str(pp_raw.get("reason") or ""),
            "strong_count": len(strong_list),
            "soft_count": len(soft_list),
            "recurring_count": len(rec_list),
            "strong_signals": len(strong_list),
            "recurring_fingerprints": len(rec_list),
            "summaries": sum_list,
        }

    # Resume command & human prompt
    waiting_on = None
    question = ""
    resume_cmd = "%s %s go" % (front_door, rkey)
    needs_human = False

    if (stage == "escalated" and dec["action"] != "advance") or dec["action"] == "escalate":
        needs_human = True
        waiting_on = "escalated"
        question = esc_question or dec["reason"]
        if dec["action"] == "resume_from_escalation":
            waiting_on = "escalated (answered)"
            resume_cmd = "%s %s go" % (front_door, rkey)
        else:
            resume_cmd = '%s %s "<answer>" && %s %s go' % (front_door, rkey, front_door, rkey)
    elif (stage == "gated" and dec["action"] != "advance") or dec["action"] == "open_gate":
        needs_human = True
        gname = status.get("pending_gate") or dec.get("gate") or "merge"
        waiting_on = "gate %s" % gname
        if gname == "merge":
            pnum = pr_obj.get("number")
            sverd = sanity_obj.get("verdict") or "pending"
            apps = _safe_int(review_obj.get("approvals"), 0)
            left = _safe_int(status.get("open_problems"), 0)
            question = "PR #%s green, sanity %s, %d approval(s)%s. Merge?" % (
                pnum or "?", sverd, apps, ", but %d open problem%s" % (left, "" if left == 1 else "s") if left else "")
        elif gname == "split" and isinstance(split_plan, dict):
            question = "Split into %d stacked PRs (%s)? (`go` or `single`)" % (
                len(_as_list(split_plan.get("slices"))), split_plan.get("reason") or "owner/size split"
            )
        else:
            question = "Gate `%s` ready for review. Proceed?" % gname
        resume_cmd = "%s %s go" % (front_door, rkey)
    elif stage == "incident" or dec["action"] == "incident":
        needs_human = True
        waiting_on = "incident"
        question = "Deploy anomaly detected during sentinel watch. Inspect or revert?"
        resume_cmd = "%s %s go" % (front_door, rkey)

    decisions, damaged = collect_decisions(
        run_dir, status, front_door, rkey, [p["id"] for p in wave_pkgs], [s["id"] for s in slices_list])

    artifacts = []
    for rel in ("status.json", "intake.md", "refine.md", "refine/thinness.json", "thinness.json",
                "context.md", "spec.md", "waves.json", "split-plan.json", "slices.json",
                "decisions.jsonl", "escalation.md", "pain_points.json", "pr.md", "sanity.md",
                "verification/ledger.json", "verification/soak.json"):
        fp_full = os.path.join(run_dir, *rel.split("/"))
        if os.path.exists(fp_full):
            artifacts.append(portable_path(fp_full))

    costs_dict = {
        "cost_usd": win_usd,
        "lifetime_cost_usd": life_usd,
        "max_cost_usd": _safe_float(budget.get("max_cost_usd"), 0.0),
        "spawns": win_spawns,
        "lifetime_spawns": life_spawns,
        "max_spawns": _safe_int(budget.get("max_agent_spawns"), 60),
        "wall_minutes": win_wall,
        "lifetime_wall_minutes": life_wall,
        "max_wall_minutes": _safe_int(budget.get("max_wall_minutes"), 240),
        "round": win_rounds,
        "lifetime_round": round_n,
        "max_rounds": _safe_int(budget.get("max_rounds"), 5),
        "rebased": rebased,
        "by_isolation": by_iso,
    }
    analytics = collect_run_analytics(
        run_dir, status, cost_rows, claims, round_n, latest_verdict, stage, costs_dict, now_dt
    )

    return {
        "key": rkey,
        "dir": portable_path(run_dir),
        "mode": mode,
        "rigor": rigor,
        "stage": stage,
        "round": round_n,
        "lane": lane,
        "harness": status.get("harness") or "",
        "summary": str(ticket_obj.get("summary") or ""),
        "size": str(ticket_obj.get("size") or "M"),
        "ticket_url": ticket_obj.get("url"),
        "branch": clock.branch_name_of(status),
        "base": repo_obj.get("base") or "main",
        "refined": refined,
        "thinness": thinness_summary,
        "decision": dec,
        "needs_human": needs_human,
        "waiting_on": waiting_on,
        "question": question,
        "resume_cmd": resume_cmd,
        "resumable": bool(resumable_reason),
        "resumable_reason": resumable_reason,
        "lock": {"owner": lock_owner, "since": lock_since, "expired": lock_expired},
        "costs": costs_dict,
        "waves": wave_pkgs,
        "wave_summary": wave_summary,
        "slices": slices_list,
        "split_plan": {
            "needs_split": bool(split_plan.get("needs_split")),
            "reason": split_plan.get("reason", ""),
            "reviewers": list(_as_list(split_plan.get("reviewers"))),
        } if isinstance(split_plan, dict) else None,
        "pr": {
            "number": pr_obj.get("number"),
            "url": pr_obj.get("url"),
            "draft": bool(pr_obj.get("draft", False)),
            "ready_at": pr_obj.get("ready_at"),
            "merged_sha": pr_obj.get("merged_sha"),
        },
        "nurse": {
            "done": bool(nurse_obj.get("done", False)),
            "passes": _safe_int(nurse_obj.get("passes"), 0),
            "blocked": nurse_obj.get("blocked"),
        },
        "sanity": {
            "verdict": sanity_obj.get("verdict"),
            "same_session": sanity_same_session,
        },
        "review": {
            "open_items": _safe_int(review_obj.get("open_items"), 0),
            "approvals": _safe_int(review_obj.get("approvals"), 0),
            "required_approvals": _safe_int(review_obj.get("required_approvals"), 0),
        },
        "sentinel": {
            "passes": _safe_int(sentinel_obj.get("passes"), 0),
            "soak": soak_summary,
            "rollout": rollout_summary,
        },
        "pain_points": pain_points_summary,
        "decisions": decisions,
        "decisions_damaged": damaged,
        "claims": claims,
        "verdict": latest_verdict,
        "verdict_round": verdict_round,
        "isolation": latest_isolation,
        "coverage": latest_coverage,
        "findings": round_findings,
        "open_problems": problems,
        "known_limits": limits,
        "by_rule": changed_by_rules(run_dir),
        "ledger": ledger_items,
        "gaps": [str(g) for g in _as_list(status.get("gaps"))],
        "last_event": str(last_hist.get("event") or ""),
        "last_ts": str(last_hist.get("ts") or ""),
        "artifacts": artifacts,
        "analytics": analytics,
    }


def changed_by_rules(run_dir):
    """What the person's rules changed in this run, by round: [{id, claim, rule}]."""
    out = []
    for n in reversed(calibrate.rounds_of(run_dir)):
        rows = load_json_safe(os.path.join(run_dir, "verification", "rules-round-%d.json" % n), [])
        out += [{k: str(r.get(k) or "") for k in ("id", "claim", "rule")} for r in _as_list(rows) if isinstance(r, dict)]
    return out


def collect_priorities(home_dir, front_door):
    rules, problems = calibrate.load(home_dir)
    p = calibrate.open_proposal(home_dir)
    return {"rules": [dict(r, text=calibrate.said(r)) for r in rules], "problems": problems,
            "command": front_door + " calibrate",
            "proposal": p and {"text": calibrate.change(p), "because": ", ".join(map(str, p["evidence"])),
                               "yes": "%s calibrate yes %s" % (front_door, p["kind"]),
                               "no": "%s calibrate no %s" % (front_door, p["kind"])}}


def collect_state(home_dir, md_path, html_path, now_str=None):
    ts = clock.now_iso(now_str)
    now_dt = clock.parse_ts(ts)
    config = load_json_safe(os.path.join(home_dir, "config.json"), {})
    if not isinstance(config, dict):
        config = {}

    prof_text = read_text_safe(os.path.join(home_dir, "profile.md"))
    prof_info = parse_profile_md(prof_text, now_dt)
    profile_name = prof_info["name"] or config.get("profile") or "unconfigured"
    front_door = str(config.get("front_door") or "/factory")

    hb = load_json_safe(os.path.join(home_dir, "_heartbeat.json"), {})
    if not isinstance(hb, dict):
        hb = {}
    shift = load_json_safe(os.path.join(home_dir, "_factory", "shift.json"), None)
    open_shift = shift if (isinstance(shift, dict) and not shift.get("closed")) else None

    runs = []
    if os.path.isdir(home_dir):
        for entry in sorted(os.listdir(home_dir)):
            if entry.startswith(("_", ".")) or entry == "tickets":
                continue
            rdir = os.path.join(home_dir, entry)
            if not os.path.isdir(rdir):
                continue
            if not os.path.isfile(os.path.join(rdir, "status.json")):
                continue
            r = collect_run(entry, rdir, config, front_door, ts, now_dt)
            if r is not None:
                runs.append(r)

    runs_by_key = {r["key"]: r for r in runs}
    epics, epic_needs = collect_epics(home_dir, runs_by_key, front_door)

    needs_you = []
    running = []
    waiting_others = []
    done_runs = []
    resumable = []

    for r in runs:
        if r["resumable"]:
            resumable.append({"key": r["key"], "stage": r["stage"], "reason": r["resumable_reason"], "resume_cmd": r["resume_cmd"]})
        if r["needs_human"]:
            needs_you.append({
                "key": r["key"],
                "waiting_on": r["waiting_on"],
                "question": r["question"],
                "resume_cmd": r["resume_cmd"],
            })
        elif r["stage"] == "done":
            done_runs.append(r)
        elif r["stage"] == "stopped" and not r["resumable"]:
            continue
        elif r["stage"] == "nurse" and r["decision"]["action"] == "wait_nurse":
            waiting_others.append(r)
        else:
            running.append(r)

    needs_you.extend(epic_needs)
    pending = [p for p in (read_pending_question(raw, front_door, runs_by_key)
                           for raw in _as_list(config.get("pending_questions"))) if p]
    for p in pending:
        if p["default_taken"] is None:  # with a default the factory goes on, so nobody has to answer
            needs_you.append({"key": p["key"], "waiting_on": "pending question", "question": p["question"],
                              "resume_cmd": p["command"]})

    # Aggregate gaps
    gaps = list(prof_info["gaps"])
    if prof_info["stale_days"]:
        gaps.append("profile.md is %d days old (refresh with `%s config rediscover`)" % (prof_info["stale_days"], front_door))
    run_gap_map = {}
    for r in runs:
        for g in r["gaps"]:
            run_gap_map.setdefault(g, []).append(r["key"])
        if r["isolation"] == "same-session":
            run_gap_map.setdefault("verifier isolation: same-session", []).append(r["key"])
        if r["sanity"]["same_session"]:
            run_gap_map.setdefault("sanity check: same-session", []).append(r["key"])
    for gtext, rkeys in sorted(run_gap_map.items()):
        gaps.append("%s (%s)" % (gtext, ", ".join(rkeys)))

    learned = parse_lessons(
        home_dir, config, hb.get("last_view"), _as_list(hb.get("seen_lessons"))
    )
    fleet_usd = round(sum(r["costs"]["lifetime_cost_usd"] for r in runs), 2)
    fleet_spawns = sum(r["costs"]["lifetime_spawns"] for r in runs)

    done_runs.sort(key=lambda r: r["last_ts"], reverse=True)

    return {
        "generated_at": ts,
        "home": portable_path(home_dir),
        "md_path": portable_path(md_path),
        "html_path": portable_path(html_path),
        "watch_command": version.watch_command(home_dir),
        "profile": profile_name,
        "harness": prof_info["harness"] or "",
        "front_door": front_door,
        "heartbeat": {
            "last_tick": hb.get("last_tick") or "never",
            "loop": hb.get("loop") or "none",
            "idle_since": hb.get("idle_since"),
        },
        "shift": {
            "mode": open_shift.get("mode"),
            "label": open_shift.get("label") or open_shift.get("epic"),
            "parallel": open_shift.get("parallel"),
            "tickets": len(_as_list(open_shift.get("tickets"))),
        } if open_shift else None,
        "kpis": {
            "needs_you": len(needs_you),
            "running": len(running),
            "waiting": len(waiting_others),
            "done": len(done_runs),
            "fleet_cost_usd": fleet_usd,
            "fleet_spawns": fleet_spawns,
        },
        "needs_you": needs_you,
        "priorities": collect_priorities(home_dir, front_door),
        "home_decisions": collect_home_decisions(home_dir, pending, front_door),
        "running": running,
        "waiting_on_others": waiting_others,
        "epics": epics,
        "gaps": gaps,
        "learned": learned,
        "recently_done": done_runs[:10],
        "resumable": resumable,
        "runs": runs,
    }


def _format_waves_or_stack(r):
    parts = []
    ws = r.get("wave_summary")
    if ws:
        wtxt = "waves %d/%d done" % (ws["done"], ws["total"])
        if ws["ready"]:
            wtxt += " (ready: %s)" % ",".join(ws["ready"])
        elif ws["running"]:
            wtxt += " (running: %s)" % ",".join(ws["running"])
        parts.append(wtxt)
    slices = r.get("slices") or []
    if slices:
        merged_n = sum(1 for s in slices if s.get("state") == "merged")
        parts.append("stack %d/%d merged" % (merged_n, len(slices)))
    return "; ".join(parts) if parts else "single"


def _format_spend_spawns(r):
    c = r["costs"]
    usd = c["cost_usd"]
    max_u = c["max_cost_usd"]
    if max_u > 0:
        utxt = "$%.2f/$%.2f" % (usd, max_u)
    else:
        utxt = "$%.2f" % usd
    if c["rebased"]:
        utxt += " (life $%.2f)" % c["lifetime_cost_usd"]
    stxt = "%d/%d spawns" % (c["spawns"], c["max_spawns"])
    sub_n = c["by_isolation"].get("subsession", 0)
    if sub_n:
        stxt += " (%d subsession)" % sub_n
    return "%s, %s" % (utxt, stxt)


def _format_pr_cell(r):
    slices = r.get("slices") or []
    if slices:
        items = []
        for s in slices:
            pnum = s.get("pr_number")
            st = s.get("state") or "pending"
            tag = "#%s" % pnum if pnum else s["id"]
            items.append("%s:%s(%s)" % (s["id"], tag, st))
        return ", ".join(items)
    pnum = r["pr"].get("number")
    if pnum:
        return "#%s%s" % (pnum, " (draft)" if r["pr"].get("draft") else "")
    return "–"


MAX_MD_DECISIONS = 12


def _markdown_decisions(state):
    """Standing defaults, assumptions and gaps of the open runs and the home; the page has the whole ledger."""
    rows = [("factory", d) for d in to_review(state["home_decisions"])]
    for r in state["runs"]:
        if r["stage"] not in ("done", "learn", "stopped"):
            rows += [(r["key"], d) for d in to_review(r["decisions"])]
    if not rows:
        return []
    out = ["", "## Defaults and assumptions", "| Key | Kind | Decision | Change |", "|---|---|---|---|"]
    for key, d in rows[:MAX_MD_DECISIONS]:
        text = ("nothing logged on %s in %s round %s" % (d["topic"], d["stage"], d["round"]) if d["mark"] == "gap"
                else "%s %s" % (d["question"], d["choice"]) if d["question"].endswith("?")
                else "%s: %s" % (d["question"], d["choice"]))
        out.append("| %s | %s | %s | %s |" % (
            md_cell(key), "not logged" if d["mark"] == "gap" else d["mark"], md_cell(text),
            "`%s`" % md_cell(d["change"]) if d["change"] else "–"))
    if len(rows) > MAX_MD_DECISIONS:
        out.append("")
        out.append("%d more in the HTML page." % (len(rows) - MAX_MD_DECISIONS))
    return out


def _markdown_priorities(state):
    p = state["priorities"]
    changed = ["- %s %s: %s" % (r["key"], c["claim"], "%s %s" % (c["id"], c["rule"])) for r in state["runs"]
               if r["stage"] not in ("done", "learn", "stopped") for c in r["by_rule"]]
    if not (p["rules"] or p["problems"] or p["proposal"]):
        return ["", "No rules yet for what matters to you: `%s` asks, in about two minutes." % p["command"]]
    out = ["", "## What matters to you"] + ["- " + r["text"] for r in p["rules"]] + ["- not a rule: " + t for t in p["problems"]]
    if p["proposal"]:
        out += ["", "This may be out of date: %s, because of %s. `%s` or `%s`" % (
            p["proposal"]["text"], p["proposal"]["because"], p["proposal"]["yes"], p["proposal"]["no"])]
    return out + (["", "Changed by your rules:"] + changed if changed else [])


def render_markdown(state):
    hb = state["heartbeat"]
    lines = [
        "# Factory — %s   profile: %s   heartbeat: %s, %s" % (
            state["generated_at"], state["profile"], hb["last_tick"], hb["loop"]
        ),
        "lattice: `%s`" % state["html_path"],
        "live: `%s`" % state["watch_command"],
    ]

    if state["needs_you"]:
        lines.extend(["", "## Needs you", "| Key | Waiting on | Question | Resume |", "|---|---|---|---|"])
        for item in state["needs_you"]:
            lines.append("| %s | %s | %s | `%s` |" % (
                md_cell(item["key"]), md_cell(item["waiting_on"]),
                md_cell(item["question"]), md_cell(item["resume_cmd"]),
            ))

    if state["running"]:
        lines.extend([
            "", "## Running",
            "| Key | Mode | Rigor | Stage | Round | Waves / Stack | Spend & Spawns | Next |",
            "|---|---|---|---|---|---|---|---|",
        ])
        for r in state["running"]:
            stage_lbl = r["stage"] + (" (%s)" % r["lane"] if r.get("lane") else "")
            nxt = r["decision"].get("action") or "–"
            if r["decision"].get("next_stage") and r["decision"]["next_stage"] != r["stage"]:
                nxt = "%s -> %s" % (nxt, r["decision"]["next_stage"])
            if r["stage"] == "sentinel" and r["sentinel"].get("rollout"):
                nxt = "%s (%s)" % (nxt, r["sentinel"]["rollout"]["summary"])
            lines.append("| %s | %s | %s | %s | %d | %s | %s | %s |" % (
                md_cell(r["key"]), md_cell(r["mode"]), md_cell(r["rigor"]),
                md_cell(stage_lbl), r["round"], md_cell(_format_waves_or_stack(r)),
                md_cell(_format_spend_spawns(r)), md_cell(nxt),
            ))

    if state["waiting_on_others"]:
        lines.extend([
            "", "## Waiting on others",
            "| Key | PR | CI | Sanity | Review | Approvals |",
            "|---|---|---|---|---|---|",
        ])
        for r in state["waiting_on_others"]:
            ci = "green" if r["nurse"]["done"] else ("blocked" if r["nurse"]["blocked"] else "pending")
            san = r["sanity"]["verdict"] or "pending"
            if r["sanity"]["same_session"]:
                san += " (same-session)"
            rev_parts = ["%d open" % r["review"]["open_items"]]
            slices = r.get("slices") or []
            revs = []
            for s in slices:
                for rv in s.get("reviewers") or []:
                    if rv not in revs:
                        revs.append(rv)
            if revs:
                rev_parts.append(" ".join(revs))
            apps = "%d/%d" % (r["review"]["approvals"], r["review"]["required_approvals"])
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                md_cell(r["key"]), md_cell(_format_pr_cell(r)), md_cell(ci),
                md_cell(san), md_cell(", ".join(rev_parts)), md_cell(apps),
            ))

    if state["epics"]:
        lines.extend(["", "## Epics", "| Epic | Done | Ready | Running | Blocked | Gated |", "|---|---|---|---|---|---|"])
        for ep in state["epics"]:
            lines.append("| %s | %d | %d | %d | %d | %d |" % (
                md_cell(ep["key"]), ep["done"], ep["ready"], ep["running"], ep["blocked"], ep["gated"],
            ))

    lines.extend(_markdown_decisions(state))
    lines.extend(_markdown_priorities(state))

    if state["gaps"]:
        lines.extend(["", "## Gaps"])
        for g in state["gaps"]:
            lines.append("- " + g)

    if state["learned"]:
        lines.extend(["", "## Learned since last view"])
        for l in state["learned"]:
            lines.append("- " + l)

    if state["recently_done"]:
        lines.extend(["", "## Recently done", "| Key | Finished | Rounds | PR | Sentinel |", "|---|---|---|---|---|"])
        for r in state["recently_done"]:
            rollout_info = r["sentinel"].get("rollout")
            if rollout_info:
                sent = rollout_info["summary"]
            else:
                sent = "settled" if (r["sentinel"]["soak"] or {}).get("settled") else (
                    "passes: %d" % r["sentinel"]["passes"] if r["sentinel"]["passes"] else "skipped"
                )
            lines.append("| %s | %s | %d | %s | %s |" % (
                md_cell(r["key"]), md_cell(r["last_ts"] or "–"), r["round"],
                md_cell(_format_pr_cell(r)), md_cell(sent),
            ))

    if not any((state["needs_you"], state["running"], state["waiting_on_others"],
                state["epics"], state["recently_done"])):
        lines.extend(["", "Idle. Run `%s <input>` to start a ticket." % state["front_door"]])

    return "\n".join(lines) + "\n"


def beside(html_path, ext):
    return os.path.splitext(html_path)[0] + ext


def write_sidecar(html_path, rev, every, live):
    """Tell open pages which revision is on disk, when that was checked, and whether somebody keeps checking."""
    write_whole(beside(html_path, ".rev.js"), "window.factoryRevision && factoryRevision(%s, %d, %g, %s);\n" % (
        json.dumps(rev), time.time() * 1000, every, "true" if live else "false"))


def write_page(state, md_path, html_path, rev):
    """Write both files; returns the Markdown."""
    md_out = render_markdown(state)
    write_whole(md_path, md_out)
    write_whole(html_path, lattice.render_html(
        state, rev, os.path.basename(beside(html_path, ".rev.js")), state["watch_command"]))
    return md_out


def watch_lock(html_path):
    """An open, locked file while this process is the only watcher; None when there is another one."""
    fh = open(beside(html_path, ".watch.lock"), "a")
    if fcntl is not None:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return None
    return fh


NOT_STATE = {".git", "node_modules", "scratch", "_repos", "_self", "_tools", "build", "__pycache__", ".venv", ".pytest_cache"}


def fingerprint(home_dir):
    """{path: (mtime, size)} of the state files; worktrees, clones and the dashboard's own files are left out."""
    seen = {}
    if not os.path.isdir(home_dir):
        return seen
    base = home_dir.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(home_dir):
        dirs[:] = [] if root.count(os.sep) - base >= 5 else [
            d for d in dirs if d not in NOT_STATE and not d.startswith("wt-") and not d.startswith("scratch-")]
        for f in files:
            if f.startswith("_dashboard.") or f.endswith(".tmp") or f.endswith(".swp") or f == ".DS_Store":
                continue
            try:
                st = os.stat(os.path.join(root, f))
                seen[os.path.join(root, f)] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass  # gone since the listing
    return seen


def _changed_relpath(home_dir, prev_fp, next_fp):
    if not prev_fp:
        return ""
    best_path, best_mtime = "", -1
    for path, stamp in next_fp.items():
        if prev_fp.get(path) != stamp and stamp[0] >= best_mtime:
            best_mtime = stamp[0]
            best_path = path
    if not best_path:
        for path in prev_fp:
            if path not in next_fp:
                best_path = path
                break
    if not best_path:
        return ""
    try:
        return os.path.relpath(best_path, home_dir)
    except ValueError:
        return os.path.basename(best_path)


def load_demo_state(md_path, html_path, now_str=None):
    with tempfile.TemporaryDirectory(prefix="factory-demo-") as tmp_dir:
        demo_fixtures.write_demo_home(tmp_dir)
        st = collect_state(tmp_dir, md_path, html_path, now_str=now_str or "2026-12-31T04:00:00Z")
        st["home"] = "$FACTORY_HOME (demo)"
        return st


def half_written(seen):
    """A config.json or status.json that is no JSON right now: a run is probably writing it."""
    for path in seen:
        if os.path.basename(path) in ("config.json", "status.json"):
            try:
                with open(path, encoding="utf-8") as fh:
                    json.load(fh)
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                return path
    return None


def _stop(signum, frame):
    raise KeyboardInterrupt


def watch(home_dir, md_path, html_path, every, idle_minutes, open_page):
    """Keep the page current until interrupted or idle. Reads run state, never writes it."""
    def tell(text):
        print("dashboard.py: " + text, file=sys.stderr, flush=True)

    os.makedirs(home_dir, exist_ok=True)
    os.makedirs(os.path.dirname(html_path), exist_ok=True)
    lock = watch_lock(html_path)
    if lock is None:
        tell("%s is already being watched" % portable_path(html_path))
        if open_page and os.path.isfile(html_path):
            webbrowser.open(Path(html_path).as_uri())
        return 0
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):  # SIGINT too: a background job starts with it ignored
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _stop)
    seen, rev, tries, said = None, "", 0, None
    changed_at = rendered_at = time.monotonic()
    tell("watching %s every %gs, page %s, Ctrl-C to stop" % (portable_path(home_dir), every, portable_path(html_path)))
    why = "stopped"
    try:
        while True:
            now = time.monotonic()
            try:
                if not os.path.isdir(home_dir):
                    why = "the home is gone"
                    break
                cur = fingerprint(home_dir)
                if cur != seen or now - rendered_at >= 60:  # some of what is shown depends only on the time
                    if tries < 5 and half_written(cur):
                        tries += 1
                    else:
                        if cur != seen:
                            changed_at = now
                        state = collect_state(home_dir, md_path, html_path)
                        new = lattice.revision(state)
                        if new != rev:
                            write_page(state, md_path, html_path, new)
                        seen, rev, tries, rendered_at, said = cur, new, 0, now, None
                        if open_page:
                            open_page = False
                            webbrowser.open(Path(html_path).as_uri())
                if rev:
                    write_sidecar(html_path, rev, every, True)
            except Exception as e:  # keep the last good page and try again
                if str(e) != said:
                    said = str(e)
                    tell("not rendered, trying again: %s: %s" % (type(e).__name__, e))
            if now - changed_at >= idle_minutes * 60:
                why = "nothing changed for %g minutes" % idle_minutes
                break
            time.sleep(every)
    except KeyboardInterrupt:
        pass
    try:
        if rev and os.path.isdir(home_dir):
            write_sidecar(html_path, rev, every, False)
    finally:
        lock.close()
    tell(why)
    return 0


def local_host(header, bound):
    """Whether a Host header names this server. A web page can point a name of its own at 127.0.0.1 (DNS rebinding), never an address."""
    try:
        name = urllib.parse.urlsplit("//" + (header or "")).hostname or ""
    except ValueError:
        return False
    if name and name in ("localhost", bound.lower()):
        return True
    try:
        return bool(ipaddress.ip_address(name))
    except ValueError:
        return False


def serve(home_dir, md_path, html_path, host, port, poll_ms, idle_minutes, open_page, start_demo):
    """Serve live interactive dashboard over HTTP + Server-Sent Events (`/events`)."""
    def tell(text):
        print("dashboard.py: " + text, file=sys.stderr, flush=True)

    poll_ms = max(50, min(10000, int(poll_ms)))
    demo_cache = load_demo_state(md_path, html_path)

    class LiveHub:
        def __init__(self):
            self.cond = threading.Condition()
            self.stopping = False
            self.demo = bool(start_demo)
            self.poll_ms = poll_ms
            self.paused = False
            self.seq = 0
            self.rev = ""
            self.state = None
            self.views = None
            self.scan_ms = 0.0
            self.changed = ""
            self.force_rescan = False

        def refresh(self, changed_rel="", force_notify=False):
            t0 = time.monotonic()
            if self.demo:
                next_state = demo_cache
            else:
                next_state = collect_state(home_dir, md_path, html_path)
            scan_ms = round((time.monotonic() - t0) * 1000.0, 2)
            next_rev = lattice.revision(next_state) + ("-demo" if self.demo else "")
            with self.cond:
                rev_changed = next_rev != self.rev
                self.scan_ms = scan_ms
                if changed_rel:
                    self.changed = changed_rel
                if rev_changed or self.state is None or force_notify:
                    self.state = next_state
                    self.rev = next_rev
                    self.views = lattice.render_live_fragments(next_state, next_rev)
                    self.seq += 1
                    self.cond.notify_all()
                return self.snapshot_locked()

        def snapshot_locked(self):
            return {
                "seq": self.seq,
                "rev": self.rev,
                "poll_ms": self.poll_ms,
                "paused": self.paused,
                "demo": self.demo,
                "scan_ms": self.scan_ms,
                "changed": self.changed,
                "state": self.state,
                "views": self.views,
            }

        def stop(self):
            with self.cond:
                self.stopping = True
                self.cond.notify_all()

    hub = LiveHub()
    hub.refresh(force_notify=True)

    class _Server(http.server.ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True

        def handle_error(self, request, client_address):
            if not isinstance(sys.exc_info()[1], ConnectionError):  # a closed page is no error
                super().handle_error(request, client_address)

    class _Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            return

        def _send_bytes(self, status_code, content_type, body):
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def _refused(self):
            asked, origin = self.headers.get("Host"), self.headers.get("Origin")
            if local_host(asked, host) and origin in (None, "http://%s" % asked):
                return False
            self._send_bytes(403, "text/plain; charset=utf-8", b"open the dashboard at its own address\n")
            return True

        def do_GET(self):
            if self._refused():
                return
            path_only = self.path.split("?", 1)[0]
            if path_only in ("/", "/index.html"):
                with hub.cond:
                    snap = hub.snapshot_locked()
                page = lattice.render_html(
                    snap["state"],
                    rev=snap["rev"],
                    sidecar="",
                    watch=snap["state"]["watch_command"],
                    serve_cfg={
                        "poll_ms": snap["poll_ms"],
                        "paused": snap["paused"],
                        "demo": snap["demo"],
                        "scan_ms": snap["scan_ms"],
                        "changed": snap["changed"],
                    },
                )
                self._send_bytes(200, "text/html; charset=utf-8", page.encode("utf-8"))
                return

            if path_only == "/api/state":
                with hub.cond:
                    snap = hub.snapshot_locked()
                self._send_bytes(200, "application/json; charset=utf-8", json.dumps(snap).encode("utf-8"))
                return

            if path_only == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                seen_seq = -1
                try:
                    while True:
                        with hub.cond:
                            if hub.stopping:
                                break
                            if hub.seq == seen_seq:
                                hub.cond.wait(timeout=15.0)
                                if hub.stopping:
                                    break
                            if hub.seq == seen_seq:
                                payload = None
                            else:
                                seen_seq = hub.seq
                                payload = hub.snapshot_locked()
                        if payload is None:
                            self.wfile.write(b": keepalive\n\n")
                        else:
                            msg = "event: snapshot\ndata: %s\n\n" % json.dumps(payload, separators=(",", ":"))
                            self.wfile.write(msg.encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                return

            self._send_bytes(404, "text/plain; charset=utf-8", b"not found\n")

        def do_POST(self):
            if self._refused():
                return
            path_only = self.path.split("?", 1)[0]
            if path_only != "/api/control":
                self._send_bytes(404, "text/plain; charset=utf-8", b"not found\n")
                return
            length = _safe_int(self.headers.get("Content-Length"), 0)
            raw = self.rfile.read(max(0, min(length, 65536))).decode("utf-8", errors="replace") if length > 0 else "{}"
            try:
                req = _as_dict(json.loads(raw))
            except ValueError:
                req = {}
            act = str(req.get("action") or "")
            if act == "toggle_demo":
                with hub.cond:
                    hub.demo = not hub.demo
                    hub.changed = ""
                snap = hub.refresh(force_notify=True)
            elif act == "set_poll":
                with hub.cond:
                    if "poll_ms" in req:
                        hub.poll_ms = max(50, min(10000, _safe_int(req.get("poll_ms"), hub.poll_ms)))
                    if "paused" in req:
                        hub.paused = bool(req.get("paused"))
                    hub.force_rescan = not hub.paused
                    hub.cond.notify_all()
                snap = hub.refresh(force_notify=True)
            elif act == "rescan":
                with hub.cond:
                    hub.force_rescan = True
                    hub.cond.notify_all()
                snap = hub.refresh(force_notify=True)
            else:
                with hub.cond:
                    snap = hub.snapshot_locked()
            self._send_bytes(200, "application/json; charset=utf-8", json.dumps(snap).encode("utf-8"))

    httpd = _Server((host, port), _Handler)
    bound_host, bound_port = httpd.server_address[0], httpd.server_address[1]
    url = "http://%s:%d/" % (bound_host, bound_port)

    def poll_worker():
        seen_fp = fingerprint(home_dir)
        tries = 0
        changed_at = last_clock_at = time.monotonic()
        while not hub.stopping:
            with hub.cond:
                wait_s = float(hub.poll_ms) / 1000.0
                hub.cond.wait(timeout=wait_s)
                if hub.stopping:
                    break
                is_demo = hub.demo
                is_paused = hub.paused
                forced = hub.force_rescan
                hub.force_rescan = False
            now_m = time.monotonic()
            if idle_minutes and (now_m - changed_at >= idle_minutes * 60.0):
                hub.stop()
                threading.Thread(target=httpd.shutdown, daemon=True).start()
                break
            if is_demo or (is_paused and not forced):
                continue
            cur_fp = fingerprint(home_dir)
            fs_diff = cur_fp != seen_fp
            has_open = any(
                (r.get("analytics") or {}).get("has_open_spans")
                or ((r.get("sentinel") or {}).get("soak") or {}).get("remaining_minutes", 0) > 0
                for r in ((hub.state or {}).get("runs") or [])
            )
            clock_due = has_open and (now_m - last_clock_at >= 1.0)
            if forced or fs_diff or clock_due:
                if fs_diff and tries < 4 and half_written(cur_fp):
                    tries += 1
                    continue
                rel = _changed_relpath(home_dir, seen_fp, cur_fp) if fs_diff else ""
                if fs_diff:
                    changed_at = now_m
                seen_fp = cur_fp
                tries = 0
                last_clock_at = now_m
                try:
                    hub.refresh(changed_rel=rel)
                except Exception:
                    pass

    poller = threading.Thread(target=poll_worker, daemon=True)
    poller.start()

    def _handle_sig(signum, frame):
        hub.stop()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    for sname in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, sname):
            signal.signal(getattr(signal, sname), _handle_sig)

    tell("serving %s (watching %s every %dms, Ctrl-C to stop)" % (url, portable_path(home_dir), poll_ms))
    if open_page:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        hub.stop()
        httpd.server_close()
    tell("stopped")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", help="factory state home (default: $FACTORY_HOME or $HOME/.factory)")
    ap.add_argument("--md", help="output Markdown path (default: <home>/_dashboard.md)")
    ap.add_argument("--html", help="output HTML path (default: <home>/_dashboard.html)")
    ap.add_argument("--json", action="store_true", help="print structured JSON summary including resumable runs")
    ap.add_argument("--tick", action="store_true", help="heartbeat render: update last_tick instead of last_view")
    ap.add_argument("--demo", action="store_true", help="render built-in multi-run demo fixtures")
    ap.add_argument("--serve", action="store_true", help="serve live dashboard over HTTP + SSE on 127.0.0.1")
    ap.add_argument("--host", default="127.0.0.1", help="with --serve: bind address (default: 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8765, help="with --serve: TCP port, 0 picks a free port (default: 8765)")
    ap.add_argument("--poll-ms", type=int, default=250, help="with --serve: poll interval in ms (default: 250)")
    ap.add_argument("--watch", nargs="?", type=float, const=2.0, metavar="SECONDS",
                    help="keep rendering while the state changes (default: look every 2 seconds)")
    ap.add_argument("--open", action="store_true", help="with --watch or --serve: open the page in the browser")
    ap.add_argument("--idle", type=float, default=60.0, metavar="MINUTES",
                    help="with --watch or --serve: stop after this long without a change (default: 60)")
    ap.add_argument("--now", help="override current UTC ISO timestamp")
    a = ap.parse_args(argv)
    if a.watch is None and not a.serve and a.open:
        ap.error("--open needs --watch or --serve")
    if a.watch is not None and (a.serve or a.json or a.tick or a.now):
        ap.error("--watch does not go with --serve, --json, --tick or --now")
    if a.serve and (a.json or a.tick or a.now):
        ap.error("--serve does not go with --json, --tick or --now")
    if a.watch is not None and not (0.2 <= a.watch <= 3600 and a.idle > 0):
        ap.error("--watch takes 0.2 to 3600 seconds, --idle more than 0 minutes")
    if a.serve and not (0 <= a.port <= 65535 and a.idle > 0):
        ap.error("--port must be 0..65535 and --idle more than 0 minutes")

    default_home = os.environ.get("FACTORY_HOME") or os.path.join(
        os.environ.get("HOME") or os.path.expanduser("~"), ".factory"
    )
    home_dir = os.path.abspath(clock.expand_path(a.home) if a.home else default_home)
    page = "_dashboard.demo" if a.demo and not a.serve else "_dashboard"  # examples never replace the real page
    md_path = os.path.abspath(clock.expand_path(a.md) if a.md else os.path.join(home_dir, page + ".md"))
    html_path = os.path.abspath(clock.expand_path(a.html) if a.html else os.path.join(home_dir, page + ".html"))

    if a.serve:
        return serve(home_dir, md_path, html_path, a.host, a.port, a.poll_ms, a.idle, a.open, a.demo)

    if a.watch is not None:
        return watch(home_dir, md_path, html_path, a.watch, a.idle, a.open)

    state = load_demo_state(md_path, html_path, now_str=a.now) if a.demo else collect_state(
        home_dir, md_path, html_path, now_str=a.now
    )
    rev = lattice.revision(state)
    md_out = write_page(state, md_path, html_path, rev)
    if not a.demo:
        lock = watch_lock(html_path)
        if lock is not None:  # a watcher says so itself, and says it is live
            write_sidecar(html_path, rev, 2, False)
            lock.close()

        hb_path = os.path.join(home_dir, "_heartbeat.json")
        hb_doc = _as_dict(load_json_safe(hb_path, {}))
        if not hb_doc.get("loop"):
            hb_doc["loop"] = "none"
        if a.tick:
            hb_doc["last_tick"] = state["generated_at"]
        else:
            hb_doc["last_view"] = state["generated_at"]
            prev_seen = [str(x) for x in _as_list(hb_doc.get("seen_lessons"))]
            for item in state.get("learned") or []:
                if item not in prev_seen:
                    prev_seen.append(item)
            hb_doc["seen_lessons"] = prev_seen[-100:]
        write_whole(hb_path, json.dumps(hb_doc, indent=2) + "\n")

    if a.json:
        summary = {
            "generated_at": state["generated_at"],
            "home": state["home"],
            "md_path": state["md_path"],
            "html_path": state["html_path"],
            "profile": state["profile"],
            "kpis": state["kpis"],
            "resumable": state["resumable"],
            "needs_you": state["needs_you"],
            "home_decisions": state["home_decisions"],
            "running": [r["key"] for r in state["running"]],
            "waiting_on_others": [r["key"] for r in state["waiting_on_others"]],
            "recently_done": [r["key"] for r in state["recently_done"]],
            "runs": {
                r["key"]: {
                    "stage": r["stage"],
                    "round": r["round"],
                    "action": r["decision"].get("action"),
                    "rollout": r["sentinel"].get("rollout"),
                    "pain_points": r.get("pain_points"),
                    "decisions": r["decisions"],
                }
                for r in state["runs"]
            },
        }
        sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    else:
        sys.stdout.write(md_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
