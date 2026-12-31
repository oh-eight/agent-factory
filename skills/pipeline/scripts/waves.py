#!/usr/bin/env python3
"""Deterministic in-run wave DAG normaliser, scheduler, consolidator, and worktree cleaner.

Subcommands:
  normalise (alias: normalize)  Validate, wire parallel_group -> depends_on, and write waves.json
  next                          Compute ready wave batch and status summary
  mark                          Update status/branch/handle/pr of one package in waves.json
  seed-wave (alias: seed)       Seed a wave package branch (and optional worktree) from settled deps
  consolidate                   Topologically consolidate done wave branches onto target branch
  filter-findings               Drop sibling-package-only and pre-PR procedural false-positive findings
  cleanup-worktrees             Enforce worktree thrift across wave and scratch worktrees
"""
import argparse
import glob
import heapq
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import decisions as decisionlib  # noqa: E402
import spec as speclib  # noqa: E402

VALID_STATUSES = ("pending", "running", "done", "skipped", "failed")

READ_ONLY_ROLES = (
    "cartographer",
    "decomposer",
    "spec-writer",
    "intent-verifier",
    "spec-critic",
    "security",
    "retrospector",
)

POST_BUILD_STAGES = ("pr", "nurse", "merge", "sentinel", "learn", "done", "stopped")

# Files that only describe how two parts talk; waiting for one of these is waiting for a contract.
INTERFACE_FILE_RE = re.compile(
    r"(?:\.d\.ts|\.(?:md|rst|txt|json|ya?ml|proto|graphqls?|gql|avsc|thrift|wsdl|xsd|raml))$|(?:^|/)(?:openapi|swagger)[^/]*$", re.I)

TEST_DIR_NAMES = frozenset(("test", "tests", "__tests__", "spec", "specs"))


