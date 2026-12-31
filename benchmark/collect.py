#!/usr/bin/env python3
"""collect.py <work dir> [--out DIR --ref label=sha ... --ticket TEXT]

One JSON summary per label (before, after) from what each run left behind,
printed to stdout. With --out, also writes the shareable result files to DIR:
summary.json, rounds.json, spawns.json and details.json. They carry no session
transcript and no local paths.

Speed: wall time (run.time, written by run.sh), API time (run.json), minutes by stage (run.log).
The session's own duration and turn count restart when it wakes for a background agent, so
wall time never comes from run.json, and `turns` can be too low.
Claims: live claims by type, rounds, verdicts and coverage per round (spec.md, verification/).
Cost: dollars and tokens by model (run.json), agent spawns by role (costs.json).
"""
import collections
import datetime
import json
import os
import re
import sys


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def rows(path):
    text = read(path).strip()
    if not text:
        return []
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else [data]
    except ValueError:
        return [json.loads(l) for l in text.splitlines() if l.strip().startswith("{")]


def ts(s):
    return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")


def run_dir(home):
    for name in sorted(os.listdir(home)):
        p = os.path.join(home, name)
        if os.path.isdir(p) and not name.startswith("_") and os.path.exists(os.path.join(p, "status.json")):
            return p
    return None


def session(path):
    d = load_json(path, {}) or {}
    timer = re.search(r"seconds=(\d+)", read(re.sub(r"\.json$", ".time", path)))
    wall_s = int(timer.group(1)) if timer else (d.get("duration_ms") or 0) / 1000
    usage = {m: {"cost": u.get("costUSD", 0), "in": u.get("inputTokens", 0), "out": u.get("outputTokens", 0),
                 "cache_read": u.get("cacheReadInputTokens", 0), "cache_write": u.get("cacheCreationInputTokens", 0)}
             for m, u in (d.get("modelUsage") or {}).items()}
    return {"cost_usd": d.get("total_cost_usd"), "wall_min": round(wall_s / 60, 1),
            "api_min": round((d.get("duration_api_ms") or 0) / 60000, 1), "turns": d.get("num_turns"),
            "is_error": d.get("is_error"), "subtype": d.get("subtype"), "models": usage,
            "result": (d.get("result") or "")[-1500:]}


def stages(log):
    """Minutes from each '<iso> <stage> start' line to the next stage line."""
    marks = []
    for l in log.splitlines():
        m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (\w[\w-]*) (start|resume|started)\b", l)
        if m:
            marks.append((ts(m.group(1)), m.group(2)))
    last = None
    for l in log.splitlines():
        m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) ", l)
        if m:
            last = ts(m.group(1))
    out = collections.OrderedDict()
    for i, (t, s) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else last
        out[s] = round(out.get(s, 0) + (end - t).total_seconds() / 60, 1)
    return out


def claims(spec):
    found, cur = [], None
    for l in spec.splitlines():
        m = re.match(r"^### (C\d+):", l)
        if m:
            cur = {"id": m.group(1), "type": "", "live": True}
            found.append(cur)
        elif cur and l.startswith("- type:"):
            cur["type"] = l.split(":", 1)[1].strip()
        elif cur and l.startswith("- status: removed"):
            cur["live"] = False
    return [c for c in found if c["live"]]


def rounds(v):
    out = []
    names = [n for n in (os.listdir(v) if os.path.isdir(v) else []) if re.match(r"^round-\d+\.md$", n)]
    for n in sorted(names, key=lambda n: int(re.findall(r"\d+", n)[0])):
        t = read(os.path.join(v, n))
        verdict = re.search(r"^verdict: (\w+)", t, re.M)
        cov = re.search(r"claims: (\d+)\s+pass: (\d+)\s+fail: (\d+)\s+unverifiable: (\d+)\s+attempts: (\d+)\s+deferred: (\d+)", t)
        personas = re.search(r"^personas: (.*)$", t, re.M)
        scope = re.search(r"^scope: (\w+)", t, re.M)
        out.append({"round": int(re.findall(r"\d+", n)[0]), "verdict": verdict.group(1) if verdict else None,
                    "scope": scope.group(1) if scope else "full",
                    "personas": personas.group(1) if personas else "",
                    "coverage": dict(zip(["claims", "pass", "fail", "unverifiable", "attempts", "deferred"],
                                         map(int, cov.groups()))) if cov else None,
                    "findings": len(re.findall(r"^### F-\d+-\d+ ", t, re.M))})
    return out


