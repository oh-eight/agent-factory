#!/usr/bin/env python3
"""Zero-token pain-point extractor, cross-run recurrence normaliser, and learner gate.

Inspects one run directory and non-improvement sibling runs under $FACTORY_HOME
to decide whether `learner` should spawn `retrospector` or skip with 0 model tokens.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import clock  # noqa: E402
import costs  # noqa: E402

UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
ISO_TS_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?(?!\w)"
)
ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
PR_REF_RE = re.compile(r"(?<!\w)#\d+\b")
ISSUE_KEY_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
HEX_SHA_RE = re.compile(r"\b[0-9a-fA-F]{7,40}\b")
PASS_ROUND_RE = re.compile(r"\b(?:pass(?:es)?|round)[= ]\d+(?:/\d+)?\b", re.I)
RATIO_RE = re.compile(r"\b\d+/\d+(?:ms|s|m|min|h)?\b", re.I)
NUM_DUR_RE = re.compile(r"\b\d+(?:\.\d+)?(?:\s*(?:ms|s|m|min|h))?\b", re.I)
LEADING_TS_RE = re.compile(
    r"^\s*\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\s+"
)


def write_whole(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def read_text(path):
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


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
        return float(val)
    except (TypeError, ValueError):
        return default


def load_json(path, default=None):
    if not path or not os.path.isfile(path):
        return default
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            val = json.load(fh)
        return val if val is not None else default
    except (OSError, ValueError):
        return default


def find_factory_home(run_dir):
    return clock.find_factory_home(run_dir)


def expand_path(raw, run_dir=None):
    return clock.expand_path(raw, run_dir=run_dir)


def normalize_signal(text):
    """Strip volatile tokens so recurring issues produce identical signatures across runs."""
    if not text or not isinstance(text, str):
        return ""
    s = text.strip()
    s = UUID_RE.sub("<uuid>", s)
    s = ISO_TS_RE.sub("<ts>", s)
    s = ISO_DATE_RE.sub("<ts>", s)
    s = PR_REF_RE.sub("<ref>", s)
    s = ISSUE_KEY_RE.sub("<ref>", s)
    s = HEX_SHA_RE.sub("<sha>", s)
    s = PASS_ROUND_RE.sub("<n>", s)
    s = RATIO_RE.sub("<n>", s)
    s = NUM_DUR_RE.sub("<num>", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def signal_fingerprint(category, norm_signature):
    cat = str(category or "").strip().lower()
    sig = str(norm_signature or "").strip()
    digest = hashlib.sha256((cat + ":" + sig).encode("utf-8")).hexdigest()[:12]
    return "pp-%s-%s" % (cat, digest)


def is_improvement_run_status(status, fallback_key="", referenced_keys=frozenset()):
    """Return (is_improvement_run, improvement_for_label_or_None)."""
    if not isinstance(status, dict):
        status = {}
    imp = status.get("improvement_for")
    if imp:
        return True, str(imp)
    ov = status.get("overrides") if isinstance(status.get("overrides"), dict) else {}
    ov_imp = ov.get("improvement_for")
    if ov_imp:
        return True, str(ov_imp)
    key = str(status.get("key") or fallback_key or "").strip()
    if key.upper().startswith("LEARN-"):
        return True, key
    if key and key in referenced_keys:
        return True, key
    return False, None


def _make_signal(category, raw_sig, detail, strong, source):
    norm_sig = normalize_signal(raw_sig) or category
    fp = signal_fingerprint(category, norm_sig)
    return {
        "fingerprint": fp,
        "category": category,
        "strength": "strong" if strong else "soft",
        "strong": bool(strong),
        "signature": norm_sig,
        "detail": re.sub(r"\s+", " ", str(detail or raw_sig)).strip()[:240],
        "source": source,
    }


def _dedup_signals(signals):
    by_fp = {}
    order = []
    for sig in signals:
        fp = sig["fingerprint"]
        if fp not in by_fp:
            by_fp[fp] = dict(sig)
            order.append(fp)
        elif sig["strong"] and not by_fp[fp]["strong"]:
            by_fp[fp]["strong"] = True
            by_fp[fp]["strength"] = "strong"
    return [by_fp[fp] for fp in order]


def _extract_escalation_reason(esc_text):
    for raw_line in (esc_text or "").splitlines():
        s = raw_line.strip()
        if not s or s.startswith("#"):
            continue
        s = re.sub(r"^[-*]\s*", "", s).strip()
        if s:
            return s[:160]
    return "escalation artifact written"


def _detect_slow_gate_waits(history, log_lines):
    signals = []
    open_gates = {}
    events = []
    for h in history:
        if isinstance(h, dict) and h.get("ts") and h.get("event"):
            events.append((clock.parse_ts(str(h["ts"])), str(h["event"])))
    if not events:
        for line in log_lines:
            parts = line.strip().split(None, 2)
            if len(parts) >= 3:
                events.append((clock.parse_ts(parts[0]), parts[2]))

    for dt, ev in events:
        if dt is None:
            continue
        m_open = re.search(r"\bpending_gate=([A-Za-z0-9_-]+)\b", ev, re.I)
        if m_open:
            open_gates[m_open.group(1).lower()] = dt
            continue
        m_go = re.search(r"\bgate[=: ]+([A-Za-z0-9_-]+)\s+(?:go|approved|cleared)\b", ev, re.I)
        if m_go:
            gname = m_go.group(1).lower()
            odt = open_gates.pop(gname, None)
            if odt is not None:
                mins = (dt - odt).total_seconds() / 60.0
                if mins > 60.0:
                    signals.append(_make_signal(
                        "manual_resume",
                        "gate %s go after %d min wait" % (gname, int(round(mins))),
                        "gate %s waited %d min before go" % (gname, int(round(mins))),
                        strong=False,
                        source="status.json:history",
                    ))
    return signals


def extract_run_signals(run_dir):
    """Extract normalized strong and soft pain-point signals for one run directory."""
    run_abs = os.path.abspath(run_dir)
    status = load_json(os.path.join(run_abs, "status.json"), {}) or {}
    if not isinstance(status, dict):
        status = {}
    history = status.get("history") if isinstance(status.get("history"), list) else []
    hist_events = [str(h.get("event") or "") for h in history if isinstance(h, dict)]
    log_text = read_text(os.path.join(run_abs, "run.log"))
    log_lines = [l for l in log_text.splitlines() if l.strip()]
    stripped_log_lines = [LEADING_TS_RE.sub("", l).strip() for l in log_lines]
    all_events = hist_events + stripped_log_lines

    signals = []

    # 1. escalation (strong)
    esc_path = os.path.join(run_abs, "escalation.md")
    has_esc = False
    if os.path.isfile(esc_path):
        rsn = _extract_escalation_reason(read_text(esc_path))
        signals.append(_make_signal("escalation", "escalation: " + rsn, rsn, True, "escalation.md"))
        has_esc = True
    if status.get("stage") == "escalated" and not has_esc:
        signals.append(_make_signal("escalation", "stage escalated", "status.stage is escalated", True, "status.json"))
        has_esc = True
    for ev in all_events:
        if re.search(r"\bcosts\s+rebased\b", ev, re.I):
            signals.append(_make_signal("escalation", "costs rebased after escalation", ev, True, "run.log"))
            has_esc = True
            break
    if not has_esc:
        for ev in all_events:
            if re.search(r"\b(?:escalat(?:e|ed)|valve(?:\s+tripped|:))\b", ev, re.I) and not ev.startswith("applied:"):
                signals.append(_make_signal("escalation", ev, ev, True, "history/run.log"))
                break

    # 2. manual_resume (strong on resync / expired lock / reopen / escalation answer; soft on >60m gate wait)
    saw_esc = False
    for ev in hist_events:
        if re.search(r"\b(?:escalat(?:e|ed)|valve)\b", ev, re.I) and not ev.startswith("applied:"):
            saw_esc = True
        elif saw_esc and (
            ev.startswith("applied:")
            or re.search(r"\b(?:escalated\s+go|resume_from_escalation|new\s+instruction\s+after\s+escalation)\b", ev, re.I)
        ):
            signals.append(_make_signal("manual_resume", "human escalation answer resume", ev, True, "status.json:history"))
            saw_esc = False
    for ev in all_events:
        if re.search(r"\bresync\s+pr\b", ev, re.I):
            signals.append(_make_signal("manual_resume", "resync external pr", ev, True, "history/run.log"))
        if re.search(r"\b(?:lock\s+expired|stale\s+lock)\b", ev, re.I):
            signals.append(_make_signal("manual_resume", "lock expired recovery", ev, True, "history/run.log"))
        if re.search(r"\breopen\s+from\s+stopped\b", ev, re.I):
            signals.append(_make_signal("manual_resume", "reopen from stopped", ev, True, "history/run.log"))
    signals.extend(_detect_slow_gate_waits(history, log_lines))

    # 3. repeated_findings (strong on ledger >=2 rounds, round >=3, or consolidation conflict; soft on round 2 single loop)
    strong_rep = False
    for cpath in sorted(glob.glob(os.path.join(glob.escape(run_abs), "build", "round-*", "consolidation-conflicts.json"))):
        cdoc = load_json(cpath, {}) or {}
        crsn = str(cdoc.get("reason") or "merge_conflict") if isinstance(cdoc, dict) else "merge_conflict"
        signals.append(_make_signal(
            "repeated_findings", "consolidation conflict: " + crsn, crsn, True, os.path.relpath(cpath, run_abs)
        ))
        strong_rep = True

    ledger = load_json(os.path.join(run_abs, "verification", "ledger.json"), {}) or {}
    ledger_loops = 0
    if isinstance(ledger, dict):
        for fp_key, entry in sorted(ledger.items()):
            if not isinstance(entry, dict):
                continue
            rounds_seen = entry.get("rounds") if isinstance(entry.get("rounds"), list) else []
            if len(rounds_seen) >= 2:
                slug = re.sub(r"^c\d+-", "claim-", str(fp_key).lower())
                signals.append(_make_signal(
                    "repeated_findings",
                    "repeat finding across rounds: " + slug,
                    "%s in rounds %s" % (fp_key, rounds_seen),
                    True,
                    "verification/ledger.json",
                ))
                strong_rep = True
            elif len(rounds_seen) == 1 and entry.get("status") in ("open", "fixed"):
                ledger_loops += 1

    round_n = max(1, _safe_int(status.get("round"), 1))
    v_loop_cats = []
    for rpath in sorted(glob.glob(os.path.join(glob.escape(run_abs), "verification", "round-*.md"))):
        if re.search(r"round-\d+-", os.path.basename(rpath)):
            continue
        rtxt = read_text(rpath)
        for blk in re.split(r"^###\s+F-", rtxt, flags=re.M)[1:]:
            if re.search(r"^-\s*triage:\s*loop\b", blk, re.M):
                cm = re.search(r"^-\s*category:\s*(\S+)", blk, re.M)
                v_loop_cats.append(cm.group(1).strip() if cm else "implementation-bug")

    total_v_loops = max(ledger_loops, len(v_loop_cats))
    if round_n >= 3 or total_v_loops >= 3:
        if not strong_rep:
            signals.append(_make_signal(
                "repeated_findings",
                "multi-round verification loop",
                "round=%d loop_findings=%d" % (round_n, total_v_loops),
                True,
                "verification",
            ))
            strong_rep = True
    elif not strong_rep and (
        total_v_loops in (1, 2)
        or (round_n == 2 and not any(re.search(r"\b(?:ci|review)[- ]findings\b", ev, re.I) for ev in hist_events))
    ):
        cat_lbl = v_loop_cats[0] if v_loop_cats else "implementation-bug"
        signals.append(_make_signal(
            "repeated_findings",
            "verification single-round loop: " + cat_lbl,
            "round=%d loop_findings=%d (%s)" % (round_n, total_v_loops, cat_lbl),
            False,
            "verification",
        ))

    # 4. nurse_fix_loops (>=2 -> strong; 1 -> soft)
    ci_hist = sum(1 for ev in hist_events if re.search(r"\bci[- ]findings\b", ev, re.I))
    ci_md_txt = read_text(os.path.join(run_abs, "nurse", "ci-findings.md"))
    ci_md_rounds = len(set(re.findall(r"^###\s+F-(\d+)-ci-", ci_md_txt, re.M)))
    if not ci_md_rounds and ci_md_txt.strip():
        ci_md_rounds = 1
    nurse_log_txt = read_text(os.path.join(run_abs, "nurse", "log.md"))
    ci_log_rounds = len(set(re.findall(r"\bfindings\s+F-(\d+)-", nurse_log_txt)))
    ci_loops = max(ci_hist, ci_md_rounds, ci_log_rounds)

    rev_hist = sum(1 for ev in hist_events if re.search(r"\breview[- ]findings\b", ev, re.I))
    rev_md_txt = read_text(os.path.join(run_abs, "nurse", "review-findings.md"))
    rev_md_rounds = len(set(re.findall(r"^###\s+F-(\d+)-R\d+", rev_md_txt, re.M)))
    if not rev_md_rounds and rev_md_txt.strip():
        rev_md_rounds = 1
    rev_loops = max(rev_hist, rev_md_rounds)

    san_loops = sum(
        1 for ev in hist_events
        if re.search(r"\bsanity\b.*(?:->|→|fix\s+code|update\s+the\s+pr\s+body)", ev, re.I)
    )
    nurse_total = ci_loops + rev_loops + san_loops
    if nurse_total >= 2:
        signals.append(_make_signal(
            "nurse_fix_loops",
            "repeated nurse fix loops",
            "%d nurse fix loops (ci=%d, review=%d, sanity=%d)" % (nurse_total, ci_loops, rev_loops, san_loops),
            True,
            "nurse",
        ))
    elif nurse_total == 1:
        kind = "ci" if ci_loops else ("review" if rev_loops else "sanity")
        signals.append(_make_signal(
            "nurse_fix_loops",
            "single nurse %s fix loop" % kind,
            "1 nurse %s fix loop" % kind,
            False,
            "nurse",
        ))

    # 5. pr_or_split_failure (strong)
    sanity_obj = status.get("sanity") if isinstance(status.get("sanity"), dict) else {}
    s_verdict = str(sanity_obj.get("verdict") or "").strip().upper()
    if s_verdict not in ("MISMATCHES", "INVALID"):
        sm = re.search(r"^verdict:\s*(MISMATCHES|INVALID)\b", read_text(os.path.join(run_abs, "sanity.md")), re.M)
        if sm:
            s_verdict = sm.group(1)
    if s_verdict in ("MISMATCHES", "INVALID"):
        signals.append(_make_signal("pr_or_split_failure", "sanity verdict " + s_verdict, s_verdict, True, "sanity"))

    nurse_obj = status.get("nurse") if isinstance(status.get("nurse"), dict) else {}
    n_blocked = nurse_obj.get("blocked")
    if n_blocked:
        brsn = str(n_blocked.get("reason") or "blocked") if isinstance(n_blocked, dict) else str(n_blocked)
        signals.append(_make_signal("pr_or_split_failure", "nurse blocked: " + brsn, brsn, True, "status.json:nurse"))
    else:
        bm = re.search(r"\bblocked\s+(base|infra|unclear)\b", nurse_log_txt)
        if bm:
            signals.append(_make_signal("pr_or_split_failure", "nurse blocked: " + bm.group(1), bm.group(0), True, "nurse/log.md"))

    for gap in (status.get("gaps") if isinstance(status.get("gaps"), list) else ()):
        gs = str(gap or "").strip()
        if re.match(r"^(?:push|pr|split(?:_pr)?)\b", gs, re.I):
            signals.append(_make_signal("pr_or_split_failure", "delivery gap: " + gs, gs, True, "status.json:gaps"))
    for ev in all_events:
        if re.search(r"\b(?:push\s+(?:failed|rejected|gap)|failed\s+to\s+push|split[_-]pr\s+(?:failed|error)|pr\s+create\s+failed)\b", ev, re.I):
            signals.append(_make_signal("pr_or_split_failure", ev, ev, True, "run.log"))

    # 6. sentinel_anomaly (strong)
    anom_files = sorted(glob.glob(os.path.join(glob.escape(run_abs), "sentinel", "anomaly-*.md")))
    if anom_files or status.get("stage") == "incident" or re.search(
        r"\bstate=anomaly\b", read_text(os.path.join(run_abs, "sentinel", "log.md"))
    ):
        src = os.path.relpath(anom_files[0], run_abs) if anom_files else "sentinel"
        signals.append(_make_signal("sentinel_anomaly", "post-deploy sentinel anomaly", src, True, src))

    # 7. slow_or_over_budget_round (strong on `over:`; soft on `slow: round`)
    saw_over = False
    saw_slow = False
    for sline in stripped_log_lines:
        m_over = re.search(r"(?:^|\s)(over:\s*.+)$", sline, re.I)
        if m_over:
            signals.append(_make_signal("slow_or_over_budget_round", sline, sline, True, "run.log"))
            saw_over = True
            continue
        if re.search(r"(?:^|\s)slow:\s*round\b", sline, re.I):
            signals.append(_make_signal("slow_or_over_budget_round", sline, sline, False, "run.log"))
            saw_slow = True

    for sline in stripped_log_lines:
        if not sline.startswith("checkpoint "):
            continue
        if not saw_over:
            over_metrics = []
            for name, pat in (("spawns", r"\bspawns=(\d+)/(\d+)"), ("wall", r"\bwall=(\d+)/(\d+)min"), ("inner", r"\binner=(\d+)/(\d+)")):
                m_b = re.search(pat, sline)
                if m_b and int(m_b.group(1)) > int(m_b.group(2)):
                    over_metrics.append(name)
            m_c = re.search(r"\bcost=\$(\d+(?:\.\d+)?)/\$(\d+(?:\.\d+)?)", sline)
            if m_c and float(m_c.group(1)) > float(m_c.group(2)):
                over_metrics.append("cost_usd")
            if over_metrics:
                ov_txt = "over: " + ", ".join(over_metrics)
                signals.append(_make_signal("slow_or_over_budget_round", ov_txt, sline, True, "run.log"))
                saw_over = True
        if not saw_slow:
            m_rw = re.search(r"\bround=(\d+)\b.*\bround_wall=(\d+)/(\d+)min", sline)
            if m_rw and int(m_rw.group(2)) > int(m_rw.group(3)):
                sl_txt = "slow: round %s took %s min, target %s" % (m_rw.group(1), m_rw.group(2), m_rw.group(3))
                signals.append(_make_signal("slow_or_over_budget_round", sl_txt, sline, False, "run.log"))
                saw_slow = True

    if not saw_over:
        costs_path = os.path.join(run_abs, "costs.json")
        costs_obj = status.get("costs") if isinstance(status.get("costs"), dict) else {}
        if os.path.isfile(costs_path) or costs_obj:
            rows = costs.read_rows(costs_path)
            cfg_raw = load_json(os.path.join(find_factory_home(run_abs), "config.json"), {}) or {}
            cfg_b = cfg_raw.get("budget") if isinstance(cfg_raw, dict) and isinstance(cfg_raw.get("budget"), dict) else {}
            budget = dict(costs.BUDGET)
            budget.update(cfg_b)
            row_spawns = sum(1 for r in rows if costs.is_isolated_spawn(r))
            row_wall = int(sum(m for m in (costs.minutes(r) for r in rows) if m is not None))
            row_cost = round(sum(_safe_float(r.get("cost_usd"), 0.0) for r in rows), 6)
            spawns = max(_safe_int(costs_obj.get("spawns"), 0), row_spawns)
            wall = max(_safe_int(costs_obj.get("wall_minutes"), 0), row_wall)
            cost_usd = round(max(_safe_float(costs_obj.get("cost_usd"), 0.0), row_cost), 6)
            eff_spawns = max(0, spawns - _safe_int(costs_obj.get("baseline_spawns"), 0))
            eff_wall = max(0, wall - _safe_int(costs_obj.get("baseline_wall_minutes"), 0))
            eff_cost = round(max(0.0, cost_usd - _safe_float(costs_obj.get("baseline_cost_usd"), 0.0)), 6)
            over_metrics = []
            if eff_spawns > _safe_int(budget.get("max_agent_spawns"), 60):
                over_metrics.append("spawns")
            if eff_wall > _safe_int(budget.get("max_wall_minutes"), 240):
                over_metrics.append("wall")
            max_cost = _safe_float(budget.get("max_cost_usd"), 0.0)
            if max_cost > 0.0 and eff_cost > round(max_cost, 6):
                over_metrics.append("cost_usd")
            if over_metrics:
                ov_txt = "over: " + ", ".join(over_metrics)
                signals.append(_make_signal("slow_or_over_budget_round", ov_txt, ov_txt, True, "costs.json"))

    return _dedup_signals(signals)


def _discover_run_dirs(home_dir):
    out = []
    if not home_dir or not os.path.isdir(home_dir):
        return out
    for entry in sorted(os.listdir(home_dir)):
        if entry.startswith(("_", ".")) or entry == "tickets":
            continue
        rdir = os.path.join(home_dir, entry)
        if os.path.isdir(rdir) and os.path.isfile(os.path.join(rdir, "status.json")):
            out.append(os.path.abspath(rdir))
    return out


def evaluate_pain_points(run_dir, home_dir=None, min_recurrence=2, force=False):
    run_abs = os.path.abspath(run_dir)
    fhome = os.path.abspath(home_dir) if home_dir else find_factory_home(run_abs)
    min_rec = max(1, int(min_recurrence))

    target_status = load_json(os.path.join(run_abs, "status.json"), {}) or {}
    if not isinstance(target_status, dict):
        target_status = {}
    run_key = str(target_status.get("key") or os.path.basename(run_abs))

    candidate_dirs = _discover_run_dirs(fhome)
    if os.path.realpath(run_abs) not in {os.path.realpath(d) for d in candidate_dirs}:
        if os.path.isfile(os.path.join(run_abs, "status.json")):
            candidate_dirs.append(run_abs)

    referenced_keys = set()
    status_by_dir = {}
    for cdir in candidate_dirs:
        st = load_json(os.path.join(cdir, "status.json"), {}) or {}
        if not isinstance(st, dict):
            st = {}
        status_by_dir[cdir] = st
        for rk in ("improvement_run", "improvement_key", "improvement_child"):
            rv = st.get(rk)
            if isinstance(rv, str) and rv.strip():
                referenced_keys.add(rv.strip())

    is_imp, imp_for = is_improvement_run_status(
        target_status, fallback_key=run_key, referenced_keys=frozenset(referenced_keys)
    )

    target_signals = extract_run_signals(run_abs)
    strong_signals = [s for s in target_signals if s["strong"]]
    soft_signals = [s for s in target_signals if not s["strong"]]

    runs_by_fp = {}
    details_by_fp = {}
    for cdir in candidate_dirs:
        st = status_by_dir.get(cdir, {})
        ckey = str(st.get("key") or os.path.basename(cdir))
        sib_imp, _ = is_improvement_run_status(
            st, fallback_key=ckey, referenced_keys=frozenset(referenced_keys)
        )
        if sib_imp:
            continue
        sigs = target_signals if os.path.realpath(cdir) == os.path.realpath(run_abs) else extract_run_signals(cdir)
        for sig in sigs:
            fp = sig["fingerprint"]
            runs_by_fp.setdefault(fp, set()).add(ckey)
            dlist = details_by_fp.setdefault(fp, [])
            if sig["detail"] and sig["detail"] not in dlist and len(dlist) < 3:
                dlist.append(sig["detail"])

    recurring = []
    summaries = []
    for sig in target_signals:
        fp = sig["fingerprint"]
        rlist = sorted(runs_by_fp.get(fp, set()))
        cnt = len(rlist)
        if not is_imp and cnt >= min_rec:
            recurring.append({
                "fingerprint": fp,
                "category": sig["category"],
                "signature": sig["signature"],
                "count": cnt,
                "runs": rlist,
            })
        summaries.append({
            "fingerprint": fp,
            "category": sig["category"],
            "signature": sig["signature"],
            "strong": sig["strong"],
            "count": cnt,
            "runs": rlist,
            "sample_details": details_by_fp.get(fp, [sig["detail"]])[:3],
        })

    recurring.sort(key=lambda item: (-item["count"], item["category"], item["fingerprint"]))
    summaries.sort(key=lambda item: (not item["strong"], -item["count"], item["category"], item["fingerprint"]))

    if force:
        should_run = True
        reason = "forced (--force)"
    elif is_imp:
        should_run = False
        reason = "skipped: run is a self-improvement run (improvement_for=%s)" % imp_for
    elif strong_signals and recurring:
        should_run = True
        reason = "%d strong signal(s) and %d recurring fingerprint(s)" % (len(strong_signals), len(recurring))
    elif strong_signals:
        should_run = True
        cats = ", ".join(sorted({s["category"] for s in strong_signals}))
        reason = "%d strong signal(s) (%s)" % (len(strong_signals), cats)
    elif recurring:
        should_run = True
        fps = ", ".join(r["fingerprint"] for r in recurring)
        reason = "%d recurring fingerprint(s) (%s)" % (len(recurring), fps)
    elif soft_signals:
        should_run = False
        reason = "skipped: %d soft signal(s) below min_recurrence=%d" % (len(soft_signals), min_rec)
    else:
        should_run = False
        reason = "skipped: clean run with zero pain points"

    return {
        "key": run_key,
        "should_run_retrospector": should_run,
        "force": bool(force),
        "is_improvement_run": bool(is_imp),
        "improvement_for": imp_for,
        "reason": reason,
        "strong_signals": strong_signals,
        "soft_signals": soft_signals,
        "recurring_fingerprints": recurring,
        "summaries": summaries,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", required=True, help="run state directory ($FACTORY_HOME/<KEY>)")
    ap.add_argument("--home", help="factory home directory (default: parent of --run)")
    ap.add_argument("--out", help="output JSON path (default: <RUN>/pain_points.json)")
    ap.add_argument("--min-recurrence", type=int, default=2, help="distinct non-improvement runs required for recurrence (default: 2)")
    ap.add_argument("--force", action="store_true", help="force should_run_retrospector=true")
    a = ap.parse_args(argv)

    run_dir = os.path.abspath(expand_path(a.run))
    spath = os.path.join(run_dir, "status.json")
    if not os.path.isfile(spath):
        print("missing status.json at " + spath, file=sys.stderr)
        return 1

    home_dir = os.path.abspath(expand_path(a.home, run_dir=run_dir)) if a.home else find_factory_home(run_dir)
    out_path = os.path.abspath(expand_path(a.out, run_dir=run_dir)) if a.out else os.path.join(run_dir, "pain_points.json")

    res = evaluate_pain_points(
        run_dir,
        home_dir=home_dir,
        min_recurrence=a.min_recurrence,
        force=bool(a.force),
    )
    text_out = json.dumps(res, indent=2) + "\n"
    write_whole(out_path, text_out)
    sys.stdout.write(text_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