def write_whole(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def find_factory_home(run_dir):
    parent = os.path.dirname(os.path.abspath(run_dir))
    if os.path.basename(parent) in ("_epics", "_drafts"):
        return os.path.dirname(parent)
    return parent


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


def dedup_preserve(items):
    seen = set()
    out = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def normalise_rel_path(raw):
    """Return normalised relative POSIX path, or None if invalid/traversal."""
    if not isinstance(raw, str):
        return None
    if "\x00" in raw or "\n" in raw or "\r" in raw:
        return None
    s = raw.strip()
    if not s or s.startswith(("/", "\\", "~", "$")):
        return None
    if re.match(r"^[A-Za-z]:", s):
        return None
    slash = s.replace("\\", "/")
    parts = slash.split("/")
    if any(part == ".." for part in parts):
        return None
    norm = posixpath.normpath(slash)
    if norm in ("", ".", "..") or norm.startswith(("../", "/")):
        return None
    return norm


def is_test_file(rel_path):
    """Classify test files using standard directory and filename conventions."""
    parts = rel_path.split("/")
    dir_parts = [p.lower() for p in parts[:-1]]
    if any(d in TEST_DIR_NAMES for d in dir_parts):
        return True
    base = parts[-1]
    low = base.lower()
    if low.startswith(("test_", "test-")):
        return True
    if re.search(r"(?:_test|_tests|-test|-tests|_spec|-spec)\.[^.]+$", low):
        return True
    if re.search(r"\.(?:test|spec)\.[^.]+$", low):
        return True
    if re.match(r"^(?:Test[A-Z].*|.+Tests?)\.(?:java|kt|scala|cs|groovy)$", base):
        return True
    return False


def extract_stems(rel_path, is_test=False):
    """Extract lowercase base stem(s) so `tests/test_parser.py` matches `src/parser.py`."""
    base = posixpath.basename(rel_path)
    root, _ = posixpath.splitext(base)
    if not root:
        return set()
    if not is_test:
        return {root.lower()}

    stems = set()
    cur = root
    while True:
        nxt = re.sub(r"\.(?:test|spec)$", "", cur, flags=re.I)
        if nxt == cur:
            break
        cur = nxt
    candidates = [cur]
    stripped = re.sub(r"^(?:test_|test-)", "", cur, flags=re.I)
    stripped = re.sub(r"(?:_tests?|-tests?|_specs?|-specs?)$", "", stripped, flags=re.I)
    candidates.append(stripped)
    if re.match(r"^.+Tests?$", cur) and len(cur) > 4:
        candidates.append(re.sub(r"Tests?$", "", cur))
    if re.match(r"^Test[A-Z].+", cur) and len(cur) > 4:
        candidates.append(cur[4:])
    for cand in candidates:
        c = cand.strip("_-.").lower()
        if c:
            stems.add(c)
    return stems


def resolve_max_files(max_files_arg, in_max, out_path):
    if max_files_arg is not None:
        return int(max_files_arg)
    if in_max is not None and not isinstance(in_max, bool):
        return int(in_max)
    if out_path:
        run_dir = os.path.dirname(os.path.abspath(out_path))
        fhome = find_factory_home(run_dir)
        cfg = load_json(os.path.join(fhome, "config.json"), {})
        if isinstance(cfg, dict):
            cfg_max = cfg.get("max_files_per_package")
            if cfg_max is not None and not isinstance(cfg_max, bool):
                return int(cfg_max)
    return 15


def find_cycle(pkgs):
    """Return first dependency cycle as a list `[P1, P2, P1]`, or None."""
    deps_map = {p["id"]: list(p["depends_on"]) for p in pkgs}
    order = [p["id"] for p in pkgs]
    color = {pid: 0 for pid in order}
    stack = []

    def dfs(u):
        color[u] = 1
        stack.append(u)
        for v in deps_map.get(u, ()):
            if v not in color:
                continue
            if color[v] == 1:
                idx = stack.index(v)
                return stack[idx:] + [v]
            if color[v] == 0:
                cyc = dfs(v)
                if cyc is not None:
                    return cyc
        stack.pop()
        color[u] = 2
        return None

    for pid in order:
        if color[pid] == 0:
            cyc = dfs(pid)
            if cyc is not None:
                return cyc
    return None


def wait_problem(pkg, by_id):
    """Why a package that waits for others should not, or has not said why; None when it has a real reason.

    A real reason names a file of an earlier package whose code this one runs, imports or edits.
    """
    reason = pkg.get("waits_for") or ""
    earlier, queue = set(), list(pkg["depends_on"])
    while queue:
        dep = queue.pop()
        if dep in by_id and dep not in earlier:
            earlier.add(dep)
            queue += by_id[dep]["depends_on"]
    named = [f for d in sorted(earlier) for f in by_id[d]["files"] if f in reason]
    waits = ",".join(d for d in pkg["depends_on"])
    if re.match(r"^\s*interface\b", reason, re.I) or (named and all(INTERFACE_FILE_RE.search(f) for f in named)):
        return ("INTERFACE_ONLY %s waits for %s only to learn an interface: write it as a contract, name the contract "
                "in both packages and put them in one parallel_group" % (pkg["id"], waits))
    if not named:
        return ("WAIT_REASON %s waits for %s: waits_for names no file of theirs whose code it runs, imports or edits"
                % (pkg["id"], waits))
    return None


def contract_problems(pkgs, run_dir):
    """A contract is a file in the run directory that two or more packages of one parallel_group build against."""
    out, users = [], {}
    for p in pkgs:
        for c in p.get("contracts") or ():
            users.setdefault(c, []).append(p)
    for c, by in sorted(users.items()):
        path = os.path.join(run_dir, c)
        if not os.path.isfile(path) or not speclib.read(path).strip():
            out.append("MISSING_CONTRACT %s: not in the run directory, or empty" % c)
        if len(by) < 2 or len({p["parallel_group"] for p in by}) > 1:
            out.append("LONE_CONTRACT %s: named by %s; it needs two packages of one parallel_group"
                       % (c, ",".join(p["id"] for p in by)))
    return out


def tiny_packages(pkgs):
    """Packages too small to be worth a builder of their own, as warnings."""
    live = [p for p in pkgs if p["status"] != "skipped"]
    if len(live) < 2:
        return []
    return ["TINY_PACKAGE %s: %d source file%s and %d claim%s; a builder of its own costs more than it saves" % (
        p["id"], n, "" if n == 1 else "s", len(p["claims"]), "" if len(p["claims"]) == 1 else "s")
        for p in live for n in [sum(1 for f in p["files"] if not is_test_file(f))] if n <= 1 and len(p["claims"]) <= 1]


def normalise_waves(raw_data, out_path=None, spec_path=None, max_files_arg=None):
    """Validate and normalise wave package definitions. Returns (doc_or_None, errors_list)."""
    if isinstance(raw_data, dict):
        raw_pkgs = raw_data.get("packages")
        in_max = raw_data.get("max_files_per_package")
    elif isinstance(raw_data, list):
        raw_pkgs = raw_data
        in_max = None
    else:
        return None, ["INVALID_INPUT: expected JSON object with 'packages' or JSON array"]

    if not isinstance(raw_pkgs, list) or not raw_pkgs:
        return None, ["NO_PACKAGES: package list must be non-empty"]

    try:
        max_files = resolve_max_files(max_files_arg, in_max, out_path)
    except (TypeError, ValueError):
        return None, ["INVALID_MAX_FILES: max_files_per_package must be an integer"]
    if max_files < 1:
        return None, ["INVALID_MAX_FILES: %d < 1" % max_files]

    errors = []
    seen_ids = set()
    pkgs = []

    for idx, raw in enumerate(raw_pkgs):
        if not isinstance(raw, dict):
            errors.append("INVALID_PACKAGE index=%d: expected object" % idx)
            continue
        raw_id = raw.get("id")
        pid = raw_id.strip() if isinstance(raw_id, str) else ""
        if not pid:
            errors.append("INVALID_ID index=%d: package id must be a non-empty string" % idx)
            continue
        if pid in seen_ids:
            errors.append("DUPLICATE_ID %s" % pid)
            continue
        seen_ids.add(pid)

        status = raw.get("status", "pending")
        if not isinstance(status, str) or status not in VALID_STATUSES:
            errors.append("INVALID_STATUS %s: %s" % (pid, status))
            status = "pending"

        pg = raw.get("parallel_group", 0)
        if isinstance(pg, bool) or not isinstance(pg, int) or pg < 0:
            errors.append("INVALID_GROUP %s: %r" % (pid, pg))
            pg = 0

        raw_files = raw.get("files", [])
        norm_files = []
        if not isinstance(raw_files, list):
            errors.append("INVALID_FILES %s: files must be a list" % pid)
        else:
            for f in raw_files:
                nf = normalise_rel_path(f)
                if nf is None:
                    errors.append("INVALID_FILE %s: %r" % (pid, f))
                else:
                    norm_files.append(nf)
            norm_files = dedup_preserve(norm_files)

        raw_deps = raw.get("depends_on", [])
        deps = []
        if not isinstance(raw_deps, list) or any(not isinstance(d, str) or not d.strip() for d in raw_deps):
            errors.append("INVALID_DEPS %s: depends_on must be a list of package ids" % pid)
        else:
            deps = dedup_preserve([d.strip() for d in raw_deps])

        raw_claims = raw.get("claims", [])
        claims = []
        if not isinstance(raw_claims, list) or any(not isinstance(c, str) or not c.strip() for c in raw_claims):
            errors.append("INVALID_CLAIMS %s: claims must be a list of claim ids" % pid)
        else:
            claims = dedup_preserve([c.strip() for c in raw_claims])

        branch = raw.get("branch", None)
        if branch is not None and not isinstance(branch, str):
            errors.append("INVALID_BRANCH %s: branch must be string or null" % pid)
            branch = None

        handle = raw.get("task_handle", None)
        if handle is not None and not isinstance(handle, str):
            errors.append("INVALID_HANDLE %s: task_handle must be string or null" % pid)
            handle = None

        pr_num = raw.get("pr_number", None)
        if pr_num is not None and (isinstance(pr_num, bool) or not isinstance(pr_num, int)):
            errors.append("INVALID_PR %s: pr_number must be integer or null" % pid)
            pr_num = None

        commit_sha = raw.get("commit_sha", None)
        if commit_sha is not None and not isinstance(commit_sha, str):
            errors.append("INVALID_COMMIT_SHA %s: commit_sha must be string or null" % pid)
            commit_sha = None

        pkg_entry = {
            "id": pid,
            "title": str(raw.get("title") or "").strip(),
            "summary": str(raw.get("summary") or "").strip(),
            "parallel_group": pg,
            "depends_on": deps,
            "files": norm_files,
            "claims": claims,
            "status": status,
            "branch": branch,
            "task_handle": handle,
            "pr_number": pr_num,
        }
        if commit_sha:
            pkg_entry["commit_sha"] = commit_sha.strip()
        if raw.get("waits_for"):
            pkg_entry["waits_for"] = str(raw["waits_for"]).strip()
        raw_contracts = raw.get("contracts") or []
        contracts = [normalise_rel_path(c) for c in raw_contracts] if isinstance(raw_contracts, list) else [None]
        if None in contracts:
            errors.append("INVALID_CONTRACTS %s: contracts must be a list of paths in the run directory" % pid)
        elif contracts:
            pkg_entry["contracts"] = dedup_preserve(contracts)
        pkgs.append(pkg_entry)

    if errors:
        return None, errors

    by_id = {p["id"]: p for p in pkgs}

    # Check explicit depends_on before mechanical wiring.
    for p in pkgs:
        for dep in p["depends_on"]:
            if dep not in by_id:
                errors.append("UNKNOWN_DEP %s: %s" % (p["id"], dep))
            elif by_id[dep]["parallel_group"] > p["parallel_group"]:
                errors.append(
                    "BACKWARD_GROUP_DEP %s (parallel_group=%d) -> %s (parallel_group=%d)"
                    % (p["id"], p["parallel_group"], dep, by_id[dep]["parallel_group"])
                )

    if any(e.startswith("UNKNOWN_DEP ") for e in errors):
        return None, errors

    # Rule 1: Mechanical parallel_group -> depends_on wiring for actionable packages.
    actionable_by_group = {}
    for p in pkgs:
        if p["status"] != "skipped":
            actionable_by_group.setdefault(p["parallel_group"], []).append(p)
    occ_groups = sorted(actionable_by_group.keys())

    for p in pkgs:
        if p["status"] == "skipped" or p["parallel_group"] == 0:
            continue
        g = p["parallel_group"]
        if (g - 1) in actionable_by_group:
            prev_pkgs = actionable_by_group[g - 1]
        else:
            lower = [og for og in occ_groups if og < g]
            prev_pkgs = actionable_by_group[lower[-1]] if lower else []
        mech_ids = [pk["id"] for pk in prev_pkgs if pk["id"] != p["id"]]
        p["depends_on"] = dedup_preserve(list(p["depends_on"]) + mech_ids)

    # Rule 1b: waiting needs a reason, and an interface is not one. Runs started before 0.5 had no such field.
    if out_path:
        run_dir = os.path.dirname(os.path.abspath(out_path))
        errors += contract_problems([p for p in pkgs if p["status"] != "skipped"], run_dir)
        if speclib.has_stakes(load_json(os.path.join(run_dir, "status.json"), {})):
            errors += filter(None, (wait_problem(p, by_id) for p in pkgs if p["status"] == "pending" and p["depends_on"]))

    # Rule 2: Cycle detection across depends_on (including self-dependencies).
    cyc = find_cycle(pkgs)
    if cyc is not None:
        errors.append("CYCLE: " + " -> ".join(cyc))

    # Rule 3: Intra-wave file-disjointness lint among actionable packages.
    for g in occ_groups:
        file_owners = {}
        for p in actionable_by_group[g]:
            for f in p["files"]:
                file_owners.setdefault(f, []).append(p["id"])
        for f in sorted(file_owners.keys()):
            owners = file_owners[f]
            if len(owners) > 1:
                errors.append("OVERLAP parallel_group=%d file=%s packages=%s" % (g, f, ",".join(owners)))

    # Rule 4a: Max files per package cap.
    for p in pkgs:
        if p["status"] != "skipped" and len(p["files"]) > max_files:
            errors.append("MAX_FILES %s: %d > %d" % (p["id"], len(p["files"]), max_files))

    # Rule 4b: Co-located claims & tests (no deferred test waves).
    meta = {}
    for p in pkgs:
        if p["status"] == "skipped":
            continue
        t_files = [f for f in p["files"] if is_test_file(f)]
        s_files = [f for f in p["files"] if not is_test_file(f)]
        s_stems = set()
        for f in s_files:
            s_stems.update(extract_stems(f, is_test=False))
        t_stems = set()
        for f in t_files:
            t_stems.update(extract_stems(f, is_test=True))
        meta[p["id"]] = {
            "pkg": p,
            "test_only": bool(t_files) and not s_files,
            "src_only": bool(s_files) and not t_files,
            "has_src": bool(s_files),
            "src_stems": s_stems,
            "test_stems": t_stems,
        }

    actionable_list = [p for p in pkgs if p["status"] != "skipped"]
    for later in actionable_list:
        if later["parallel_group"] <= 0:
            continue
        lmeta = meta[later["id"]]
        if not lmeta["test_only"]:
            continue
        for earlier in actionable_list:
            if earlier["parallel_group"] >= later["parallel_group"]:
                continue
            emeta = meta[earlier["id"]]
            shared_claims = [c for c in later["claims"] if c in earlier["claims"]]
            if emeta["has_src"] and shared_claims:
                errors.append(
                    "DEFERRED_TESTS %s (parallel_group=%d): test-only wave covers claims %s from %s (parallel_group=%d)"
                    % (later["id"], later["parallel_group"], ",".join(shared_claims),
                       earlier["id"], earlier["parallel_group"])
                )
                break
            shared_stems = sorted(lmeta["test_stems"] & emeta["src_stems"])
            if emeta["src_only"] and shared_stems:
                errors.append(
                    "DEFERRED_TESTS %s (parallel_group=%d): test-only wave matches untested source stems %s from %s (parallel_group=%d)"
                    % (later["id"], later["parallel_group"], ",".join(shared_stems),
                       earlier["id"], earlier["parallel_group"])
                )
                break

    # Rule 4c: Live spec claim validation.
    eff_spec = None
    if spec_path:
        if not os.path.exists(spec_path):
            errors.append("MISSING_SPEC %s" % spec_path)
        else:
            eff_spec = spec_path
    elif out_path:
        cand = os.path.join(os.path.dirname(os.path.abspath(out_path)), "spec.md")
        has_claims = any(p["claims"] for p in actionable_list)
        if has_claims and os.path.exists(cand):
            eff_spec = cand

    if eff_spec is not None:
        live_claims = set(speclib.live_ids(speclib.read(eff_spec)))
        for p in actionable_list:
            for cid in p["claims"]:
                if cid not in live_claims:
                    errors.append("UNKNOWN_CLAIM %s: %s" % (p["id"], cid))

    if errors:
        return None, errors

    doc = {
        "max_files_per_package": max_files,
        "packages": pkgs,
    }
    return doc, []


def compute_next(doc):
    packages = list(doc.get("packages") or [])
    by_id = {p["id"]: p for p in packages}

    def sort_key(p):
        return (int(p.get("parallel_group", 0)), str(p.get("id", "")))

    sorted_pkgs = sorted(packages, key=sort_key)
    ready = []
    blocked_pending = []
    running = []
    done = []
    skipped = []
    failed = []

    for p in sorted_pkgs:
        st = p.get("status", "pending")
        pid = p["id"]
        if st == "pending":
            deps = p.get("depends_on") or []
            deps_satisfied = all(
                (dep in by_id and by_id[dep].get("status") in ("done", "skipped"))
                for dep in deps
            )
            if deps_satisfied:
                ready.append(p)
            else:
                blocked_pending.append(pid)
        elif st == "running":
            running.append(pid)
        elif st == "done":
            done.append(pid)
        elif st == "skipped":
            skipped.append(pid)
        elif st == "failed":
            failed.append(pid)

    all_done = all(p.get("status") in ("done", "skipped") for p in packages)
    return {
        "ready": ready,
        "ready_ids": [p["id"] for p in ready],
        "running": running,
        "done": done,
        "skipped": skipped,
        "failed": failed,
        "blocked_pending": blocked_pending,
        "all_done": all_done,
    }


HEX_OID_RE = re.compile(r"^[0-9a-fA-F]{40,64}$")


def git_run(repo_path, *args, env=None, binary=False, stdin_data=None):
    run_env = None
    if env is not None:
        run_env = os.environ.copy()
        run_env.update(env)
    try:
        r = subprocess.run(
            ["git", "-C", repo_path] + list(args),
            input=stdin_data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=not binary,
            env=run_env,
        )
        return r.returncode, r.stdout, r.stderr
    except OSError as exc:
        empty = b"" if binary else ""
        err = str(exc).encode("utf-8") if binary else str(exc)
        return 1, empty, err


def compute_dependency_closure(packages):
    """Return (ancestors_by_id, descendants_by_id) across depends_on in packages."""
    by_id = {}
    for p in packages or ():
        if isinstance(p, dict) and p.get("id"):
            by_id[str(p["id"])] = p

    direct = {}
    for pid, p in by_id.items():
        deps = []
        for d in p.get("depends_on") or ():
            ds = str(d).strip()
            if ds in by_id and ds != pid:
                deps.append(ds)
        direct[pid] = dedup_preserve(deps)

    ancestors = {}
    descendants = {pid: set() for pid in by_id}
    for pid in by_id:
        seen = set()
        stack = list(direct.get(pid, ()))
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in direct.get(cur, ()):
                if nxt not in seen:
                    stack.append(nxt)
        ancestors[pid] = seen
        for anc in seen:
            if anc in descendants and anc != pid:
                descendants[anc].add(pid)
    return ancestors, descendants


def topological_order_packages(packages, statuses=("done",)):
    """Deterministically order packages matching statuses via min-heap Kahn sort.

    Respects direct and transitive depends_on (including across skipped intermediates)
    and breaks ties by (parallel_group, original_index, id).
    """
    status_set = set(statuses)
    indexed = []
    for idx, p in enumerate(packages or ()):
        if isinstance(p, dict) and p.get("id") and p.get("status") in status_set:
            indexed.append((idx, p))
    if not indexed:
        return []

    cyc = find_cycle([
        {
            "id": str(p["id"]),
            "depends_on": [str(d).strip() for d in (p.get("depends_on") or ()) if isinstance(d, str)],
        }
        for p in (packages or ())
        if isinstance(p, dict) and p.get("id")
    ])
    if cyc is not None:
        raise ValueError("CYCLE in wave packages: " + " -> ".join(cyc))

    ancestors, _ = compute_dependency_closure(packages)
    by_id = {str(p["id"]): (idx, p) for idx, p in indexed}
    in_degree = {}
    dependents = {pid: [] for pid in by_id}

    for idx, p in indexed:
        pid = str(p["id"])
        eff_deps = sorted(anc for anc in ancestors.get(pid, set()) if anc in by_id and anc != pid)
        in_degree[pid] = len(eff_deps)
        for dep in eff_deps:
            dependents[dep].append(pid)

    heap = [
        (int(p.get("parallel_group", 0) or 0), idx, str(p["id"]))
        for idx, p in indexed
        if in_degree[str(p["id"])] == 0
    ]
    heapq.heapify(heap)

    ordered = []
    while heap:
        _, _, pid = heapq.heappop(heap)
        _, pkg = by_id[pid]
        ordered.append(pkg)
        for dep_id in dependents[pid]:
            in_degree[dep_id] -= 1
            if in_degree[dep_id] == 0:
                d_idx, d_pkg = by_id[dep_id]
                heapq.heappush(heap, (int(d_pkg.get("parallel_group", 0) or 0), d_idx, dep_id))

    if len(ordered) != len(indexed):
        raise ValueError("CYCLE in wave packages prevented full topological ordering")
    return ordered


def detect_default_base(repo_path):
    """Detect repository default base branch (origin/HEAD -> main -> master)."""
    code, sym, _ = git_run(repo_path, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    if code == 0 and sym.strip():
        s = sym.strip()
        return s[len("origin/"):] if s.startswith("origin/") else s
    for cand in ("main", "master"):
        for ref in ("origin/" + cand, cand):
            rc, out, _ = git_run(repo_path, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
            if rc == 0 and out.strip():
                return cand
    return "main"


def resolve_commit_ref(repo_path, ref_expr):
    if not ref_expr:
        return None
    rc, out, _ = git_run(repo_path, "rev-parse", "--verify", "--quiet", str(ref_expr).strip() + "^{commit}")
    if rc == 0 and out.strip():
        return out.strip()
    return None


def resolve_tree_oid(repo_path, treeish):
    rc, out, err = git_run(repo_path, "rev-parse", "--verify", "--quiet", str(treeish).strip() + "^{tree}")
    if rc != 0 or not out.strip():
        raise ValueError("cannot resolve tree for %r: %s" % (treeish, err.strip()))
    return out.strip()


def is_ancestor(repo_path, anc_sha, desc_sha):
    if not anc_sha or not desc_sha:
        return False
    if anc_sha == desc_sha:
        return True
    rc, _, _ = git_run(repo_path, "merge-base", "--is-ancestor", anc_sha, desc_sha)
    return rc == 0


def merge_bases_all(repo_path, sha_a, sha_b):
    rc, out, _ = git_run(repo_path, "merge-base", "--all", sha_a, sha_b)
    if rc != 0 or not out.strip():
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def octopus_merge_base(repo_path, shas):
    unique = dedup_preserve([s for s in shas if s])
    if not unique:
        return None
    if len(unique) == 1:
        return unique[0]
    rc, out, _ = git_run(repo_path, "merge-base", "--octopus", *unique)
    if rc == 0 and out.strip():
        return out.strip().splitlines()[0].strip()
    cur = unique[0]
    for nxt in unique[1:]:
        mbs = merge_bases_all(repo_path, cur, nxt)
        if not mbs:
            return None
        cur = mbs[0]
    return cur


def read_tree_entries(repo_path, treeish):
    """Return {rel_path: (mode, blob_sha)} for every entry in treeish."""
    rc, out, err = git_run(repo_path, "ls-tree", "-r", "-z", treeish, binary=True)
    if rc != 0:
        raise ValueError("git ls-tree failed for %s: %s" % (treeish, err.decode("utf-8", errors="replace").strip()))
    entries = {}
    for raw in out.split(b"\x00"):
        if not raw:
            continue
        text = raw.decode("utf-8", errors="replace")
        if "\t" not in text:
            continue
        meta, path = text.split("\t", 1)
        parts = meta.split()
        if len(parts) >= 3:
            entries[path] = (parts[0], parts[2])
    return entries


def diff_trees_name_only(repo_path, tree_a, tree_b):
    """Return sorted relative file paths changed between tree_a and tree_b (no renames)."""
    rc, out, err = git_run(
        repo_path, "diff-tree", "-r", "--name-only", "--no-renames", "-z", tree_a, tree_b, binary=True
    )
    if rc != 0:
        raise ValueError("git diff-tree failed: %s" % err.decode("utf-8", errors="replace").strip())
    return sorted({
        entry.decode("utf-8", errors="replace")
        for entry in out.split(b"\x00")
        if entry
    })


def read_commit_identity(repo_path, commit_sha):
    if commit_sha:
        rc, out, _ = git_run(repo_path, "log", "-1", "--format=%an%n%ae", commit_sha)
        if rc == 0:
            lines = [l.strip() for l in out.splitlines()]
            if len(lines) >= 2 and lines[0] and lines[1]:
                return lines[0], lines[1]
    return "Factory", "factory@localhost"


def commit_tree_plumbing(repo_path, tree_sha, parent_shas, message, identity_hint=None):
    hint = identity_hint or (parent_shas[-1] if parent_shas else None)
    aname, aemail = read_commit_identity(repo_path, hint)
    env = {
        "GIT_AUTHOR_NAME": aname,
        "GIT_AUTHOR_EMAIL": aemail,
        "GIT_COMMITTER_NAME": aname,
        "GIT_COMMITTER_EMAIL": aemail,
    }
    args = ["-c", "commit.gpgsign=false", "commit-tree", tree_sha]
    for p_sha in dedup_preserve([p for p in (parent_shas or ()) if p]):
        args.extend(["-p", p_sha])
    args.extend(["-m", message])
    rc, out, err = git_run(repo_path, *args, env=env)
    if rc != 0 or not out.strip():
        raise ValueError("git commit-tree failed: %s" % err.strip())
    return out.strip()


def _paths_collide(paths_a, paths_b):
    collided = set()
    for pa in paths_a:
        for pb in paths_b:
            if pa == pb or pa.startswith(pb + "/") or pb.startswith(pa + "/"):
                collided.add(pa if len(pa) <= len(pb) else pb)
                if pa != pb:
                    collided.add(pa)
                    collided.add(pb)
    return sorted(collided)


def _merge_trees_index_fallback(repo_path, commit_a, commit_b, _depth=0):
    """Worktree-free 3-way merge fallback via temporary GIT_INDEX_FILE + git merge-file."""
    mbs = merge_bases_all(repo_path, commit_a, commit_b)
    mb_sha = mbs[0] if mbs else ""
    if not mbs:
        _, empty_out, _ = git_run(repo_path, "hash-object", "-t", "tree", "/dev/null")
        mb_tree = empty_out.strip() or "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    elif len(mbs) == 1 or _depth >= 5:
        mb_tree = resolve_tree_oid(repo_path, mbs[0])
    else:
        virt_commit = mbs[0]
        for extra_mb in mbs[1:]:
            v_tree, v_conf, _, _ = _merge_trees_index_fallback(repo_path, virt_commit, extra_mb, _depth=_depth + 1)
            if v_tree is None:
                mb_tree = resolve_tree_oid(repo_path, mbs[0])
                break
            virt_commit = commit_tree_plumbing(repo_path, v_tree, [virt_commit, extra_mb], "Virtual merge base")
        else:
            mb_tree = resolve_tree_oid(repo_path, virt_commit)

    tree_a = resolve_tree_oid(repo_path, commit_a)
    tree_b = resolve_tree_oid(repo_path, commit_b)

    tmp_dir = tempfile.mkdtemp(prefix="waves-merge-idx-")
    idx_file = os.path.join(tmp_dir, "index")
    idx_env = {"GIT_INDEX_FILE": idx_file}
    try:
        rc, _, rerr = git_run(repo_path, "read-tree", "-m", "--aggressive", mb_tree, tree_a, tree_b, env=idx_env)
        if rc != 0:
            da = diff_trees_name_only(repo_path, mb_tree, tree_a)
            db = diff_trees_name_only(repo_path, mb_tree, tree_b)
            col = _paths_collide(da, db) or sorted(set(da) & set(db))
            return None, col, mb_sha, (rerr.strip() or "read-tree -m failed")

        uc, uout, uerr = git_run(repo_path, "ls-files", "-u", "-z", env=idx_env, binary=True)
        if uc != 0:
            raise ValueError("git ls-files -u failed: %s" % uerr.decode("utf-8", errors="replace").strip())

        unmerged = {}
        for rec in uout.split(b"\x00"):
            if not rec:
                continue
            txt = rec.decode("utf-8", errors="replace")
            if "\t" not in txt:
                continue
            meta, path = txt.split("\t", 1)
            parts = meta.split()
            if len(parts) >= 3:
                unmerged.setdefault(path, {})[int(parts[2])] = (parts[0], parts[1])

        conflicts = []
        reg_modes = ("100644", "100755")
        for idx_num, path in enumerate(sorted(unmerged.keys())):
            stages = unmerged[path]
            s1, s2, s3 = stages.get(1), stages.get(2), stages.get(3)
            # Trivial 3-way deletions / single-side additions if left unmerged by read-tree:
            if (s2 is None and s3 is None) or (
                s1 is not None and s2 is None and s3 == s1
            ) or (
                s1 is not None and s3 is None and s2 == s1
            ):
                git_run(repo_path, "update-index", "--force-remove", "--", path, env=idx_env)
                continue
            if s1 is None and s2 is None and s3 is not None:
                git_run(repo_path, "update-index", "--add", "--cacheinfo", s3[0], s3[1], path, env=idx_env)
                continue
            if s1 is None and s3 is None and s2 is not None:
                git_run(repo_path, "update-index", "--add", "--cacheinfo", s2[0], s2[1], path, env=idx_env)
                continue
            if (
                s2 is not None and s3 is not None
                and s2[0] in reg_modes and s3[0] in reg_modes
                and (s1 is None or s1[0] in reg_modes)
            ):
                if s1 is None and s2[1] == s3[1]:
                    merged_mode = "100755" if "100755" in (s2[0], s3[0]) else s2[0]
                    git_run(repo_path, "update-index", "--add", "--cacheinfo", merged_mode, s2[1], path, env=idx_env)
                    continue
                f1 = os.path.join(tmp_dir, "b1_%d" % idx_num)
                f2 = os.path.join(tmp_dir, "b2_%d" % idx_num)
                f3 = os.path.join(tmp_dir, "b3_%d" % idx_num)
                for fpath, st_entry in ((f1, s1), (f2, s2), (f3, s3)):
                    if st_entry is None:
                        raw_bytes = b""
                    else:
                        bc, bout, berr = git_run(repo_path, "cat-file", "blob", st_entry[1], binary=True)
                        if bc != 0:
                            raise ValueError("git cat-file failed: %s" % berr.decode("utf-8", errors="replace").strip())
                        raw_bytes = bout
                    with open(fpath, "wb") as bfh:
                        bfh.write(raw_bytes)
                mc, mout, _ = git_run(repo_path, "merge-file", "-p", "-q", f2, f1, f3, binary=True)
                if mc == 0:
                    hc, hout, herr = git_run(repo_path, "hash-object", "-w", "--stdin", binary=True, stdin_data=mout)
                    if hc != 0 or not hout.strip():
                        raise ValueError("git hash-object failed: %s" % herr.decode("utf-8", errors="replace").strip())
                    new_blob = hout.decode("utf-8", errors="replace").strip()
                    if s1 is not None and s2[0] != s1[0]:
                        merged_mode = s2[0]
                    elif s1 is not None and s3[0] != s1[0]:
                        merged_mode = s3[0]
                    elif "100755" in (s2[0], s3[0]):
                        merged_mode = "100755"
                    else:
                        merged_mode = s2[0]
                    uc2, _, uerr2 = git_run(
                        repo_path, "update-index", "--add", "--cacheinfo", merged_mode, new_blob, path, env=idx_env
                    )
                    if uc2 != 0:
                        conflicts.append(path)
                else:
                    conflicts.append(path)
            else:
                conflicts.append(path)

        if conflicts:
            c_sorted = sorted(set(conflicts))
            return None, c_sorted, mb_sha, "merge conflict: " + ", ".join(c_sorted)

        wc, wout, werr = git_run(repo_path, "write-tree", env=idx_env)
        if wc != 0 or not wout.strip():
            da = diff_trees_name_only(repo_path, mb_tree, tree_a)
            db = diff_trees_name_only(repo_path, mb_tree, tree_b)
            col = _paths_collide(da, db) or sorted(set(da) & set(db))
            return None, col, mb_sha, (werr.strip() or "git write-tree failed")
        return wout.strip(), [], mb_sha, ""
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def merge_commits_plumbing(repo_path, commit_a, commit_b, force_index_fallback=False):
    """3-way merge commit_a and commit_b without touching any working tree.

    Returns (merged_tree_sha_or_None, conflicting_files, merge_base_sha, details).
    """
    mbs = merge_bases_all(repo_path, commit_a, commit_b)
    mb_sha = mbs[0] if mbs else ""
    if force_index_fallback:
        return _merge_trees_index_fallback(repo_path, commit_a, commit_b)

    rc, out, err = git_run(
        repo_path, "merge-tree", "--write-tree", "--name-only", "-z", commit_a, commit_b, binary=True
    )
    out_text = out.decode("utf-8", errors="replace")
    err_text = err.decode("utf-8", errors="replace").strip()
    fields = out_text.split("\x00")

    if rc == 0:
        tree_oid = fields[0].strip() if fields else ""
        if HEX_OID_RE.match(tree_oid):
            return tree_oid, [], mb_sha, err_text
    elif rc == 1:
        conflicts = []
        seen = set()
        for field in fields[1:]:
            if field == "":
                break
            if field not in seen:
                seen.add(field)
                conflicts.append(field)
        detail = err_text or ("merge conflict: " + ", ".join(conflicts) if conflicts else "merge conflict")
        return None, sorted(conflicts), mb_sha, detail

    # Fallback for older Git (< 2.38) lacking `merge-tree --write-tree`.
    return _merge_trees_index_fallback(repo_path, commit_a, commit_b)


def list_git_worktrees(repo_path):
    """Parse `git -C <repo> worktree list --porcelain` into `[{path, branch}]`."""
    if not repo_path or not os.path.isdir(repo_path):
        return []
    code, out, _ = git_run(repo_path, "worktree", "list", "--porcelain")
    if code != 0:
        return []
    entries = []
    cur = None
    for raw_line in out.splitlines():
        line = raw_line.strip()
        if not line:
            if cur and cur.get("path"):
                entries.append(cur)
            cur = None
            continue
        if line.startswith("worktree "):
            if cur and cur.get("path"):
                entries.append(cur)
            cur = {"path": line[len("worktree "):].strip(), "branch": None}
        elif cur is not None and line.startswith("branch "):
            ref = line[len("branch "):].strip()
            if ref.startswith("refs/heads/"):
                cur["branch"] = ref[len("refs/heads/"):]
            else:
                cur["branch"] = ref
    if cur and cur.get("path"):
        entries.append(cur)
    return entries


def list_local_branches(repo_path):
    if not repo_path or not os.path.isdir(repo_path):
        return []
    code, out, _ = git_run(repo_path, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
    if code != 0:
        return []
    return sorted(b.strip() for b in out.splitlines() if b.strip())


def discover_run_scratch_dirs(run_dir):
    """Discover wave, verifier, mutant, and red-check worktree directories inside `<RUN>`."""
    esc = glob.escape(run_dir)
    patterns = (
        os.path.join(esc, "waves", "wt-*"),
        os.path.join(esc, "verification", "wt-*"),
        os.path.join(esc, "build", "*", "mutants", "*"),
        os.path.join(esc, "build", "*", "red", "*"),
    )
    found = []
    for pat in patterns:
        for match in sorted(glob.glob(pat)):
            if os.path.isdir(match) or os.path.islink(match):
                found.append(os.path.abspath(match))
    return found


def cleanup_worktrees(run_dir, repo_path, role=None, dry_run=False):
    run_abs = os.path.abspath(run_dir)
    repo_abs = os.path.abspath(repo_path)
    run_real = os.path.realpath(run_abs)
    repo_real = os.path.realpath(repo_abs)

    def inside_run(p):
        ap = os.path.abspath(p)
        if os.path.islink(ap):
            parent_real = os.path.realpath(os.path.dirname(ap))
            return parent_real == run_real or parent_real.startswith(run_real + os.sep)
        rp = os.path.realpath(ap)
        return rp != run_real and rp.startswith(run_real + os.sep)

    wt_entries = list_git_worktrees(repo_abs)
    scratch_dirs = discover_run_scratch_dirs(run_abs)

    waves_doc = load_json(os.path.join(run_abs, "waves.json"), {}) or {}
    packages = waves_doc.get("packages") if isinstance(waves_doc, dict) else []
    packages = packages if isinstance(packages, list) else []

    status_doc = load_json(os.path.join(run_abs, "status.json"), {}) or {}
    stage = status_doc.get("stage") if isinstance(status_doc, dict) else None
    sweep_all_in_run = stage in POST_BUILD_STAGES

    done_pkg_ids = set()
    done_branches = set()
    for p in packages:
        if not isinstance(p, dict):
            continue
        if p.get("status") in ("done", "skipped"):
            if p.get("id"):
                done_pkg_ids.add(str(p["id"]))
            if p.get("branch"):
                done_branches.add(str(p["branch"]))

    targets_by_real = {}

    def add_target(p):
        ap = os.path.abspath(p)
        if not inside_run(ap):
            return
        if os.path.islink(ap):
            targets_by_real.setdefault("link:" + ap, ap)
            return
        rp = os.path.realpath(ap)
        if rp == repo_real or rp == run_real:
            return
        # git lists worktrees by their real path; report them the way the
        # caller spelled the run directory (macOS: /var is /private/var).
        if rp.startswith(run_real + os.sep):
            ap = run_abs + rp[len(run_real):]
        targets_by_real.setdefault(rp, ap)

    # 1. Done/skipped wave worktrees (in any stage).
    for pid in sorted(done_pkg_ids):
        if "/" in pid or "\\" in pid or pid in (".", ".."):
            continue
        cand = os.path.join(run_abs, "waves", "wt-" + pid)
        if os.path.isdir(cand) or os.path.islink(cand):
            add_target(cand)

    for entry in wt_entries:
        epath = entry["path"]
        ebranch = entry.get("branch")
        if os.path.realpath(epath) == repo_real:
            continue
        base_name = os.path.basename(os.path.normpath(epath))
        if inside_run(epath) and base_name.startswith("wt-") and base_name[3:] in done_pkg_ids:
            add_target(epath)
        elif inside_run(epath) and ebranch and ebranch in done_branches:
            add_target(epath)

    # 2. Post-build stage sweep: prune ALL worktrees rooted inside <RUN>.
    if sweep_all_in_run:
        for entry in wt_entries:
            if inside_run(entry["path"]):
                add_target(entry["path"])
        for dpath in scratch_dirs:
            if inside_run(dpath):
                add_target(dpath)

    removed = []
    for rp in sorted(targets_by_real.keys()):
        target = targets_by_real[rp]
        if not dry_run:
            if os.path.islink(target):
                try:
                    os.unlink(target)
                except OSError:
                    pass
            else:
                if os.path.isdir(repo_abs):
                    git_run(repo_abs, "worktree", "remove", "--force", target)
                if os.path.isdir(target):
                    shutil.rmtree(target, ignore_errors=True)
            status_sidecar = target + ".status"
            if os.path.isfile(status_sidecar):
                try:
                    os.remove(status_sidecar)
                except OSError:
                    pass
        removed.append(target)

    if removed and not dry_run and os.path.isdir(repo_abs):
        git_run(repo_abs, "worktree", "prune")

    out = {
        "removed": sorted(removed),
        "kept_branches": list_local_branches(repo_abs),
        "read_only_roles": list(READ_ONLY_ROLES),
    }
    if role is not None:
        out["role"] = role
        out["role_needs_worktree"] = role not in READ_ONLY_ROLES
    if dry_run:
        out["dry_run"] = True
    return out


# ---------------------------------------------------------------- Wave seeding & consolidation


def resolve_run_git_defaults(run_dir, repo_path, target_branch=None, base_name=None, round_n=None):
    status_doc = load_json(os.path.join(run_dir, "status.json"), {}) or {}
    if not isinstance(status_doc, dict):
        status_doc = {}

    if round_n is not None:
        eff_round = int(round_n)
    else:
        raw_round = status_doc.get("round")
        eff_round = int(raw_round) if isinstance(raw_round, int) and not isinstance(raw_round, bool) and raw_round >= 1 else 1

    if target_branch and str(target_branch).strip():
        eff_target = str(target_branch).strip()
    else:
        br = status_doc.get("branch")
        raw_t = br.get("name") if isinstance(br, dict) else (br if isinstance(br, str) else "")
        eff_target = str(raw_t or "").strip()
    if eff_target.startswith("refs/heads/"):
        eff_target = eff_target[len("refs/heads/"):]
    if not eff_target:
        raise ValueError("target branch not provided and missing from status.json")

    repo_obj = status_doc.get("repo") if isinstance(status_doc.get("repo"), dict) else {}
    raw_base = ""
    if base_name and str(base_name).strip() and str(base_name).strip().lower() != "auto":
        raw_base = str(base_name).strip()
    elif repo_obj.get("base") and str(repo_obj.get("base")).strip():
        raw_base = str(repo_obj.get("base")).strip()
    else:
        raw_base = detect_default_base(repo_path)

    if raw_base.startswith("refs/heads/"):
        raw_base = raw_base[len("refs/heads/"):]
    if raw_base.startswith("origin/"):
        clean_base = raw_base[len("origin/"):]
        candidates = [raw_base, "refs/remotes/" + raw_base, "refs/heads/" + clean_base, clean_base]
    else:
        clean_base = raw_base
        candidates = ["refs/remotes/origin/" + raw_base, "origin/" + raw_base, "refs/heads/" + raw_base, raw_base]

    base_ref = None
    base_ref_sha = None
    for cand in candidates:
        sha = resolve_commit_ref(repo_path, cand)
        if sha:
            base_ref = cand
            base_ref_sha = sha
            break
    if not base_ref_sha:
        raise ValueError("cannot resolve base ref %r in %s" % (raw_base, repo_path))

    return eff_round, eff_target, clean_base, base_ref, base_ref_sha


def resolve_done_package_sha(repo_path, pkg, target_branch, fallback_sha):
    pid = str(pkg.get("id") or "")
    raw_br = pkg.get("branch")
    bname = str(raw_br).strip() if isinstance(raw_br, str) and raw_br.strip() else ""
    if bname.startswith("refs/heads/"):
        bname = bname[len("refs/heads/"):]

    if bname:
        for cand in ("refs/heads/" + bname, "refs/remotes/origin/" + bname, "origin/" + bname, bname):
            sha = resolve_commit_ref(repo_path, cand)
            if sha:
                return sha
        if pkg.get("commit_sha"):
            sha = resolve_commit_ref(repo_path, pkg.get("commit_sha"))
            if sha:
                return sha
        if bname == target_branch and fallback_sha:
            return fallback_sha
        raise ValueError("cannot resolve git commit for package %s (branch %r)" % (pid, bname))

    if pkg.get("commit_sha"):
        sha = resolve_commit_ref(repo_path, pkg.get("commit_sha"))
        if sha:
            return sha
        raise ValueError("cannot resolve commit_sha %r for package %s" % (pkg.get("commit_sha"), pid))

    for cand in ("refs/heads/" + target_branch, "refs/remotes/origin/" + target_branch, "origin/" + target_branch):
        sha = resolve_commit_ref(repo_path, cand)
        if sha:
            return sha
    return fallback_sha


def write_consolidation_conflicts(run_dir, round_n, payload):
    cpath = os.path.join(run_dir, "build", "round-%d" % int(round_n), "consolidation-conflicts.json")
    write_whole(cpath, json.dumps(payload, indent=2) + "\n")
    return cpath


def _fold_commits_dag(repo_path, start_sha, pkg_entries):
    """Fold [(pid, title, pkg_sha), ...] onto start_sha using multi-parent DAG commits.

    Returns (ok, acc_commit, acc_before_map, mb_map, conflict_info_or_None).
    """
    acc_commit = start_sha
    acc_before = {}
    mb_map = {}

    for pid, title, pkg_sha in pkg_entries:
        acc_before[pid] = acc_commit
        if pkg_sha == acc_commit or is_ancestor(repo_path, pkg_sha, acc_commit):
            mb_map[pid] = pkg_sha
            continue
        if is_ancestor(repo_path, acc_commit, pkg_sha):
            mb_map[pid] = acc_commit
            acc_commit = pkg_sha
            continue

        merged_tree, cfiles, mb_sha, detail = merge_commits_plumbing(repo_path, acc_commit, pkg_sha)
        mb_map[pid] = mb_sha
        if merged_tree is None:
            return False, acc_commit, acc_before, mb_map, {
                "failed_package": pid,
                "conflicting_files": cfiles,
                "partial_head_sha": acc_commit,
                "theirs_sha": pkg_sha,
                "merge_base_sha": mb_sha,
                "details": detail,
            }

        msg = "Consolidate wave package %s: %s" % (pid, title) if title else ("Consolidate wave package %s" % pid)
        acc_commit = commit_tree_plumbing(
            repo_path, merged_tree, [acc_commit, pkg_sha], msg, identity_hint=pkg_sha
        )

    return True, acc_commit, acc_before, mb_map, None


def seed_wave_branch(
    run_dir,
    repo_path,
    package_id,
    target_branch=None,
    base_name=None,
    branch_name=None,
    worktree_path=None,
    round_n=None,
):
    """Seed `<target>-wave-<id>` (and optional worktree) from settled `depends_on` ancestors."""
    run_abs = os.path.abspath(run_dir)
    repo_abs = os.path.abspath(repo_path)
    if not os.path.isdir(repo_abs):
        return 1, {"ok": False, "error": "missing repository at " + repo_abs}

    wpath = os.path.join(run_abs, "waves.json")
    waves_doc = load_json(wpath, None)
    if not isinstance(waves_doc, dict) or not isinstance(waves_doc.get("packages"), list):
        return 1, {"ok": False, "error": "missing or invalid waves.json at " + wpath}

    try:
        eff_round, eff_target, _, _, base_ref_sha = resolve_run_git_defaults(
            run_abs, repo_abs, target_branch=target_branch, base_name=base_name, round_n=round_n
        )
    except ValueError as exc:
        return 1, {"ok": False, "error": str(exc)}

    packages = waves_doc["packages"]
    by_id = {str(p.get("id")): p for p in packages if isinstance(p, dict) and p.get("id")}
    if package_id not in by_id:
        return 1, {"ok": False, "error": "unknown package %s in %s" % (package_id, wpath)}
    pkg = by_id[package_id]

    wbranch = (
        str(branch_name).strip()
        if branch_name and str(branch_name).strip()
        else (str(pkg.get("branch") or "").strip() or ("%s-wave-%s" % (eff_target, package_id)))
    )
    if wbranch.startswith("refs/heads/"):
        wbranch = wbranch[len("refs/heads/"):]

    target_sha = (
        resolve_commit_ref(repo_abs, "refs/heads/" + eff_target)
        or resolve_commit_ref(repo_abs, "refs/remotes/origin/" + eff_target)
        or base_ref_sha
    )

    ancestors_map, _ = compute_dependency_closure(packages)
    anc_ids = ancestors_map.get(package_id, set())
    incomplete_deps = [
        aid for aid in sorted(anc_ids)
        if aid in by_id and by_id[aid].get("status") not in ("done", "skipped")
    ]
    if incomplete_deps:
        return 1, {"ok": False, "error": "unmet dependencies for %s: %s" % (package_id, ", ".join(incomplete_deps))}

    anc_pkgs = [p for p in packages if isinstance(p, dict) and p.get("id") in anc_ids and p.get("status") == "done"]
    ordered_ancs = topological_order_packages(anc_pkgs, statuses=("done",))

    try:
        entries = [
            (str(ap["id"]), str(ap.get("title") or ""), resolve_done_package_sha(repo_abs, ap, eff_target, target_sha))
            for ap in ordered_ancs
        ]
    except ValueError as exc:
        return 1, {"ok": False, "error": str(exc)}

    start_sha = octopus_merge_base(repo_abs, [target_sha] + [e[2] for e in entries]) or target_sha
    if is_ancestor(repo_abs, start_sha, target_sha) and all(is_ancestor(repo_abs, target_sha, e[2]) for e in entries):
        start_sha = target_sha

    ok, seed_sha, _, _, cinfo = _fold_commits_dag(repo_abs, start_sha, entries)
    if not ok:
        git_run(repo_abs, "update-ref", "refs/factory/partial/" + eff_target, cinfo["partial_head_sha"])
        conflict_doc = {
            "round": eff_round,
            "reason": "merge_conflict",
            "target_branch": eff_target,
            "base_sha": base_ref_sha,
            "failed_package": cinfo["failed_package"],
            "conflicting_packages": dedup_preserve([e[0] for e in entries if e[0] != cinfo["failed_package"]] + [cinfo["failed_package"]]),
            "conflicting_files": cinfo["conflicting_files"],
            "partial_head_sha": cinfo["partial_head_sha"],
            "theirs_sha": cinfo["theirs_sha"],
            "merge_base_sha": cinfo["merge_base_sha"],
            "details": cinfo["details"],
        }
        cpath = write_consolidation_conflicts(run_abs, eff_round, conflict_doc)
        conflict_doc["conflicts_file"] = cpath
        return 2, conflict_doc

    wt_out = None
    if worktree_path:
        wt_abs = os.path.abspath(expand_path(worktree_path, run_dir=run_abs))
        os.makedirs(os.path.dirname(wt_abs), exist_ok=True)
        if os.path.isdir(wt_abs):
            git_run(repo_abs, "worktree", "remove", "--force", wt_abs)
            if os.path.isdir(wt_abs):
                shutil.rmtree(wt_abs, ignore_errors=True)
            git_run(repo_abs, "worktree", "prune")
        rc_wt, _, err_wt = git_run(repo_abs, "worktree", "add", "-B", wbranch, wt_abs, seed_sha)
        if rc_wt != 0:
            return 1, {"ok": False, "error": "git worktree add failed: " + err_wt.strip()}
        wt_out = wt_abs
    else:
        rc_ref, _, err_ref = git_run(repo_abs, "update-ref", "refs/heads/" + wbranch, seed_sha)
        if rc_ref != 0:
            return 1, {"ok": False, "error": "git update-ref failed: " + err_ref.strip()}

    if pkg.get("branch") != wbranch:
        pkg["branch"] = wbranch
        write_whole(wpath, json.dumps(waves_doc, indent=2) + "\n")

    return 0, {
        "ok": True,
        "package": package_id,
        "branch": wbranch,
        "seed_sha": seed_sha,
        "seeded_from": [e[0] for e in entries],
        "worktree": wt_out,
    }


def _compute_package_fork_tree(repo_path, root_base, pkg_sha, earlier_shas):
    """Return tree OID of pkg_sha's fork point relative to root_base and earlier wave commits."""
    anc_shas = [s for s in dedup_preserve(earlier_shas) if s != pkg_sha and is_ancestor(repo_path, s, pkg_sha)]
    maximal = [
        s for s in anc_shas
        if not any(other != s and is_ancestor(repo_path, s, other) for other in anc_shas)
    ]
    if not maximal:
        mbs = merge_bases_all(repo_path, root_base, pkg_sha)
        fb = mbs[0] if mbs else root_base
        return resolve_tree_oid(repo_path, fb)
    if len(maximal) == 1:
        return resolve_tree_oid(repo_path, maximal[0])

    ok, merged_anc, _, _, _ = _fold_commits_dag(
        repo_path,
        maximal[0],
        [("anc-%d" % idx, "", sha) for idx, sha in enumerate(maximal[1:], start=1)],
    )
    if ok:
        return resolve_tree_oid(repo_path, merged_anc)
    return resolve_tree_oid(repo_path, maximal[-1])


def consolidate_waves(
    run_dir,
    repo_path,
    target_branch=None,
    base_name=None,
    round_n=None,
    keep_worktrees=False,
):
    """Consolidate all `done` wave branches onto `target_branch` via worktree-free git plumbing.

    Returns `(exit_code, payload_dict)` where exit_code is:
      0 -> consolidated cleanly, verified free of silent reversions
      1 -> invalid arguments, dirty target worktree, or incomplete wave packages
      2 -> merge conflict or silent reversion (`consolidation-conflicts.json` written)
    """
    run_abs = os.path.abspath(run_dir)
    repo_abs = os.path.abspath(repo_path)
    if not os.path.isdir(repo_abs):
        return 1, {"ok": False, "error": "missing repository at " + repo_abs}

    wpath = os.path.join(run_abs, "waves.json")
    waves_doc = load_json(wpath, None)
    if not isinstance(waves_doc, dict) or not isinstance(waves_doc.get("packages"), list):
        return 1, {"ok": False, "error": "missing or invalid waves.json at " + wpath}

    try:
        eff_round, eff_target, _, _, base_ref_sha = resolve_run_git_defaults(
            run_abs, repo_abs, target_branch=target_branch, base_name=base_name, round_n=round_n
        )
    except ValueError as exc:
        return 1, {"ok": False, "error": str(exc)}

    packages = waves_doc["packages"]
    incomplete = [
        "%s (%s)" % (str(p.get("id") or "?"), str(p.get("status") or "pending"))
        for p in packages
        if isinstance(p, dict) and p.get("status") not in ("done", "skipped")
    ]
    if incomplete:
        return 1, {"ok": False, "error": "incomplete wave packages: " + ", ".join(incomplete)}

    hc, hbranch_raw, _ = git_run(repo_abs, "symbolic-ref", "-q", "--short", "HEAD")
    checked_out_target = (hc == 0 and hbranch_raw.strip() == eff_target)
    if checked_out_target:
        sc, sout, _ = git_run(repo_abs, "status", "--porcelain")
        if sc != 0 or sout.strip():
            return 1, {
                "ok": False,
                "error": "target branch %r is checked out with uncommitted modifications in %s" % (eff_target, repo_abs),
            }

    repo_real = os.path.realpath(repo_abs)
    run_real = os.path.realpath(run_abs)
    linked_target_wts = []
    for entry in list_git_worktrees(repo_abs):
        ep = entry.get("path") or ""
        if not ep or os.path.realpath(ep) == repo_real:
            continue
        if entry.get("branch") == eff_target:
            ep_real = os.path.realpath(ep)
            if ep_real == run_real or ep_real.startswith(run_real + os.sep):
                linked_target_wts.append(ep)
            else:
                return 1, {
                    "ok": False,
                    "error": "target branch %r is checked out in external worktree %s" % (eff_target, ep),
                }

    try:
        ordered = topological_order_packages(packages, statuses=("done",))
    except ValueError as exc:
        return 1, {"ok": False, "error": str(exc)}

    target_existing = (
        resolve_commit_ref(repo_abs, "refs/heads/" + eff_target)
        or resolve_commit_ref(repo_abs, "refs/remotes/origin/" + eff_target)
    )
    fallback_sha = target_existing or base_ref_sha

    if not ordered:
        final_sha = fallback_sha
        for lwt in linked_target_wts:
            git_run(repo_abs, "worktree", "remove", "--force", lwt)
        if checked_out_target:
            git_run(repo_abs, "reset", "--hard", final_sha)
        else:
            git_run(repo_abs, "update-ref", "refs/heads/" + eff_target, final_sha)
        waves_doc["consolidated_sha"] = final_sha
        waves_doc["root_base_sha"] = base_ref_sha
        waves_doc["target_branch"] = eff_target
        write_whole(wpath, json.dumps(waves_doc, indent=2) + "\n")
        removed = [] if keep_worktrees else cleanup_worktrees(run_abs, repo_abs)["removed"]
        return 0, {
            "ok": True,
            "target_branch": eff_target,
            "head_sha": final_sha,
            "base_sha": base_ref_sha,
            "order": [],
            "files_verified": 0,
            "removed_worktrees": removed,
        }

    sha_by_id = {}
    try:
        for p in ordered:
            pid = str(p["id"])
            sha_by_id[pid] = resolve_done_package_sha(repo_abs, p, eff_target, fallback_sha)
    except ValueError as exc:
        return 1, {"ok": False, "error": str(exc)}

    ordered_ids = [str(p["id"]) for p in ordered]
    pkg_shas = [sha_by_id[pid] for pid in ordered_ids]
    base_sha = octopus_merge_base(repo_abs, [base_ref_sha] + pkg_shas) or base_ref_sha

    if target_existing:
        if (
            waves_doc.get("consolidated_sha") == target_existing
            and waves_doc.get("root_base_sha")
            and all(is_ancestor(repo_abs, ps, target_existing) for ps in pkg_shas)
        ):
            root_base = resolve_commit_ref(repo_abs, waves_doc.get("root_base_sha")) or base_sha
        elif all(ps == target_existing for ps in pkg_shas):
            root_base = base_sha
        else:
            tb_mb = octopus_merge_base(repo_abs, [target_existing] + pkg_shas)
            root_base = tb_mb if (tb_mb and is_ancestor(repo_abs, base_sha, tb_mb)) else base_sha
    else:
        root_base = base_sha

    changed_by_id = {}
    pkg_entries_map = {}
    for idx, p in enumerate(ordered):
        pid = str(p["id"])
        psha = sha_by_id[pid]
        earlier_shas = [sha_by_id[str(q["id"])] for q in ordered[:idx]]
        fork_tree = _compute_package_fork_tree(repo_abs, root_base, psha, earlier_shas)
        pkg_tree = resolve_tree_oid(repo_abs, psha)
        changed_by_id[pid] = diff_trees_name_only(repo_abs, fork_tree, pkg_tree)
        pkg_entries_map[pid] = read_tree_entries(repo_abs, pkg_tree)

    fold_inputs = [(str(p["id"]), str(p.get("title") or ""), sha_by_id[str(p["id"])]) for p in ordered]
    ok, acc_commit, acc_before, mb_map, cinfo = _fold_commits_dag(repo_abs, root_base, fold_inputs)
    if not ok:
        failed_pid = cinfo["failed_package"]
        cfiles = cinfo["conflicting_files"]
        f_idx = ordered_ids.index(failed_pid)
        earlier_ids = [
            oid for oid in ordered_ids[:f_idx]
            if _paths_collide(changed_by_id.get(oid, ()), cfiles)
        ]
        conf_pkgs = dedup_preserve(earlier_ids + [failed_pid])
        git_run(repo_abs, "update-ref", "refs/factory/partial/" + eff_target, cinfo["partial_head_sha"])
        conflict_doc = {
            "round": eff_round,
            "reason": "merge_conflict",
            "target_branch": eff_target,
            "base_sha": base_sha,
            "failed_package": failed_pid,
            "conflicting_packages": conf_pkgs,
            "conflicting_files": cfiles,
            "partial_head_sha": cinfo["partial_head_sha"],
            "theirs_sha": cinfo["theirs_sha"],
            "merge_base_sha": cinfo["merge_base_sha"],
            "merged_packages": ordered_ids[:f_idx],
            "remaining_packages": ordered_ids[f_idx:],
            "details": cinfo["details"],
        }
        cpath = write_consolidation_conflicts(run_abs, eff_round, conflict_doc)
        conflict_doc["conflicts_file"] = cpath
        return 2, conflict_doc

    final_tree = resolve_tree_oid(repo_abs, acc_commit)
    if (
        target_existing
        and waves_doc.get("consolidated_sha") == target_existing
        and resolve_tree_oid(repo_abs, target_existing) == final_tree
        and all(is_ancestor(repo_abs, ps, target_existing) for ps in pkg_shas)
    ):
        final_sha = target_existing
    else:
        final_sha = acc_commit

    # Mechanical no-silent-reversion verification across all consolidated packages.
    root_entries = read_tree_entries(repo_abs, resolve_tree_oid(repo_abs, root_base))
    final_entries = read_tree_entries(repo_abs, final_tree)
    ancestors_map, descendants_map = compute_dependency_closure(packages)
    by_id = {str(p["id"]): p for p in ordered}

    reverted_files = []
    victim_ids = []
    culprit_ids = []
    verified_files = set()
    anc_fold_cache = {}

    for p in ordered:
        pid = str(p["id"])
        psha = sha_by_id[pid]
        p_descs = descendants_map.get(pid, set())
        p_ancs = ancestors_map.get(pid, set())

        for f in changed_by_id.get(pid, ()):
            verified_files.add(f)
            downstream_mods = [
                oid for oid in ordered_ids
                if oid in p_descs and f in changed_by_id.get(oid, ())
            ]
            if downstream_mods:
                # Even a downstream package must not silently revert an undeclared file back to root_base.
                if (
                    final_entries.get(f) == root_entries.get(f)
                    and pkg_entries_map[pid].get(f) != root_entries.get(f)
                ):
                    declared_by_desc = any(
                        f in {
                            normalise_rel_path(df)
                            for df in (by_id[did].get("files") or ())
                        }
                        for did in downstream_mods
                        if did in by_id
                    )
                    if not declared_by_desc:
                        reverted_files.append(f)
                        victim_ids.append(pid)
                        culprit_ids.extend(downstream_mods)
                continue

            unmerged_anc_mods = [
                oid for oid in ordered_ids
                if oid in p_ancs
                and f in changed_by_id.get(oid, ())
                and not is_ancestor(repo_abs, sha_by_id[oid], psha)
            ]
            if not unmerged_anc_mods:
                expected_entry = pkg_entries_map[pid].get(f)
            else:
                if pid not in anc_fold_cache:
                    sub_inputs = [
                        (oid, "", sha_by_id[oid])
                        for oid in ordered_ids
                        if oid in p_ancs or oid == pid
                    ]
                    sub_ok, sub_sha, _, _, _ = _fold_commits_dag(repo_abs, root_base, sub_inputs)
                    anc_fold_cache[pid] = (
                        read_tree_entries(repo_abs, resolve_tree_oid(repo_abs, sub_sha))
                        if sub_ok else pkg_entries_map[pid]
                    )
                expected_entry = anc_fold_cache[pid].get(f)

            if final_entries.get(f) != expected_entry or (
                unmerged_anc_mods
                and final_entries.get(f) == root_entries.get(f)
                and pkg_entries_map[pid].get(f) != root_entries.get(f)
            ):
                reverted_files.append(f)
                victim_ids.append(pid)
                for oid in ordered_ids:
                    if oid != pid and (
                        f in changed_by_id.get(oid, ())
                        or pkg_entries_map[oid].get(f) == final_entries.get(f)
                    ):
                        if oid not in p_ancs:
                            culprit_ids.append(oid)

    if reverted_files:
        rev_files = sorted(set(reverted_files))
        victims = dedup_preserve(victim_ids)
        culprits = dedup_preserve([c for c in culprit_ids if c not in victims] or culprit_ids)
        failed_pid = culprits[-1] if culprits else victims[-1]
        conf_pkgs = dedup_preserve(victims + culprits)
        f_idx = ordered_ids.index(failed_pid)
        partial_sha = acc_before.get(failed_pid, root_base)
        git_run(repo_abs, "update-ref", "refs/factory/partial/" + eff_target, partial_sha)
        detail = (
            "Silent reversion detected on %s: package(s) %s overwrote or reverted changes from %s"
            % (", ".join(rev_files), ", ".join(culprits or [failed_pid]), ", ".join(victims))
        )
        conflict_doc = {
            "round": eff_round,
            "reason": "silent_reversion",
            "target_branch": eff_target,
            "base_sha": base_sha,
            "failed_package": failed_pid,
            "conflicting_packages": conf_pkgs,
            "conflicting_files": rev_files,
            "partial_head_sha": partial_sha,
            "theirs_sha": sha_by_id[failed_pid],
            "merge_base_sha": mb_map.get(failed_pid, root_base),
            "merged_packages": ordered_ids[:f_idx],
            "remaining_packages": ordered_ids[f_idx:],
            "details": detail,
        }
        cpath = write_consolidation_conflicts(run_abs, eff_round, conflict_doc)
        conflict_doc["conflicts_file"] = cpath
        return 2, conflict_doc

    for lwt in linked_target_wts:
        git_run(repo_abs, "worktree", "remove", "--force", lwt)
        if os.path.isdir(lwt):
            shutil.rmtree(lwt, ignore_errors=True)
    if linked_target_wts:
        git_run(repo_abs, "worktree", "prune")

    if checked_out_target:
        rc_sync, _, err_sync = git_run(repo_abs, "reset", "--hard", final_sha)
        if rc_sync != 0:
            return 1, {"ok": False, "error": "git reset --hard failed: " + err_sync.strip()}
    else:
        rc_ref, _, err_ref = git_run(repo_abs, "update-ref", "refs/heads/" + eff_target, final_sha)
        if rc_ref != 0:
            return 1, {"ok": False, "error": "git update-ref failed: " + err_ref.strip()}

    waves_doc["consolidated_sha"] = final_sha
    waves_doc["root_base_sha"] = root_base
    waves_doc["target_branch"] = eff_target
    write_whole(wpath, json.dumps(waves_doc, indent=2) + "\n")

    removed_wts = []
    if not keep_worktrees:
        removed_wts = cleanup_worktrees(run_abs, repo_abs)["removed"]

    return 0, {
        "ok": True,
        "target_branch": eff_target,
        "head_sha": final_sha,
        "base_sha": base_sha,
        "order": ordered_ids,
        "files_verified": len(verified_files),
        "removed_worktrees": removed_wts,
        "contracts_to_check": contracts_of(waves_doc),
    }


def contracts_of(doc):
    return sorted({c for p in doc.get("packages") or () if isinstance(p, dict) and p.get("status") != "skipped"
                   for c in p.get("contracts") or ()})


def record_packages(run_dir, raw_data, doc, group_count):
    """Log the spec-writer's split with the `why` it left in waves.raw.json; only in a run directory."""
    if not os.path.isfile(os.path.join(run_dir, "status.json")):
        return
    why = raw_data.get("why") if isinstance(raw_data, dict) else None
    whys = [why.strip()] if isinstance(why, str) and why.strip() else []
    whys += ["%s waits for %s: %s" % (p["id"], ", ".join(p["depends_on"]), p["waits_for"])
             for p in doc["packages"] if p["depends_on"] and p.get("waits_for")]
    whys += ["%s share a contract, %s" % (" and ".join(p["id"] for p in doc["packages"] if c in (p.get("contracts") or ())), c)
             for c in contracts_of(doc)]
    n = len(doc["packages"])
    decisionlib.log(
        run_dir, "spec", "agent", role="spec-writer", topic="packages", replace=True,
        round_n=decisionlib.load_status(run_dir).get("round"), question="One package or several?",
        choice="one package" if n == 1 else "%d packages in %d wave%s: %s" % (
            n, group_count, "" if group_count == 1 else "s", ", ".join(p["id"] for p in doc["packages"])),
        alternatives=["several packages" if n == 1 else "one package"], why="; ".join(whys) or None)


def cmd_normalise(a):
    in_path = expand_path(a.in_file)
    out_path = os.path.abspath(expand_path(a.out))
    spec_path = os.path.abspath(expand_path(a.spec)) if a.spec else None

    if not in_path or not os.path.exists(in_path):
        print("MISSING_INPUT %s" % (a.in_file or ""), file=sys.stderr)
        return 1
    try:
        with open(in_path, encoding="utf-8") as fh:
            raw_data = json.load(fh)
    except ValueError as exc:
        print("INVALID_JSON %s: %s" % (in_path, exc), file=sys.stderr)
        return 1

    doc, errors = normalise_waves(
        raw_data,
        out_path=out_path,
        spec_path=spec_path,
        max_files_arg=a.max_files,
    )
    if errors:
        for line in errors:
            print(line)
        return 1

    write_whole(out_path, json.dumps(doc, indent=2) + "\n")
    groups = sorted({p["parallel_group"] for p in doc["packages"]})
    record_packages(os.path.dirname(out_path), raw_data, doc, len(groups))
    out = {
        "ok": True,
        "packages": len(doc["packages"]),
        "groups": groups,
        "out": out_path,
    }
    out.update({k: v for k, v in (("contracts", contracts_of(doc)), ("warnings", tiny_packages(doc["packages"]))) if v})
    print(json.dumps(out, indent=2))
    return 0


def cmd_next(a):
    run_dir = os.path.abspath(expand_path(a.run))
    wpath = os.path.join(run_dir, "waves.json")
    if not os.path.exists(wpath):
        print("missing waves.json at " + wpath, file=sys.stderr)
        return 1
    doc = load_json(wpath, {})
    if not isinstance(doc, dict) or not isinstance(doc.get("packages"), list):
        print("invalid waves.json at " + wpath, file=sys.stderr)
        return 1
    print(json.dumps(compute_next(doc), indent=2))
    return 0


def cmd_mark(a):
    run_dir = os.path.abspath(expand_path(a.run))
    wpath = os.path.join(run_dir, "waves.json")
    if not os.path.exists(wpath):
        print("missing waves.json at " + wpath, file=sys.stderr)
        return 1
    doc = load_json(wpath, {})
    packages = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(packages, list):
        print("invalid waves.json at " + wpath, file=sys.stderr)
        return 1

    target = None
    for p in packages:
        if isinstance(p, dict) and p.get("id") == a.package:
            target = p
            break
    if target is None:
        print("unknown package %s in %s" % (a.package, wpath), file=sys.stderr)
        return 1

    target["status"] = a.status
    if a.branch is not None:
        target["branch"] = a.branch if a.branch != "" else None
    if a.handle is not None:
        target["task_handle"] = a.handle if a.handle != "" else None
    if a.pr is not None:
        target["pr_number"] = int(a.pr)
    if a.commit_sha is not None:
        if a.commit_sha != "":
            target["commit_sha"] = a.commit_sha.strip()
        else:
            target.pop("commit_sha", None)

    write_whole(wpath, json.dumps(doc, indent=2) + "\n")
    print(json.dumps(target, indent=2))
    return 0


def cmd_seed_wave(a):
    run_dir = os.path.abspath(expand_path(a.run))
    repo_dir = os.path.abspath(expand_path(a.repo, run_dir=run_dir))
    code, res = seed_wave_branch(
        run_dir,
        repo_dir,
        package_id=a.package,
        target_branch=a.target_branch,
        base_name=a.base,
        branch_name=a.branch,
        worktree_path=a.worktree,
        round_n=a.round,
    )
    if code == 1 and res.get("error"):
        print(res["error"], file=sys.stderr)
    print(json.dumps(res, indent=2))
    return code


def cmd_consolidate(a):
    run_dir = os.path.abspath(expand_path(a.run))
    repo_dir = os.path.abspath(expand_path(a.repo, run_dir=run_dir))
    code, res = consolidate_waves(
        run_dir,
        repo_dir,
        target_branch=a.target_branch,
        base_name=a.base,
        round_n=a.round,
        keep_worktrees=bool(a.keep_worktrees),
    )
    if code == 1 and res.get("error"):
        print(res["error"], file=sys.stderr)
    print(json.dumps(res, indent=2))
    return code


# ---------------------------------------------------------------- Out-of-scope finding filter

REPO_FILE_EXTS = frozenset((
    "py", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "mts", "cts",
    "java", "kt", "kts", "scala", "groovy", "go", "rs", "rb", "php",
    "cs", "fs", "swift", "c", "cc", "cpp", "cxx", "h", "hh", "hpp",
    "m", "mm", "zig", "lua", "pl", "pm", "r", "jl", "ex", "exs",
    "erl", "hrl", "clj", "hs", "ml", "mli", "elm", "dart", "vue",
    "svelte", "astro", "sh", "bash", "zsh", "ps1", "sql", "graphql",
    "gql", "proto", "thrift", "sol", "html", "htm", "css", "scss",
    "sass", "less", "md", "mdx", "rst", "adoc", "txt", "svg",
    "json", "jsonc", "yaml", "yml", "toml", "ini", "cfg", "conf",
    "xml", "gradle", "props", "properties", "cmake", "mk", "bzl",
    "bazel", "nix", "tf", "tfvars", "hcl", "lock", "sum", "mod",
))

EXTENSIONLESS_REPO_BASENAMES = frozenset((
    "Makefile", "Dockerfile", "Containerfile", "BUILD", "WORKSPACE",
    "OWNERS", "CODEOWNERS", "Gemfile", "Rakefile",
))

RESERVED_BARE_STATE_FILES = frozenset((
    "spec.md", "spec-impl-notes.md", "intake.md", "context.md",
    "status.json", "config.json", "waves.json", "waves.raw.json",
    "costs.json", "ledger.json", "pr.md", "sanity.md", "escalation.md",
    "summary.md", "qa.md", "qa-kill.md", "qa-flaky.md", "builder.md",
    "security.md", "ux.md", "mutation.md", "burn-in.md", "deferred.md",
    "deferred-findings.md", "profile.md", "pain_points.json",
    "split-plan.json", "slices.json", "train.json", "checks.json", "decisions.jsonl", "suite.json", "findings.json", "integration.md",
    "red.json", "soak.json", "consolidation-conflicts.json",
))

STATE_REL_PATH_RE = re.compile(
    r"^(?:build/round-\d+/|verification/(?:round-\d+|ledger\.json$|deferred-findings\.md$|"
    r"baseline-round-\d+|plan-round-\d+|clusters-round-\d+|red\.json$|soak\.json$)|"
    r"history/spec-round-\d+\.md$|intent/checks-round-\d+\.md$|"
    r"nurse/(?:log|failure-\d+|ci-findings|review-findings)\.md$|"
    r"sentinel/(?:log|anomaly-\d+)\.md$|waves/wt-|build/suite\.json$|contracts/)"
)

MIME_LIKE_RE = re.compile(r"^(?:application|text|image|audio|video|multipart)/[a-z0-9.+-]+$", re.I)
LINE_COL_SUFFIX_RE = re.compile(r"(?::\d+(?:-\d+)?(?::\d+)?|#L\d+(?:-L\d+)?)$")
URL_SPAN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
BACKTICK_SPAN_RE = re.compile(r"`([^`\n]+)`")
DIR_PATH_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.\\/$~:-])(?:\.[\\/])?([A-Za-z0-9_.-]+(?:[\\/][A-Za-z0-9_.-]+)+)"
    r"((?::\d+(?:-\d+)?(?::\d+)?|#L\d+(?:-L\d+)?)?)(?![A-Za-z0-9_.\\/-])"
)
DOT_REL_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_.\\/$~:-])\.(?:[\\/])([A-Za-z0-9_.-]+\.[A-Za-z][A-Za-z0-9]{0,9})"
    r"((?::\d+(?:-\d+)?(?::\d+)?|#L\d+(?:-L\d+)?)?)(?![A-Za-z0-9_.\\/-])"
)
BARE_FILE_LINE_RE = re.compile(
    r"(?<![A-Za-z0-9_.\\/$~:-])(?:\.[\\/])?([A-Za-z0-9_.-]+\.[A-Za-z][A-Za-z0-9]{0,9})"
    r"(?::\d+(?:-\d+)?(?::\d+)?|#L\d+(?:-L\d+)?)(?![A-Za-z0-9_.\\/-])"
)
MD_FINDING_HEAD_RE = re.compile(r"^###\s+(F-[A-Za-z0-9_-]+)\b(.*)$")
FENCE_RE = re.compile(r"^ {0,3}(?:```|~~~)")

