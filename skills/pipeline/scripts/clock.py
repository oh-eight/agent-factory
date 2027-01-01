#!/usr/bin/env python3
"""Deterministic pipeline state clock: decide, transition, resync, burst.

Shapes and rules: pipeline/SKILL.md, references/state-schema.md,
references/config-schema.md, references/governor.md, references/heartbeat.md.
"""
import argparse
import copy
import datetime
import glob
import json
import math
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import costs as costslib  # noqa: E402
import decisions as decisionlib  # noqa: E402
import light as lightlib  # noqa: E402
import report as reportlib  # noqa: E402
import spec as speclib  # noqa: E402
import suite as suitelib  # noqa: E402
import waves as waveslib  # noqa: E402

STAGES = (
    "intake", "prepare", "spec", "verify", "pr", "nurse", "gated",
    "merge", "sentinel", "incident", "learn", "done", "escalated", "stopped",
)

BUDGET = costslib.BUDGET

GATE_STAGE = {
    "ticket": "prepare",
    "repo": "prepare",
    "spec": "spec",
    "split": "pr",
    "pr": "pr",
    "merge": "merge",
    "measure": "learn",
    "decision": "done",
}

PURE_ACTIONS = ("advance", "next_round", "reroute_prepare", "resume")

EXECUTABLE_ACTIONS = (
    "run_prepare", "run_spec", "run_verify", "create_pr", "update_pr",
    "promote_draft", "merge", "rebase", "run_sentinel", "run_learn", "dispatch_train",
    "escalate", "open_gate", "incident", "resume_from_escalation", "run_mode",
)

WAITING_ACTIONS = (
    "wait_gate", "wait_human", "wait_nurse", "wait_merge_queue",
    "wait_soak", "wait_deploy", "none",
)

ACTION_HANDLERS = {
    "run_prepare": "prepare",
    "run_spec": "spec-task",
    "run_verify": "adversarial-review",
    "create_pr": "pr",
    "update_pr": "pr",
    "promote_draft": "promote_draft",
    "merge": "merge",
    "rebase": "rebase",
    "run_sentinel": "deploy-sentinel",
    "run_learn": "learner",
    "dispatch_train": "dispatch_train",
    "escalate": "escalate",
    "open_gate": "open_gate",
    "incident": "incident",
    "resume_from_escalation": "resume_from_escalation",
    "run_mode": "modes",
}


def format_next_command(act, key, status, dec):
    if act == "run_prepare":
        return "prepare %s" % key
    if act == "run_spec":
        return "spec-task %s" % key
    if act == "run_verify":
        return "adversarial-review %s" % key
    if act == "create_pr":
        return "pr %s" % key
    if act == "update_pr":
        return "pr %s --update" % key
    if act == "promote_draft":
        return "promote_draft %s" % key
    if act == "merge":
        return "merge %s" % key
    if act == "rebase":
        return "git fetch origin && git rebase %s" % (dec.get("rebase_target") or "origin/main")
    if act == "run_sentinel":
        env_name = as_dict(dec.get("rollout")).get("env")
        return ("deploy-sentinel %s --env %s" % (key, env_name)) if env_name else ("deploy-sentinel %s" % key)
    if act == "run_learn":
        return "learner %s" % key
    if act == "dispatch_train":
        return "dispatch_train %s" % key
    if act == "escalate":
        return "escalate %s" % key
    if act == "open_gate":
        gate = dec.get("gate")
        return ("open_gate %s %s" % (key, gate)).strip() if gate else ("open_gate %s" % key)
    if act == "incident":
        return "incident %s" % key
    if act == "resume_from_escalation":
        return 'costs.py rebase --run "$FACTORY_HOME/%s" && prepare %s' % (key, key)
    if act == "run_mode":
        return "mode %s %s" % (status.get("mode") or "code", key)
    return None

MODE_ARTIFACTS = {
    "research": "research.md",
    "closeout": "research.md",
    "measure": "measurement.md",
    "decision": "recommendation.md",
    "rollout": "recommendation.md",
    "epic": "report.md",
}