def summary(bench, label):
    w = os.path.join(bench, label)
    home = os.path.join(w, "home")
    rd = run_dir(home) if os.path.isdir(home) else None
    out = {"label": label, "bootstrap": session(os.path.join(w, "bootstrap.json")),
           "run": session(os.path.join(w, "run.json")), "run_dir": rd}
    if not rd:
        return out
    st = load_json(os.path.join(rd, "status.json"), {})
    cs = rows(os.path.join(rd, "costs.json"))
    out.update({
        "key": st.get("key"), "stage": st.get("stage"), "round": st.get("round"), "light": st.get("light"),
        "size": (st.get("ticket") or {}).get("size"),
        "history": [h.get("event") for h in st.get("history", []) if isinstance(h, dict)],
        "claims": collections.Counter(c["type"] for c in claims(read(os.path.join(rd, "spec.md")))),
        "rounds": rounds(os.path.join(rd, "verification")),
        "spawns": len(cs), "spawns_by_role": collections.Counter(r.get("role", "?") for r in cs),
        "spawns_by_stage": collections.Counter(r.get("stage", "?") for r in cs),
        "stage_minutes": stages(read(os.path.join(rd, "run.log"))),
        "status_costs": st.get("costs"),
    })
    return out


def slim(full, refs, ticket):
    summary, rnds, spawns, details = [], [], [], {"ticket": ticket, "versions": {}}
    for label, x in full.items():
        r = x["run"]
        models = r.get("models") or {}
        rs = x.get("rounds") or []
        summary.append({
            "version": label, "ref": refs.get(label), "cost_usd": round(r["cost_usd"] or 0, 2),
            "wall_min": r["wall_min"], "api_min": r["api_min"], "turns": r["turns"],
            "spawns": x.get("spawns"), "claims": sum((x.get("claims") or {}).values()),
            "rounds": len(rs),
            "attempts": sum((z["coverage"] or {}).get("attempts", 0) for z in rs),
            "findings": sum(z["findings"] for z in rs),
            "output_tokens_k": round(sum(m["out"] for m in models.values()) / 1000, 1),
            "cache_read_tokens_m": round(sum(m["cache_read"] for m in models.values()) / 1e6, 2),
            "size": x.get("size"), "light": x.get("light"),
            "final_verdict": rs[-1]["verdict"] if rs else None,
        })
        for z in rs:
            cov = z["coverage"] or {}
            rnds.append({"key": "%s-%d" % (label, z["round"]), "version": label, "round": z["round"],
                         "verdict": z["verdict"], "scope": z["scope"], "claims": cov.get("claims"),
                         "fail": cov.get("fail"), "attempts": cov.get("attempts"),
                         "deferred": cov.get("deferred"), "findings": z["findings"],
                         "personas": z["personas"]})
        for role, n in (x.get("spawns_by_role") or {}).items():
            spawns.append({"key": "%s-%s" % (label, role), "version": label, "role": role, "spawns": n})
        b = x["bootstrap"]
        details["versions"][label] = {
            "ref": refs.get(label), "stage": x.get("stage"), "history": x.get("history"),
            "claims_by_type": x.get("claims"), "spawns_by_stage": x.get("spawns_by_stage"),
            "models": models, "session_ok": not r.get("is_error"),
            "bootstrap": {"cost_usd": round(b["cost_usd"] or 0, 2), "wall_min": b["wall_min"]},
        }
    return {"summary": summary, "rounds": rnds, "spawns": spawns, "details": details}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--out")
    ap.add_argument("--ref", action="append", default=[], help="label=sha")
    ap.add_argument("--ticket", default="")
    a = ap.parse_args()
    full = json.loads(json.dumps({l: summary(a.work, l) for l in ("before", "after")}, default=str))
    print(json.dumps(full, indent=1))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        refs = dict(r.split("=", 1) for r in a.ref)
        for name, data in slim(full, refs, a.ticket).items():
            with open(os.path.join(a.out, name + ".json"), "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=1)
                fh.write("\n")