PRE_PR_PROCEDURAL_RES = (
    re.compile(r"\bbranch\s+(?:has\s+|is\s+|was\s+)?not\s+(?:yet\s+)?(?:been\s+)?pushed\b", re.I),
    re.compile(
        r"\b(?:branch|commits?|changes?|head|ref)\b[^\n.;]{0,30}"
        r"\b(?:(?:has|have|is|was|were)\s+not|hasn't|haven't|isn't|wasn't|weren't)\s+"
        r"(?:yet\s+)?(?:been\s+)?pushed\b", re.I,
    ),
    re.compile(
        r"\b(?:(?:has|have|is|was|were)\s+not|hasn't|haven't|isn't|wasn't|weren't)\s+"
        r"(?:yet\s+)?(?:been\s+)?pushed\s+to\s+(?:the\s+)?(?:remote|origin|upstream)\b", re.I,
    ),
    re.compile(r"\bnot\s+(?:yet\s+)?(?:been\s+)?pushed\s+to\s+(?:the\s+)?(?:remote|origin|upstream)\b", re.I),
    re.compile(r"\bunpushed(?:\s+(?:commits?|branch|changes?|head|ref))?\b", re.I),
    re.compile(r"\bno\s+(?:open(?:ed)?\s+)?(?:github\s+|gitlab\s+)?(?:pull\s+request|merge\s+request|pr)\b", re.I),
    re.compile(r"\bmissing\s+(?:an?\s+)?(?:open(?:ed)?\s+)?(?:pull\s+request|merge\s+request|pr)\b", re.I),
    re.compile(
        r"\b(?:pull\s+request|merge\s+request|pr)\b[^\n.;]{0,40}"
        r"\b(?:(?:has|is|was)\s+not|(?:hasn't|isn't|wasn't)|not)\s+(?:yet\s+)?(?:been\s+)?"
        r"(?:opened|created|raised|submitted)\b", re.I,
    ),
    re.compile(r"\bunopened\s+(?:pull\s+request|merge\s+request|pr)\b", re.I),
    re.compile(r"\bmissing\s+(?:a\s+)?remote\s+branch\b", re.I),
    re.compile(
        r"\bremote\s+branch\b[^\n.;]{0,40}\b(?:missing|does\s+not\s+exist|doesn't\s+exist|not\s+found|not\s+pushed)\b",
        re.I,
    ),
    re.compile(r"\blocal-only\s+branch\b", re.I),
)

