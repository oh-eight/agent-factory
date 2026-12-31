#!/usr/bin/env python3
"""Zero-token factory dashboard & interactive state lattice generator.

Reads $FACTORY_HOME and atomically writes _dashboard.md and _dashboard.html.
"""
import argparse
import datetime
import html
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import clock  # noqa: E402
import costs  # noqa: E402
import report  # noqa: E402
import spec as speclib  # noqa: E402
import waves  # noqa: E402

LOCK_EXPIRE_SECONDS = 2 * 3600


def write_whole(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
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


def safe_json_for_script(data):
    raw = json.dumps(data, separators=(",", ":"))
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def md_cell(text):
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s.replace("|", "\\|") if s else "–"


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


def collect_run(key, run_dir, config, budget, front_door, now_str, now_dt):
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
    live_types = set()
    for c in parsed_claims:
        fl = c.get("fields") or {}
        ctype = fl.get("type", "")
        if c.get("live"):
            live_types.add(ctype)
        claims.append({
            "id": c["id"],
            "title": c.get("title", ""),
            "live": bool(c.get("live")),
            "type": ctype,
            "status": fl.get("status", "pending"),
            "bounds": fl.get("bounds", ""),
            "expect": fl.get("expect", ""),
        })

    raw_rigor = (
        _as_dict(status.get("overrides")).get("rigor")
        or status.get("rigor")
        or config.get("rigor")
        or "auto"
    )
    rigor = report.resolve_rigor(str(raw_rigor), config, status, live_types)

    # Costs & budgets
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
                "running": len(nxt["running"]),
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

    latest_verdict = None
    latest_coverage = ""
    latest_isolation = None
    round_findings = []
    if os.path.isdir(vdir):
        rnums = []
        for fn in os.listdir(vdir):
            m = re.match(r"^round-(\d+)\.md$", fn)
            if m:
                rnums.append(int(m.group(1)))
        if rnums:
            ln = max(rnums)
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
                        "category": fl.get("category", ""),
                        "triage": fl.get("triage", "pending"),
                        "observed": fl.get("observed", ""),
                    })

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
            question = "PR #%s green, sanity %s, %d approval(s). Merge?" % (pnum or "?", sverd, apps)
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

    artifacts = []
    for rel in ("status.json", "intake.md", "refine.md", "refine/thinness.json", "thinness.json",
                "context.md", "spec.md", "waves.json", "split-plan.json", "slices.json",
                "escalation.md", "pain_points.json", "pr.md", "sanity.md",
                "verification/ledger.json", "verification/soak.json"):
        fp_full = os.path.join(run_dir, *rel.split("/"))
        if os.path.exists(fp_full):
            artifacts.append(portable_path(fp_full))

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
        "costs": {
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
        },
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
        "claims": claims,
        "verdict": latest_verdict,
        "isolation": latest_isolation,
        "coverage": latest_coverage,
        "findings": round_findings,
        "ledger": ledger_items,
        "gaps": [str(g) for g in _as_list(status.get("gaps"))],
        "last_event": str(last_hist.get("event") or ""),
        "last_ts": str(last_hist.get("ts") or ""),
        "artifacts": artifacts,
    }


def collect_state(home_dir, md_path, html_path, now_str=None):
    ts = clock.now_iso(now_str)
    now_dt = clock.parse_ts(ts)
    config = load_json_safe(os.path.join(home_dir, "config.json"), {})
    if not isinstance(config, dict):
        config = {}
    budget = dict(clock.BUDGET)
    if isinstance(config.get("budget"), dict):
        budget.update(config["budget"])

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
            r = collect_run(entry, rdir, config, budget, front_door, ts, now_dt)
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
    for pq in config.get("pending_questions") or []:
        if isinstance(pq, dict):
            qkey = str(pq.get("key") or "config")
            qtxt = str(pq.get("question") or pq.get("text") or "")
            qcmd = str(pq.get("resume") or ("%s config %s" % (front_door, qkey)))
        else:
            qkey = "config"
            qtxt = str(pq)
            qcmd = "%s config <answer>" % front_door
        if qtxt:
            needs_you.append({"key": qkey, "waiting_on": "pending question", "question": qtxt, "resume_cmd": qcmd})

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
            wtxt += " (run: %s)" % ",".join(ws["running"])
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


