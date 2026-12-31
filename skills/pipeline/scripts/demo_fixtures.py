"""Built-in multi-run demo fixtures for `dashboard.py --demo` and `--serve` Demo toggle.

Vendor-free capability names only (checked by `tests/lint.sh`).
"""
import json
import os


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def write_demo_home(home_dir):
    _w(os.path.join(home_dir, "config.json"), json.dumps({
        "profile": "discovered",
        "front_door": "/factory",
        "strict_security": True,
        "budget": {
            "max_cost_usd": 30.0,
            "max_agent_spawns": 60,
            "max_wall_minutes": 240,
            "max_rounds": 5,
        },
        "pending_questions": [
            {
                "key": "auto_merge",
                "ts": "2026-12-31T01:00:00Z",
                "question": "Allow unattended merge?",
                "options": ["no", "yes"],
                "default_taken": "no",
                "change": "/factory config auto_merge yes",
            },
        ],
    }, indent=2) + "\n")

    _w(os.path.join(home_dir, "profile.md"), (
        "# Profile: agent-factory\n"
        "generated: 2026-12-28T09:00:00Z\n"
        "harness: claude-code\n\n"
        "## Gaps\n"
        "- alerting: read-only token -> incident acks require human confirmation\n"
    ))

    _w(os.path.join(home_dir, "_heartbeat.json"), json.dumps({
        "last_tick": "2026-12-31T03:59:12Z",
        "loop": "started",
        "last_view": "2026-12-29T00:00:00Z",
        "seen_lessons": [],
    }, indent=2) + "\n")

    _w(os.path.join(home_dir, "_factory", "shift.json"), json.dumps({
        "started": "2026-12-31T01:30:00Z",
        "closed": None,
        "mode": "epic",
        "epic": "PLAT-100",
        "parallel": 4,
        "tickets": [
            {"key": "CORE-412", "state": "gated"},
            {"key": "AUTH-89", "state": "escalated"},
            {"key": "RENDER-204", "state": "running"},
            {"key": "API-77", "state": "running"},
            {"key": "EDGE-51", "state": "running"},
            {"key": "PERF-19", "state": "done"},
        ],
    }, indent=2) + "\n")

    _w(os.path.join(home_dir, "_epics", "PLAT-100", "status.json"), json.dumps({
        "key": "PLAT-100",
        "stage": "dispatching",
        "ticket": {"summary": "Zero-copy worker pipeline and staged rollout"},
    }, indent=2) + "\n")
    _w(os.path.join(home_dir, "_epics", "PLAT-100", "graph.json"), json.dumps({
        "epic": "PLAT-100",
        "nodes": [
            {"key": "PERF-19", "status": "done", "ready": False},
            {"key": "CORE-412", "status": "open", "ready": True},
            {"key": "AUTH-89", "status": "open", "ready": True},
            {"key": "RENDER-204", "status": "open", "ready": True},
            {"key": "EDGE-51", "status": "open", "ready": True},
            {"key": "PLAT-106", "status": "open", "ready": True},
            {"key": "PLAT-107", "status": "open", "ready": False},
        ],
    }, indent=2) + "\n")

    _w(os.path.join(home_dir, "_lessons", "INDEX.md"), (
        "# Lessons\n\n"
        "## Applied\n"
        "- 2026-12-30 wave_max_files: 12 -> 8 on C++ targets (4 runs)\n"
        "- 2026-12-31 nurse_flake_retry: 2 passes on GPU smoke step\n\n"
        "## PRs\n"
        "- 2026-12-30 agent-factory#27 (verifier: add symbol export check to attack catalogue)\n"
    ))

    # 1. CORE-412: Gated merge with 3 stacked PR slices
    core = os.path.join(home_dir, "CORE-412")
    _w(os.path.join(core, "status.json"), json.dumps({
        "key": "CORE-412",
        "mode": "code",
        "stage": "gated",
        "pending_gate": "merge",
        "round": 1,
        "rigor": "standard",
        "ticket": {"summary": "Split frame arena allocator into lock-free slabs", "size": "L"},
        "branch": {"name": "core-412-slab-arena"},
        "repo": {"base": "main"},
        "pr": {"number": 419, "draft": False, "ready_at": "2026-12-31T03:20:00Z"},
        "nurse": {"done": True, "passes": 3},
        "sanity": {"verdict": "MATCH"},
        "review": {"open_items": 0, "approvals": 2, "required_approvals": 1},
        "costs": {
            "spawns": 18, "wall_minutes": 42, "cost_usd": 8.40,
            "by_isolation": {"subagent": 15, "subsession": 3, "same-session": 0},
        },
        "history": [{"ts": "2026-12-31T03:42:00Z", "event": "PR #419 merge-ready; opened gate merge"}],
    }, indent=2) + "\n")
    _w(os.path.join(core, "refine.md"), "# Refined brief\n")
    _w(os.path.join(core, "spec.md"), (
        "## Claims\n"
        "### C1: Slab reuse frees zero pages during steady frame\n"
        "- type: perf\n- stakes: high\n- origin: ticket (AC-1)\n- status: pass-r1\n- bounds: <= 0 heap allocs after warmup\n\n"
        "### C2: Cross-thread slab handoff preserves alignment\n"
        "- type: functional\n- stakes: high\n- origin: ticket (AC-2)\n- status: pass-r1\n- bounds: 64-byte align\n\n"
        "### C3: Oversized blocks fall back to direct page map\n"
        "- type: negative\n- stakes: medium\n- origin: ticket (AC-3)\n- status: pass-r1\n- bounds: > 2 MiB\n"
    ))
    _w(os.path.join(core, "slices.json"), json.dumps({
        "slices": [
            {"id": "S1", "title": "Page header layout", "branch": "core-412-s1", "base_branch": "main",
             "pr_number": 418, "state": "merged", "reviewers": ["@runtime"], "files": ["src/slab_hdr.hpp"]},
            {"id": "S2", "title": "Lock-free freelist", "branch": "core-412-s2", "base_branch": "core-412-s1",
             "pr_number": 419, "state": "open", "reviewers": ["@perf"], "files": ["src/slab_pool.cpp"]},
            {"id": "S3", "title": "Arena telemetry wiring", "branch": "core-412-s3", "base_branch": "core-412-s2",
             "pr_number": 420, "state": "pending", "reviewers": ["@obs"], "files": ["src/arena_stats.cpp"]},
        ],
    }, indent=2) + "\n")
    _w(os.path.join(core, "verification", "round-1.md"), (
        "# Verification round 1\nverdict: CLEAN  isolation: subagent\n\n"
        "## Coverage\nclaims: 3  pass: 3  fail: 0  unverifiable: 0  attempts: 9  deferred: 0\n"
    ))
    _w(os.path.join(core, "costs.json"), json.dumps([
        {"stage": "prepare", "role": "cartographer", "isolation": "subagent", "started": "2026-12-31T02:38:00Z", "ended": "2026-12-31T02:41:00Z", "cost_usd": 0.45},
        {"stage": "spec", "role": "spec-writer", "isolation": "subagent", "started": "2026-12-31T02:41:00Z", "ended": "2026-12-31T02:47:00Z", "cost_usd": 0.95},
        {"stage": "spec", "role": "builder", "isolation": "subagent", "started": "2026-12-31T02:47:00Z", "ended": "2026-12-31T03:02:00Z", "cost_usd": 2.80},
        {"stage": "spec", "role": "qa", "isolation": "subagent", "started": "2026-12-31T03:02:00Z", "ended": "2026-12-31T03:11:00Z", "cost_usd": 1.35},
        {"stage": "spec", "role": "security", "isolation": "subagent", "started": "2026-12-31T03:02:00Z", "ended": "2026-12-31T03:10:00Z", "cost_usd": 1.15},
        {"stage": "verify", "role": "verifier:fuzzer", "isolation": "subagent", "started": "2026-12-31T03:11:00Z", "ended": "2026-12-31T03:20:00Z", "cost_usd": 0.90},
        {"stage": "verify", "role": "verifier:attacker", "isolation": "subagent", "started": "2026-12-31T03:11:00Z", "ended": "2026-12-31T03:19:00Z", "cost_usd": 0.80},
    ], indent=2) + "\n")
    _w(os.path.join(core, "run.log"), (
        "2026-12-31T02:38:00Z prepare start round=1\n"
        "2026-12-31T03:20:00Z checkpoint round=1 spawns=18/60 wall=42/240min round_wall=42/60min\n"
        "2026-12-31T03:20:05Z verify round 1 CLEAN fail=0 loop=0\n"
        "2026-12-31T03:20:10Z gated open_gate merge\n"
    ))

    # 2. AUTH-89: Escalated security run in Round 2 (lane: spec)
    auth = os.path.join(home_dir, "AUTH-89")
    _w(os.path.join(auth, "status.json"), json.dumps({
        "key": "AUTH-89",
        "mode": "code",
        "stage": "escalated",
        "round": 2,
        "lane": "spec",
        "rigor": "strict",
        "ticket": {"summary": "Enforce Ed25519 detached signatures on agent bundles", "size": "L"},
        "branch": {"name": "auth-89-ed25519"},
        "repo": {"base": "main"},
        "costs": {
            "spawns": 34, "wall_minutes": 96, "cost_usd": 19.85,
            "by_isolation": {"subagent": 28, "subsession": 6, "same-session": 0},
        },
        "history": [{"ts": "2026-12-31T03:50:00Z", "event": "escalated on C2 key rotation ambiguity"}],
    }, indent=2) + "\n")
    _w(os.path.join(auth, "escalation.md"), (
        "# Escalation — AUTH-89\n\n"
        "## Unblocking question\n"
        "- C2 fails during key rollover: should bundles signed by a revoked-but-cached key within the 5m grace window be rejected immediately or drained?\n"
    ))
    _w(os.path.join(auth, "spec.md"), (
        "## Claims\n"
        "### C1: Tampered bundle manifest fails signature verification\n"
        "- type: security\n- stakes: high\n- origin: ticket (AC-1)\n- status: pass-r1\n- bounds: 1-bit flip across payload\n\n"
        "### C2: Revoked signing key behavior during cache TTL\n"
        "- type: security\n- stakes: high\n- origin: ticket (AC-2)\n- status: fail-r2\n- bounds: 0..300s grace window\n"
    ))
    _w(os.path.join(auth, "verification", "ledger.json"), json.dumps({
        "fp-revoked-ttl": {"claim": "C2", "rounds": [1, 2], "status": "open"},
    }, indent=2) + "\n")
    _w(os.path.join(auth, "verification", "round-1.md"), (
        "# Verification round 1\nverdict: FINDINGS  isolation: subagent\n\n"
        "## Coverage\nclaims: 2  pass: 0  fail: 2  unverifiable: 0  attempts: 14  deferred: 0\n"
    ))
    _w(os.path.join(auth, "verification", "round-2.md"), (
        "# Verification round 2\nverdict: FINDINGS  isolation: subagent\n\n"
        "## Findings\n"
        "### F-2-1 fingerprint: fp-revoked-ttl personas: attacker, fuzzer\n"
        "- claim: C2\n- severity: high\n- stakes: high\n- category: auth-policy\n- triage: loop\n"
        "- observed: cached verifier accepted revoked key 140s after revocation push\n\n"
        "## Coverage\nclaims: 2  pass: 1  fail: 1  unverifiable: 0  attempts: 11  deferred: 0\n"
    ))
    _w(os.path.join(auth, "costs.json"), json.dumps([
        {"stage": "prepare", "role": "cartographer", "isolation": "subagent", "started": "2026-12-31T02:10:00Z", "ended": "2026-12-31T02:16:00Z", "cost_usd": 0.85},
        {"stage": "spec", "role": "spec-writer", "isolation": "subagent", "started": "2026-12-31T02:16:00Z", "ended": "2026-12-31T02:26:00Z", "cost_usd": 1.65},
        {"stage": "spec", "role": "builder", "isolation": "subagent", "started": "2026-12-31T02:26:00Z", "ended": "2026-12-31T02:48:00Z", "cost_usd": 4.20},
        {"stage": "spec", "role": "security", "isolation": "subagent", "started": "2026-12-31T02:48:00Z", "ended": "2026-12-31T03:02:00Z", "cost_usd": 2.90},
        {"stage": "verify", "role": "verifier:attacker", "isolation": "subagent", "started": "2026-12-31T03:02:00Z", "ended": "2026-12-31T03:16:00Z", "cost_usd": 2.65},
        {"stage": "verify", "role": "verifier:fuzzer", "isolation": "subagent", "started": "2026-12-31T03:02:00Z", "ended": "2026-12-31T03:15:00Z", "cost_usd": 2.30},
        {"stage": "spec", "role": "builder", "isolation": "subagent", "started": "2026-12-31T03:18:00Z", "ended": "2026-12-31T03:36:00Z", "cost_usd": 3.10},
        {"stage": "verify", "role": "verifier:retest", "isolation": "subagent", "started": "2026-12-31T03:36:00Z", "ended": "2026-12-31T03:49:00Z", "cost_usd": 2.20},
    ], indent=2) + "\n")
    _w(os.path.join(auth, "run.log"), (
        "2026-12-31T02:10:00Z prepare start round=1\n"
        "2026-12-31T03:16:00Z checkpoint round=1 spawns=20/60 wall=58/240min round_wall=58/60min\n"
        "2026-12-31T03:16:05Z verify round 1 FINDINGS fail=2 loop=2 lane=spec\n"
        "2026-12-31T03:49:00Z checkpoint round=2 spawns=34/60 wall=96/240min round_wall=38/60min\n"
        "2026-12-31T03:49:05Z verify round 2 FINDINGS fail=1 loop=1 lane=spec\n"
        "2026-12-31T03:50:00Z escalated C2 key rollover policy\n"
    ))

    # 3. RENDER-204: Active 5-package wave DAG in Round 2 (lane: fix, rebased budget)
    render = os.path.join(home_dir, "RENDER-204")
    _w(os.path.join(render, "status.json"), json.dumps({
        "key": "RENDER-204",
        "mode": "code",
        "stage": "spec",
        "round": 2,
        "lane": "fix",
        "rigor": "standard",
        "ticket": {"summary": "Subpixel glyph atlas eviction and multi-DPI cache", "size": "L"},
        "branch": {"name": "render-204-glyph-evict"},
        "repo": {"base": "main"},
        "lock": {"owner": "worker-2:41802", "since": "2026-12-31T03:40:00Z"},
        "costs": {
            "spawns": 29, "wall_minutes": 68, "cost_usd": 16.40,
            "baseline_spawns": 12, "baseline_wall_minutes": 28, "baseline_cost_usd": 6.90, "baseline_rounds": 1,
            "by_isolation": {"subagent": 22, "subsession": 5, "same-session": 2},
        },
        "history": [{"ts": "2026-12-31T03:54:00Z", "event": "wave P3 running; P4 ready"}],
    }, indent=2) + "\n")
    _w(os.path.join(render, "spec.md"), (
        "## Claims\n"
        "### C1: Atlas eviction preserves pinned glyphs\n"
        "- type: functional\n- stakes: high\n- origin: ticket (AC-1)\n- status: pass-r1\n\n"
        "### C2: DPI scale switch rebuilds shelf index without frame drop\n"
        "- type: perf\n- stakes: medium\n- origin: ticket (AC-2)\n- status: open\n\n"
        "### C3: Shelf packer rejects zero-area glyph quads\n"
        "- type: negative\n- stakes: medium\n- origin: assumed (A-1)\n- status: pass-r1\n"
    ))
    _w(os.path.join(render, "waves.json"), json.dumps({
        "packages": [
            {"id": "P1", "title": "LRU shelf index", "parallel_group": 0, "depends_on": [], "status": "done", "files": ["src/atlas_lru.cpp"], "claims": ["C1"]},
            {"id": "P2", "title": "DPI bucket table", "parallel_group": 0, "depends_on": [], "status": "done", "files": ["src/dpi_bucket.cpp"], "claims": ["C2"]},
            {"id": "P3", "title": "Upload staging ring", "parallel_group": 1, "depends_on": ["P1", "P2"], "status": "running", "files": ["src/upload_ring.cpp"], "claims": ["C1", "C2"]},
            {"id": "P4", "title": "Quad packer guard", "parallel_group": 1, "depends_on": ["P1"], "status": "pending", "files": ["src/quad_pack.cpp"], "claims": ["C3"]},
            {"id": "P5", "title": "Swapchain DPI hook", "parallel_group": 2, "depends_on": ["P3", "P4"], "status": "pending", "files": ["src/dpi_hook.cpp"], "claims": ["C2"]},
        ],
    }, indent=2) + "\n")
    _w(os.path.join(render, "verification", "round-1.md"), (
        "# Verification round 1\nverdict: FINDINGS  isolation: subagent\n\n"
        "## Coverage\nclaims: 3  pass: 2  fail: 1  unverifiable: 0  attempts: 12  deferred: 0\n"
    ))
    _w(os.path.join(render, "costs.json"), json.dumps([
        {"stage": "prepare", "role": "cartographer", "isolation": "subagent", "started": "2026-12-31T02:46:00Z", "ended": "2026-12-31T02:51:00Z", "cost_usd": 0.90},
        {"stage": "spec", "role": "builder:P1", "isolation": "subagent", "started": "2026-12-31T02:51:00Z", "ended": "2026-12-31T03:09:00Z", "cost_usd": 3.40},
        {"stage": "spec", "role": "builder:P2", "isolation": "subagent", "started": "2026-12-31T02:51:00Z", "ended": "2026-12-31T03:08:00Z", "cost_usd": 3.10},
        {"stage": "verify", "role": "verifier:fuzzer", "isolation": "subagent", "started": "2026-12-31T03:09:00Z", "ended": "2026-12-31T03:22:00Z", "cost_usd": 2.40},
        {"stage": "verify", "role": "verifier:stranger", "isolation": "subagent", "started": "2026-12-31T03:09:00Z", "ended": "2026-12-31T03:21:00Z", "cost_usd": 2.10},
        {"stage": "spec", "role": "builder:P3", "isolation": "subsession", "started": "2026-12-31T03:25:00Z", "ended": "2026-12-31T03:54:00Z", "cost_usd": 4.50},
    ], indent=2) + "\n")
    _w(os.path.join(render, "run.log"), (
        "2026-12-31T02:46:00Z prepare start round=1\n"
        "2026-12-31T03:22:00Z checkpoint round=1 spawns=12/60 wall=36/240min round_wall=36/60min\n"
        "2026-12-31T03:22:05Z verify round 1 FINDINGS fail=1 loop=1 lane=fix\n"
        "2026-12-31T03:54:00Z stopped snapshot\n"
    ))

    # 4. API-77: Waiting on PR review in nurse stage
    api = os.path.join(home_dir, "API-77")
    _w(os.path.join(api, "status.json"), json.dumps({
        "key": "API-77",
        "mode": "code",
        "stage": "nurse",
        "round": 1,
        "rigor": "lean",
        "ticket": {"summary": "Add cursor pagination to artifact listing endpoint", "size": "S"},
        "branch": {"name": "api-77-cursor-page"},
        "repo": {"base": "main"},
        "pr": {"number": 424, "draft": False, "ready_at": "2026-12-31T03:10:00Z"},
        "nurse": {"done": True, "passes": 2},
        "sanity": {"verdict": "MATCH"},
        "review": {"open_items": 1, "approvals": 0, "required_approvals": 1},
        "costs": {
            "spawns": 7, "wall_minutes": 16, "cost_usd": 3.20,
            "by_isolation": {"subagent": 7, "subsession": 0, "same-session": 0},
        },
        "history": [{"ts": "2026-12-31T03:35:00Z", "event": "answered reviewer thread on page limit"}],
    }, indent=2) + "\n")

    # 5. EDGE-51: Multi-env sentinel rollout + pain points
    edge = os.path.join(home_dir, "EDGE-51")
    _w(os.path.join(edge, "status.json"), json.dumps({
        "key": "EDGE-51",
        "mode": "code",
        "stage": "sentinel",
        "round": 1,
        "rigor": "standard",
        "ticket": {"summary": "Stream gzip chunks without intermediate buffer copy", "size": "M"},
        "branch": {"name": "edge-51-gzip-stream"},
        "repo": {"base": "main"},
        "pr": {"number": 412, "draft": False, "merged_sha": "9f81c2e"},
        "nurse": {"done": True, "passes": 2},
        "sanity": {"verdict": "MATCH"},
        "review": {"open_items": 0, "approvals": 2, "required_approvals": 1},
        "sentinel": {
            "passes": 3,
            "environments": [
                {"name": "dev", "soak_minutes": 30},
                {"name": "staging", "soak_minutes": 60},
                {"name": "prod", "soak_minutes": 120},
            ],
            "stages": {
                "dev": {"live_at": "2026-12-31T02:00:00Z", "soak_settled": True, "healthy": True, "version": "2026.12.31-9f81c2e", "passes": 2},
                "staging": {"live_at": "2026-12-31T03:18:00Z", "healthy": True, "version": "2026.12.31-9f81c2e", "passes": 1},
            },
        },
        "costs": {
            "spawns": 11, "wall_minutes": 29, "cost_usd": 5.10,
            "by_isolation": {"subagent": 10, "subsession": 1, "same-session": 0},
        },
        "history": [{"ts": "2026-12-31T03:48:00Z", "event": "sentinel staging soak healthy (18m left)"}],
    }, indent=2) + "\n")
    _w(os.path.join(edge, "pain_points.json"), json.dumps({
        "should_run_retrospector": True,
        "reason": "recurring timeout in staging smoke probe",
        "strong_signals": [{"fp": "fp-stage-warmup"}],
        "soft_signals": [{"fp": "fp-gzip-flush"}],
        "recurring_fingerprints": [{"fp": "fp-stage-warmup"}],
        "summaries": [
            {
                "fingerprint": "fp-stage-warmup",
                "category": "deploy",
                "signature": "cold pod healthcheck exceeded 5s on first request",
                "strong": True,
                "count": 3,
                "runs": ["EDGE-51", "API-62", "EDGE-44"],
            },
        ],
    }, indent=2) + "\n")

    # 6. PERF-19: Settled done run
    perf = os.path.join(home_dir, "PERF-19")
    _w(os.path.join(perf, "status.json"), json.dumps({
        "key": "PERF-19",
        "mode": "code",
        "stage": "done",
        "round": 1,
        "rigor": "lean",
        "ticket": {"summary": "Precompute FNV-1a header key hashes at compile time", "size": "S"},
        "branch": {"name": "perf-19-constexpr-fnv"},
        "repo": {"base": "main"},
        "pr": {"number": 405, "draft": False, "merged_sha": "3a77b10"},
        "nurse": {"done": True, "passes": 1},
        "sanity": {"verdict": "MATCH"},
        "review": {"open_items": 0, "approvals": 1, "required_approvals": 1},
        "sentinel": {"passes": 2},
        "costs": {
            "spawns": 6, "wall_minutes": 14, "cost_usd": 1.90,
            "by_isolation": {"subagent": 6, "subsession": 0, "same-session": 0},
        },
        "history": [{"ts": "2026-12-31T02:10:00Z", "event": "transition learn -> done"}],
    }, indent=2) + "\n")
    _w(os.path.join(perf, "verification", "soak.json"), json.dumps({
        "wait_minutes": 60, "started_at": "2026-12-31T01:00:00Z", "settled": True,
    }, indent=2) + "\n")