REAL_CODE_DEFECT_RE = re.compile(
    r"\b(?:AssertionError|TypeError|ValueError|KeyError|IndexError|AttributeError|RuntimeError|"
    r"SyntaxError|ImportError|NameError|ZeroDivisionError|NullPointerException|ReferenceError|"
    r"Traceback|segfault|segmentation\s+fault|panic:|compile\s+error|syntax\s+error|"
    r"assertion\s+failed|failing\s+(?:test|assertion)|sql\s+injection|xss|csrf|ssrf|"
    r"command\s+injection|path\s+traversal|cors\s+origin|allow-origin)\b",
    re.I,
)


def _clean_repo_path_token(
    raw_tok, known_paths=frozenset(), from_backtick=False, has_line_suffix=False, has_dot_prefix=False,
):
    if not raw_tok or not isinstance(raw_tok, str):
        return None
    s = raw_tok.strip().strip("(),;\"'[]<>")
    if not s or s.startswith(("/", "\\", "~", "$", "-")):
        return None
    if "://" in s or s.startswith(("http:", "https:", "git@", "mailto:")):
        return None
    had_dot = bool(has_dot_prefix or s.startswith(("./", ".\\")))
    had_line = bool(has_line_suffix or LINE_COL_SUFFIX_RE.search(s))
    s = LINE_COL_SUFFIX_RE.sub("", s).rstrip(".:,;")
    norm = normalise_rel_path(s)
    if norm is None:
        return None
    if norm in known_paths:
        return norm
    if norm.startswith(("origin/", "refs/")):
        return None
    if MIME_LIKE_RE.match(norm):
        return None
    if STATE_REL_PATH_RE.search(norm):
        return None
    base = posixpath.basename(norm)
    if "/" not in norm:
        if base.lower() in RESERVED_BARE_STATE_FILES:
            return None
        if not from_backtick and not had_line and not had_dot:
            return None
    if base in EXTENSIONLESS_REPO_BASENAMES and ("/" in norm or had_dot):
        return norm
    root, ext = posixpath.splitext(base)
    ext_clean = ext[1:].lower() if ext.startswith(".") else ""
    if not root or not ext_clean or ext_clean not in REPO_FILE_EXTS:
        return None
    if re.match(r"^v?\d+(?:\.\d+)*$", root, re.I):
        return None
    return norm