def render_markdown(state):
    hb = state["heartbeat"]
    lines = [
        "# Factory — %s   profile: %s   heartbeat: %s, %s" % (
            state["generated_at"], state["profile"], hb["last_tick"], hb["loop"]
        ),
        "lattice: `%s`" % state["html_path"],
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


STAGE_ORDER = (
    "intake", "refine", "prepare", "spec", "verify",
    "pr", "nurse", "merge", "sentinel", "learn", "done",
)


def _esc(val):
    return html.escape(str(val if val is not None else ""), quote=True)


def _stage_rank(stage, guarded=None):
    if stage in ("gated", "escalated", "stopped"):
        ref = guarded or "verify"
        return STAGE_ORDER.index(ref) if ref in STAGE_ORDER else 4
    if stage == "incident":
        return STAGE_ORDER.index("sentinel")
    return STAGE_ORDER.index(stage) if stage in STAGE_ORDER else 2


def _node_visual_state(node_stage, run):
    cur = run["stage"]
    if cur == "done":
        if node_stage == "refine" and not run.get("refined"):
            return "skipped"
        return "done"
    if node_stage == "refine" and not run.get("refined") and _stage_rank(cur) > 1:
        return "skipped"
    guarded = run["decision"].get("next_stage") if cur == "gated" else None
    cur_idx = _stage_rank(cur, guarded=guarded)
    n_idx = STAGE_ORDER.index(node_stage) if node_stage in STAGE_ORDER else 0
    if cur in ("escalated", "incident") and n_idx == cur_idx:
        return "alert"
    if cur == "gated" and n_idx == cur_idx:
        return "gated"
    if n_idx < cur_idx:
        return "done"
    if n_idx == cur_idx:
        return "active"
    return "pending"


def _svg_ring(cx, cy, radius, pct, label, cls=""):
    circ = 2.0 * 3.14159265 * radius
    clamped = max(0.0, min(100.0, float(pct)))
    dash = round(circ * clamped / 100.0, 2)
    gap = round(circ - dash, 2)
    return (
        '<g class="ring-grp %s">'
        '<circle class="ring-bg" cx="%.1f" cy="%.1f" r="%.1f"/>'
        '<circle class="ring-fg" cx="%.1f" cy="%.1f" r="%.1f" '
        'stroke-dasharray="%.2f %.2f" transform="rotate(-90 %.1f %.1f)"/>'
        '<text class="ring-lbl" x="%.1f" y="%.1f" text-anchor="middle">%s</text>'
        '</g>'
    ) % (cls, cx, cy, radius, cx, cy, radius, dash, gap, cx, cy, cx, cy + 3.0, _esc(label))


def _svg_box_node(rkey, node_id, x, y, w, h, title, sub, vstate, aria):
    cx = x + w / 2.0
    parts = [
        '<g class="lattice-node st-%s" tabindex="0" role="button" '
        'data-run="%s" data-node="%s" aria-label="%s">' % (
            _esc(vstate), _esc(rkey), _esc(node_id), _esc(aria)
        ),
        '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="7"/>' % (x, y, w, h),
        '<text class="nd-title" x="%.1f" y="%.1f" text-anchor="middle">%s</text>' % (
            cx, y + (17 if sub else h / 2.0 + 4), _esc(title)
        ),
    ]
    if sub:
        parts.append(
            '<text class="nd-sub" x="%.1f" y="%.1f" text-anchor="middle">%s</text>' % (
                cx, y + 31, _esc(sub)
            )
        )
    parts.append("</g>")
    return "".join(parts)


def _svg_edge(x1, y1, x2, y2, marker_id="arrow", cls="edge"):
    mx = (x1 + x2) / 2.0
    return '<path class="%s" d="M%.1f,%.1f C%.1f,%.1f %.1f,%.1f %.1f,%.1f" marker-end="url(#%s)"/>' % (
        cls, x1, y1, mx, y1, mx, y2, x2, y2, marker_id
    )


def _render_empty_lattice_svg():
    return (
        '<svg class="lattice-svg" viewBox="0 0 1160 240" role="img" aria-label="Empty factory state lattice">'
        '<polygon class="plate plate-plan" points="38,24 276,24 260,216 22,216"/>'
        '<text class="plate-title" x="48" y="48">PLAN</text>'
        '<polygon class="plate plate-build" points="304,24 692,24 676,216 288,216"/>'
        '<text class="plate-title" x="316" y="48">BUILD &amp; VERIFY</text>'
        '<polygon class="plate plate-ship" points="720,24 1144,24 1128,216 704,216"/>'
        '<text class="plate-title" x="732" y="48">SHIP</text>'
        '<text class="empty-svg-msg" x="580" y="130" text-anchor="middle">'
        'No runs recorded in $FACTORY_HOME yet — start with your front door command.'
        '</text>'
        '</svg>'
    )


def _render_run_lattice_svg(r):
    rkey = r["key"]
    mid = "arr-" + re.sub(r"[^A-Za-z0-9_-]", "-", rkey)
    out = [
        '<svg class="lattice-svg" viewBox="0 0 1160 310" role="group" '
        'aria-label="State lattice for %s">' % _esc(rkey),
        '<defs><marker id="%s" viewBox="0 0 10 10" refX="8" refY="5" '
        'markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        '<path d="M 0 1 L 10 5 L 0 9 z" class="arrow-head"/></marker></defs>' % _esc(mid),
        # Three sheared isometric / parallelogram stage plates
        '<polygon class="plate plate-plan" points="42,28 278,28 260,290 24,290"/>',
        '<text class="plate-title" x="52" y="50">PLAN</text>',
        '<polygon class="plate plate-build" points="306,28 694,28 676,290 288,290"/>',
        '<text class="plate-title" x="318" y="50">BUILD &amp; VERIFY</text>',
        '<polygon class="plate plate-ship" points="722,28 1146,28 1128,290 704,290"/>',
        '<text class="plate-title" x="734" y="50">SHIP</text>',
    ]

    # PLAN plate: intake -> refine -> prepare (+ rigor & size badge)
    out.append(_svg_edge(106, 146, 122, 146, mid))
    out.append(_svg_edge(180, 146, 196, 146, mid))
    out.append(_svg_edge(262, 146, 310, 146, mid))
    out.append(_svg_box_node(
        rkey, "stage:intake", 48, 126, 58, 40, "intake", r["mode"],
        _node_visual_state("intake", r), "%s stage intake" % rkey
    ))
    out.append(_svg_box_node(
        rkey, "stage:refine", 122, 126, 58, 40, "refine",
        "ran" if r.get("refined") else "auto",
        _node_visual_state("refine", r), "%s stage refine" % rkey
    ))
    out.append(_svg_box_node(
        rkey, "stage:prepare", 196, 126, 66, 40, "prepare",
        "%s · %s" % (r["rigor"], r["size"]),
        _node_visual_state("prepare", r), "%s stage prepare rigor %s size %s" % (rkey, r["rigor"], r["size"])
    ))

    # BUILD & VERIFY plate: spec -> wave DAG (or direct) -> verify + feedback loop + gated/escalated spur
    spec_vst = _node_visual_state("spec", r)
    ver_vst = _node_visual_state("verify", r)
    out.append(_svg_box_node(
        rkey, "stage:spec", 310, 126, 62, 40, "spec",
        "%d claims" % sum(1 for c in r["claims"] if c.get("live")),
        spec_vst, "%s stage spec" % rkey
    ))

    wpkgs = r.get("waves") or []
    if wpkgs:
        groups = {}
        for p in wpkgs:
            groups.setdefault(int(p.get("parallel_group", 0)), []).append(p)
        gkeys = sorted(groups.keys())
        ready_set = set((r.get("wave_summary") or {}).get("ready") or [])
        col_span = 186.0 / max(1, len(gkeys))
        pkg_coords = {}
        for ci, gk in enumerate(gkeys):
            col_pkgs = groups[gk]
            wx = 388.0 + ci * col_span
            ww = min(56.0, max(42.0, col_span - 12.0))
            out.append('<text class="wave-hdr" x="%.1f" y="76" text-anchor="middle">W%d</text>' % (wx + ww / 2.0, gk))
            step_y = min(52.0, 150.0 / max(1, len(col_pkgs)))
            start_y = 146.0 - ((len(col_pkgs) - 1) * step_y) / 2.0 - 18.0
            for pi, p in enumerate(col_pkgs):
                wy = start_y + pi * step_y
                pkg_coords[p["id"]] = (wx, wy, ww, 36.0)

        all_dep_targets = {dep for p in wpkgs for dep in (p.get("depends_on") or [])}
        for p in wpkgs:
            px, py, pw, ph = pkg_coords[p["id"]]
            deps = [d for d in (p.get("depends_on") or []) if d in pkg_coords]
            if not deps:
                out.append(_svg_edge(372, 146, px, py + ph / 2.0, mid))
            else:
                for d in deps:
                    dx, dy, dw, dh = pkg_coords[d]
                    out.append(_svg_edge(dx + dw, dy + dh / 2.0, px, py + ph / 2.0, mid))
            if p["id"] not in all_dep_targets:
                out.append(_svg_edge(px + pw, py + ph / 2.0, 588, 146, mid))

        for p in wpkgs:
            px, py, pw, ph = pkg_coords[p["id"]]
            pst = p.get("status") or "pending"
            if pst == "done":
                pvst = "done"
            elif pst == "failed":
                pvst = "alert"
            elif pst == "running" or p["id"] in ready_set:
                pvst = "active"
            elif pst == "skipped":
                pvst = "skipped"
            else:
                pvst = "pending"
            sub_lbl = "ready" if (pst == "pending" and p["id"] in ready_set) else pst
            out.append(_svg_box_node(
                rkey, "wave:" + p["id"], px, py, pw, ph, p["id"], sub_lbl, pvst,
                "%s wave package %s (%s)" % (rkey, p["id"], sub_lbl)
            ))
    else:
        out.append(_svg_edge(372, 146, 588, 146, mid))

    out.append(_svg_box_node(
        rkey, "stage:verify", 588, 126, 76, 40, "verify",
        "r%d %s" % (r["round"], r.get("verdict") or ""),
        ver_vst, "%s stage verify round %d" % (rkey, r["round"])
    ))

    # Feedback loop arc for round > 1 or active lane
    if r["round"] > 1 or r.get("lane"):
        lane_name = r.get("lane") or "spec"
        back_x = 341 if lane_name == "fix" else (626 if lane_name == "verify" else 229)
        out.append(
            '<path class="edge edge-loop" d="M626,126 C626,64 %.1f,64 %.1f,126" marker-end="url(#%s)"/>' % (
                back_x, back_x, _esc(mid)
            )
        )
        out.append(
            '<text class="loop-lbl" x="%.1f" y="72" text-anchor="middle">r%d lane: %s</text>' % (
                (626 + back_x) / 2.0, r["round"], _esc(lane_name)
            )
        )

    # Gated / escalated spur node
    spur_vst = "alert" if r["stage"] == "escalated" else ("gated" if r["stage"] == "gated" else "pending")
    spur_title = "escalated" if r["stage"] == "escalated" else (
        ("gate: " + str(r["waiting_on"]).replace("gate ", "")) if r["stage"] == "gated" else "gate / valve"
    )
    spur_sub = "action needed" if r["needs_human"] else "clear"
    out.append('<path class="edge edge-spur" d="M626,166 L626,222" marker-end="url(#%s)"/>' % _esc(mid))
    out.append(_svg_box_node(
        rkey, "stage:spur", 574, 222, 102, 40, spur_title, spur_sub, spur_vst,
        "%s %s (%s)" % (rkey, spur_title, spur_sub)
    ))

    # SHIP plate: pr -> stacked PR lanes (or single nurse lane with rings) -> merge -> sentinel (soak ring) -> learn -> done
    out.append(_svg_edge(664, 146, 724, 146, mid))
    out.append(_svg_box_node(
        rkey, "stage:pr", 724, 126, 52, 40, "pr",
        ("#%s" % r["pr"]["number"]) if r["pr"].get("number") else ("draft" if r["pr"].get("draft") else "open"),
        _node_visual_state("pr", r), "%s stage pr" % rkey
    ))

    ci_pct = 100 if r["nurse"]["done"] else (25 if r["nurse"]["passes"] else 0)
    san_pct = 100 if r["sanity"]["verdict"] == "MATCH" else (0 if not r["sanity"]["verdict"] else 50)
    req_a = max(1, r["review"]["required_approvals"]) if r["review"]["required_approvals"] else 1
    app_pct = 100 if (r["review"]["approvals"] >= req_a and r["review"]["approvals"] > 0) else (
        min(99, int(r["review"]["approvals"] * 100 / req_a))
    )

    slices = r.get("slices") or []
    if slices:
        step_sy = min(56.0, 180.0 / max(1, len(slices)))
        start_sy = 146.0 - ((len(slices) - 1) * step_sy) / 2.0 - 22.0
        for si, sl in enumerate(slices):
            sy = start_sy + si * step_sy
            st_s = (sl.get("state") or "pending").lower()
            svst = "done" if st_s == "merged" else ("active" if st_s == "open" else "pending")
            s_ci = 100 if st_s == "merged" else ci_pct
            s_san = 100 if st_s == "merged" else san_pct
            s_app = 100 if st_s == "merged" else app_pct
            p_lbl = "#%s" % sl["pr_number"] if sl.get("pr_number") else sl["id"]
            rev_lbl = ",".join(sl.get("reviewers") or [])[:14] or st_s
            out.append(_svg_edge(776, 146, 792, sy + 22, mid))
            out.append(_svg_edge(914, sy + 22, 928, 146, mid))
            out.append(
                '<g class="lattice-node st-%s" tabindex="0" role="button" data-run="%s" '
                'data-node="slice:%s" aria-label="%s stacked slice %s %s">'
                '<rect x="792" y="%.1f" width="122" height="44" rx="7"/>'
                '<text class="nd-title" x="800" y="%.1f">%s %s</text>'
                '<text class="nd-sub" x="800" y="%.1f">%s</text>'
                '%s%s%s</g>' % (
                    svst, _esc(rkey), _esc(sl["id"]), _esc(rkey), _esc(sl["id"]), _esc(st_s),
                    sy, sy + 17, _esc(sl["id"]), _esc(p_lbl), sy + 32, _esc(rev_lbl),
                    _svg_ring(868, sy + 22, 8, s_ci, "C"),
                    _svg_ring(886, sy + 22, 8, s_san, "S"),
                    _svg_ring(904, sy + 22, 8, s_app, "R"),
                )
            )
    else:
        nvst = _node_visual_state("nurse", r)
        out.append(_svg_edge(776, 146, 792, 146, mid))
        out.append(_svg_edge(914, 146, 928, 146, mid))
        out.append(
            '<g class="lattice-node st-%s" tabindex="0" role="button" data-run="%s" '
            'data-node="stage:nurse" aria-label="%s stage nurse CI %d%% sanity %s">'
            '<rect x="792" y="118" width="122" height="56" rx="7"/>'
            '<text class="nd-title" x="802" y="138">nurse</text>'
            '<text class="nd-sub" x="802" y="156">%s</text>'
            '%s%s%s</g>' % (
                nvst, _esc(rkey), _esc(rkey), ci_pct, _esc(r["sanity"]["verdict"] or "pending"),
                _esc(r["sanity"]["verdict"] or "checks"),
                _svg_ring(864, 146, 9, ci_pct, "C"),
                _svg_ring(884, 146, 9, san_pct, "S"),
                _svg_ring(904, 146, 9, app_pct, "R"),
            )
        )

    out.append(_svg_box_node(
        rkey, "stage:merge", 928, 126, 56, 40, "merge",
        "merged" if r["pr"].get("merged_sha") else "gate",
        _node_visual_state("merge", r), "%s stage merge" % rkey
    ))
    out.append(_svg_edge(984, 146, 998, 146, mid))

    soak_pct = (r["sentinel"].get("soak") or {}).get("pct", 100 if r["stage"] in ("learn", "done") else 0)
    senvst = _node_visual_state("sentinel", r)
    rollout_node = r["sentinel"].get("rollout")
    if rollout_node:
        sen_title = "sentinel"
        if rollout_node.get("active_env"):
            sen_sub = "%s %d/%d" % (rollout_node["active_env"][:6], rollout_node["settled_count"], rollout_node["total"])
        else:
            sen_sub = "%d/%d env" % (rollout_node["settled_count"], rollout_node["total"])
        sen_aria = "%s stage sentinel %s" % (rkey, rollout_node["summary"])
    else:
        sen_title = "soak"
        sen_sub = "%d%%" % soak_pct
        sen_aria = "%s stage sentinel soak %d%%" % (rkey, soak_pct)
    out.append(
        '<g class="lattice-node st-%s" tabindex="0" role="button" data-run="%s" '
        'data-node="stage:sentinel" aria-label="%s">'
        '<rect x="998" y="118" width="68" height="56" rx="7"/>'
        '<text class="nd-title" x="1022" y="142" text-anchor="middle">%s</text>'
        '<text class="nd-sub" x="1022" y="158" text-anchor="middle">%s</text>'
        '%s</g>' % (
            senvst, _esc(rkey), _esc(sen_aria), _esc(sen_title), _esc(sen_sub),
            _svg_ring(1053, 146, 9, soak_pct, "W"),
        )
    )

    out.append(_svg_edge(1066, 136, 1080, 108, mid))
    out.append(_svg_box_node(
        rkey, "stage:learn", 1080, 88, 54, 38, "learn", "",
        _node_visual_state("learn", r), "%s stage learn" % rkey
    ))
    out.append('<path class="edge" d="M1107,126 L1107,164" marker-end="url(#%s)"/>' % _esc(mid))
    out.append(_svg_box_node(
        rkey, "stage:done", 1080, 164, 54, 38, "done", "",
        _node_visual_state("done", r), "%s stage done" % rkey
    ))
    out.append("</svg>")
    return "".join(out)


def _bar_html(label, val_txt, sub_txt, pct):
    clamped = max(0, min(100, int(pct)))
    tone = "bar-warn" if clamped >= 85 else "bar-ok"
    return (
        '<div class="budget-item">'
        '<div class="budget-top"><span class="budget-lbl">%s</span><span class="budget-val">%s</span></div>'
        '<div class="budget-track"><div class="budget-fill %s" style="width:%d%%"></div></div>'
        '<div class="budget-sub">%s</div>'
        '</div>'
    ) % (_esc(label), _esc(val_txt), tone, clamped, _esc(sub_txt))


def _render_budget_bars(r):
    c = r["costs"]
    if c["max_cost_usd"] > 0:
        u_pct = int(round(c["cost_usd"] * 100.0 / c["max_cost_usd"]))
        u_val = "$%.2f / $%.2f" % (c["cost_usd"], c["max_cost_usd"])
    else:
        u_pct = min(100, int(round(c["cost_usd"] * 10.0))) if c["cost_usd"] > 0 else 0
        u_val = "$%.2f (uncapped)" % c["cost_usd"]
    u_sub = ("rebased window · lifetime $%.2f" % c["lifetime_cost_usd"]) if c["rebased"] else "current budget window"

    iso = c["by_isolation"]
    sp_pct = int(round(c["spawns"] * 100.0 / max(1, c["max_spawns"])))
    sp_val = "%d / %d" % (c["spawns"], c["max_spawns"])
    sp_sub = "subagent %d · subsession %d · inline %d" % (
        iso.get("subagent", 0), iso.get("subsession", 0), iso.get("same-session", 0)
    )
    if c["rebased"]:
        sp_sub += " (life %d)" % c["lifetime_spawns"]

    w_pct = int(round(c["wall_minutes"] * 100.0 / max(1, c["max_wall_minutes"])))
    w_val = "%d / %d min" % (c["wall_minutes"], c["max_wall_minutes"])
    w_sub = ("lifetime %d min" % c["lifetime_wall_minutes"]) if c["rebased"] else "active minutes (human waits excluded)"

    r_pct = int(round(c["round"] * 100.0 / max(1, c["max_rounds"])))
    r_val = "%d / %d" % (c["round"], c["max_rounds"])
    r_sub = ("round %d total (rebased)" % c["lifetime_round"]) if c["rebased"] else ("rigor: %s" % r["rigor"])

    return (
        '<div class="budget-grid">'
        + _bar_html("USD Spend", u_val, u_sub, u_pct)
        + _bar_html("Isolated Spawns", sp_val, sp_sub, sp_pct)
        + _bar_html("Active Wall Minutes", w_val, w_sub, w_pct)
        + _bar_html("Rounds", r_val, r_sub, r_pct)
        + "</div>"
    )


LATTICE_CSS = """
:root {
  color-scheme: light dark;
  --bg: #0d1117; --surface: #151b23; --surface-2: #1c2430; --border: #2d3748;
  --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff; --ok: #3fb950;
  --warn: #d29922; --err: #f85149; --plate-a: rgba(88,166,255,0.07);
  --plate-b: rgba(63,185,80,0.07); --plate-c: rgba(210,153,34,0.07);
}
@media (prefers-color-scheme: light) {
  :root:not([data-theme="dark"]) {
    --bg: #f6f8fa; --surface: #ffffff; --surface-2: #f0f3f6; --border: #d0d7de;
    --text: #1f2328; --muted: #59636e; --accent: #0969da; --ok: #1a7f37;
    --warn: #9a6700; --err: #cf222e; --plate-a: rgba(9,105,218,0.06);
    --plate-b: rgba(26,127,55,0.06); --plate-c: rgba(154,103,0,0.06);
  }
}
:root[data-theme="light"] {
  --bg: #f6f8fa; --surface: #ffffff; --surface-2: #f0f3f6; --border: #d0d7de;
  --text: #1f2328; --muted: #59636e; --accent: #0969da; --ok: #1a7f37;
  --warn: #9a6700; --err: #cf222e; --plate-a: rgba(9,105,218,0.06);
  --plate-b: rgba(26,127,55,0.06); --plate-c: rgba(154,103,0,0.06);
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 18px 22px 36px; background: var(--bg); color: var(--text);
  font: 14px/1.45 ui-sans-serif, system-ui, -apple-system, sans-serif;
}
code, pre, .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12.5px; }
.top-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
.top-title { font-size: 18px; font-weight: 700; margin: 0; }
.top-meta { color: var(--muted); font-size: 12.5px; }
.btn, .pill {
  background: var(--surface); color: var(--text); border: 1px solid var(--border);
  border-radius: 999px; padding: 5px 12px; font-size: 12.5px; cursor: pointer;
}
.btn:hover, .pill:hover { border-color: var(--accent); }
.pill[aria-selected="true"], .pill.active { background: var(--accent); color: #fff; border-color: var(--accent); }
.kpi-strip { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 10px; margin-bottom: 14px; }
.kpi-card { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
.kpi-lbl { color: var(--muted); font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.04em; }
.kpi-val { font-size: 20px; font-weight: 700; margin-top: 2px; }
.kpi-alert .kpi-val { color: var(--err); }
.controls-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; margin-bottom: 14px; }
.pill-group { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.workspace-grid { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: 16px; align-items: start; }
@media (max-width: 1024px) { .workspace-grid { grid-template-columns: 1fr; } }
.run-card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px; margin-bottom: 14px; }
.run-hdr { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 8px; }
.run-key { font-weight: 700; font-size: 15px; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11.5px; background: var(--surface-2); border: 1px solid var(--border); }
.badge-alert { border-color: var(--err); color: var(--err); }
.badge-ok { border-color: var(--ok); color: var(--ok); }
.lattice-svg { width: 100%; height: auto; display: block; overflow: visible; }
.plate { stroke: var(--border); stroke-width: 1.2; }
.plate-plan { fill: var(--plate-a); }
.plate-build { fill: var(--plate-b); }
.plate-ship { fill: var(--plate-c); }
.plate-title { fill: var(--muted); font-size: 11px; font-weight: 700; letter-spacing: 0.08em; }
.wave-hdr, .loop-lbl { fill: var(--muted); font-size: 10.5px; font-weight: 600; }
.empty-svg-msg { fill: var(--muted); font-size: 13px; }
.edge { fill: none; stroke: var(--border); stroke-width: 1.6; }
.edge-loop { stroke: var(--warn); stroke-dasharray: 4 3; }
.edge-spur { stroke: var(--border); stroke-dasharray: 3 3; }
.arrow-head { fill: var(--muted); }
.lattice-node { cursor: pointer; outline: none; }
.lattice-node rect { fill: var(--surface); stroke: var(--border); stroke-width: 1.5; transition: stroke 0.12s, stroke-width 0.12s; }
.lattice-node:hover rect, .lattice-node:focus rect, .lattice-node.selected rect { stroke: var(--accent); stroke-width: 2.4; }
.lattice-node.st-done rect { stroke: var(--ok); }
.lattice-node.st-active rect { stroke: var(--accent); stroke-width: 2.2; }
.lattice-node.st-gated rect { stroke: var(--warn); stroke-width: 2.2; }
.lattice-node.st-alert rect { stroke: var(--err); stroke-width: 2.2; }
.lattice-node.st-skipped { opacity: 0.55; }
.nd-title { fill: var(--text); font-size: 11.5px; font-weight: 600; }
.nd-sub { fill: var(--muted); font-size: 9.8px; }
.ring-bg { fill: none; stroke: var(--border); stroke-width: 2.4; }
.ring-fg { fill: none; stroke: var(--ok); stroke-width: 2.4; stroke-linecap: round; }
.ring-lbl { fill: var(--muted); font-size: 7.5px; font-weight: 700; }
.budget-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-top: 10px; }
.budget-item { background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
.budget-top { display: flex; justify-content: space-between; font-size: 12px; font-weight: 600; margin-bottom: 5px; }
.budget-track { height: 6px; background: var(--border); border-radius: 4px; overflow: hidden; }
.budget-fill { height: 100%; background: var(--accent); }
.budget-fill.bar-warn { background: var(--err); }
.budget-sub { color: var(--muted); font-size: 11px; margin-top: 4px; }
.drawer { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px; position: sticky; top: 14px; }
.drawer h2 { margin: 0 0 6px; font-size: 15px; }
.drawer h3 { margin: 12px 0 4px; font-size: 12px; text-transform: uppercase; color: var(--muted); letter-spacing: 0.04em; }
.drawer ul { margin: 4px 0; padding-left: 18px; font-size: 12.5px; }
.drawer li { margin-bottom: 3px; }
.resume-box { display: flex; gap: 6px; align-items: center; background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; padding: 7px 9px; margin-top: 8px; }
.resume-box code { flex: 1; word-break: break-all; }
"""

LATTICE_JS = """
(function() {
  var dataEl = document.getElementById("factory-lattice-data");
  var STATE = dataEl ? JSON.parse(dataEl.textContent || "{}") : {};
  var runsByKey = {};
  (STATE.runs || []).forEach(function(r) { runsByKey[r.key] = r; });

  var root = document.documentElement;
  var themeBtn = document.getElementById("theme-toggle");
  var prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  var curTheme = prefersDark ? "dark" : "light";
  function syncThemeBtn() {
    if (!themeBtn) return;
    var isDark = curTheme === "dark";
    themeBtn.setAttribute("aria-pressed", isDark ? "true" : "false");
    themeBtn.textContent = isDark ? "Theme: Dark" : "Theme: Light";
  }
  syncThemeBtn();
  if (themeBtn) {
    themeBtn.addEventListener("click", function() {
      curTheme = curTheme === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", curTheme);
      syncThemeBtn();
    });
  }

  var activeFilter = "all";
  var selectedRun = "";
  function applyFilters() {
    var cards = document.querySelectorAll(".run-card");
    cards.forEach(function(card) {
      var rk = card.getAttribute("data-run-key");
      var cat = card.getAttribute("data-category");
      var matchFilter = (activeFilter === "all") || (cat === activeFilter);
      var matchRun = (!selectedRun) || (rk === selectedRun);
      card.hidden = !(matchFilter && matchRun);
    });
  }

  document.querySelectorAll("[data-filter]").forEach(function(btn) {
    btn.addEventListener("click", function() {
      activeFilter = btn.getAttribute("data-filter") || "all";
      selectedRun = "";
      document.querySelectorAll("[data-filter]").forEach(function(b) {
        b.setAttribute("aria-selected", b === btn ? "true" : "false");
      });
      document.querySelectorAll("[data-select-run]").forEach(function(b) {
        b.classList.remove("active");
      });
      applyFilters();
    });
  });

  document.querySelectorAll("[data-select-run]").forEach(function(btn) {
    btn.addEventListener("click", function() {
      var rk = btn.getAttribute("data-select-run") || "";
      selectedRun = (selectedRun === rk) ? "" : rk;
      document.querySelectorAll("[data-select-run]").forEach(function(b) {
        b.classList.toggle("active", b.getAttribute("data-select-run") === selectedRun);
      });
      applyFilters();
      if (runsByKey[rk]) renderDrawer(runsByKey[rk], "stage:" + runsByKey[rk].stage);
    });
  });

  function el(tag, cls, txt) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (txt !== undefined && txt !== null) node.textContent = String(txt);
    return node;
  }

  function renderDrawer(run, nodeSpec) {
    var box = document.getElementById("drawer-body");
    if (!box || !run) return;
    box.textContent = "";
    var parts = (nodeSpec || "").split(":");
    var nkind = parts[0] || "stage";
    var nid = parts[1] || run.stage;

    box.appendChild(el("h2", "", run.key + " — " + nkind + " " + nid));
    if (run.summary) box.appendChild(el("div", "top-meta", run.summary));

    if (run.question) {
      box.appendChild(el("h3", "", "Unblocking Question (" + (run.waiting_on || run.stage) + ")"));
      box.appendChild(el("div", "", run.question));
    }

    var rbox = el("div", "resume-box");
    rbox.appendChild(el("code", "", run.resume_cmd || ""));
    var cbtn = el("button", "btn", "Copy Resume Command");
    cbtn.type = "button";
    cbtn.id = "copy-resume-btn";
    cbtn.addEventListener("click", function() {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(run.resume_cmd || "");
      }
      cbtn.textContent = "Copied";
      setTimeout(function() { cbtn.textContent = "Copy Resume Command"; }, 1400);
    });
    rbox.appendChild(cbtn);
    box.appendChild(rbox);

    var dec = run.decision || {};
    box.appendChild(el("h3", "", "Clock Decision"));
    var dul = el("ul");
    dul.appendChild(el("li", "", "action: " + (dec.action || "none") + " -> " + (dec.next_stage || run.stage)));
    dul.appendChild(el("li", "", "reason: " + (dec.reason || "")));
    if (dec.blockers && dec.blockers.length) {
      dul.appendChild(el("li", "", "blockers: " + dec.blockers.join("; ")));
    }
    box.appendChild(dul);

    if (nkind === "wave" || (run.waves && run.waves.length)) {
      box.appendChild(el("h3", "", "Wave Packages"));
      var wul = el("ul");
      (run.waves || []).forEach(function(p) {
        if (nkind === "wave" && p.id !== nid) return;
        var deps = (p.depends_on && p.depends_on.length) ? " deps:" + p.depends_on.join(",") : "";
        var fls = (p.files && p.files.length) ? " [" + p.files.join(", ") + "]" : "";
        wul.appendChild(el("li", "", p.id + " (W" + p.parallel_group + ", " + p.status + ")" + deps + fls));
      });
      box.appendChild(wul);
    }

    if (nkind === "slice" || (run.slices && run.slices.length)) {
      box.appendChild(el("h3", "", "Stacked PR Slices"));
      var sul = el("ul");
      (run.slices || []).forEach(function(s) {
        if (nkind === "slice" && s.id !== nid) return;
        var prt = s.pr_number ? (" #" + s.pr_number) : "";
        var rvs = (s.reviewers && s.reviewers.length) ? (" reviewers: " + s.reviewers.join(", ")) : "";
        var fls = (s.files && s.files.length) ? (" [" + s.files.join(", ") + "]") : "";
        sul.appendChild(el("li", "", s.id + prt + " (" + s.state + ") " + s.branch + " -> " + s.base_branch + rvs + fls));
      });
      box.appendChild(sul);
    }

    if (run.claims && run.claims.length) {
      box.appendChild(el("h3", "", "Spec Claims"));
      var cul = el("ul");
      run.claims.forEach(function(c) {
        if (!c.live) return;
        cul.appendChild(el("li", "", c.id + " [" + c.type + ", " + c.status + "]: " + c.title + (c.bounds ? " — bounds: " + c.bounds : "")));
      });
      box.appendChild(cul);
    }

    if ((run.findings && run.findings.length) || (run.ledger && run.ledger.length)) {
      box.appendChild(el("h3", "", "Findings & Ledger"));
      var ful = el("ul");
      (run.findings || []).forEach(function(f) {
        ful.appendChild(el("li", "", f.id + " (" + f.severity + ", " + f.triage + ") " + f.fingerprint + ": " + f.observed));
      });
      (run.ledger || []).forEach(function(l) {
        ful.appendChild(el("li", "", "ledger " + l.fingerprint + " [" + l.status + "] claim " + l.claim + " rounds " + (l.rounds || []).join(",")));
      });
      box.appendChild(ful);
    }

    if (run.sentinel && run.sentinel.rollout) {
      var rl = run.sentinel.rollout;
      box.appendChild(el("h3", "", "Rollout Environments"));
      box.appendChild(el("div", "top-meta", rl.summary || ""));
      var rul = el("ul");
      (rl.environments || []).forEach(function(evItem) {
        var verTxt = evItem.version ? (" v=" + evItem.version) : "";
        var passTxt = evItem.passes ? (" passes=" + evItem.passes) : "";
        rul.appendChild(el("li", "", evItem.label + verTxt + passTxt));
      });
      box.appendChild(rul);
    }

    if (run.pain_points) {
      var pp = run.pain_points;
      box.appendChild(el("h3", "", "Pain Points"));
      var pul = el("ul");
      pul.appendChild(el("li", "", "retrospector: " + (pp.should_run_retrospector ? "run" : "skip") + " — " + (pp.reason || "")));
      pul.appendChild(el("li", "", "strong: " + (pp.strong_count || 0) + ", recurring: " + (pp.recurring_count || 0)));
      (pp.summaries || []).forEach(function(sm) {
        var kind = sm.strong ? "strong" : "soft";
        pul.appendChild(el("li", "", sm.fingerprint + " [" + kind + ", count=" + sm.count + "]: " + sm.signature));
      });
      box.appendChild(pul);
    }

    if (run.artifacts && run.artifacts.length) {
      box.appendChild(el("h3", "", "State Artifacts"));
      var aul = el("ul");
      run.artifacts.forEach(function(p) { aul.appendChild(el("li", "mono", p)); });
      box.appendChild(aul);
    }
  }

  function activateNode(g) {
    document.querySelectorAll(".lattice-node.selected").forEach(function(n) { n.classList.remove("selected"); });
    g.classList.add("selected");
    var rk = g.getAttribute("data-run");
    var nd = g.getAttribute("data-node");
    if (rk && runsByKey[rk]) renderDrawer(runsByKey[rk], nd);
  }

  document.querySelectorAll(".lattice-node").forEach(function(g) {
    g.addEventListener("click", function() { activateNode(g); });
    g.addEventListener("keydown", function(ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        activateNode(g);
      }
    });
  });

  if (STATE.runs && STATE.runs.length) {
    renderDrawer(STATE.runs[0], "stage:" + STATE.runs[0].stage);
  }
})();
"""


def _run_category(r):
    if r["needs_human"]:
        return "needs-you"
    if r["stage"] == "done":
        return "done"
    return "active"


def _render_initial_drawer(runs):
    if not runs:
        return (
            '<aside class="drawer" id="detail-drawer" aria-live="polite">'
            '<div id="drawer-body">'
            '<h2>Node Detail Drawer</h2>'
            '<p class="top-meta">Select any stage, wave package, or stacked PR lane node once a run starts.</p>'
            '</div></aside>'
        )
    r0 = runs[0]
    dec = r0["decision"]
    extra_sections = []
    rl0 = r0["sentinel"].get("rollout")
    if rl0:
        extra_sections.append(
            '<h3>Rollout Environments</h3><div class="top-meta">%s</div>' % _esc(rl0.get("summary") or "")
        )
    pp0 = r0.get("pain_points")
    if pp0:
        extra_sections.append(
            '<h3>Pain Points</h3><ul><li>retrospector: %s — %s</li><li>strong: %d, recurring: %d</li></ul>' % (
                "run" if pp0.get("should_run_retrospector") else "skip",
                _esc(pp0.get("reason") or ""),
                int(pp0.get("strong_count") or 0),
                int(pp0.get("recurring_count") or 0),
            )
        )
    return (
        '<aside class="drawer" id="detail-drawer" aria-live="polite">'
        '<div id="drawer-body">'
        '<h2>%s — stage %s</h2>'
        '<div class="top-meta">%s</div>'
        '<div class="resume-box"><code>%s</code>'
        '<button class="btn" type="button" id="copy-resume-btn">Copy Resume Command</button></div>'
        '<h3>Clock Decision</h3>'
        '<ul><li>action: %s -&gt; %s</li><li>reason: %s</li></ul>'
        '%s'
        '</div></aside>'
    ) % (
        _esc(r0["key"]), _esc(r0["stage"]), _esc(r0["summary"]),
        _esc(r0["resume_cmd"]), _esc(dec.get("action")), _esc(dec.get("next_stage")), _esc(dec.get("reason")),
        "".join(extra_sections),
    )


def render_html(state):
    kpis = state["kpis"]
    hb = state["heartbeat"]
    runs = state["runs"]

    run_pills = "".join(
        '<button type="button" class="pill" data-select-run="%s">%s</button>' % (_esc(r["key"]), _esc(r["key"]))
        for r in runs
    )

    if runs:
        cards_html = []
        for r in runs:
            cat = _run_category(r)
            badge_cls = "badge badge-alert" if r["needs_human"] else ("badge badge-ok" if r["stage"] == "done" else "badge")
            cards_html.append(
                '<section class="run-card" data-run-key="%s" data-category="%s">'
                '<div class="run-hdr">'
                '<div><span class="run-key">%s</span> <span class="%s">%s</span> '
                '<span class="badge">rigor: %s</span> <span class="badge">r%d</span></div>'
                '<div class="top-meta">%s</div>'
                '</div>'
                '%s%s</section>' % (
                    _esc(r["key"]), _esc(cat), _esc(r["key"]), badge_cls,
                    _esc(r["waiting_on"] or r["stage"]), _esc(r["rigor"]), r["round"],
                    _esc(r["summary"]), _render_run_lattice_svg(r), _render_budget_bars(r),
                )
            )
        board_body = "".join(cards_html)
    else:
        board_body = '<section class="run-card" data-category="all">%s</section>' % _render_empty_lattice_svg()

    fleet_bar = _bar_html(
        "Fleet Lifetime Spend & Spawns",
        "$%.2f · %d spawns" % (kpis["fleet_cost_usd"], kpis["fleet_spawns"]),
        "home: %s · front door: %s" % (state["home"], state["front_door"]),
        min(100, int(kpis["fleet_cost_usd"] * 5)) if kpis["fleet_cost_usd"] > 0 else 0,
    )

    return (
        '<!doctype html>\n<html lang="en">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<title>Factory State Lattice — %s</title>\n'
        '<style>%s</style>\n'
        '</head>\n<body>\n'
        '<header class="top-bar">'
        '<div><h1 class="top-title">Factory State Lattice</h1>'
        '<div class="top-meta">generated %s · profile: %s · heartbeat: %s (%s)</div></div>'
        '<button id="theme-toggle" class="btn" type="button" aria-pressed="false">Theme</button>'
        '</header>\n'
        '<section class="kpi-strip" aria-label="Factory KPIs">'
        '<div class="kpi-card %s"><div class="kpi-lbl">Needs You</div><div class="kpi-val">%d</div></div>'
        '<div class="kpi-card"><div class="kpi-lbl">Running</div><div class="kpi-val">%d</div></div>'
        '<div class="kpi-card"><div class="kpi-lbl">Waiting on CI/Review</div><div class="kpi-val">%d</div></div>'
        '<div class="kpi-card"><div class="kpi-lbl">Done</div><div class="kpi-val">%d</div></div>'
        '<div class="kpi-card"><div class="kpi-lbl">Fleet USD Spend</div><div class="kpi-val">$%.2f</div></div>'
        '<div class="kpi-card"><div class="kpi-lbl">Heartbeat Loop</div><div class="kpi-val">%s</div></div>'
        '</section>\n'
        '<div style="margin-bottom:14px">%s</div>\n'
        '<nav class="controls-row" aria-label="Run selector and filters">'
        '<div class="pill-group" role="tablist" aria-label="Status filter">'
        '<button type="button" class="pill" role="tab" data-filter="all" aria-selected="true">All (%d)</button>'
        '<button type="button" class="pill" role="tab" data-filter="needs-you" aria-selected="false">Needs You (%d)</button>'
        '<button type="button" class="pill" role="tab" data-filter="active" aria-selected="false">Active (%d)</button>'
        '<button type="button" class="pill" role="tab" data-filter="done" aria-selected="false">Done (%d)</button>'
        '</div>'
        '<div class="pill-group" aria-label="Run selector">%s</div>'
        '</nav>\n'
        '<main class="workspace-grid">'
        '<div id="lattice-viewport">%s</div>'
        '%s'
        '</main>\n'
        '<script id="factory-lattice-data" type="application/json">%s</script>\n'
        '<script>%s</script>\n'
        '</body>\n</html>\n'
    ) % (
        _esc(state["profile"]), LATTICE_CSS,
        _esc(state["generated_at"]), _esc(state["profile"]),
        _esc(hb["last_tick"]), _esc(hb["loop"]),
        "kpi-alert" if kpis["needs_you"] else "", kpis["needs_you"],
        kpis["running"], kpis["waiting"], kpis["done"],
        kpis["fleet_cost_usd"], _esc(hb["loop"]),
        fleet_bar,
        len(runs), kpis["needs_you"], kpis["running"] + kpis["waiting"], kpis["done"],
        run_pills,
        board_body,
        _render_initial_drawer(runs),
        safe_json_for_script(state),
        LATTICE_JS,
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--home", help="factory state home (default: $FACTORY_HOME or $HOME/.factory)")
    ap.add_argument("--md", help="output Markdown path (default: <home>/_dashboard.md)")
    ap.add_argument("--html", help="output HTML path (default: <home>/_dashboard.html)")
    ap.add_argument("--json", action="store_true", help="print structured JSON summary including resumable runs")
    ap.add_argument("--tick", action="store_true", help="heartbeat render: update last_tick instead of last_view")
    ap.add_argument("--now", help="override current UTC ISO timestamp")
    a = ap.parse_args(argv)

    default_home = os.environ.get("FACTORY_HOME") or os.path.join(
        os.environ.get("HOME") or os.path.expanduser("~"), ".factory"
    )
    home_dir = os.path.abspath(clock.expand_path(a.home) if a.home else default_home)
    md_path = os.path.abspath(clock.expand_path(a.md) if a.md else os.path.join(home_dir, "_dashboard.md"))
    html_path = os.path.abspath(clock.expand_path(a.html) if a.html else os.path.join(home_dir, "_dashboard.html"))

    state = collect_state(home_dir, md_path, html_path, now_str=a.now)
    md_out = render_markdown(state)
    html_out = render_html(state)

    write_whole(md_path, md_out)
    write_whole(html_path, html_out)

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