def parse_ts(text):
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime, or None."""
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    m = re.match(
        r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?(?:([+-]\d{2}):?(\d{2}))?$",
        s,
    )
    if not m:
        return None
    base = "%sT%s" % (m.group(1), m.group(2))
    dt = datetime.datetime.strptime(base, "%Y-%m-%dT%H:%M:%S")
    if m.group(3):
        frac = (m.group(3) + "000000")[:6]
        dt = dt.replace(microsecond=int(frac))
    if m.group(4) and m.group(5):
        sign = -1 if m.group(4).startswith("-") else 1
        hours = int(m.group(4)[1:])
        mins = int(m.group(5))
        tz = datetime.timezone(datetime.timedelta(minutes=sign * (hours * 60 + mins)))
        dt = dt.replace(tzinfo=tz).astimezone(datetime.timezone.utc)
    else:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


def fmt_ts(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_iso(override=None):
    if override:
        parsed = parse_ts(override)
        return fmt_ts(parsed) if parsed else override.strip()
    return fmt_ts(datetime.datetime.now(datetime.timezone.utc))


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


def append_line(path, line):
    existing = read_text(path)
    if existing and not existing.endswith("\n"):
        existing += "\n"
    write_whole(path, existing + line + "\n")


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except ValueError as e:
        raise ValueError("%s: %s" % (os.path.basename(path), e))


def expand_path(raw, run_dir=None):
    if not raw or not isinstance(raw, str):
        return None
    home = os.environ.get("HOME") or os.path.expanduser("~")
    factory_home = os.environ.get("FACTORY_HOME")
    if not factory_home:
        factory_home = find_factory_home(run_dir) if run_dir else os.path.join(home, ".factory")
    out = raw.replace("${FACTORY_HOME}", factory_home).replace("$FACTORY_HOME", factory_home)
    out = out.replace("${HOME}", home).replace("$HOME", home)
    return os.path.expanduser(out)


def find_factory_home(run_dir):
    parent = os.path.dirname(os.path.abspath(run_dir))
    if os.path.basename(parent) in ("_epics", "_drafts"):
        return os.path.dirname(parent)
    return parent


def load_config(run_dir):
    fhome = find_factory_home(run_dir)
    return load_json(os.path.join(fhome, "config.json"), {})


def instruction_texts(status):
    out = []
    for item in status.get("instructions") or []:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            txt = item.get("text") or item.get("instruction") or ""
            if txt:
                out.append(str(txt))
    return out


def unapplied_instructions(status):
    """Instructions not yet matched by an `applied: <text>` entry in history[]."""
    return unapplied_instructions_since(status, 0)


def unapplied_instructions_since(status, start_idx=0):
    """Unapplied instructions occurring at or after `start_idx` in `instruction_texts(status)`."""
    applied_counts = {}
    for h in status.get("history") or []:
        ev = (h.get("event") or "").strip()
        if ev.startswith("applied:"):
            txt = ev[len("applied:"):].strip()
            applied_counts[txt] = applied_counts.get(txt, 0) + 1
    seen = {}
    pending = []
    cur = max(0, _safe_int(start_idx, 0))
    for idx, raw in enumerate(instruction_texts(status)):
        txt = raw.strip()
        if not txt:
            continue
        seen[txt] = seen.get(txt, 0) + 1
        if seen[txt] > applied_counts.get(txt, 0) and idx >= cur:
            pending.append(txt)
    return pending


def as_dict(val):
    return val if isinstance(val, dict) else {}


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


def branch_name_of(status):
    b = status.get("branch") if isinstance(status, dict) else None
    if isinstance(b, str) and b.strip():
        return b.strip()
    if isinstance(b, dict):
        return b.get("name")
    return None


def round_start_index(history, round_n):
    """Index of the first history entry belonging to `round_n`."""
    if round_n <= 1 or not history:
        return 0
    for idx, h in enumerate(history):
        ev = (h.get("event") if isinstance(h, dict) else "") or ""
        if re.search(r"(?:^|\b|_)round[= ]+%d\b" % round_n, ev, re.I):
            return idx
    for idx in range(len(history) - 1, -1, -1):
        h = history[idx]
        ev = (h.get("event") if isinstance(h, dict) else "") or ""
        if re.search(r"(?:^|\b|_)round[= ]+%d\b" % (round_n - 1), ev, re.I):
            return idx + 1
    return 0


def round_history_slice(history, round_n):
    """History entries belonging to the current round."""
    if not history:
        return []
    return list(history[round_start_index(history, round_n):])


def last_opened_gate(history_slice):
    for h in reversed(history_slice or []):
        ev = (h.get("event") if isinstance(h, dict) else "") or ""
        m = re.search(r"\bpending_gate=([A-Za-z0-9_-]+)\b", ev)
        if m:
            return m.group(1)
        m2 = re.search(r"\bgate[=: ]+([A-Za-z0-9_-]+)\b", ev, re.I)
        if m2 and not re.search(r"\b(?:declined|skipped|stop)\b", ev, re.I):
            return m2.group(1)
    return None


def is_gate_approved(gate_name, history_slice):
    pat = re.compile(
        r"\b(?:gate[=: ]+%s\s+(?:go|approved|pass(?:ed)?|cleared)|approved\s+gate[=: ]+%s)\b"
        % (re.escape(gate_name), re.escape(gate_name)),
        re.I,
    )
    target_stage = GATE_STAGE.get(gate_name)
    saw_open = False
    approved = False
    for h in history_slice or []:
        ev = (h.get("event") if isinstance(h, dict) else "") or ""
        if gate_name in ("merge", "pr") and re.search(r"\badvanced\s+to\s+slice\b", ev, re.I):
            approved = False
            saw_open = False
            continue
        if pat.search(ev):
            approved = True
            saw_open = False
            continue
        if re.search(r"\bpending_gate=%s\b" % re.escape(gate_name), ev, re.I):
            saw_open = True
            continue
        if saw_open:
            if re.search(r"\b(?:stop(?:ped)?|escalat(?:e|ed))\b", ev, re.I):
                saw_open = False
            elif target_stage and re.search(r"(?:\b->\s*%s\b|^stage\s+%s\b|\bresume\b)" % (
                re.escape(target_stage), re.escape(target_stage)
            ), ev, re.I):
                approved = True
                saw_open = False
    return approved


def effective_gates(status, config):
    raw = status.get("gates")
    if not isinstance(raw, list):
        raw = config.get("gates")
    if not isinstance(raw, list):
        raw = ["merge"]
    if _safe_int(status.get("open_problems"), 0) > 0 and "merge" not in raw:
        raw = list(raw) + ["merge"]  # a person decides on what verification left open, whatever the config waives
    round_n = max(1, _safe_int(status.get("round"), 1))
    hslice = round_history_slice(status.get("history") or [], round_n)
    return [g for g in raw if not is_gate_approved(str(g), hslice)]


SPLIT_DECLINE_INST_RE = re.compile(
    r"^(?:single(?:\s+pr)?|no\s+split|skip\s+split|decline\s+split|split\s+(?:declined|skipped|off))\s*$",
    re.I,
)
SPLIT_DECLINE_HIST_RE = re.compile(
    r"(?:\bsplit\s+(?:declined|skipped)\b|^applied:\s*(?:single(?:\s+pr)?|no\s+split|skip\s+split|decline\s+split)\s*$)",
    re.I,
)


def is_split_decline_instruction(text):
    return bool(SPLIT_DECLINE_INST_RE.match((text or "").strip()))


def is_split_declined(status):
    round_n = max(1, _safe_int(status.get("round"), 1))
    hslice = round_history_slice(status.get("history") or [], round_n)
    if any(SPLIT_DECLINE_HIST_RE.search((h.get("event") or "").strip()) for h in hslice):
        return True
    return any(is_split_decline_instruction(txt) for txt in unapplied_instructions(status))


def is_split_gate_needed(run_dir, status, eff_gates):
    if "split" not in eff_gates:
        return False
    if os.path.exists(os.path.join(run_dir, "slices.json")):
        return False
    if is_split_declined(status):
        return False
    plan_path = os.path.join(run_dir, "split-plan.json")
    if not os.path.exists(plan_path):
        return False
    plan_doc = load_json(plan_path, None)
    return isinstance(plan_doc, dict) and plan_doc.get("needs_split") is True


_WAIVE_MOD_RE = r"(?:(?:the|any|all|required|mandatory|pr|pull\s+request|merge|code|peer)\s+)*"
_WAIVE_TARGET_RE = r"(?:approvals?|(?:review|reviewer)\s+approvals?)"
APPROVAL_WAIVE_CMD_RE = re.compile(
    r"^(?:applied:\s*)?(?:please\s+)?"
    r"(?:(?:waive|skip|bypass)\s+" + _WAIVE_MOD_RE + _WAIVE_TARGET_RE +
    r"|" + _WAIVE_MOD_RE + _WAIVE_TARGET_RE + r"\s+waived"
    r"|no\s+" + _WAIVE_MOD_RE + _WAIVE_TARGET_RE + r"\s+(?:needed|required)"
    r"|(?:use\s+)?owner[- ]merge)\s*[.!]?\s*$",
    re.I,
)
APPROVAL_WAIVE_NEG_RE = re.compile(
    r"^(?:applied:\s*)?(?:please\s+)?"
    r"(?:(?:do\s+not|don['’]?t|never|cannot|can['’]?t|without)\s+(?:ever\s+)?"
    r"(?:(?:waive|waiving|skip|skipping|bypass|bypassing)\s+" + _WAIVE_MOD_RE + _WAIVE_TARGET_RE +
    r"|(?:use|using)\s+owner[- ]merge)"
    r"|no\s+owner[- ]merge"
    r"|(?:still\s+)?require\s+" + _WAIVE_MOD_RE + _WAIVE_TARGET_RE +
    r"|(?:revoke|clear|cancel|remove)\s+" + _WAIVE_MOD_RE + r"(?:approval\s+)?waivers?)\s*[.!]?\s*$",
    re.I,
)
GATE_CONTROL_INST_RE = re.compile(
    r"^(?:go|approve|approved|pass|proceed|continue|reopen|resume)\s*$",
    re.I,
)


def _approval_waiver_delta(text):
    """Return True for explicit waiver, False for revocation, or None for unrelated text."""
    s = (text or "").strip()
    if not s:
        return None
    if APPROVAL_WAIVE_NEG_RE.match(s):
        return False
    if APPROVAL_WAIVE_CMD_RE.match(s):
        return True
    return None


def is_gate_control_instruction(text, pending_gate=None):
    s = (text or "").strip()
    if not s:
        return False
    if GATE_CONTROL_INST_RE.match(s):
        return True
    if pending_gate == "split" and is_split_decline_instruction(s):
        return True
    return False


def effective_steps(status, config):
    steps = {
        "mutation": True,
        "ux": True,
        "sentinel": True,
        "split_pr": False,
        "request_reviewers": False,
    }
    for src in (
        as_dict(config).get("steps"),
        as_dict(status).get("steps"),
        as_dict(as_dict(status).get("overrides")).get("steps"),
    ):
        if isinstance(src, dict):
            steps.update(src)
    return steps


def is_approvals_waived(status, config):
    eff_steps = effective_steps(status, config)
    ov = as_dict(status.get("overrides"))
    req_flag = None
    for src in (ov, status, config):
        if not isinstance(src, dict):
            continue
        if "pr_require_approvals" in src and src["pr_require_approvals"] is not None:
            req_flag = bool(src["pr_require_approvals"])
            break
        if "require_approvals" in src and src["require_approvals"] is not None:
            req_flag = bool(src["require_approvals"])
            break
    waived = bool(req_flag is False and eff_steps.get("request_reviewers") is False)
    round_n = max(1, _safe_int(status.get("round"), 1))
    history = status.get("history") or []
    start_idx = round_start_index(history, round_n)
    pre_hist = history[:start_idx]
    hslice = history[start_idx:]

    pre_applied = {}
    for h in pre_hist:
        ev = (h.get("event") or "").strip()
        if ev.startswith("applied:"):
            txt = ev[len("applied:"):].strip()
            pre_applied[txt] = pre_applied.get(txt, 0) + 1

    seen_inst = {}
    round_inst = []
    for raw in instruction_texts(status):
        txt = raw.strip()
        if not txt:
            continue
        seen_inst[txt] = seen_inst.get(txt, 0) + 1
        if seen_inst[txt] > pre_applied.get(txt, 0):
            round_inst.append(txt)

    inst_budget = {}
    for txt in round_inst:
        inst_budget[txt] = inst_budget.get(txt, 0) + 1
        d = _approval_waiver_delta(txt)
        if d is not None:
            waived = d

    seen_h = {}
    for h in hslice:
        ev = (h.get("event") or "").strip()
        if ev.startswith("applied:"):
            payload = ev[len("applied:"):].strip()
            seen_h[payload] = seen_h.get(payload, 0) + 1
            if seen_h[payload] <= inst_budget.get(payload, 0):
                continue
        d = _approval_waiver_delta(ev)
        if d is not None:
            waived = d
    return waived


def _stopped_reopen_target(run_dir, status):
    """Target stage when reopening a stopped run (reopens to next slice only when current slice merged)."""
    if as_dict(status.get("pr")).get("merged_sha"):
        rem = remaining_unmerged_slices_for_run(run_dir, status)
        if rem:
            return "nurse" if rem[0].get("pr_number") is not None else "pr"
    return "prepare"


def guarded_stage_for_gate(status):
    gate = status.get("pending_gate")
    if gate in GATE_STAGE:
        if gate == "measure" and status.get("mode", "code") != "code":
            return "done"
        return GATE_STAGE[gate]
    for h in reversed(status.get("history") or []):
        ev = h.get("event") or ""
        m = re.search(r"\bfrom\s+(prepare|spec|verify|pr|nurse|merge|sentinel|learn)\b", ev)
        if m:
            return m.group(1)
    return "prepare"


def git_cmd(repo_path, *args):
    try:
        r = subprocess.run(
            ["git", "-C", repo_path] + list(args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
        return r.returncode, r.stdout.strip()
    except OSError:
        return 1, ""


def is_git_checkout(repo_path):
    if not repo_path or not os.path.isdir(repo_path):
        return False
    code, out = git_cmd(repo_path, "rev-parse", "--is-inside-work-tree")
    if code != 0 or out != "true":
        return False
    hcode, _ = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "HEAD")
    return hcode == 0


def run_dir_of(fhome, key):
    """The run directory of `key`: `<key>/`, else the one whose status.json says so (`owner/repo#3` runs elsewhere)."""
    direct = os.path.join(fhome, str(key))
    if os.path.exists(os.path.join(direct, "status.json")) or not re.search(r"[/#]", str(key)):
        return direct
    try:
        names = sorted(os.listdir(fhome))
    except OSError:
        return direct
    for name in names:
        try:
            st = load_json(os.path.join(fhome, name, "status.json"), None)
        except (OSError, ValueError):
            continue
        if isinstance(st, dict) and st.get("key") == key:
            return os.path.join(fhome, name)
    return direct


def item_is_merged(item, fhome):
    if not isinstance(item, dict):
        return False
    if item.get("state") == "merged" or bool(item.get("pr_merged")) or bool(item.get("merged")):
        return True
    if item.get("merged_sha"):
        return True
    key = item.get("key")
    if key and fhome:
        cstatus = load_json(os.path.join(run_dir_of(fhome, key), "status.json"), None)
        if isinstance(cstatus, dict) and (cstatus.get("pr") or {}).get("merged_sha"):
            return True
    return False


def item_branch(item, fhome):
    if not isinstance(item, dict):
        return None
    b = item.get("branch") or item.get("branch_name") or item.get("head_branch")
    if b:
        return b
    key = item.get("key")
    if key and fhome:
        cstatus = load_json(os.path.join(run_dir_of(fhome, key), "status.json"), None)
        if isinstance(cstatus, dict):
            return (cstatus.get("branch") or {}).get("name")
    return None


def extract_stack_items(data):
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for k in ("slices", "children", "items"):
            if isinstance(data.get(k), list):
                return [x for x in data[k] if isinstance(x, dict)]
    return []


def detect_repo_default_base(repo_path):
    if not is_git_checkout(repo_path):
        return "main"
    code, sym = git_cmd(repo_path, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    if code == 0 and sym:
        return sym[len("origin/"):] if sym.startswith("origin/") else sym
    for cand in ("main", "master"):
        for ref in ("origin/" + cand, cand):
            rc, sha = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", ref)
            if rc == 0 and sha:
                return cand
    return "main"


def _match_stack_item_idx(items, fhome, my_slice, my_key, my_branch, my_pr_num):
    for idx, it in enumerate(items):
        ib = item_branch(it, fhome)
        it_pr = it.get("pr_number")
        if my_slice and (it.get("id") == my_slice or it.get("key") == my_slice):
            return idx
        if my_key and (it.get("key") == my_key or it.get("id") == my_key):
            return idx
        if my_branch and ib == my_branch:
            return idx
        if my_pr_num is not None and it_pr is not None:
            try:
                if int(it_pr) == int(my_pr_num):
                    return idx
            except (TypeError, ValueError):
                pass
    return None


def resolve_target_base(run_dir, status, repo_path):
    """Resolve target base branch across slices.json / train.json predecessor stacks."""
    repo_obj = as_dict(status.get("repo"))
    default_base = repo_obj.get("base") or detect_repo_default_base(repo_path)
    fhome = find_factory_home(run_dir)
    my_key = status.get("key")
    my_slice = status.get("slice")
    my_branch = branch_name_of(status)
    my_pr_num = as_dict(status.get("pr")).get("number")
    if not my_branch and repo_path:
        code, head_ref = git_cmd(repo_path, "rev-parse", "--abbrev-ref", "HEAD")
        if code == 0 and head_ref and head_ref != "HEAD":
            my_branch = head_ref

    candidates = [
        os.path.join(run_dir, "slices.json"),
        os.path.join(run_dir, "train.json"),
    ]
    epic = status.get("epic")
    if epic:
        candidates.extend([
            os.path.join(fhome, str(epic), "slices.json"),
            os.path.join(fhome, str(epic), "train.json"),
            os.path.join(fhome, "_epics", str(epic), "slices.json"),
            os.path.join(fhome, "_epics", str(epic), "train.json"),
        ])

    for path in candidates:
        if not os.path.exists(path):
            continue
        raw_data = load_json(path, None)
        items = extract_stack_items(raw_data)
        if not items:
            continue
        root_base = None
        if isinstance(raw_data, dict):
            root_base = raw_data.get("base_branch") or raw_data.get("base")

        by_branch = {}
        for idx, it in enumerate(items):
            ib = item_branch(it, fhome)
            if ib:
                by_branch[ib] = idx
        me_idx = _match_stack_item_idx(items, fhome, my_slice, my_key, my_branch, my_pr_num)

        cur_base = default_base
        if me_idx is not None and items[me_idx].get("base_branch"):
            cur_base = items[me_idx]["base_branch"]

        visited = set()
        cur_idx = me_idx
        while cur_base and cur_base not in visited:
            visited.add(cur_base)
            pred_idx = by_branch.get(cur_base)
            if pred_idx is None and cur_idx is not None and cur_idx > 0:
                prev_item = items[cur_idx - 1]
                prev_b = item_branch(prev_item, fhome)
                if prev_b is None and prev_item.get("base_branch") and prev_item.get("base_branch") != cur_base:
                    pred_idx = cur_idx - 1
            if pred_idx is None:
                break
            pred = items[pred_idx]
            if not item_is_merged(pred, fhome):
                break
            fallback_base = root_base or (default_base if default_base != cur_base else None) or detect_repo_default_base(repo_path)
            next_base = pred.get("base_branch") or fallback_base
            cur_base = next_base
            cur_idx = pred_idx
        return cur_base or default_base

    return default_base


def unmerged_slice_predecessors(run_dir, status, repo_path=None):
    """Return blocker strings for unmerged predecessor slices in slices.json."""
    fhome = find_factory_home(run_dir)
    my_key = status.get("key")
    my_slice = status.get("slice")
    my_branch = branch_name_of(status)
    my_pr_num = as_dict(status.get("pr")).get("number")
    if not my_branch and is_git_checkout(repo_path):
        code, head_ref = git_cmd(repo_path, "rev-parse", "--abbrev-ref", "HEAD")
        if code == 0 and head_ref and head_ref != "HEAD":
            my_branch = head_ref

    candidates = [os.path.join(run_dir, "slices.json")]
    epic = status.get("epic")
    if epic:
        candidates.extend([
            os.path.join(fhome, str(epic), "slices.json"),
            os.path.join(fhome, "_epics", str(epic), "slices.json"),
        ])

    for path in candidates:
        if not os.path.exists(path):
            continue
        items = extract_stack_items(load_json(path, None))
        if len(items) < 2:
            continue

        me_idx = _match_stack_item_idx(items, fhome, my_slice, my_key, my_branch, my_pr_num)
        eff_idx = me_idx if me_idx is not None else (len(items) - 1)
        blockers = []
        for p_i, pred in enumerate(items[:eff_idx]):
            if not item_is_merged(pred, fhome):
                pid = str(pred.get("id") or pred.get("key") or pred.get("branch") or ("S%d" % (p_i + 1)))
                blockers.append("predecessor slice %s not yet merged" % pid)
        return blockers

    return []


def _active_rebase_head_ref(run_dir, status, repo_path):
    """Return git ref for the active slice/branch if materialized locally, else HEAD."""
    fhome = find_factory_home(run_dir)
    my_key = status.get("key")
    my_slice = status.get("slice")
    my_branch = branch_name_of(status)
    my_pr_num = as_dict(status.get("pr")).get("number")

    slices_path = os.path.join(run_dir, "slices.json")
    if os.path.exists(slices_path):
        items = extract_stack_items(load_json(slices_path, None))
        idx = _match_stack_item_idx(items, fhome, my_slice, my_key, my_branch, my_pr_num)
        if idx is not None:
            sb = item_branch(items[idx], fhome)
            if sb:
                rc, sha = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "refs/heads/" + sb)
                if rc == 0 and sha:
                    return "refs/heads/" + sb

    if my_branch:
        ab_code, ab_ref = git_cmd(repo_path, "rev-parse", "--abbrev-ref", "HEAD")
        if ab_code == 0 and ab_ref and ab_ref != "HEAD" and ab_ref != my_branch:
            rc, sha = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "refs/heads/" + my_branch)
            if rc == 0 and sha:
                return "refs/heads/" + my_branch
    return "HEAD"


def remaining_unmerged_slices_for_run(run_dir, status=None):
    """Return unmerged slice dicts from $RUN/slices.json when a multi-slice stack exists.

    When `status` carries `pr.merged_sha`, the currently tracked slice is treated as merged
    even if `slices.json` has not yet been updated on disk.
    """
    slices_path = os.path.join(run_dir, "slices.json")
    if not os.path.exists(slices_path):
        return []
    fhome = find_factory_home(run_dir)
    items = extract_stack_items(load_json(slices_path, None))
    if len(items) < 2:
        return []
    merged_idx = None
    if isinstance(status, dict) and as_dict(status.get("pr")).get("merged_sha"):
        merged_idx = _match_stack_item_idx(
            items,
            fhome,
            status.get("slice"),
            status.get("key"),
            branch_name_of(status),
            as_dict(status.get("pr")).get("number"),
        )
    return [
        it for idx, it in enumerate(items)
        if idx != merged_idx and not item_is_merged(it, fhome)
    ]


def _retarget_to_next_unmerged_slice(run_dir, status, repo_path=None, persist_slices=False, config=None, now_ts=None):
    """Mark the tracked merged slice in slices.json and retarget status to the next unmerged slice."""
    slices_path = os.path.join(run_dir, "slices.json")
    if not os.path.exists(slices_path):
        return None
    fhome = find_factory_home(run_dir)
    slices_doc = load_json(slices_path, None)
    items = extract_stack_items(slices_doc)
    if len(items) < 2:
        return None
    me_idx = _match_stack_item_idx(
        items,
        fhome,
        status.get("slice"),
        status.get("key"),
        branch_name_of(status),
        as_dict(status.get("pr")).get("number"),
    )
    changed = False
    if me_idx is not None and as_dict(status.get("pr")).get("merged_sha"):
        if items[me_idx].get("state") != "merged":
            items[me_idx]["state"] = "merged"
            changed = True
    if persist_slices and changed and isinstance(slices_doc, (dict, list)):
        write_whole(slices_path, json.dumps(slices_doc, indent=2) + "\n")

    rem = [it for it in items if not item_is_merged(it, fhome)]
    if not rem:
        return None

    next_sl = rem[0]
    if not isinstance(status.get("branch"), dict):
        status["branch"] = {"name": branch_name_of(status), "pushed_sha": None}
    branch_obj = status["branch"]
    status["slice"] = next_sl.get("id")
    next_sha = next_sl.get("head_sha")
    if next_sl.get("branch"):
        branch_obj["name"] = next_sl["branch"]
        if not next_sha and is_git_checkout(repo_path):
            rc_o, sha_o = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "origin/" + next_sl["branch"])
            if rc_o == 0 and sha_o:
                next_sha = sha_o
            else:
                rc_l, sha_l = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "refs/heads/" + next_sl["branch"])
                if rc_l == 0 and sha_l:
                    next_sha = sha_l
        branch_obj["pushed_sha"] = next_sha
    if next_sl.get("base_branch"):
        if not isinstance(status.get("repo"), dict):
            status["repo"] = {}
        status["repo"]["base"] = next_sl["base_branch"]

    pr_obj = status.setdefault("pr", {
        "number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None,
    })
    prev_ready_at = pr_obj.get("ready_at")
    pr_obj.pop("merged_at", None)
    nurse_obj = status.setdefault("nurse", {
        "done": False, "passes": 0, "last_head": None, "retries": {}, "blocked": None,
    })
    nurse_obj["done"] = False
    nurse_obj["last_head"] = next_sha
    nurse_obj.pop("ci_pending", None)

    status["sanity"] = {"verdict": None, "head": None, "body_hash": None, "checked_at": None}
    status["review"] = {"last_seen": None, "checked_at": None, "open_items": 0, "approvals": 0, "required_approvals": None}

    cfg = config if isinstance(config, dict) else load_config(run_dir)
    default_draft = not bool(cfg.get("pr_ready"))
    if next_sl.get("pr_number") is not None:
        is_next_draft = bool(next_sl["draft"]) if isinstance(next_sl.get("draft"), bool) else default_draft
        next_ready_at = None if is_next_draft else (next_sl.get("ready_at") or prev_ready_at or now_ts or now_iso(None))
        pr_obj.update({
            "number": int(next_sl["pr_number"]),
            "url": next_sl.get("pr_url"),
            "draft": is_next_draft,
            "ready_at": next_ready_at,
            "merged_sha": None,
            "merge_requested_head": None,
            "merge_requested_at": None,
        })
    else:
        pr_obj.update({
            "number": None,
            "url": None,
            "draft": True,
            "ready_at": None,
            "merged_sha": None,
            "merge_requested_head": None,
            "merge_requested_at": None,
        })
    return next_sl


def unmerged_slice_successors(run_dir, status, repo_path=None):
    """Return unmerged slices strictly after the currently tracked slice in $RUN/slices.json."""
    slices_path = os.path.join(run_dir, "slices.json")
    if not os.path.exists(slices_path):
        return []
    fhome = find_factory_home(run_dir)
    items = extract_stack_items(load_json(slices_path, None))
    if len(items) < 2:
        return []
    my_key = status.get("key")
    my_slice = status.get("slice")
    my_branch = branch_name_of(status)
    my_pr_num = as_dict(status.get("pr")).get("number")
    if not my_branch and is_git_checkout(repo_path):
        code, head_ref = git_cmd(repo_path, "rev-parse", "--abbrev-ref", "HEAD")
        if code == 0 and head_ref and head_ref != "HEAD":
            my_branch = head_ref
    me_idx = _match_stack_item_idx(items, fhome, my_slice, my_key, my_branch, my_pr_num)
    if me_idx is None:
        return []
    return [it for it in items[me_idx + 1:] if not item_is_merged(it, fhome)]


def _maybe_fetch_origin_base(repo_path, base_name, config=None, no_fetch=False):
    if no_fetch or not base_name:
        return
    rc, url = git_cmd(repo_path, "remote", "get-url", "origin")
    if rc != 0 or not url:
        return
    is_local = os.path.exists(url) or url.startswith("/") or url.startswith("file://")
    if not is_local and as_dict(config).get("offline") is True:
        return
    bname = base_name[len("origin/"):] if base_name.startswith("origin/") else base_name
    try:
        subprocess.run(
            ["git", "-C", repo_path, "fetch", "--quiet", "origin", bname],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def check_rebase(run_dir, status, repo_path, config=None, no_fetch=False):
    """Return (rebase_target, reason) if target base ref moved ahead of branch merge-base."""
    if not is_git_checkout(repo_path):
        return None, None
    target_base = resolve_target_base(run_dir, status, repo_path)
    if not target_base:
        return None, None

    _maybe_fetch_origin_base(repo_path, target_base, config=config, no_fetch=no_fetch)

    refs = []
    if target_base.startswith("origin/"):
        refs.append(target_base)
        refs.append(target_base[len("origin/"):])
    else:
        refs.append("origin/" + target_base)
        refs.append(target_base)

    target_ref, target_sha = None, None
    for ref in refs:
        code, sha = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", ref)
        if code == 0 and sha:
            target_ref, target_sha = ref, sha
            break
    if not target_ref:
        return None, None

    head_ref = _active_rebase_head_ref(run_dir, status, repo_path)
    mb_code, mb_sha = git_cmd(repo_path, "merge-base", head_ref, target_ref)
    if mb_code != 0 or mb_sha != target_sha:
        return target_ref, "%s advanced ahead of branch merge-base" % target_ref
    return None, None


def incomplete_wave_packages(run_dir):
    wpath = os.path.join(run_dir, "waves.json")
    if not os.path.exists(wpath):
        return []
    doc = load_json(wpath, {})
    pkgs = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(pkgs, list):
        return []
    return [
        str(p.get("id") or "?")
        for p in pkgs
        if isinstance(p, dict) and p.get("status") not in ("done", "skipped")
    ]


def any_wave_started(run_dir):
    wpath = os.path.join(run_dir, "waves.json")
    if not os.path.exists(wpath):
        return False
    doc = load_json(wpath, {})
    pkgs = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(pkgs, list):
        return False
    return any(
        isinstance(p, dict) and p.get("status") in ("running", "done", "failed")
        for p in pkgs
    )


def builder_decisions_needed(run_dir, round_n):
    """Non-empty lines under `## Decisions needed` in builder.md / builder-*.md."""
    bdir = os.path.join(run_dir, "build", "round-%d" % round_n)
    if not os.path.isdir(bdir):
        return []
    names = []
    if os.path.exists(os.path.join(bdir, "builder.md")):
        names.append("builder.md")
    wave_files = sorted(
        f for f in os.listdir(bdir)
        if re.match(r"^builder-.+\.md$", f) and not re.match(r"^builder-fix-\d+\.md$", f)
    )
    names.extend(wave_files)
    fix_files = sorted(
        (f for f in os.listdir(bdir) if re.match(r"^builder-fix-\d+\.md$", f)),
        key=lambda f: int(re.sub(r"\D", "", f) or 0),
    )
    names.extend(fix_files)
    decisions = []
    seen = set()
    for name in names:
        secs = speclib.sections(read_text(os.path.join(bdir, name)))
        for raw_line in secs.get("Decisions needed", []):
            if raw_line.startswith("# "):
                break  # a level-1 heading ends the section too
            cleaned = re.sub(r"<!--.*?-->", "", raw_line).strip()
            if not cleaned:
                continue
            item = re.sub(r"^[-*]\s*", "", cleaned).strip()
            if item.lower() in ("", "none", "none.", "n/a", "(none)"):
                continue
            if item in seen:
                continue
            seen.add(item)
            decisions.append("%s: %s" % (name, item))
    return decisions


def summary_outcome(run_dir, round_n):
    spath = os.path.join(run_dir, "build", "round-%d" % round_n, "summary.md")
    if not os.path.exists(spath):
        return None
    m = re.search(r"^outcome:\s*(\S+)", read_text(spath), re.M)
    return m.group(1).strip().lower() if m else ""


def is_fix_lane_round(run_dir, round_n, lane, history=None):
    """True when round N (> 1) is executing or completed on the fix lane."""
    if round_n <= 1:
        return False
    if lane == "fix":
        return True
    if lane in ("spec", "verify"):
        return False
    bdir = os.path.join(run_dir, "build", "round-%d" % round_n)
    if os.path.exists(os.path.join(bdir, "fix-pass-1.md")):
        return True
    if os.path.exists(os.path.join(bdir, "builder-fix-1.md")) and not os.path.exists(
        os.path.join(bdir, "spec-critique.md")
    ):
        return True
    if history:
        saw_fix = False
        for h in round_history_slice(history, round_n):
            ev = (h.get("event") if isinstance(h, dict) else "") or ""
            if re.search(r"(?:\bnext_round\s+%d\s+\(fix\)|\blane=fix\b)" % round_n, ev, re.I):
                saw_fix = True
            if re.search(r"(?:\breroute_prepare\b|\bprepare\s+start\s+round=%d\b)" % round_n, ev, re.I):
                saw_fix = False
        if saw_fix:
            return True
    return False


def unchecked_contracts(run_dir):
    """Contracts two packages were built against at once, with no integration report naming them yet."""
    contracts = waveslib.contracts_of(as_dict(load_json(os.path.join(run_dir, "waves.json"), {})))
    seen = "\n".join(read_text(p) for p in glob.glob(os.path.join(run_dir, "build", "round-*", "integration.md")))
    return [c for c in contracts if c not in seen]


def missing_role_artifacts(run_dir, round_n, lane, history=None):
    """What the build still owes before verification: role artifacts, one suite result, a tested seam."""
    missing = _missing_role_files(run_dir, round_n, lane, history=history)
    if speclib.has_stakes(load_json(os.path.join(run_dir, "status.json"), {})):
        missing += ["integration.md does not name contract " + c for c in unchecked_contracts(run_dir)]
        owed = suitelib.missing(run_dir, round_n)
        if owed:
            missing.append(owed)
    return missing


def _missing_role_files(run_dir, round_n, lane, history=None):
    bdir = os.path.join(run_dir, "build", "round-%d" % round_n)
    missing = []
    if is_fix_lane_round(run_dir, round_n, lane, history=history):
        has_builder = (
            os.path.exists(os.path.join(bdir, "builder.md"))
            or os.path.exists(os.path.join(bdir, "builder-fix-1.md"))
        )
        if not has_builder:
            missing.append("builder.md or builder-fix-1.md")
        if not os.path.exists(os.path.join(bdir, "summary.md")):
            missing.append("summary.md")
        return missing

    if round_n == 1:
        has_ic = (
            os.path.exists(os.path.join(bdir, "intent-checks.md"))
            or os.path.exists(os.path.join(run_dir, "intent", "checks-round-1.md"))
        )
        if not has_ic:
            missing.append("intent-checks.md")
    for req in ("intent-gaps.md", "spec-critique.md", "builder.md", "summary.md"):
        if not os.path.exists(os.path.join(bdir, req)):
            missing.append(req)
    inc_waves = incomplete_wave_packages(run_dir)
    if inc_waves:
        missing.append("waves.json incomplete: " + ",".join(inc_waves))
    return missing


def spec_pre_builder_ready(run_dir, round_n, lane):
    """True when spec.md and pre-builder critique artifacts exist, before builder.md."""
    if lane == "fix" and round_n > 1:
        return False
    bdir = os.path.join(run_dir, "build", "round-%d" % round_n)
    if not os.path.exists(os.path.join(run_dir, "spec.md")):
        return False
    if os.path.exists(os.path.join(bdir, "builder.md")) or any_wave_started(run_dir):
        return False
    if round_n == 1:
        has_ic = (
            os.path.exists(os.path.join(bdir, "intent-checks.md"))
            or os.path.exists(os.path.join(run_dir, "intent", "checks-round-1.md"))
        )
        if not has_ic:
            return False
    return (
        os.path.exists(os.path.join(bdir, "intent-gaps.md"))
        and os.path.exists(os.path.join(bdir, "spec-critique.md"))
    )


def inner_passes_count(run_dir, round_n):
    bdir = os.path.join(run_dir, "build", "round-%d" % round_n)
    if not os.path.isdir(bdir):
        return 0
    names = os.listdir(bdir)
    reports = sum(1 for f in names if re.match(r"^(?:builder-fix-\d+|builder-consolidate(?:-\d+)?)\.md$", f))
    # A pass that died before its report has only its findings file.
    return max(reports, sum(1 for f in names if re.match(r"^fix-pass-.*\.md$", f)))


def parse_round_verdict(run_dir, round_n):
    """Return finished verdict (CLEAN|OPEN|FINDINGS|BLOCKED|INVALID) for round N, or None."""
    vpath = os.path.join(run_dir, "verification", "round-%d.md" % round_n)
    if not os.path.exists(vpath):
        return None
    text = read_text(vpath)
    lines = text.split("\n")
    first_sec = next((i for i, l in enumerate(lines) if l.startswith("## ")), len(lines))
    header = "\n".join(lines[:first_sec])
    mv = re.search(r"^verdict:[ \t]*(CLEAN|OPEN|FINDINGS|BLOCKED|INVALID)(?=\s|$)", header, re.M)
    if not mv:
        return None
    mf = re.search(r"\bfinished:\s*(\S+)", header)
    if mf and mf.group(1).strip().lower() == "pending":
        return None
    return mv.group(1)


class ValveInputError(ValueError):
    """A file the valve needs is there but cannot be read or evaluated."""


def _valve_text(run_dir, rel):
    """Text of an optional input, or None when it does not exist."""
    path = os.path.join(run_dir, rel)
    if not os.path.lexists(path):
        return None
    if not os.path.isfile(path):
        raise ValveInputError("%s: not a readable file" % rel)
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        raise ValveInputError("%s: not a readable file" % rel)


def _is_int(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value // 1


def _printable(text):
    """JSON-encoded, ASCII only: a fingerprint comes from a report and must not carry control characters."""
    return json.dumps(text).replace("\x7f", "\\u007f")


def _repeat_in_ledger(run_dir, round_n):
    """Open high-stakes fingerprints seen in rounds N-2, N-1 and N, sorted; a medium one has its own count of fix rounds.

    After the second time the spec decides whether the claim can be promised at all; a third time is for a person."""
    text = _valve_text(run_dir, os.path.join("verification", "ledger.json"))
    if text is None:
        return []
    try:
        ledger = json.loads(text)
    except ValueError:
        raise ValveInputError("verification/ledger.json: not one JSON object")
    if not isinstance(ledger, dict):
        raise ValveInputError("verification/ledger.json: not one JSON object")
    hits = []
    for fp, entry in ledger.items():
        if not isinstance(entry, dict):
            raise ValveInputError("verification/ledger.json: an entry is not an object")
        rounds = entry.get("rounds")
        if not isinstance(rounds, list) or not all(_is_int(r) for r in rounds):
            raise ValveInputError("verification/ledger.json: rounds is not a list of integers")
        if not isinstance(entry.get("status"), str):
            raise ValveInputError("verification/ledger.json: status is not a string")
        if entry["status"] == "open" and entry.get("stakes", "high") == "high" and all(
                round_n - k in rounds for k in range(3)):
            hits.append(fp)
    return sorted(hits)


def _repeat_in_ci_findings(run_dir, round_n):
    """(fingerprint, round) of a CI finding of round N-1 or N marked `repeat-of:`, or None."""
    text = _valve_text(run_dir, os.path.join("nurse", "ci-findings.md"))
    section, hits = None, []

    def field(words, name):
        for k in range(1, len(words) - 1):
            if words[k] == name and not words[k + 1].endswith(":"):
                return words[k + 1]
        return ""

    for line in (text or "").split("\n"):
        m = re.match(r"^# CI findings round (\d+)", line)
        if m:
            section = int(m.group(1))
        elif line.startswith("### F-") and section in (round_n - 1, round_n):
            words = line.split()
            if field(words, "repeat-of:").lower() in ("", "none"):
                continue
            fp = field(words, "fingerprint:")
            if not fp:
                raise ValveInputError("nurse/ci-findings.md: a repeat has no fingerprint")
            hits.append((fp, section))
    return sorted(hits, key=lambda h: (h[0], -h[1]))[0] if hits else None


def _spawn_rows(run_dir):
    """Isolated spawns recorded in costs.json."""
    text = _valve_text(run_dir, "costs.json")
    if text is None:
        return 0
    rows, dec, i = [], json.JSONDecoder(), 0
    text = text.strip()
    if not text:
        raise ValveInputError("costs.json: empty")
    while i < len(text):
        try:
            value, i = dec.raw_decode(text, i)
        except ValueError:
            raise ValveInputError("costs.json: not JSON")
        rows += value if isinstance(value, list) else [value]
        while i < len(text) and text[i].isspace():
            i += 1
    if not all(isinstance(r, dict) for r in rows):
        raise ValveInputError("costs.json: an entry is not an object")
    return sum(1 for r in rows if costslib.is_isolated_spawn(r))


CHECKPOINT_TS_RE = re.compile(
    r"^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\dZ$", re.ASCII)


def _checkpoint_wall(run_dir):
    """`wall=` of the last run.log checkpoint in this budget window (it is already net of the baseline), or 0."""
    wall = 0
    for line in (_valve_text(run_dir, "run.log") or "").split("\n"):
        words = line.split()
        if len(words) < 2 or not CHECKPOINT_TS_RE.match(words[0]) or line[:1].isspace():
            continue
        if words[1:3] == ["costs", "rebased"]:
            wall = 0
        elif words[1] == "checkpoint":
            wall = 0
            for w in words[2:]:
                m = re.match(r"^wall=(\d+)(?:\.\d+)?/", w, re.ASCII)
                if m:
                    wall = int(m.group(1))
    return wall


def _cost_number(costs_obj, name):
    value = costs_obj.get(name)
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < float("inf"):
        raise ValveInputError("status.json: costs.%s is not a number >= 0" % name)
    return value


def evaluate_valve(run_dir, status, config, round_n, verdict=None):
    """Return list of valve trip reasons (empty when untripped). An input it cannot evaluate trips it too."""
    try:
        return _valve_reasons(run_dir, status, config, round_n, verdict)
    except ValueError as e:
        return ["valve could not evaluate: %s" % e]


def _valve_reasons(run_dir, status, config, round_n, verdict):
    budget = costslib.effective_budget(status, config, strict=True)
    costs_obj = status.get("costs")
    if costs_obj is not None and not isinstance(costs_obj, dict):
        raise ValveInputError("status.json: costs is not an object")
    costs_obj = costs_obj or {}
    eff_rounds = round_n - int(_cost_number(costs_obj, "baseline_rounds"))
    spawns = max(int(_cost_number(costs_obj, "spawns")), _spawn_rows(run_dir))
    eff_spawns = spawns - int(_cost_number(costs_obj, "baseline_spawns"))
    eff_wall = int(_cost_number(costs_obj, "wall_minutes")) - int(_cost_number(costs_obj, "baseline_wall_minutes"))
    eff_wall = max(eff_wall, _checkpoint_wall(run_dir))
    eff_cost_usd = round(_cost_number(costs_obj, "cost_usd") - _cost_number(costs_obj, "baseline_cost_usd"), 6)
    inner = inner_passes_count(run_dir, round_n)

    # The limits on rounds, time and agents stop a run for a person only over a high-stakes finding: at a limit
    # report.py has already left every other one open, and the verdict sends the run on to its PR.
    stops = verdict != "FINDINGS" or not reportlib.only_medium(run_dir, round_n)
    reasons = []
    if verdict in ("FINDINGS", "BLOCKED", "INVALID"):
        if stops and eff_rounds >= budget["max_rounds"]:
            reasons.append("max_rounds reached (%d/%d)" % (eff_rounds, budget["max_rounds"]))
        for fp in _repeat_in_ledger(run_dir, round_n):
            reasons.append("repeat open fingerprint %s in rounds %d, %d and %d" % (_printable(fp), round_n - 2, round_n - 1, round_n))
        ci = _repeat_in_ci_findings(run_dir, round_n)
        if ci:
            reasons.append("repeat CI finding %s in round %d" % (_printable(ci[0]), ci[1]))
        prev_verdict = parse_round_verdict(run_dir, round_n - 1) if round_n >= 2 else None
        for twice in ("BLOCKED", "INVALID"):
            if verdict == twice and prev_verdict == twice:
                reasons.append("two consecutive %s rounds (%d, %d)" % (twice, round_n - 1, round_n))

    if builder_decisions_needed(run_dir, round_n):
        reasons.append("builder reported decisions needed")

    if stops and eff_spawns > budget["max_agent_spawns"]:
        reasons.append("spawns %d > %d" % (eff_spawns, budget["max_agent_spawns"]))
    # What was built is always verified once, and a high finding of that first round always gets one fix round:
    # until then only twice the time stops the run.
    first = verdict is None or (verdict == "FINDINGS" and eff_rounds <= 1)
    minutes = budget["max_wall_minutes"] * (costslib.FIRST_FIX if first else 1)
    if stops and eff_wall > minutes:
        reasons.append("wall_minutes %d > %d" % (eff_wall, minutes))
    if inner > budget["max_inner_passes"]:
        reasons.append("inner_passes %d > %d" % (inner, budget["max_inner_passes"]))
    max_cost = float(budget["max_cost_usd"])
    if max_cost > 0.0 and eff_cost_usd > max_cost:
        reasons.append("cost_usd %.2f > %.2f" % (eff_cost_usd, max_cost))

    return reasons


def same_head_prefix(got, want):
    g, w = (got or "").strip().lower(), (want or "").strip().lower()
    if not w:
        return bool(g)
    if not re.match(r"^[0-9a-f]{4,}$", g) or not re.match(r"^[0-9a-f]{4,}$", w):
        return False
    return g.startswith(w) or w.startswith(g)


def has_green_nurse_after_ready(run_dir, ready_dt, want_head):
    log_path = os.path.join(run_dir, "nurse", "log.md")
    if not os.path.exists(log_path):
        return False
    pat = re.compile(r"^(\S+)\s+pass=\d+\s+head=(\S+)\s+green\b", re.I)
    for line in read_text(log_path).split("\n"):
        m = pat.match(line.strip())
        if not m:
            continue
        log_dt = parse_ts(m.group(1))
        if log_dt is None or log_dt <= ready_dt:
            continue
        if same_head_prefix(m.group(2), want_head):
            return True
    return False


def is_ci_actively_pending(run_dir, status):
    """True when CI is actively running/retrying for the current head so rebase should hold."""
    nurse_obj = as_dict(status.get("nurse"))
    if nurse_obj.get("done") or nurse_obj.get("blocked"):
        return False
    if nurse_obj.get("ci_pending") is True:
        return True
    if "ci_pending" in nurse_obj and nurse_obj.get("ci_pending") is False:
        return False
    log_path = os.path.join(run_dir, "nurse", "log.md")
    if not os.path.isfile(log_path):
        return False
    cur_head = nurse_obj.get("last_head") or as_dict(status.get("branch")).get("pushed_sha")
    pat = re.compile(r"^(?:\S+\s+)?pass=\d+(?:\s+head=(\S+))?\s+(\S+)", re.I)
    new_head_pat = re.compile(r"\bnew\s+head\s+(\S+)", re.I)
    lines = read_text(log_path).split("\n")
    any_head_tagged = any(
        pat.match(rl.strip()) and pat.match(rl.strip()).group(1)
        for rl in lines
    )
    last_outcome = None
    for raw_line in lines:
        stripped = raw_line.strip()
        if new_head_pat.search(stripped):
            last_outcome = None
            continue
        m = pat.match(stripped)
        if not m:
            continue
        line_head = m.group(1)
        outcome = m.group(2).strip().lower()
        if cur_head:
            if line_head:
                if (
                    line_head.strip().lower() != str(cur_head).strip().lower()
                    and not same_head_prefix(line_head, cur_head)
                ):
                    continue
            elif any_head_tagged:
                continue
        last_outcome = outcome
    return last_outcome in ("pending", "retry")


def default_sentinel_stage_state():
    return {
        "live_at": None,
        "version": None,
        "last_checked_at": None,
        "soak_settled": False,
        "soak_settled_at": None,
        "passes": 0,
        "healthy": False,
    }


def normalize_sentinel_environments(status, config):
    """Return normalized ordered list of {name, soak_minutes, recheck_minutes} or []."""
    cfg_sentinel = as_dict(as_dict(config).get("sentinel"))
    st_sentinel = as_dict(as_dict(status).get("sentinel"))
    ov_sentinel = as_dict(as_dict(as_dict(status).get("overrides")).get("sentinel"))

    raw_envs = None
    for cand in (ov_sentinel.get("environments"), st_sentinel.get("environments"), cfg_sentinel.get("environments")):
        if isinstance(cand, list) and len(cand) > 0:
            raw_envs = cand
            break
    if not raw_envs:
        return []

    default_soak = _safe_float(cfg_sentinel.get("window_minutes"), 120.0)
    default_recheck = _safe_float(cfg_sentinel.get("recheck_minutes"), 30.0)

    out = []
    seen = set()
    for item in raw_envs:
        if isinstance(item, str):
            name = item.strip()
            if not name or name in seen:
                continue
            seen.add(name)
            out.append({
                "name": name,
                "soak_minutes": default_soak,
                "recheck_minutes": default_recheck,
            })
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("env") or item.get("id") or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            if item.get("soak_minutes") is not None:
                soak_m = _safe_float(item["soak_minutes"], default_soak)
            elif item.get("window_minutes") is not None:
                soak_m = _safe_float(item["window_minutes"], default_soak)
            else:
                soak_m = default_soak
            recheck_m = (
                _safe_float(item["recheck_minutes"], default_recheck)
                if item.get("recheck_minutes") is not None
                else default_recheck
            )
            out.append({
                "name": name,
                "soak_minutes": soak_m,
                "recheck_minutes": recheck_m,
            })
    return out


def is_env_settled(env_cfg, stage_state, now_dt):
    st = as_dict(stage_state)
    if st.get("soak_settled") is True:
        return True
    live_dt = parse_ts(st.get("live_at"))
    checked_dt = parse_ts(st.get("last_checked_at"))
    if live_dt is None or checked_dt is None or now_dt is None:
        return False
    soak_end = live_dt + datetime.timedelta(minutes=float(env_cfg.get("soak_minutes", 120)))
    return now_dt >= soak_end and checked_dt >= soak_end


def env_last_check_dt(stage_state):
    st = as_dict(stage_state)
    dts = [d for d in (parse_ts(st.get("last_checked_at")), parse_ts(st.get("soak_settled_at"))) if d is not None]
    return max(dts) if dts else None


def is_sentinel_step_off(status, config):
    for src in (as_dict(status.get("overrides")).get("steps"), status.get("steps"), config.get("steps")):
        if isinstance(src, dict) and "sentinel" in src:
            return src["sentinel"] is False
    return False


def is_sentinel_disabled(status, config):
    return is_sentinel_step_off(status, config) or "obs: sentinel skipped" in (status.get("gaps") or [])


def history_merge_ts(history):
    for h in reversed(history or []):
        ev = (h.get("event") or "").strip()
        if re.search(r"\bgate\b", ev, re.I):
            continue
        if re.search(r"\bmerg(?:e|ed)\b", ev, re.I):
            dt = parse_ts(h.get("ts"))
            if dt is not None:
                return dt
    return None


def make_decision(stage, action, next_stage, reason, lane=None, gate=None,
                  blockers=None, valve_tripped=False, rebase_target=None,
                  soak=None, rollout=None):
    return {
        "stage": stage,
        "action": action,
        "next_stage": next_stage,
        "lane": lane,
        "reason": reason,
        "gate": gate,
        "blockers": list(blockers or []),
        "valve_tripped": bool(valve_tripped),
        "rebase_target": rebase_target,
        "soak": soak,
        "rollout": rollout,
    }


def _resolve_merge_action(stage, next_stage, base_reason, lane, status, config, now_dt):
    pr_obj = as_dict(status.get("pr"))
    req_at_dt = parse_ts(pr_obj.get("merge_requested_at"))
    req_head = pr_obj.get("merge_requested_head")
    cur_head = as_dict(status.get("nurse")).get("last_head") or as_dict(status.get("branch")).get("pushed_sha")
    head_matches = (
        not cur_head
        or not req_head
        or str(req_head).strip() == str(cur_head).strip()
        or same_head_prefix(req_head, cur_head)
    )
    if req_at_dt is not None and head_matches and now_dt is not None:
        elapsed_s = (now_dt - req_at_dt).total_seconds()
        raw_stale = config.get("merge_stale_seconds")
        stale_s = float(raw_stale) if raw_stale is not None else 900.0
        if elapsed_s < stale_s:
            el_i = int(max(0, elapsed_s))
            st_i = int(stale_s)
            short_h = str(req_head or cur_head or "head")[:7]
            return make_decision(
                stage,
                "wait_merge_queue",
                stage,
                "merge already requested for head; waiting on merge queue (%ds/%ds)" % (el_i, st_i),
                lane=lane,
                blockers=["merge in flight for %s (%ds/%ds)" % (short_h, el_i, st_i)],
            )
        return make_decision(
            stage,
            "merge",
            next_stage,
            "merge request stale (%ds >= %ds); retrying merge" % (int(elapsed_s), int(stale_s)),
            lane=lane,
        )
    return make_decision(stage, "merge", next_stage, base_reason, lane=lane)


def decide_multi_env_sentinel(stage, lane, envs, sentinel_obj, now_dt):
    stages_map = as_dict(sentinel_obj.get("stages"))
    total = len(envs)

    frontier_idx = None
    for idx, ecfg in enumerate(envs):
        if not is_env_settled(ecfg, stages_map.get(ecfg["name"]), now_dt):
            frontier_idx = idx
            break

    if frontier_idx is None:
        return make_decision(
            stage, "advance", "learn",
            "all %d rollout environments healthy" % total,
            lane=lane,
            soak={"settled": True, "remaining_minutes": 0},
            rollout={"phase": "complete", "environments": [e["name"] for e in envs]},
        )

    frontier_cfg = envs[frontier_idx]
    frontier_name = frontier_cfg["name"]

    for j in range(frontier_idx):
        ecfg_j = envs[j]
        est_j = as_dict(stages_map.get(ecfg_j["name"]))
        if est_j.get("skipped") is True:
            continue
        recheck_m = float(ecfg_j.get("recheck_minutes", 30))
        if recheck_m <= 0:
            continue
        last_chk = env_last_check_dt(est_j)
        if last_chk is not None and now_dt is not None:
            if (now_dt - last_chk) >= datetime.timedelta(minutes=recheck_m):
                return make_decision(
                    stage, "run_sentinel", "sentinel",
                    "periodic recheck due on %s while %s bakes" % (ecfg_j["name"], frontier_name),
                    lane=lane,
                    rollout={
                        "phase": "recheck",
                        "env": ecfg_j["name"],
                        "frontier_env": frontier_name,
                        "index": j,
                        "total": total,
                    },
                )

    f_state = as_dict(stages_map.get(frontier_name))
    live_dt = parse_ts(f_state.get("live_at"))
    if live_dt is None:
        return make_decision(
            stage, "wait_deploy", "sentinel",
            "waiting for deploy to %s" % frontier_name,
            lane=lane,
            blockers=["waiting for deploy to %s" % frontier_name],
            rollout={
                "phase": "release",
                "env": frontier_name,
                "index": frontier_idx,
                "total": total,
            },
        )

    soak_m = float(frontier_cfg.get("soak_minutes", 120))
    soak_end = live_dt + datetime.timedelta(minutes=soak_m)
    if now_dt < soak_end:
        rem = max(1, int(math.ceil((soak_end - now_dt).total_seconds() / 60.0)))
        return make_decision(
            stage, "wait_soak", "sentinel",
            "%s soak %d min remaining" % (frontier_name, rem),
            lane=lane,
            blockers=["%s soak %d min remaining" % (frontier_name, rem)],
            soak={"settled": False, "remaining_minutes": rem},
            rollout={
                "phase": "soak",
                "env": frontier_name,
                "remaining_minutes": rem,
                "index": frontier_idx,
                "total": total,
            },
        )

    return make_decision(
        stage, "run_sentinel", "sentinel",
        "soak elapsed on %s; run post-soak verification pass" % frontier_name,
        lane=lane,
        rollout={
            "phase": "check",
            "env": frontier_name,
            "index": frontier_idx,
            "total": total,
        },
    )


def decide_state(run_dir, status, config, repo_override=None, approvals=None,
                 required_approvals=None, now_str=None, no_fetch=False):
    stage = status.get("stage") or "prepare"
    mode = status.get("mode") or "code"
    round_n = max(1, _safe_int(status.get("round"), 1))
    lane = status.get("lane")
    history = status.get("history") or []
    pending_inst = unapplied_instructions(status)
    eff_gates = effective_gates(status, config)
    now_dt = parse_ts(now_iso(now_str))

    # 1. Terminal / parked stages first
    if stage in ("done", "incident"):
        return make_decision(stage, "none", stage, "stage is %s" % stage, lane=lane)

    if stage in ("stopped", "gated", "escalated"):
        if as_dict(status.get("pr")).get("merged_sha"):
            rem_slices_parked = remaining_unmerged_slices_for_run(run_dir, status)
            if not rem_slices_parked:
                post_merge = "learn" if is_sentinel_disabled(status, config) else "sentinel"
                return make_decision(
                    stage, "advance", post_merge,
                    "PR externally merged; advancing from %s" % stage, lane=None,
                )
            elif stage == "gated" and status.get("pending_gate") in (None, "merge"):
                nxt_park = rem_slices_parked[0]
                nxt_park_stage = "nurse" if nxt_park.get("pr_number") is not None else "pr"
                return make_decision(
                    stage, "advance", nxt_park_stage,
                    "tracked slice externally merged; advancing to %s for remaining slices" % nxt_park_stage,
                    lane=None,
                )

    if stage == "stopped":
        has_reopen = any(re.match(r"^(?:go|reopen|resume)\b", x, re.I) for x in pending_inst)
        if not has_reopen:
            last_stop = -1
            for idx, h in enumerate(history):
                ev_s = (h.get("event") or "").strip()
                if re.search(r"\bstop(?:ped)?\b", ev_s, re.I) and not ev_s.startswith(("applied:", "resync ")):
                    last_stop = idx
            if last_stop >= 0:
                has_reopen = any(
                    re.match(r"^(?:go|reopen|resume)\b", (h.get("event") or "").strip(), re.I)
                    for h in history[last_stop + 1:]
                )
        if has_reopen:
            reopen_target = _stopped_reopen_target(run_dir, status)
            return make_decision(stage, "resume", reopen_target, "reopen instruction received", lane=lane)
        return make_decision(stage, "none", "stopped", "run is stopped", lane=lane,
                             blockers=["run is stopped"])

    if stage == "gated":
        pgate = status.get("pending_gate")
        if "gate_instruction_cursor" in status:
            gate_inst = unapplied_instructions_since(status, status.get("gate_instruction_cursor"))
        else:
            gate_inst = pending_inst
        if not pgate or gate_inst:
            target = guarded_stage_for_gate(status)
            if as_dict(status.get("pr")).get("merged_sha"):
                rem_g = remaining_unmerged_slices_for_run(run_dir, status)
                if rem_g:
                    target = "nurse" if rem_g[0].get("pr_number") is not None else "pr"
            return make_decision(stage, "resume", target, "gate %s cleared" % (pgate or "none"),
                                 lane=lane, gate=pgate)
        return make_decision(stage, "wait_gate", "gated", "waiting on gate %s" % pgate,
                             lane=lane, gate=pgate, blockers=["waiting on gate " + str(pgate)])

    if stage == "escalated":
        if "escalation_instruction_cursor" in status:
            esc_inst = unapplied_instructions_since(status, status.get("escalation_instruction_cursor"))
        else:
            esc_inst = pending_inst
        has_esc_answer = bool(esc_inst)
        if not has_esc_answer:
            last_esc = -1
            for idx, h in enumerate(history):
                ev = (h.get("event") or "").strip()
                if re.search(r"\b(?:escalat(?:e|ed)|valve\b)", ev, re.I) and not ev.startswith(("applied:", "resync ")):
                    last_esc = idx
            if last_esc >= 0:
                has_esc_answer = any(
                    (h.get("event") or "").strip().startswith("applied:")
                    or re.search(r"\b(?:costs\s+rebased|escalated\s+go)\b", h.get("event") or "", re.I)
                    for h in history[last_esc + 1:]
                )
        if has_esc_answer:
            if as_dict(status.get("pr")).get("merged_sha"):
                rem_esc = remaining_unmerged_slices_for_run(run_dir, status)
                if rem_esc:
                    esc_target = "nurse" if rem_esc[0].get("pr_number") is not None else "pr"
                    return make_decision(
                        stage, "resume", esc_target,
                        "escalation answered; resuming remaining slices", lane=None,
                    )
            return make_decision(stage, "resume_from_escalation", "prepare",
                                 "new instruction after escalation", lane="spec")
        return make_decision(stage, "wait_human", "escalated", "waiting on escalation answer",
                             lane=lane, blockers=["waiting on escalation answer"])

    # 2. Non-code modes
    if mode != "code":
        if stage == "learn":
            learned = any(re.search(r"\blearn(?:er)?\s+done\b", h.get("event") or "", re.I) for h in history)
            if learned:
                return make_decision(stage, "advance", "done", "learner completed", lane=lane)
            return make_decision(stage, "run_learn", "done", "run learner", lane=lane)
        art = MODE_ARTIFACTS.get(mode)
        art_exists = bool(art and os.path.exists(os.path.join(run_dir, art)))
        hslice = round_history_slice(history, round_n)
        gate_ok = True
        if mode in ("decision", "rollout") and not is_gate_approved("decision", hslice):
            gate_ok = False
        if eff_gates:
            for g in eff_gates:
                if g in (mode, "decision", "measure"):
                    gate_ok = False
        target = "done" if (art_exists and gate_ok) else stage
        return make_decision(stage, "run_mode", target, "non-code mode %s" % mode, lane=lane)

    # 3. Real stacked-PR / base rebase detection
    repo_path = repo_override or expand_path(as_dict(status.get("repo")).get("path"), run_dir)
    pr_obj = as_dict(status.get("pr"))
    rem_run_slices = remaining_unmerged_slices_for_run(run_dir, status)
    fully_merged = bool(pr_obj.get("merged_sha")) and not rem_run_slices
    if (
        stage in ("verify", "pr", "nurse", "merge")
        and not (stage in ("nurse", "merge") and fully_merged)
        and not (stage in ("nurse", "merge") and is_ci_actively_pending(run_dir, status))
    ):
        rebase_ref, rebase_reason = check_rebase(
            run_dir, status, repo_path, config=config, no_fetch=no_fetch,
        )
        if rebase_ref:
            return make_decision(stage, "rebase", stage, rebase_reason,
                                 lane=lane, rebase_target=rebase_ref)

    # 4. Stage intake & prepare
    if stage == "intake":
        return make_decision(stage, "advance", "prepare", "advance from intake to prepare", lane=lane)

    if stage == "prepare":
        train_path = os.path.join(run_dir, "train.json")
        if os.path.exists(train_path):
            fhome = find_factory_home(run_dir)
            children = extract_stack_items(load_json(train_path, None))
            if children:
                escalated_kids = []
                all_done = True
                for c in children:
                    ckey = c.get("key")
                    cstate = c.get("state")
                    cstage = None
                    if ckey:
                        cs = load_json(os.path.join(run_dir_of(fhome, ckey), "status.json"), None)
                        if isinstance(cs, dict):
                            cstage = cs.get("stage")
                    if cstate == "escalated" or cstage == "escalated":
                        escalated_kids.append(str(ckey or "child"))
                    if cstate not in ("done", "merged") and cstage != "done":
                        all_done = False
                if escalated_kids:
                    return make_decision(
                        stage, "escalate", "escalated", "train child escalated",
                        lane=lane, valve_tripped=True,
                        blockers=["escalated child: " + k for k in escalated_kids],
                    )
                if all_done:
                    return make_decision(stage, "advance", "done", "all train children done", lane=lane)
                return make_decision(stage, "dispatch_train", "prepare",
                                     "train has non-done children", lane=lane)

        ctx_path = os.path.join(run_dir, "context.md")
        has_ctx = os.path.exists(ctx_path)
        if has_ctx and round_n > 1:
            has_ctx = bool(re.search(r"^## Round %d\b" % round_n, read_text(ctx_path), re.M))
        has_size = bool(as_dict(status.get("ticket")).get("size"))
        if has_ctx and has_size:
            return make_decision(stage, "advance", "spec", "context and size ready", lane=lane or "spec")
        missing_prep = []
        if not has_ctx:
            missing_prep.append("context.md" if round_n == 1 else ("context.md round %d delta" % round_n))
        if not has_size:
            missing_prep.append("ticket.size")
        return make_decision(stage, "run_prepare", "spec", "prepare incomplete",
                             lane=lane, blockers=missing_prep)

    # 5. Stage spec
    if stage == "spec":
        decisions = builder_decisions_needed(run_dir, round_n)
        if decisions:
            return make_decision(stage, "escalate", "escalated", "builder reported decisions needed",
                                 lane=lane, valve_tripped=True, blockers=decisions)
        s_out = summary_outcome(run_dir, round_n)
        if s_out == "blocked":
            return make_decision(stage, "escalate", "escalated", "summary.md outcome is blocked",
                                 lane=lane, valve_tripped=True, blockers=["summary.md outcome: blocked"])
        if s_out == "rerouted":
            return make_decision(stage, "reroute_prepare", "prepare",
                                 "builder disputed finding; reroute to prepare", lane="spec")
        if "spec" in eff_gates and spec_pre_builder_ready(run_dir, round_n, lane):
            return make_decision(stage, "open_gate", "gated", "gate spec before builder",
                                 lane=lane, gate="spec")
        missing = missing_role_artifacts(run_dir, round_n, lane, history=history)
        if not missing and s_out == "complete":
            return make_decision(stage, "advance", "verify", "spec and build complete", lane=None)
        if not missing and s_out != "complete":
            missing = ["summary.md outcome is %s (expected complete)" % (s_out or "missing")]
        return make_decision(stage, "run_spec", "spec", "spec/build artifacts incomplete",
                             lane=lane, blockers=missing)

    # 6. Stage verify
    if stage == "verify":
        decisions = builder_decisions_needed(run_dir, round_n)
        if decisions:
            return make_decision(stage, "escalate", "escalated", "builder reported decisions needed",
                                 lane=lane, valve_tripped=True, blockers=decisions)
        s_out = summary_outcome(run_dir, round_n)
        if s_out == "blocked":
            return make_decision(stage, "escalate", "escalated", "summary.md outcome is blocked",
                                 lane=lane, valve_tripped=True, blockers=["summary.md outcome: blocked"])
        if s_out == "rerouted":
            return make_decision(stage, "reroute_prepare", "prepare",
                                 "builder disputed finding; reroute to prepare", lane="spec")

        bdir = os.path.join(run_dir, "build", "round-%d" % round_n)
        vpath = os.path.join(run_dir, "verification", "round-%d.md" % round_n)
        if os.path.isdir(bdir) and not os.path.exists(vpath):
            missing = missing_role_artifacts(run_dir, round_n, lane, history=history)
            if not missing and s_out != "complete":
                missing = ["summary.md outcome is %s (expected complete)" % (s_out or "missing")]
            if missing:
                return make_decision(stage, "run_spec", "spec",
                                     "missing build role artifacts before verify",
                                     lane=lane, blockers=missing)

        verdict = parse_round_verdict(run_dir, round_n)
        if verdict is None:
            valve_reasons = evaluate_valve(run_dir, status, config, round_n, verdict=None)
            if valve_reasons:
                return make_decision(stage, "escalate", "escalated", "; ".join(valve_reasons),
                                     lane=lane, valve_tripped=True, blockers=valve_reasons)
            return make_decision(stage, "run_verify", "verify",
                                 "awaiting finished verification round %d" % round_n, lane=lane)

        if verdict in ("CLEAN", "OPEN"):
            drift = reportlib.unverified_files(run_dir, round_n, repo_path)
            if drift:
                return make_decision(stage, "next_round", "verify",
                                     "product files changed after the verified commit: %s" % ", ".join(drift[:5]),
                                     lane="verify")
            return make_decision(stage, "advance", "pr", "verification round %d %s" % (round_n, verdict), lane=None)

        valve_reasons = evaluate_valve(run_dir, status, config, round_n, verdict=verdict)
        if valve_reasons:
            return make_decision(stage, "escalate", "escalated", "; ".join(valve_reasons),
                                 lane=lane, valve_tripped=True, blockers=valve_reasons)

        eff_lane = lane if lane in ("fix", "verify", "spec") else ("verify" if verdict == "INVALID" else "spec")
        if eff_lane == "fix":
            return make_decision(stage, "next_round", "spec",
                                 "round %d %s -> fix lane" % (round_n, verdict), lane="fix")
        if eff_lane == "verify":
            return make_decision(stage, "next_round", "verify",
                                 "round %d %s -> re-verify" % (round_n, verdict), lane="verify")
        return make_decision(stage, "next_round", "prepare",
                             "round %d %s -> spec lane" % (round_n, verdict), lane="spec")

    # 7. Stage pr
    if stage == "pr":
        if pr_obj.get("number") is None:
            if is_split_gate_needed(run_dir, status, eff_gates):
                return make_decision(stage, "open_gate", "gated",
                                     "gate split before applying stacked PR split",
                                     lane=lane, gate="split")
            if "pr" in eff_gates:
                return make_decision(stage, "open_gate", "gated", "gate pr before PR creation",
                                     lane=lane, gate="pr")
            return make_decision(stage, "create_pr", "nurse", "create pull request", lane=lane)

        if _safe_int(status.get("open_problems"), 0) > 0 and "Open problems" not in read_text(
                os.path.join(run_dir, "pr.md")):
            return make_decision(stage, "update_pr", "nurse",
                                 "the PR body does not open with its open problems (report.py pr-notes)", lane=lane)
        has_sanity_inst = any("sanity: update the pr body" in x.lower() for x in pending_inst)
        sanity_verdict = as_dict(status.get("sanity")).get("verdict")
        if has_sanity_inst or sanity_verdict == "MISMATCHES":
            return make_decision(stage, "update_pr", "nurse",
                                 "update PR description for sanity check", lane=lane)
        return make_decision(stage, "advance", "nurse",
                             "PR #%s already open" % pr_obj.get("number"), lane=lane)

    sentinel_disabled = is_sentinel_disabled(status, config)
    post_merge_stage = "learn" if sentinel_disabled else "sentinel"
    slice_pred_blockers = unmerged_slice_predecessors(run_dir, status, repo_path)
    slice_succ_unmerged = unmerged_slice_successors(run_dir, status, repo_path)

    # 8. Stage nurse
    if stage == "nurse":
        if pr_obj.get("merged_sha"):
            if rem_run_slices:
                next_sl = rem_run_slices[0]
                nxt_sl_stage = "nurse" if next_sl.get("pr_number") is not None else "pr"
                return make_decision(
                    stage, "advance", nxt_sl_stage,
                    "tracked slice merged; advancing to slice %s" % (next_sl.get("id") or "?"),
                    lane=lane,
                )
            return make_decision(stage, "advance", post_merge_stage,
                                 "PR already merged", lane=lane)

        nurse_obj = as_dict(status.get("nurse"))
        sanity_obj = as_dict(status.get("sanity"))
        review_obj = as_dict(status.get("review"))
        open_items = int(review_obj.get("open_items") or 0)
        is_draft = bool(pr_obj.get("draft", False))
        active_head = nurse_obj.get("last_head") or as_dict(status.get("branch")).get("pushed_sha")
        sanity_head = sanity_obj.get("head")
        sanity_head_mismatch = (
            isinstance(sanity_head, str)
            and isinstance(active_head, str)
            and len(sanity_head.strip()) >= 4
            and len(active_head.strip()) >= 4
            and not same_head_prefix(sanity_head, active_head)
        )
        sanity_ok = (sanity_obj.get("verdict") == "MATCH" and not sanity_head_mismatch)

        if is_draft:
            if nurse_obj.get("done") is True and sanity_ok and open_items == 0:
                return make_decision(
                    stage, "promote_draft", "nurse",
                    "draft PR is green, sanity MATCH, 0 open review items", lane=lane,
                )
            draft_blockers = []
            if not nurse_obj.get("done"):
                draft_blockers.append("nurse.done is false")
            if not sanity_ok:
                draft_blockers.append(
                    "sanity.head does not match current head"
                    if (sanity_obj.get("verdict") == "MATCH" and sanity_head_mismatch)
                    else "sanity.verdict is not MATCH"
                )
            if open_items != 0:
                draft_blockers.append("review.open_items > 0")
            return make_decision(stage, "wait_nurse", "nurse", "waiting on draft nurse checks",
                                 lane=lane, blockers=draft_blockers)

        blockers = []
        if not nurse_obj.get("done"):
            blockers.append("nurse.done is false")
        if not sanity_ok:
            blockers.append(
                "sanity.head does not match current head"
                if (sanity_obj.get("verdict") == "MATCH" and sanity_head_mismatch)
                else "sanity.verdict is not MATCH"
            )
        if open_items != 0:
            blockers.append("review.open_items > 0")

        ready_at = pr_obj.get("ready_at")
        ready_dt = parse_ts(ready_at)
        if not ready_at or ready_dt is None:
            blockers.append("pr.ready_at missing")
        else:
            want_head = active_head
            if not has_green_nurse_after_ready(run_dir, ready_dt, want_head):
                blockers.append("no green build-nurse pass for current head after pr.ready_at")

        approvals_waived = is_approvals_waived(status, config)
        if not approvals_waived:
            if required_approvals is not None or review_obj.get("required_approvals") is not None:
                req_app = (
                    int(required_approvals)
                    if required_approvals is not None
                    else int(review_obj.get("required_approvals") or 0)
                )
                got_app = (
                    int(approvals)
                    if approvals is not None
                    else int(review_obj.get("approvals") or 0)
                )
                if got_app < req_app:
                    blockers.append("approvals %d/%d" % (got_app, req_app))
            else:
                rdec_present = "review_decision" in review_obj
                rdec = str(review_obj.get("review_decision") or "").strip().upper()
                checked_dt = parse_ts(review_obj.get("checked_at"))
                last_seen_dt = parse_ts(review_obj.get("last_seen"))
                if "checked_at" in review_obj and review_obj.get("checked_at") is not None:
                    seen_after_ready = checked_dt is not None and ready_dt is not None and checked_dt >= ready_dt
                else:
                    seen_after_ready = last_seen_dt is not None and ready_dt is not None and last_seen_dt >= ready_dt
                if rdec == "APPROVED" or review_obj.get("approved") is True:
                    pass
                elif rdec == "REVIEW_REQUIRED":
                    blockers.append("approvals required (review_decision=REVIEW_REQUIRED)")
                elif rdec == "CHANGES_REQUESTED":
                    blockers.append("changes requested (review_decision=CHANGES_REQUESTED)")
                elif rdec_present and rdec in ("", "NONE") and seen_after_ready:
                    # Repository requires zero approvals (`reviewDecision == ""` checked after pr.ready_at).
                    pass
                else:
                    blockers.append("required approvals not yet checked")

        if slice_pred_blockers:
            blockers.extend(slice_pred_blockers)

        if not blockers:
            cfg_gates = status.get("gates") if isinstance(status.get("gates"), list) else config.get("gates")
            if not isinstance(cfg_gates, list):
                cfg_gates = ["merge"]
            if "merge" in eff_gates and not (config.get("auto_merge") is True and "merge" not in cfg_gates):
                return make_decision(stage, "open_gate", "gated",
                                     "PR merge-ready; gate merge required", lane=lane, gate="merge")
            return _resolve_merge_action(stage, "merge", "PR is merge-ready", lane, status, config, now_dt)

        return make_decision(stage, "wait_nurse", "nurse", "waiting on nurse merge conditions",
                             lane=lane, blockers=blockers)

    # 9. Stage merge
    if stage == "merge":
        if not pr_obj.get("merged_sha") and slice_pred_blockers:
            return make_decision(stage, "wait_nurse", "merge", slice_pred_blockers[0],
                                 lane=lane, blockers=slice_pred_blockers)
        if "merge" in eff_gates:
            return make_decision(stage, "open_gate", "gated", "gate merge required",
                                 lane=lane, gate="merge")
        if not pr_obj.get("merged_sha"):
            if slice_succ_unmerged:
                nxt = slice_succ_unmerged[0]
                nxt_stage = "nurse" if nxt.get("pr_number") is not None else "pr"
                return _resolve_merge_action(
                    stage, nxt_stage,
                    "merge slice pull request (%d later slice(s) remain)" % len(slice_succ_unmerged),
                    lane, status, config, now_dt,
                )
            return _resolve_merge_action(stage, post_merge_stage, "merge pull request", lane, status, config, now_dt)
        if rem_run_slices:
            next_sl = rem_run_slices[0]
            nxt_sl_stage = "nurse" if next_sl.get("pr_number") is not None else "pr"
            return make_decision(
                stage, "advance", nxt_sl_stage,
                "tracked slice merged; advancing to slice %s" % (next_sl.get("id") or "?"),
                lane=lane,
            )
        return make_decision(stage, "advance", post_merge_stage, "PR merged", lane=lane)

    # 10. Stage sentinel & mechanical soak settlement
    if stage == "sentinel":
        if is_sentinel_step_off(status, config):
            return make_decision(stage, "advance", "learn", "sentinel step disabled", lane=lane)
        sdir = os.path.join(run_dir, "sentinel")
        if os.path.isdir(sdir) and any(re.match(r"^anomaly-.*\.md$", f) for f in os.listdir(sdir)):
            return make_decision(stage, "incident", "incident", "sentinel anomaly detected",
                                 lane=lane, blockers=["sentinel anomaly detected"])

        sentinel_obj = as_dict(status.get("sentinel"))
        cfg_sentinel = as_dict(config.get("sentinel"))
        envs = normalize_sentinel_environments(status, config)
        if envs:
            return decide_multi_env_sentinel(stage, lane, envs, sentinel_obj, now_dt)

        soak_path = os.path.join(run_dir, "verification", "soak.json")
        soak_data = load_json(soak_path, None) if os.path.exists(soak_path) else None

        if isinstance(soak_data, dict) and soak_data.get("settled") is True:
            return make_decision(stage, "advance", "learn", "soak already settled",
                                 lane=lane, soak={"settled": True, "remaining_minutes": 0})

        if isinstance(soak_data, dict) and soak_data.get("wait_minutes") is not None:
            wait_minutes = float(soak_data["wait_minutes"])
        else:
            wait_minutes = float(cfg_sentinel.get("window_minutes", 120))

        anchor_dt = None
        for cand in (
            soak_data.get("started_at") if isinstance(soak_data, dict) else None,
            sentinel_obj.get("live_at"),
            pr_obj.get("merged_at"),
        ):
            anchor_dt = parse_ts(cand)
            if anchor_dt is not None:
                break
        if anchor_dt is None:
            anchor_dt = history_merge_ts(history)

        window_end_dt = parse_ts(sentinel_obj.get("window_end")) if soak_data is None else None
        if window_end_dt is not None:
            target_end = window_end_dt
        elif anchor_dt is not None:
            target_end = anchor_dt + datetime.timedelta(minutes=wait_minutes)
        else:
            return make_decision(
                stage, "wait_deploy", "sentinel", "waiting for live_at or merge timestamp",
                lane=lane, blockers=["waiting for live_at or merge timestamp"],
            )

        if now_dt >= target_end:
            return make_decision(
                stage, "advance", "learn", "soak window elapsed",
                lane=lane, soak={"settled": True, "remaining_minutes": 0},
            )

        rem = max(1, int(math.ceil((target_end - now_dt).total_seconds() / 60.0)))
        return make_decision(
            stage, "wait_soak", "sentinel", "soak %d min remaining" % rem,
            lane=lane, blockers=["soak %d min remaining" % rem],
            soak={"settled": False, "remaining_minutes": rem},
        )

    # 11. Stage learn
    if stage == "learn":
        learned = any(re.search(r"\blearn(?:er)?\s+done\b", h.get("event") or "", re.I) for h in history)
        if learned:
            return make_decision(stage, "advance", "done", "learner completed", lane=lane)
        return make_decision(stage, "run_learn", "done", "run learner", lane=lane)

    return make_decision(stage, "none", stage, "unknown stage %s" % stage, lane=lane)


def apply_transition_in_memory(status, to_stage, ts, event=None, lane_arg=None,
                               pending_gate=None, round_arg=None):
    prev_stage = status.get("stage")
    prev_gate = status.get("pending_gate")
    status["stage"] = to_stage
    status["pending_gate"] = pending_gate if to_stage == "gated" else None
    if to_stage == "gated":
        if prev_stage != "gated" or pending_gate != prev_gate:
            status["gate_instruction_cursor"] = len(instruction_texts(status))
    else:
        status.pop("gate_instruction_cursor", None)
    if to_stage == "escalated":
        if prev_stage != "escalated":
            status["escalation_instruction_cursor"] = len(instruction_texts(status))
    else:
        status.pop("escalation_instruction_cursor", None)

    if lane_arg is not None:
        status["lane"] = None if str(lane_arg).lower() in ("none", "null", "") else lane_arg
    elif prev_stage == "spec" and to_stage == "verify":
        status["lane"] = None

    prev_round = max(1, _safe_int(status.get("round"), 1))
    if round_arg is not None:
        if int(round_arg) > prev_round:
            hist_pre = status.setdefault("history", [])
            for inst_txt in unapplied_instructions(status):
                if _approval_waiver_delta(inst_txt) is not None:
                    hist_pre.append({"ts": ts, "event": "applied: " + inst_txt})
        status["round"] = int(round_arg)

    if event:
        ev = event
    elif to_stage == "gated" and pending_gate:
        ev = "gated pending_gate=%s from %s" % (pending_gate, prev_stage or "unknown")
    elif prev_stage == "gated" and prev_gate and to_stage not in ("gated", "stopped", "escalated", "incident"):
        ev = "gate %s go (%s -> %s)" % (prev_gate, prev_stage, to_stage)
    elif prev_stage:
        ev = "transition %s -> %s" % (prev_stage, to_stage)
    else:
        ev = "stage %s" % to_stage

    history = status.setdefault("history", [])
    if not history or history[-1].get("event") != ev:
        history.append({"ts": ts, "event": ev})
    return prev_stage, ev


def persist_transition(run_dir, status, prev_stage, to_stage, ts, ev):
    if (
        prev_stage in ("escalated", "stopped", "gated")
        and to_stage not in ("gated", "stopped", "escalated", "incident", "done")
        and as_dict(status.get("pr")).get("merged_sha")
        and remaining_unmerged_slices_for_run(run_dir, status)
    ):
        repo_p = expand_path(as_dict(status.get("repo")).get("path"), run_dir)
        _retarget_to_next_unmerged_slice(run_dir, status, repo_path=repo_p, persist_slices=True, now_ts=ts)
    if prev_stage == "sentinel" and to_stage == "learn":
        cfg_tr = load_config(run_dir)
        envs = normalize_sentinel_environments(status, cfg_tr)
        sentinel_obj = status.get("sentinel")
        if isinstance(sentinel_obj, dict):
            stages_obj = sentinel_obj.get("stages")
            if isinstance(stages_obj, dict):
                ts_dt = parse_ts(ts)
                by_name = {e["name"]: e for e in envs}
                for ename, est in stages_obj.items():
                    if not isinstance(est, dict) or est.get("soak_settled") is True:
                        continue
                    ecfg = by_name.get(ename, {"name": ename, "soak_minutes": 120.0, "recheck_minutes": 30.0})
                    if is_env_settled(ecfg, est, ts_dt) or (est.get("live_at") and est.get("last_checked_at")):
                        est["soak_settled"] = True
                        est["soak_settled_at"] = est.get("soak_settled_at") or ts
                        est["healthy"] = True

    write_whole(os.path.join(run_dir, "status.json"), json.dumps(status, indent=2) + "\n")
    append_line(os.path.join(run_dir, "run.log"), "%s %s %s" % (ts, to_stage, ev))
    if prev_stage == "sentinel" and to_stage == "learn":
        soak_path = os.path.join(run_dir, "verification", "soak.json")
        if os.path.exists(soak_path):
            soak_data = load_json(soak_path, {})
            if isinstance(soak_data, dict) and soak_data.get("settled") is not True:
                soak_data["settled"] = True
                soak_data["settled_at"] = ts
                write_whole(soak_path, json.dumps(soak_data, indent=2) + "\n")


def human_answer(status):
    """decisions.log() arguments for the person's answer a gated or escalated run resumes on, else None.

    Read it before the transition: that drops the cursors the answer is found by.
    """
    try:
        return _human_answer(status)
    except (AttributeError, TypeError, ValueError):  # a malformed status.json; the transition reports it
        return None


def _human_answer(status):
    stage = status.get("stage")
    round_n = max(1, _safe_int(status.get("round"), 1))
    if stage == "gated":
        gate = status.get("pending_gate") or last_opened_gate(round_history_slice(status.get("history") or [], round_n))
        if not gate:
            return None
        given = unapplied_instructions_since(status, status.get("gate_instruction_cursor") or 0)
        said = [t for t in given if not is_gate_control_instruction(t, gate)]
        choice = "one PR" if gate == "split" and any(map(is_split_decline_instruction, given)) else "go"
        pr_n = as_dict(status.get("pr")).get("number")
        return {"stage": GATE_STAGE.get(gate, "gated"), "by": "human", "round_n": round_n,
                "topic": "gate", "ref": gate,
                "question": "Gate %s%s, round %d: go on?" % (gate, " (PR #%s)" % pr_n if pr_n else "", round_n),
                "choice": choice + (": " + "; ".join(said) if said else ""), "alternatives": ["stop"]}
    if stage == "escalated":
        said = [t for t in unapplied_instructions_since(status, status.get("escalation_instruction_cursor") or 0)
                if not is_gate_control_instruction(t)]
        return {"stage": "escalated", "by": "human", "round_n": round_n, "topic": "escalation",
                "question": "How to go on after round %d escalated?" % round_n,
                "choice": "; ".join(said) or "go on with a fresh budget"}
    return None


def with_decision_notes(out, run_dir, status, handler=None):
    """`out` plus what the coming stage should log and what the finished ones did not; keys only when there is any."""
    stage = {"prepare": "prepare", "spec-task": "spec"}.get(handler)
    try:
        notes = {"decisions_expected": decisionlib.brief(run_dir, status, stage) if stage else [],
                 "decisions_missing": decisionlib.follow_up(run_dir, status)}
        out.update((k, v) for k, v in notes.items() if v)
    except Exception as e:  # the ledger never stops the clock
        print("clock.py: decisions not checked: %s" % e, file=sys.stderr)
    return out


def record_escalation(run_dir, status, dec):
    """The clock stopped the run for a person: say so in the ledger, with every reason."""
    round_n = max(1, _safe_int(status.get("round"), 1))
    decisionlib.log(
        run_dir, dec["stage"], "script", role="clock.py", round_n=round_n, topic="escalation",
        question="Can round %d go on without a person?" % round_n, choice="no, escalate",
        why="; ".join(dec.get("blockers") or []) or dec["reason"])


def cmd_decide(a):
    run_dir = os.path.abspath(a.run)
    spath = os.path.join(run_dir, "status.json")
    if not os.path.exists(spath):
        print("missing status.json at " + spath, file=sys.stderr)
        return 1
    status = load_json(spath, {})
    config = load_config(run_dir)
    out = decide_state(
        run_dir, status, config,
        repo_override=a.repo,
        approvals=a.approvals,
        required_approvals=a.required_approvals,
        now_str=a.now,
        no_fetch=getattr(a, "no_fetch", False),
    )
    print(json.dumps(out, indent=2))
    return 0


def cmd_transition(a):
    run_dir = os.path.abspath(a.run)
    spath = os.path.join(run_dir, "status.json")
    if not os.path.exists(spath):
        print("missing status.json at " + spath, file=sys.stderr)
        return 1
    status = load_json(spath, {})
    ts = now_iso(a.now)
    answer = human_answer(status) if a.to == "stopped" and status.get("stage") == "gated" else None
    prev_stage, ev = apply_transition_in_memory(
        status, a.to, ts,
        event=a.event,
        lane_arg=a.lane,
        pending_gate=a.pending_gate,
        round_arg=a.round,
    )
    persist_transition(run_dir, status, prev_stage, a.to, ts, ev)
    if answer:
        answer.update(choice="stop", alternatives=["go"])
        decisionlib.log(run_dir, ts=ts, **answer)
    print(json.dumps(with_decision_notes({
        "stage": status["stage"],
        "round": max(1, _safe_int(status.get("round"), 1)),
        "lane": status.get("lane"),
        "pending_gate": status.get("pending_gate"),
        "ts": ts,
        "event": ev,
    }, run_dir, status), indent=2))
    return 0


def cmd_resync(a):
    run_dir = os.path.abspath(a.run)
    spath = os.path.join(run_dir, "status.json")
    if not os.path.exists(spath):
        print("missing status.json at " + spath, file=sys.stderr)
        return 1
    status = load_json(spath, {})
    ts = now_iso(a.now)
    prev_stage = status.get("stage") or "prepare"

    pr_in = as_dict(load_json(a.pr_json, {})) if a.pr_json else {}
    number = pr_in.get("number")
    url = pr_in.get("url")
    head_branch = pr_in.get("headRefName") or pr_in.get("head_branch")
    head_sha = pr_in.get("headRefOid") or pr_in.get("head_sha")
    base_name = pr_in.get("baseRefName") or pr_in.get("base")
    draft = pr_in["isDraft"] if "isDraft" in pr_in else pr_in.get("draft")
    raw_state = (pr_in.get("state") or "").upper()
    merged_at = pr_in.get("mergedAt") or pr_in.get("merged_at")
    mc = pr_in.get("mergeCommit")
    if isinstance(mc, dict):
        merged_sha = mc.get("oid") or mc.get("sha")
    elif isinstance(mc, str) and mc.strip():
        merged_sha = mc.strip()
    else:
        merged_sha = pr_in.get("merged_sha")

    matched_slice_updated = False
    if number is not None:
        slices_path = os.path.join(run_dir, "slices.json")
        if os.path.exists(slices_path):
            slices_doc = load_json(slices_path, None)
            for sl in extract_stack_items(slices_doc):
                try:
                    if sl.get("pr_number") is not None and int(sl["pr_number"]) == int(number):
                        if not head_branch and sl.get("branch"):
                            head_branch = sl["branch"]
                        if not head_sha and sl.get("head_sha"):
                            head_sha = sl["head_sha"]
                        if not base_name and sl.get("base_branch"):
                            base_name = sl["base_branch"]
                        if url:
                            sl["pr_url"] = url
                        if raw_state == "MERGED" or merged_sha:
                            sl["state"] = "merged"
                        elif raw_state == "OPEN" and sl.get("state") in (None, "pending"):
                            sl["state"] = "open"
                        if isinstance(draft, bool) and raw_state != "MERGED" and not merged_sha:
                            sl["draft"] = draft
                            if not draft and not sl.get("ready_at"):
                                sl["ready_at"] = pr_in.get("ready_at") or ts
                        matched_slice_updated = True
                        break
                except (TypeError, ValueError):
                    pass
            if matched_slice_updated and isinstance(slices_doc, (dict, list)):
                write_whole(slices_path, json.dumps(slices_doc, indent=2) + "\n")

    if not isinstance(status.get("branch"), dict):
        status["branch"] = {"name": branch_name_of(status), "pushed_sha": None}
    branch_obj = status["branch"]
    if head_branch:
        branch_obj["name"] = head_branch
    repo_path = a.repo or expand_path(as_dict(status.get("repo")).get("path"), run_dir)
    if head_sha:
        branch_obj["pushed_sha"] = head_sha
    elif is_git_checkout(repo_path):
        bname = branch_obj.get("name")
        resolved = ""
        if bname:
            code, sha = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "origin/" + bname)
            if code == 0 and sha:
                resolved = sha
            else:
                code2, sha2 = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "refs/heads/" + bname)
                if code2 == 0 and sha2:
                    resolved = sha2
        if not resolved:
            code, sha = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "HEAD")
            if code == 0 and sha:
                resolved = sha
        if resolved:
            branch_obj["pushed_sha"] = resolved

    if base_name:
        if not isinstance(status.get("repo"), dict):
            status["repo"] = {}
        status["repo"]["base"] = base_name

    pr_obj = status.setdefault("pr", {
        "number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None,
    })
    if number is not None:
        pr_obj["number"] = int(number)
    if url:
        pr_obj["url"] = url
    if draft is not None:
        pr_obj["draft"] = bool(draft)
    if pr_obj.get("number") is not None and not pr_obj.get("draft", True) and not pr_obj.get("ready_at"):
        pr_obj["ready_at"] = ts
    if merged_at:
        pr_obj["merged_at"] = merged_at
    if raw_state == "MERGED" or merged_sha:
        pr_obj["merged_sha"] = merged_sha or pr_obj.get("merged_sha") or branch_obj.get("pushed_sha") or "merged"

    nurse_obj = status.setdefault("nurse", {
        "done": False, "passes": 0, "last_head": None, "retries": {}, "blocked": None,
    })
    eff_head = head_sha or branch_obj.get("pushed_sha")
    if not nurse_obj.get("last_head") and eff_head:
        nurse_obj["last_head"] = eff_head

    if pr_obj.get("number") is not None:
        pr_md = os.path.join(run_dir, "pr.md")
        if not os.path.exists(pr_md):
            write_whole(pr_md, "# PR #%s\nurl: %s\ndraft: %s\n" % (
                pr_obj["number"], pr_obj.get("url") or "", str(bool(pr_obj.get("draft"))).lower(),
            ))

        eff_state = "MERGED" if (raw_state == "MERGED" or pr_obj.get("merged_sha")) else (raw_state or "OPEN")
        rem_slices_after = remaining_unmerged_slices_for_run(run_dir, status)
        hold_parked = (
            prev_stage in ("stopped", "escalated")
            or (prev_stage == "gated" and status.get("pending_gate") not in (None, "merge"))
        )
        if eff_state == "MERGED" and rem_slices_after and hold_parked:
            pr_obj["merge_requested_head"] = None
            pr_obj["merge_requested_at"] = None
            ev = "resync pr #%s (MERGED; slice advance held)" % (
                number if number is not None else "?",
            )
        elif eff_state == "MERGED" and rem_slices_after:
            next_sl = rem_slices_after[0]
            status["slice"] = next_sl.get("id")
            next_sha = next_sl.get("head_sha")
            if next_sl.get("branch"):
                branch_obj["name"] = next_sl["branch"]
                if not next_sha and is_git_checkout(repo_path):
                    rc_o, sha_o = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "origin/" + next_sl["branch"])
                    if rc_o == 0 and sha_o:
                        next_sha = sha_o
                    else:
                        rc_l, sha_l = git_cmd(repo_path, "rev-parse", "--verify", "--quiet", "refs/heads/" + next_sl["branch"])
                        if rc_l == 0 and sha_l:
                            next_sha = sha_l
                branch_obj["pushed_sha"] = next_sha
            if next_sl.get("base_branch"):
                status.setdefault("repo", {})["base"] = next_sl["base_branch"]
            prev_ready_at = pr_obj.get("ready_at")
            pr_obj.pop("merged_at", None)
            nurse_obj["done"] = False
            nurse_obj["last_head"] = next_sha
            nurse_obj.pop("ci_pending", None)
            status["sanity"] = {"verdict": None, "head": None, "body_hash": None, "checked_at": None}
            status["review"] = {"last_seen": None, "checked_at": None, "open_items": 0, "approvals": 0, "required_approvals": None}
            cfg = load_config(run_dir)
            default_draft = not bool(cfg.get("pr_ready"))
            if next_sl.get("pr_number") is not None:
                is_next_draft = bool(next_sl["draft"]) if isinstance(next_sl.get("draft"), bool) else default_draft
                next_ready_at = None if is_next_draft else (next_sl.get("ready_at") or prev_ready_at or ts)
                pr_obj.update({
                    "number": int(next_sl["pr_number"]),
                    "url": next_sl.get("pr_url"),
                    "draft": is_next_draft,
                    "ready_at": next_ready_at,
                    "merged_sha": None,
                    "merge_requested_head": None,
                    "merge_requested_at": None,
                })
                status["stage"] = "nurse"
            else:
                pr_obj.update({
                    "number": None,
                    "url": None,
                    "draft": True,
                    "ready_at": None,
                    "merged_sha": None,
                    "merge_requested_head": None,
                    "merge_requested_at": None,
                })
                status["stage"] = "pr"
            status["pending_gate"] = None
            ev = "resync pr #%s (MERGED; advanced to slice %s)" % (
                number if number is not None else "?", next_sl.get("id") or "?",
            )
        elif eff_state == "MERGED" and prev_stage in ("pr", "nurse", "gated", "escalated", "merge", "stopped"):
            pr_obj["merge_requested_head"] = None
            pr_obj["merge_requested_at"] = None
            cfg_resync = load_config(run_dir)
            status["stage"] = "learn" if is_sentinel_disabled(status, cfg_resync) else "sentinel"
            status["pending_gate"] = None
            ev = "resync pr #%s (%s)" % (pr_obj["number"], eff_state)
        elif eff_state == "OPEN" and (
            prev_stage in ("pr", "escalated")
            or (prev_stage == "gated" and status.get("pending_gate") in ("pr", "split"))
        ):
            status["stage"] = "nurse"
            status["pending_gate"] = None
            ev = "resync pr #%s (%s)" % (pr_obj["number"], eff_state)
        else:
            ev = "resync pr #%s (%s)" % (pr_obj["number"], eff_state)
    else:
        ev = "resync branch %s" % (branch_obj.get("pushed_sha") or "none")

    history = status.setdefault("history", [])
    if not history or history[-1].get("event") != ev:
        history.append({"ts": ts, "event": ev})

    write_whole(spath, json.dumps(status, indent=2) + "\n")
    append_line(os.path.join(run_dir, "run.log"), "%s %s %s" % (ts, status.get("stage") or prev_stage, ev))

    print(json.dumps({
        "stage": status.get("stage"),
        "previous_stage": prev_stage,
        "pending_gate": status.get("pending_gate"),
        "pr": pr_obj,
        "pushed_sha": branch_obj.get("pushed_sha"),
        "ts": ts,
        "event": ev,
    }, indent=2))
    return 0


def cmd_burst(a):
    run_dir = os.path.abspath(a.run)
    spath = os.path.join(run_dir, "status.json")
    if not os.path.exists(spath):
        print("missing status.json at " + spath, file=sys.stderr)
        return 1
    orig_status = load_json(spath, {})
    status = orig_status if a.apply else copy.deepcopy(orig_status)
    config = load_config(run_dir)
    ts = now_iso(a.now)
    key = str(status.get("key") or os.path.basename(run_dir))

    raw_burst = config.get("burst", True)
    burst_enabled = bool(raw_burst) if raw_burst is not None else True
    effective_burst = burst_enabled or bool(getattr(a, "force_burst", False))
    max_iters = int(a.max_steps) if effective_burst else 1

    steps = []
    stopped_on = "max_steps" if effective_burst else "burst_disabled"
    next_handler = None
    next_command = None

    if a.apply:
        for text in speclib.apply_instructions(run_dir, unapplied_instructions(status)):
            status.setdefault("history", []).append({"ts": ts, "event": "applied: " + text})
            write_whole(spath, json.dumps(status, indent=2) + "\n")

    for _ in range(max_iters):
        dec = decide_state(
            run_dir, status, config,
            repo_override=a.repo,
            approvals=getattr(a, "approvals", None),
            required_approvals=getattr(a, "required_approvals", None),
            now_str=a.now,
            no_fetch=getattr(a, "no_fetch", False),
        )
        act = dec["action"]

        if act in PURE_ACTIONS:
            prev_stage = status.get("stage") or "prepare"
            to_stage = dec["next_stage"]
            new_round = max(1, _safe_int(status.get("round"), 1))
            lane_arg = None
            ev = "%s: %s -> %s" % (act, prev_stage, to_stage)
            answer = human_answer(status) if act == "resume" and a.apply else None
            light_line = None

            if act == "next_round":
                new_round += 1
                if status.get("light") is True:
                    # Two rounds that were not clean, or past the light limits: full from here on.
                    line, light_changed = lightlib.decide(run_dir, status)
                    light_line = line if light_changed else None
                if dec.get("lane") == "verify":
                    lane_arg = "none"
                    ev = "next_round %d (verify): %s -> %s" % (new_round, prev_stage, to_stage)
                    if a.apply:
                        spec_src = os.path.join(run_dir, "spec.md")
                        if os.path.exists(spec_src):
                            write_whole(
                                os.path.join(run_dir, "history", "spec-round-%d.md" % new_round),
                                read_text(spec_src),
                            )
                else:
                    lane_arg = dec.get("lane") or "spec"
                    ev = "next_round %d (%s): %s -> %s" % (new_round, lane_arg, prev_stage, to_stage)
            elif act == "reroute_prepare":
                lane_arg = "spec"
                ev = "reroute_prepare: %s -> %s" % (prev_stage, to_stage)
            elif act == "advance":
                if prev_stage == "verify" and to_stage == "pr":
                    left = len(reportlib.leftovers(reportlib.at(run_dir, new_round))[0])
                    status.pop("open_problems", None)
                    if left:
                        status["open_problems"] = left
                if prev_stage in ("spec", "verify", "stopped", "gated", "escalated"):
                    lane_arg = "none"
                if (
                    as_dict(status.get("pr")).get("merged_sha")
                    and to_stage in ("nurse", "pr")
                    and remaining_unmerged_slices_for_run(run_dir, status)
                ):
                    repo_p = a.repo or expand_path(as_dict(status.get("repo")).get("path"), run_dir)
                    nxt_sl = _retarget_to_next_unmerged_slice(
                        run_dir, status, repo_path=repo_p, persist_slices=bool(a.apply),
                        config=config, now_ts=ts,
                    )
                    if nxt_sl is not None:
                        ev = "advanced to slice %s (%s -> %s)" % (
                            nxt_sl.get("id") or "?", prev_stage, to_stage,
                        )
            elif act == "resume":
                hslice_cur = round_history_slice(status.get("history") or [], new_round)
                pgate = status.get("pending_gate") or last_opened_gate(hslice_cur)
                if prev_stage == "gated" and "gate_instruction_cursor" in status:
                    pending_inst = unapplied_instructions_since(status, status.get("gate_instruction_cursor"))
                else:
                    pending_inst = unapplied_instructions(status)
                if prev_stage == "escalated":
                    lane_arg = "none"
                    if a.apply:
                        _rebase_costs_in_place(run_dir, status, new_round)
                for inst_txt in pending_inst:
                    if is_gate_control_instruction(inst_txt, pgate):
                        hist = status.setdefault("history", [])
                        hist.append({"ts": ts, "event": "applied: " + inst_txt})
                if (
                    as_dict(status.get("pr")).get("merged_sha")
                    and remaining_unmerged_slices_for_run(run_dir, status)
                ):
                    repo_p = a.repo or expand_path(as_dict(status.get("repo")).get("path"), run_dir)
                    _retarget_to_next_unmerged_slice(
                        run_dir, status, repo_path=repo_p, persist_slices=bool(a.apply),
                        config=config, now_ts=ts,
                    )
                if prev_stage == "gated" and pgate:
                    if pgate == "split" and any(is_split_decline_instruction(x) for x in pending_inst):
                        ev = "split declined"
                    else:
                        ev = "gate %s go" % pgate

            apply_transition_in_memory(
                status, to_stage, ts,
                event=ev,
                lane_arg=lane_arg,
                pending_gate=None,
                round_arg=new_round,
            )
            if a.apply:
                persist_transition(run_dir, status, prev_stage, to_stage, ts, ev)
                if light_line:
                    lightlib.record(run_dir, dict(status, stage=prev_stage), light_line)
                if answer:
                    decisionlib.log(run_dir, ts=ts, **answer)

            steps.append({
                "kind": "transition",
                "stage": prev_stage,
                "action": act,
                "next_stage": to_stage,
                "round": max(1, _safe_int(status.get("round"), 1)),
                "lane": status.get("lane"),
                "reason": dec["reason"],
            })
            continue

        if act in EXECUTABLE_ACTIONS:
            if (
                act == "resume_from_escalation"
                and a.apply
                and as_dict(status.get("pr")).get("merged_sha")
                and remaining_unmerged_slices_for_run(run_dir, status)
            ):
                repo_p = a.repo or expand_path(as_dict(status.get("repo")).get("path"), run_dir)
                nxt_esc = _retarget_to_next_unmerged_slice(
                    run_dir, status, repo_path=repo_p, persist_slices=True, config=config, now_ts=ts,
                )
                if nxt_esc is not None:
                    write_whole(spath, json.dumps(status, indent=2) + "\n")
            if a.apply and act == "escalate":
                record_escalation(run_dir, status, dec)
            elif a.apply and act == "resume_from_escalation":
                answer = human_answer(status)
                if answer:
                    decisionlib.log(run_dir, ts=ts, **answer)
            next_handler = ACTION_HANDLERS.get(act, act)
            next_command = format_next_command(act, key, status, dec)
            steps.append({
                "kind": "execute",
                "stage": dec["stage"],
                "action": act,
                "handler": next_handler,
                "next_command": next_command,
                "next_stage": dec["next_stage"],
                "round": max(1, _safe_int(status.get("round"), 1)),
                "lane": dec.get("lane"),
                "gate": dec.get("gate"),
                "rebase_target": dec.get("rebase_target"),
                "rollout": dec.get("rollout"),
                "reason": dec["reason"],
                "blockers": dec.get("blockers", []),
            })
            stopped_on = act
            break

        stopped_on = act
        break

    is_waiting = stopped_on in WAITING_ACTIONS
    if stopped_on == "burst_disabled" and next_handler is None:
        dec_after = decide_state(
            run_dir, status, config,
            repo_override=a.repo,
            approvals=getattr(a, "approvals", None),
            required_approvals=getattr(a, "required_approvals", None),
            now_str=a.now,
            no_fetch=getattr(a, "no_fetch", False),
        )
        act_after = dec_after["action"]
        if act_after in EXECUTABLE_ACTIONS:
            next_handler = ACTION_HANDLERS.get(act_after, act_after)
            next_command = format_next_command(act_after, key, status, dec_after)
            is_waiting = False
        else:
            is_waiting = act_after in WAITING_ACTIONS

    out = {
        "steps": steps,
        "final_stage": status.get("stage"),
        "round": max(1, _safe_int(status.get("round"), 1)),
        "stopped_on": stopped_on,
        "handler": next_handler,
        "next_command": next_command,
        "waiting": is_waiting,
        "burst_enabled": burst_enabled,
        "applied": bool(a.apply),
    }
    if a.apply:
        with_decision_notes(out, run_dir, status, next_handler)
    print(json.dumps(out, indent=2))
    return 0


def _rebase_costs_in_place(run_dir, status, cur_round):
    import contextlib
    import io
    spath = os.path.join(run_dir, "status.json")
    pre_len = len(load_json(spath, {}).get("history") or [])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        costslib.main(["rebase", "--run", run_dir, "--round", str(cur_round)])
    disk_st = load_json(spath, {})
    if isinstance(disk_st.get("costs"), dict):
        status["costs"] = disk_st["costs"]
    for h_new in (disk_st.get("history") or [])[pre_len:]:
        status.setdefault("history", []).append(h_new)


def cmd_go(a):
    """Pass the active gate, rebase and resume an escalated run, or reopen a stopped run."""
    run_dir = os.path.abspath(a.run)
    spath = os.path.join(run_dir, "status.json")
    if not os.path.exists(spath):
        print("missing status.json at " + spath, file=sys.stderr)
        return 1
    status = load_json(spath, {})
    ts = now_iso(a.now)
    stage = status.get("stage") or "prepare"
    cur_round = max(1, _safe_int(status.get("round"), 1))
    answer = human_answer(status)

    if stage == "gated":
        hslice = round_history_slice(status.get("history") or [], cur_round)
        pgate = status.get("pending_gate") or last_opened_gate(hslice) or "merge"
        target = guarded_stage_for_gate(status) if status.get("pending_gate") else GATE_STAGE.get(pgate, "prepare")
        if "gate_instruction_cursor" in status:
            pending_inst = unapplied_instructions_since(status, status.get("gate_instruction_cursor"))
        else:
            pending_inst = unapplied_instructions(status)
        for inst_txt in pending_inst:
            if is_gate_control_instruction(inst_txt, pgate):
                hist = status.setdefault("history", [])
                hist.append({"ts": ts, "event": "applied: " + inst_txt})
        if pgate == "split" and any(is_split_decline_instruction(x) for x in pending_inst):
            ev = "split declined"
        else:
            ev = "gate %s go" % pgate
        if as_dict(status.get("pr")).get("merged_sha") and remaining_unmerged_slices_for_run(run_dir, status):
            repo_p = expand_path(as_dict(status.get("repo")).get("path"), run_dir)
            nxt_g = _retarget_to_next_unmerged_slice(
                run_dir, status, repo_path=repo_p, persist_slices=True, now_ts=ts,
            )
            if nxt_g is not None:
                target = "nurse" if nxt_g.get("pr_number") is not None else "pr"
        prev_stage, ev_out = apply_transition_in_memory(
            status, target, ts, event=ev, pending_gate=None, round_arg=cur_round,
        )
        persist_transition(run_dir, status, prev_stage, target, ts, ev_out)
    elif stage == "escalated":
        _rebase_costs_in_place(run_dir, status, cur_round)
        if (
            as_dict(status.get("pr")).get("merged_sha")
            and remaining_unmerged_slices_for_run(run_dir, status)
        ):
            for inst_txt in unapplied_instructions(status):
                if is_gate_control_instruction(inst_txt, None):
                    status.setdefault("history", []).append({"ts": ts, "event": "applied: " + inst_txt})
            repo_p = expand_path(as_dict(status.get("repo")).get("path"), run_dir)
            nxt_e = _retarget_to_next_unmerged_slice(run_dir, status, repo_path=repo_p, persist_slices=True, now_ts=ts)
            esc_to = "nurse" if (nxt_e and nxt_e.get("pr_number") is not None) else "pr"
            ev = "escalated go -> %s (slice %s)" % (esc_to, nxt_e.get("id") or "?" if nxt_e else "?")
            prev_stage, ev_out = apply_transition_in_memory(
                status, esc_to, ts, event=ev, lane_arg="none", pending_gate=None, round_arg=cur_round,
            )
            persist_transition(run_dir, status, prev_stage, esc_to, ts, ev_out)
        else:
            new_round = cur_round + 1
            ev = "escalated go -> prepare round %d" % new_round
            prev_stage, ev_out = apply_transition_in_memory(
                status, "prepare", ts, event=ev, lane_arg="spec", pending_gate=None, round_arg=new_round,
            )
            persist_transition(run_dir, status, prev_stage, "prepare", ts, ev_out)
    elif stage == "stopped":
        reopen_to = _stopped_reopen_target(run_dir, status)
        if as_dict(status.get("pr")).get("merged_sha") and remaining_unmerged_slices_for_run(run_dir, status):
            repo_p = expand_path(as_dict(status.get("repo")).get("path"), run_dir)
            _retarget_to_next_unmerged_slice(
                run_dir, status, repo_path=repo_p, persist_slices=True, now_ts=ts,
            )
        ev = "reopen from stopped"
        prev_stage, ev_out = apply_transition_in_memory(
            status, reopen_to, ts, event=ev, pending_gate=None, round_arg=cur_round,
        )
        persist_transition(run_dir, status, prev_stage, reopen_to, ts, ev_out)
    else:
        ev_out = "go noop (stage %s)" % stage
    if answer:
        decisionlib.log(run_dir, ts=ts, **answer)

    print(json.dumps({
        "previous_stage": stage,
        "stage": status.get("stage"),
        "round": max(1, _safe_int(status.get("round"), 1)),
        "lane": status.get("lane"),
        "pending_gate": status.get("pending_gate"),
        "ts": ts,
        "event": ev_out,
    }, indent=2))
    return 0


def cmd_sentinel_update(a):
    """Atomically update per-environment rollout state in status.sentinel.stages[<ENV>]."""
    run_dir = os.path.abspath(a.run)
    spath = os.path.join(run_dir, "status.json")
    if not os.path.exists(spath):
        print("missing status.json at " + spath, file=sys.stderr)
        return 1
    status = load_json(spath, {})
    config = load_config(run_dir)
    ts = now_iso(a.now)
    ts_dt = parse_ts(ts)
    env_name = a.env.strip()
    if not env_name:
        print("--env must be non-empty", file=sys.stderr)
        return 1

    if a.checked or a.settled:
        sdir = os.path.join(run_dir, "sentinel")
        has_anomaly = os.path.isdir(sdir) and any(
            re.match(r"^anomaly-.*\.md$", f) for f in os.listdir(sdir)
        )
        if status.get("stage") == "incident" or has_anomaly:
            print("sentinel-update refused: run has an active sentinel anomaly or incident", file=sys.stderr)
            return 1

    if not isinstance(status.get("sentinel"), dict):
        status["sentinel"] = {"live_at": None, "window_end": None, "passes": 0}
    sentinel_obj = status["sentinel"]
    stages_obj = sentinel_obj.get("stages")
    if not isinstance(stages_obj, dict):
        stages_obj = {}
        sentinel_obj["stages"] = stages_obj

    entry = default_sentinel_stage_state()
    if isinstance(stages_obj.get(env_name), dict):
        entry.update(stages_obj[env_name])

    if a.live_at:
        entry["live_at"] = now_iso(a.live_at)
        if not sentinel_obj.get("live_at"):
            sentinel_obj["live_at"] = entry["live_at"]
    if a.version is not None:
        entry["version"] = a.version
    if a.checked:
        entry["last_checked_at"] = ts
        entry["passes"] = _safe_int(entry.get("passes"), 0) + 1
        entry["healthy"] = True
        sentinel_obj["passes"] = _safe_int(sentinel_obj.get("passes"), 0) + 1
        envs = normalize_sentinel_environments(status, config)
        ecfg = next((e for e in envs if e["name"] == env_name), {"name": env_name, "soak_minutes": 120.0})
        if is_env_settled(ecfg, entry, ts_dt):
            entry["soak_settled"] = True
            entry["soak_settled_at"] = entry.get("soak_settled_at") or ts
    if a.skipped:
        entry["soak_settled"] = True
        entry["soak_settled_at"] = entry.get("soak_settled_at") or ts
        entry["skipped"] = True
        entry["healthy"] = False
    elif a.settled:
        entry["soak_settled"] = True
        entry["soak_settled_at"] = entry.get("soak_settled_at") or ts
        if a.checked or entry.get("live_at"):
            entry["healthy"] = True

    stages_obj[env_name] = entry
    write_whole(spath, json.dumps(status, indent=2) + "\n")
    append_line(
        os.path.join(run_dir, "run.log"),
        "%s sentinel update env=%s live_at=%s checked=%s settled=%s" % (
            ts,
            env_name,
            entry.get("live_at") or "none",
            str(bool(a.checked)).lower(),
            str(bool(entry.get("soak_settled"))).lower(),
        ),
    )
    print(json.dumps({
        "env": env_name,
        "stage_state": entry,
        "ts": ts,
    }, indent=2))
    return 0


def cmd_mark_merge_requested(a):
    """Record per-head merge submission timestamp on status.pr for deduplication & stale retry."""
    run_dir = os.path.abspath(a.run)
    spath = os.path.join(run_dir, "status.json")
    if not os.path.exists(spath):
        print("missing status.json at " + spath, file=sys.stderr)
        return 1
    status = load_json(spath, {})
    ts = now_iso(a.now)
    head_val = (
        (a.head.strip() if a.head and a.head.strip() else None)
        or as_dict(status.get("nurse")).get("last_head")
        or as_dict(status.get("branch")).get("pushed_sha")
        or "head"
    )
    pr_obj = status.setdefault("pr", {
        "number": None, "url": None, "draft": False, "ready_at": None, "merged_sha": None,
    })
    pr_obj["merge_requested_head"] = head_val
    pr_obj["merge_requested_at"] = ts

    write_whole(spath, json.dumps(status, indent=2) + "\n")
    append_line(
        os.path.join(run_dir, "run.log"),
        "%s %s merge requested head=%s" % (ts, status.get("stage") or "merge", head_val),
    )
    print(json.dumps({
        "merge_requested_head": head_val,
        "merge_requested_at": ts,
        "ts": ts,
    }, indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("decide", help="compute deterministic next action from state")
    p.add_argument("--run", required=True)
    p.add_argument("--repo", help="override repository checkout path")
    p.add_argument("--approvals", type=int, help="current PR approvals count")
    p.add_argument("--required-approvals", type=int, help="required PR approvals count")
    p.add_argument("--no-fetch", action="store_true", help="skip git fetch origin before rebase check")
    p.add_argument("--now", help="override current UTC ISO timestamp")
    p.set_defaults(fn=cmd_decide)

    p = sub.add_parser("transition", help="atomically transition stage and append history/run.log")
    p.add_argument("--run", required=True)
    p.add_argument("--to", required=True, choices=STAGES)
    p.add_argument("--event", help="history and run.log event text")
    p.add_argument("--lane", help="lane value (spec, fix, verify, or none)")
    p.add_argument("--pending-gate", help="gate name when transitioning to gated")
    p.add_argument("--round", type=int, help="override round number")
    p.add_argument("--now", help="override current UTC ISO timestamp")
    p.set_defaults(fn=cmd_transition)

    p = sub.add_parser("go", help="pass pending gate, rebase+resume escalated run, or reopen stopped run")
    p.add_argument("--run", required=True)
    p.add_argument("--now", help="override current UTC ISO timestamp")
    p.set_defaults(fn=cmd_go)

    p = sub.add_parser("resync", help="adopt external PR state and reconcile pushed_sha")
    p.add_argument("--run", required=True)
    p.add_argument("--repo", help="override repository checkout path")
    p.add_argument("--pr-json", help="path to PR metadata JSON file")
    p.add_argument("--now", help="override current UTC ISO timestamp")
    p.set_defaults(fn=cmd_resync)

    p = sub.add_parser("burst", help="chain immediate pure transitions up to the next work or wait action")
    p.add_argument("--run", required=True)
    p.add_argument("--repo", help="override repository checkout path")
    p.add_argument("--approvals", type=int, help="current PR approvals count")
    p.add_argument("--required-approvals", type=int, help="required PR approvals count")
    p.add_argument("--no-fetch", action="store_true", help="skip git fetch origin before rebase check")
    p.add_argument("--apply", action="store_true", help="persist pure transitions to state files")
    p.add_argument("--force-burst", action="store_true", help="chain transitions even when config.burst is false")
    p.add_argument("--max-steps", type=int, default=10)
    p.add_argument("--now", help="override current UTC ISO timestamp")
    p.set_defaults(fn=cmd_burst)

    p = sub.add_parser("sentinel-update", help="atomically update per-environment sentinel stage state")
    p.add_argument("--run", required=True)
    p.add_argument("--env", required=True, help="rollout environment name")
    p.add_argument("--live-at", help="ISO timestamp when PR went live in this environment")
    p.add_argument("--version", help="deployed version identifier")
    p.add_argument("--checked", action="store_true", help="record a healthy sentinel check pass at --now")
    p.add_argument("--settled", action="store_true", help="mark soak_settled=true on this environment")
    p.add_argument("--skipped", action="store_true", help="mark environment skipped (settled without healthy=true)")
    p.add_argument("--now", help="override current UTC ISO timestamp")
    p.set_defaults(fn=cmd_sentinel_update)

    p = sub.add_parser("mark-merge-requested", help="record merge request head and timestamp for stale-retry tracking")
    p.add_argument("--run", required=True)
    p.add_argument("--head", help="commit SHA submitted to merge (default: nurse.last_head or branch.pushed_sha)")
    p.add_argument("--now", help="override current UTC ISO timestamp")
    p.set_defaults(fn=cmd_mark_merge_requested)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (OSError, ValueError) as e:
        print("clock.py: cannot evaluate the run: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