def extract_cited_repo_paths(text, known_paths=frozenset()):
    """Extract normalised relative repository paths cited in backticks or path tokens."""
    if not text or not isinstance(text, str):
        return []
    found = []
    for m in BACKTICK_SPAN_RE.finditer(text):
        span = m.group(1)
        if "://" in span:
            span = URL_SPAN_RE.sub(" ", span)
        for tok in span.split():
            if "=" in tok and tok.startswith("-"):
                continue
            norm = _clean_repo_path_token(tok, known_paths=known_paths, from_backtick=True)
            if norm:
                found.append(norm)

    scrubbed = URL_SPAN_RE.sub(" ", text)
    for m in DIR_PATH_TOKEN_RE.finditer(scrubbed):
        cand = m.group(1) + (m.group(2) or "")
        norm = _clean_repo_path_token(
            cand, known_paths=known_paths, from_backtick=False, has_line_suffix=bool(m.group(2))
        )
        if norm:
            found.append(norm)
    for m in DOT_REL_FILE_RE.finditer(scrubbed):
        cand = m.group(1) + (m.group(2) or "")
        norm = _clean_repo_path_token(
            cand, known_paths=known_paths, from_backtick=False,
            has_line_suffix=bool(m.group(2)), has_dot_prefix=True,
        )
        if norm:
            found.append(norm)
    for m in BARE_FILE_LINE_RE.finditer(scrubbed):
        norm = _clean_repo_path_token(m.group(0), known_paths=known_paths, from_backtick=False, has_line_suffix=True)
        if norm:
            found.append(norm)
    return dedup_preserve(found)


def is_pre_pr_procedural_finding(text, cited_paths, category="", fid=""):
    if cited_paths:
        return False
    cat = (category or "").strip().lower()
    if cat == "security" or re.match(r"^F-[^-]+-sec(?:-\d+)?$", fid or "", re.I):
        return False
    body_lines = []
    for raw_line in (text or "").splitlines():
        ls = raw_line.strip()
        if ls.startswith("### "):
            continue
        if re.match(r"^-\s*(?:claim|category|severity|scope|triage|blocking)\s*:", ls, re.I):
            continue
        body_lines.append(raw_line)
    prose = "\n".join(body_lines) if body_lines else (text or "")
    if not any(pat.search(prose) for pat in PRE_PR_PROCEDURAL_RES):
        return False
    if REAL_CODE_DEFECT_RE.search(prose):
        return False
    return True


def _resolve_pre_pr_active(run_dir, pre_pr_flag=False):
    if pre_pr_flag:
        return True
    if not run_dir:
        return False
    status = load_json(os.path.join(run_dir, "status.json"), None)
    if not isinstance(status, dict):
        return False
    stage = status.get("stage")
    pr_obj = status.get("pr") if isinstance(status.get("pr"), dict) else {}
    return stage in ("prepare", "spec", "verify") and pr_obj.get("number") is None


def _load_wave_ownership(run_dir, package_id):
    """Return (err_or_None, target_files, target_claims, file_to_sibs, claim_to_sibs, known_paths)."""
    if not package_id or not run_dir:
        return None, set(), set(), {}, {}, frozenset()
    wpath = os.path.join(run_dir, "waves.json")
    if not os.path.exists(wpath):
        return None, set(), set(), {}, {}, frozenset()
    doc = load_json(wpath, None)
    pkgs = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(pkgs, list):
        return "invalid waves.json at " + wpath, set(), set(), {}, {}, frozenset()

    target_pkg = None
    for p in pkgs:
        if isinstance(p, dict) and p.get("id") == package_id:
            target_pkg = p
            break
    if target_pkg is None:
        return "unknown package %s in %s" % (package_id, wpath), set(), set(), {}, {}, frozenset()

    target_files = set()
    for f in target_pkg.get("files") or ():
        nf = normalise_rel_path(f)
        if nf:
            target_files.add(nf)
    target_claims = {str(c).strip() for c in (target_pkg.get("claims") or ()) if str(c).strip()}

    file_to_sibs = {}
    claim_to_sibs = {}
    all_known = set(target_files)
    for p in pkgs:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        if not pid or pid == package_id or p.get("status") == "skipped":
            continue
        for f in p.get("files") or ():
            nf = normalise_rel_path(f)
            if nf:
                all_known.add(nf)
                if nf not in target_files:
                    file_to_sibs.setdefault(nf, []).append(pid)
        for c in p.get("claims") or ():
            cs = str(c).strip()
            if cs and cs not in target_claims:
                claim_to_sibs.setdefault(cs, []).append(pid)

    return None, target_files, target_claims, file_to_sibs, claim_to_sibs, frozenset(all_known)


def _evaluate_finding_drop(
    fid, fp, text, cited_paths, cited_claims, category, summary,
    has_pkg_scope, target_files, target_claims, file_to_sibs, claim_to_sibs, pre_pr_active,
):
    sibling_files = set(file_to_sibs.keys())
    sibling_claims = set(claim_to_sibs.keys())

    if has_pkg_scope and cited_paths and set(cited_paths).issubset(sibling_files):
        owners = dedup_preserve([pid for path in cited_paths for pid in file_to_sibs.get(path, ())])
        return {
            "id": fid,
            "fingerprint": fp,
            "reason": "exclusive_to_sibling_package",
            "cited_paths": list(cited_paths),
            "owning_packages": owners,
            "summary": summary,
        }

    if pre_pr_active and is_pre_pr_procedural_finding(text, cited_paths, category=category, fid=fid):
        return {
            "id": fid,
            "fingerprint": fp,
            "reason": "pre_pr_procedural",
            "cited_paths": [],
            "owning_packages": [],
            "summary": summary,
        }

    if (
        has_pkg_scope
        and not cited_paths
        and cited_claims
        and set(cited_claims).issubset(sibling_claims)
    ):
        owners = dedup_preserve([pid for cid in cited_claims for pid in claim_to_sibs.get(cid, ())])
        return {
            "id": fid,
            "fingerprint": fp,
            "reason": "exclusive_to_sibling_package",
            "cited_paths": [],
            "owning_packages": owners,
            "summary": summary,
        }

    return None


def _parse_md_finding_meta(fid, header_rest, block_lines, known_paths):
    fp_m = re.search(r"\bfingerprint:\s*(\S+)", header_rest)
    fp = fp_m.group(1).strip() if fp_m else ""
    claims = []
    category = ""
    observed = ""
    reason_line = ""
    for l in block_lines[1:]:
        ls = l.strip()
        cm = re.match(r"^-\s*claim\s*:\s*(.+)$", ls, re.I)
        if cm:
            claim_seg = re.split(r"\s{2,}(?:category|severity|scope|triage)\s*:", cm.group(1), maxsplit=1)[0]
            claims.extend(re.findall(r"\bC\d+\b", claim_seg))
        cat_m = re.search(r"(?:^-\s*|\s{2,})category\s*:\s*([A-Za-z0-9_-]+)", ls, re.I)
        if cat_m and not category:
            category = cat_m.group(1).strip()
        obs_m = re.search(r"(?:^-\s*|\s{2,})observed\s*:\s*(.+)$", ls, re.I)
        if obs_m and not observed:
            observed = obs_m.group(1).strip()
        rsn_m = re.match(r"^-\s*reason\s*:\s*(.+)$", ls, re.I)
        if rsn_m and not reason_line:
            reason_line = rsn_m.group(1).strip()

    full_text = "\n".join(block_lines)
    cited_paths = extract_cited_repo_paths(full_text, known_paths=known_paths)
    raw_sum = observed or reason_line or header_rest.strip() or fid
    summary = re.sub(r"\s+", " ", raw_sum).strip()[:160]
    return fp, dedup_preserve(claims), category, cited_paths, summary, full_text


def _filter_markdown_findings(
    text, has_pkg_scope, target_files, target_claims, file_to_sibs, claim_to_sibs, known_paths, pre_pr_active,
):
    lines = text.splitlines()
    n = len(lines)
    kept_lines = []
    kept_items = []
    dropped = []
    existing_audit_lines = []
    kept_count = 0

    i = 0
    in_fence = False
    while i < n:
        line = lines[i]
        if FENCE_RE.match(line):
            in_fence = not in_fence
            kept_lines.append(line)
            i += 1
            continue
        if not in_fence and line.strip() == "## Filtered out of scope":
            j = i + 1
            aud_fence = False
            while j < n:
                lj = lines[j]
                if FENCE_RE.match(lj):
                    aud_fence = not aud_fence
                elif not aud_fence and re.match(r"^#{1,2}\s+", lj):
                    break
                if lj.strip():
                    existing_audit_lines.append(lj)
                j += 1
            while kept_lines and not kept_lines[-1].strip() and j < n and not lines[j].strip():
                kept_lines.pop()
            i = j
            continue
        if not in_fence:
            hm = MD_FINDING_HEAD_RE.match(line)
            if hm:
                fid, hrest = hm.group(1), hm.group(2)
                j = i + 1
                blk_fence = False
                while j < n:
                    lj = lines[j]
                    if FENCE_RE.match(lj):
                        blk_fence = not blk_fence
                    elif not blk_fence and re.match(r"^#{1,3}\s+", lj):
                        break
                    j += 1
                block_lines = lines[i:j]
                fp, claims, cat, cpaths, summary, full_txt = _parse_md_finding_meta(
                    fid, hrest, block_lines, known_paths
                )
                drop_rec = _evaluate_finding_drop(
                    fid, fp, full_txt, cpaths, claims, cat, summary,
                    has_pkg_scope, target_files, target_claims, file_to_sibs, claim_to_sibs, pre_pr_active,
                )
                if drop_rec is not None:
                    dropped.append(drop_rec)
                    while kept_lines and not kept_lines[-1].strip() and j < n and not lines[j].strip():
                        kept_lines.pop()
                else:
                    kept_count += 1
                    kept_lines.extend(block_lines)
                    kept_items.append({
                        "id": fid,
                        "fingerprint": fp,
                        "claims": claims,
                        "category": cat,
                        "cited_paths": cpaths,
                        "summary": summary,
                    })
                i = j
                continue
        kept_lines.append(line)
        i += 1

    new_audit_bullets = []
    for d in dropped:
        parts = []
        if d["owning_packages"]:
            parts.append("packages: " + ", ".join(d["owning_packages"]))
        if d["cited_paths"]:
            parts.append("paths: " + ", ".join(d["cited_paths"]))
        if not parts:
            parts.append(d["summary"] or d["reason"])
        new_audit_bullets.append("- %s: %s (%s)" % (d["id"], d["reason"], "; ".join(parts)))

    combined_audit = dedup_preserve(existing_audit_lines + new_audit_bullets)
    if combined_audit:
        while kept_lines and not kept_lines[-1].strip():
            kept_lines.pop()
        if kept_lines:
            kept_lines.append("")
        kept_lines.append("## Filtered out of scope")
        kept_lines.extend(combined_audit)

    out_text = "\n".join(kept_lines) + "\n"
    return out_text, kept_items, kept_count, dropped


def _filter_json_findings(
    raw_json, has_pkg_scope, target_files, target_claims, file_to_sibs, claim_to_sibs, known_paths, pre_pr_active,
):
    if isinstance(raw_json, list):
        items = raw_json
    elif isinstance(raw_json, dict) and isinstance(raw_json.get("findings"), list):
        items = raw_json["findings"]
    else:
        raise ValueError("JSON findings input must be a list or an object with a 'findings' list")

    kept = []
    dropped = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            kept.append(item)
            continue
        fid = str(item.get("id") or ("F-%d" % idx)).strip()
        fp = str(item.get("fingerprint") or item.get("fp") or "").strip()
        category = str(item.get("category") or "").strip()

        claims = []
        for ck in ("claim", "claims"):
            cval = item.get(ck)
            if isinstance(cval, str):
                claims.extend(re.findall(r"\bC\d+\b", cval))
            elif isinstance(cval, list):
                for el in cval:
                    if isinstance(el, str):
                        claims.extend(re.findall(r"\bC\d+\b", el))
        claims = dedup_preserve(claims)

        explicit_paths = []
        for pk in ("file", "path"):
            pval = item.get(pk)
            if isinstance(pval, str):
                nf = _clean_repo_path_token(pval, known_paths=known_paths, from_backtick=True)
                if nf:
                    explicit_paths.append(nf)
        for pk in ("files", "paths", "cited_paths"):
            pval = item.get(pk)
            if isinstance(pval, list):
                for el in pval:
                    if isinstance(el, str):
                        nf = _clean_repo_path_token(el, known_paths=known_paths, from_backtick=True)
                        if nf:
                            explicit_paths.append(nf)

        text_chunks = []
        for tk in ("title", "summary", "observed", "expected", "repro", "reason", "message", "description", "note"):
            tval = item.get(tk)
            if isinstance(tval, str) and tval.strip():
                text_chunks.append(tval.strip())
        combined_text = "\n".join(text_chunks)
        cited_paths = dedup_preserve(explicit_paths + extract_cited_repo_paths(combined_text, known_paths=known_paths))

        raw_sum = (
            item.get("summary") or item.get("observed") or item.get("title")
            or item.get("message") or item.get("description") or item.get("reason") or fid
        )
        summary = re.sub(r"\s+", " ", str(raw_sum)).strip()[:160]

        drop_rec = _evaluate_finding_drop(
            fid, fp, combined_text, cited_paths, claims, category, summary,
            has_pkg_scope, target_files, target_claims, file_to_sibs, claim_to_sibs, pre_pr_active,
        )
        if drop_rec is not None:
            dropped.append(drop_rec)
        else:
            kept.append(item)

    return kept, len(kept), dropped


def filter_findings_file(run_dir, in_path, out_path, package_id=None, log_path=None, pre_pr=False):
    if not in_path or not os.path.exists(in_path):
        return 1, {"error": "missing input findings file at " + str(in_path or "")}

    err, target_files, target_claims, file_to_sibs, claim_to_sibs, known_paths = _load_wave_ownership(
        run_dir, package_id
    )
    if err:
        return 1, {"error": err}

    has_pkg_scope = bool(package_id and os.path.exists(os.path.join(run_dir, "waves.json")))
    pre_pr_active = _resolve_pre_pr_active(run_dir, pre_pr_flag=pre_pr)

    with open(in_path, encoding="utf-8") as fh:
        raw_text = fh.read()

    stripped = raw_text.lstrip()
    in_is_json = in_path.lower().endswith(".json")
    parsed_json = None
    if in_is_json:
        try:
            parsed_json = json.loads(raw_text)
        except ValueError as exc:
            return 1, {"error": "invalid JSON in %s: %s" % (in_path, exc)}
    elif stripped.startswith(("{", "[")):
        try:
            cand = json.loads(raw_text)
            if isinstance(cand, (list, dict)):
                parsed_json = cand
                in_is_json = True
        except ValueError:
            pass

    if in_is_json:
        try:
            kept_items, kept_count, dropped = _filter_json_findings(
                parsed_json, has_pkg_scope, target_files, target_claims,
                file_to_sibs, claim_to_sibs, known_paths, pre_pr_active,
            )
        except ValueError as exc:
            return 1, {"error": str(exc)}
        out_payload = {
            "findings": kept_items,
            "kept_count": kept_count,
            "dropped_count": len(dropped),
            "filtered_out_of_scope": dropped,
        }
        write_whole(out_path, json.dumps(out_payload, indent=2) + "\n")
    else:
        md_out, kept_items, kept_count, dropped = _filter_markdown_findings(
            raw_text, has_pkg_scope, target_files, target_claims,
            file_to_sibs, claim_to_sibs, known_paths, pre_pr_active,
        )
        if out_path.lower().endswith(".json"):
            out_payload = {
                "findings": kept_items,
                "markdown": md_out,
                "kept_count": kept_count,
                "dropped_count": len(dropped),
                "filtered_out_of_scope": dropped,
            }
            write_whole(out_path, json.dumps(out_payload, indent=2) + "\n")
        else:
            write_whole(out_path, md_out)

    if log_path:
        log_payload = {
            "kept_count": kept_count,
            "dropped_count": len(dropped),
            "filtered_out_of_scope": dropped,
        }
        write_whole(log_path, json.dumps(log_payload, indent=2) + "\n")

    return 0, {
        "kept_count": kept_count,
        "dropped_count": len(dropped),
        "filtered_out_of_scope": dropped,
        "out": out_path,
    }


def cmd_filter_findings(a):
    run_dir = os.path.abspath(expand_path(a.run))
    in_path = os.path.abspath(expand_path(a.in_file, run_dir=run_dir))
    out_path = os.path.abspath(expand_path(a.out, run_dir=run_dir))
    log_path = os.path.abspath(expand_path(a.log, run_dir=run_dir)) if a.log else None
    code, res = filter_findings_file(
        run_dir,
        in_path=in_path,
        out_path=out_path,
        package_id=a.package,
        log_path=log_path,
        pre_pr=bool(a.pre_pr),
    )
    if code != 0 and res.get("error"):
        print(res["error"], file=sys.stderr)
        return code
    print(json.dumps(res, indent=2))
    return 0


def cmd_cleanup_worktrees(a):
    run_dir = expand_path(a.run)
    repo_dir = expand_path(a.repo, run_dir=run_dir)
    res = cleanup_worktrees(run_dir, repo_dir, role=a.role, dry_run=bool(a.dry_run))
    print(json.dumps(res, indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_norm = sub.add_parser(
        "normalise",
        aliases=["normalize"],
        help="validate and wire parallel_group -> depends_on into waves.json",
    )
    p_norm.add_argument("--in", dest="in_file", required=True, help="input raw packages JSON file")
    p_norm.add_argument("--out", required=True, help="output waves.json path")
    p_norm.add_argument("--spec", help="optional spec.md path to validate live claims")
    p_norm.add_argument("--max-files", type=int, help="maximum files per package (default 15)")
    p_norm.set_defaults(fn=cmd_normalise)

    p_next = sub.add_parser("next", help="compute ready wave batch from RUN/waves.json")
    p_next.add_argument("--run", required=True, help="ticket run directory")
    p_next.set_defaults(fn=cmd_next)

    p_mark = sub.add_parser("mark", help="atomically update one package in RUN/waves.json")
    p_mark.add_argument("--run", required=True, help="ticket run directory")
    p_mark.add_argument("--package", required=True, help="package id (e.g. P1)")
    p_mark.add_argument("--status", required=True, choices=VALID_STATUSES)
    p_mark.add_argument("--branch", help="git branch name for this package")
    p_mark.add_argument("--handle", help="task or subagent handle")
    p_mark.add_argument("--pr", type=int, help="associated PR number")
    p_mark.add_argument("--commit-sha", help="optional resolved commit SHA for this package")
    p_mark.set_defaults(fn=cmd_mark)

    p_seed = sub.add_parser(
        "seed-wave",
        aliases=["seed"],
        help="seed a wave package branch (and optional worktree) from settled depends_on ancestors",
    )
    p_seed.add_argument("--run", required=True, help="ticket run directory")
    p_seed.add_argument("--repo", required=True, help="main repository checkout path")
    p_seed.add_argument("--package", required=True, help="package id (e.g. P2)")
    p_seed.add_argument("--target-branch", help="target branch name (default: status.branch.name)")
    p_seed.add_argument("--base", help="base branch name (default: status.repo.base or auto)")
    p_seed.add_argument("--branch", help="override wave branch name (default: <target>-wave-<id>)")
    p_seed.add_argument("--worktree", help="optional worktree path to create/reset on the wave branch")
    p_seed.add_argument("--round", type=int, help="round number (default: status.round or 1)")
    p_seed.set_defaults(fn=cmd_seed_wave)

    p_cons = sub.add_parser(
        "consolidate",
        help="topologically consolidate done wave branches onto target branch",
    )
    p_cons.add_argument("--run", required=True, help="ticket run directory")
    p_cons.add_argument("--repo", required=True, help="main repository checkout path")
    p_cons.add_argument("--target-branch", help="target branch name (default: status.branch.name)")
    p_cons.add_argument("--base", help="base branch name (default: status.repo.base or auto)")
    p_cons.add_argument("--round", type=int, help="round number (default: status.round or 1)")
    p_cons.add_argument("--keep-worktrees", action="store_true", help="do not prune finished wave worktrees")
    p_cons.set_defaults(fn=cmd_consolidate)

    p_filt = sub.add_parser(
        "filter-findings",
        help="drop sibling-package-only and pre-PR procedural false-positive findings",
    )
    p_filt.add_argument("--run", required=True, help="ticket run directory")
    p_filt.add_argument("--package", help="target wave package id (e.g. P1)")
    p_filt.add_argument("--in", dest="in_file", required=True, help="input findings Markdown or JSON file")
    p_filt.add_argument("--out", required=True, help="output filtered Markdown or JSON file")
    p_filt.add_argument("--log", help="optional JSON audit log output path")
    p_filt.add_argument("--pre-pr", action="store_true", help="force pre-PR procedural false-positive filter on")
    p_filt.set_defaults(fn=cmd_filter_findings)

    p_clean = sub.add_parser("cleanup-worktrees", help="prune finished wave and scratch worktrees")
    p_clean.add_argument("--run", required=True, help="ticket run directory")
    p_clean.add_argument("--repo", required=True, help="main repository checkout path")
    p_clean.add_argument("--role", help="check whether role requires an extra worktree")
    p_clean.add_argument("--dry-run", action="store_true", help="report targets without removing")
    p_clean.set_defaults(fn=cmd_cleanup_worktrees)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
