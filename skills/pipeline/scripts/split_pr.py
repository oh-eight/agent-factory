#!/usr/bin/env python3
"""Post-build CODEOWNERS / OWNERS stacked PR splitter and minimal reviewer router.

Subcommands:
  plan          Parse owner files, co-locate tests, compute slices and minimal reviewers
  apply         Materialize stacked git branches via clean index plumbing and verify tip tree
  render-stack  Stamp PR numbers/URLs/states onto slices.json and refresh ## Stack blocks
"""
import argparse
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

CODEOWNERS_LOCATIONS = (
    ".github/CODEOWNERS",
    "CODEOWNERS",
    ".gitlab/CODEOWNERS",
    "docs/CODEOWNERS",
)

TEST_DIR_NAMES = frozenset((
    "test", "tests", "__tests__", "spec", "specs",
    "testdata", "fixture", "fixtures", "__fixtures__", "__mocks__",
))

GENERIC_ROOT_DIRS = frozenset((
    "src", "lib", "pkg", "app", "packages", "modules", "internal",
))

FOUNDATIONAL_SEGMENTS = frozenset((
    "shared", "common", "schema", "schemas", "proto", "protos",
    "models", "model", "types", "config", "configs", "core",
    "lib", "libs", "db", "migrations", "storage",
))

MIDDLE_SEGMENTS = frozenset((
    "services", "service", "api", "handlers", "handler",
    "controllers", "controller", "server", "backend",
    "workers", "worker", "scripts", "middleware",
))

SURFACE_SEGMENTS = frozenset((
    "cli", "cmd", "ui", "web", "frontend", "client",
    "views", "pages", "components",
))

DOCS_SEGMENTS = frozenset(("docs", "doc"))

FOUNDATIONAL_FILES = frozenset((
    "pyproject.toml", "setup.py", "setup.cfg", "package.json",
    "tsconfig.json", "go.mod", "go.sum", "cargo.toml", "makefile",
))


# ---------------------------------------------------------------- IO & paths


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


def find_factory_home(path_hint):
    if not path_hint:
        home = os.environ.get("HOME") or os.path.expanduser("~")
        return os.path.join(home, ".factory")
    parent = os.path.dirname(os.path.abspath(path_hint))
    if os.path.basename(parent) in ("_epics", "_drafts"):
        return os.path.dirname(parent)
    return parent


def expand_path(raw, run_dir=None):
    if not raw or not isinstance(raw, str):
        return None
    home = os.environ.get("HOME") or os.path.expanduser("~")
    factory_home = os.environ.get("FACTORY_HOME")
    if not factory_home:
        factory_home = find_factory_home(run_dir)
    out = raw.replace("${FACTORY_HOME}", factory_home).replace("$FACTORY_HOME", factory_home)
    out = out.replace("${HOME}", home).replace("$HOME", home)
    return os.path.expanduser(out)


def portable_path(path):
    if not path:
        return path
    ap = os.path.abspath(path)
    home = os.environ.get("HOME")
    if home:
        home_norm = os.path.abspath(home)
        if ap == home_norm:
            return "$HOME"
        if ap.startswith(home_norm + os.sep):
            return "$HOME" + ap[len(home_norm):]
    return ap


def dedup_preserve(items):
    seen = set()
    out = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


# ---------------------------------------------------------------- Git helpers


def git_run(repo_path, *args, env=None, binary=False):
    run_env = None
    if env is not None:
        run_env = os.environ.copy()
        run_env.update(env)
    try:
        r = subprocess.run(
            ["git", "-C", repo_path] + list(args),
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


def resolve_base_and_head(repo_path, base_name, head_name="HEAD"):
    """Return (clean_base_name, base_ref, base_sha, head_sha) or raise ValueError."""
    raw_in = (base_name or "").strip()
    if not raw_in or raw_in.lower() == "auto":
        raw_base = detect_default_base(repo_path)
    else:
        raw_base = raw_in
    if raw_base.startswith("refs/heads/"):
        raw_base = raw_base[len("refs/heads/"):]
    if raw_base.startswith("origin/"):
        clean_base = raw_base[len("origin/"):]
        candidates = [raw_base, clean_base]
    else:
        clean_base = raw_base
        candidates = ["origin/" + raw_base, raw_base]

    base_ref = None
    for cand in candidates:
        code, out, _ = git_run(repo_path, "rev-parse", "--verify", "--quiet", cand + "^{commit}")
        if code == 0 and out.strip():
            base_ref = cand
            break
    if not base_ref:
        raise ValueError("cannot resolve base ref %r in %s" % (base_name, repo_path))

    hcode, hout, herr = git_run(repo_path, "rev-parse", "--verify", "--quiet", head_name + "^{commit}")
    if hcode != 0 or not hout.strip():
        raise ValueError("cannot resolve head ref %r: %s" % (head_name, herr.strip()))
    head_sha = hout.strip()

    mb_code, mb_out, mb_err = git_run(repo_path, "merge-base", base_ref, head_sha)
    if mb_code != 0 or not mb_out.strip():
        raise ValueError("cannot compute merge-base(%s, %s): %s" % (base_ref, head_name, mb_err.strip()))
    base_sha = mb_out.strip()
    return clean_base, base_ref, base_sha, head_sha


def read_repo_file(repo_path, rev, rel_path, fallback_fs=True):
    """Read UTF-8 text of rel_path from git tree at rev, with optional filesystem fallback."""
    norm = rel_path.strip("/")
    if rev and repo_path:
        tcode, tout, _ = git_run(repo_path, "cat-file", "-t", "%s:%s" % (rev, norm))
        if tcode == 0 and tout.strip() == "blob":
            scode, sout, _ = git_run(repo_path, "show", "%s:%s" % (rev, norm), binary=True)
            if scode == 0:
                return sout.decode("utf-8", errors="replace")
    if fallback_fs and repo_path:
        fs_path = os.path.join(repo_path, *norm.split("/"))
        if os.path.isfile(fs_path):
            with open(fs_path, encoding="utf-8", errors="replace") as fh:
                return fh.read()
    return None


def diff_changed_files(repo_path, base_sha, head_sha):
    """Return (sorted_changed_files, rename_pairs) across base_sha..head_sha."""
    code, out, err = git_run(
        repo_path, "diff", "--name-only", "--no-renames", "-z", "%s..%s" % (base_sha, head_sha), binary=True
    )
    if code != 0:
        raise ValueError("git diff failed: %s" % err.decode("utf-8", errors="replace").strip())
    files = sorted({
        entry.decode("utf-8", errors="replace")
        for entry in out.split(b"\x00")
        if entry
    })

    renames = []
    rcode, rout, _ = git_run(
        repo_path, "diff", "--name-status", "-M", "-z", "%s..%s" % (base_sha, head_sha), binary=True
    )
    if rcode == 0 and rout:
        tokens = [t.decode("utf-8", errors="replace") for t in rout.split(b"\x00") if t]
        idx = 0
        while idx < len(tokens):
            st = tokens[idx]
            if st.startswith("R") and idx + 2 < len(tokens):
                renames.append((tokens[idx + 1], tokens[idx + 2]))
                idx += 3
            elif st.startswith("C") and idx + 2 < len(tokens):
                idx += 3
            else:
                idx += 2
    return files, renames


def read_tree_entries(repo_path, treeish):
    """Return {rel_path: (mode, obj_type, sha)} for every entry in treeish."""
    code, out, err = git_run(repo_path, "ls-tree", "-r", "-z", treeish, binary=True)
    if code != 0:
        raise ValueError("git ls-tree failed: %s" % err.decode("utf-8", errors="replace").strip())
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
            entries[path] = (parts[0], parts[1], parts[2])
    return entries


# ---------------------------------------------------------------- Owner handles & globs


HANDLE_RE = re.compile(
    r"^(?:@[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*|[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_.-]+)*)$"
)


def canonical_owner_key(handle):
    s = (handle or "").strip()
    if not s:
        return ""
    if s.startswith("@"):
        return s[1:].lower()
    return s.lower()


def is_valid_owner_handle(token):
    s = (token or "").strip()
    if not s or s.startswith("#"):
        return False
    if s.lower() in ("set", "noparent", "include", "per-file", "true", "false", "none"):
        return False
    return bool(HANDLE_RE.match(s))


class OwnerRegistry(object):
    """Normalises owner handles case-insensitively while preserving display strings."""

    def __init__(self):
        self._display = {}

    def register(self, raw_handle):
        h = (raw_handle or "").strip()
        key = canonical_owner_key(h)
        if not key:
            return ""
        prev = self._display.get(key)
        if prev is None:
            self._display[key] = h
        elif not prev.startswith("@") and h.startswith("@") and "@" not in prev:
            self._display[key] = h
        return key

    def display(self, key):
        return self._display.get(key, key)

    def display_list(self, keys):
        out = []
        seen = set()
        for k in keys:
            if k and k not in seen:
                seen.add(k)
                out.append(self.display(k))
        return out


def _compile_segment(seg):
    if seg == "*":
        return "[^/]+"
    buf = []
    i = 0
    n = len(seg)
    while i < n:
        ch = seg[i]
        if ch == "*":
            while i + 1 < n and seg[i + 1] == "*":
                i += 1
            buf.append("[^/]*")
        elif ch == "?":
            buf.append("[^/]")
        elif ch == "[":
            end = seg.find("]", i + 1)
            if end > i + 1:
                inner = seg[i + 1:end]
                if inner.startswith("!"):
                    inner = "^" + inner[1:]
                buf.append("[" + inner + "]")
                i = end
            else:
                buf.append(re.escape(ch))
        else:
            buf.append(re.escape(ch))
        i += 1
    return "".join(buf)


def compile_codeowners_pattern(pattern):
    """Compile a CODEOWNERS / gitignore-style glob pattern into a regex over repo-relative POSIX paths."""
    if not pattern:
        return None
    pat = pattern
    dir_only = pat.endswith("/")
    if dir_only:
        pat = pat.rstrip("/")
        if not pat:
            return None

    if pat.startswith("/"):
        anchored = True
        pat = pat.lstrip("/")
        if not pat:
            return None
    elif "/" in pat:
        anchored = True
    else:
        anchored = False

    raw_segments = [s for s in pat.split("/") if s != ""]
    if not raw_segments:
        return None

    segments = []
    for s in raw_segments:
        if s == "**" and segments and segments[-1] == "**":
            continue
        segments.append(s)

    last_seg = segments[-1]
    last_has_wild = any(c in last_seg for c in ("*", "?", "["))

    if segments == ["**"]:
        return re.compile(r"^.+$")

    pieces = ["^" if anchored else r"(?:^|.*/)"]
    idx = 0
    total = len(segments)
    while idx < total:
        seg = segments[idx]
        if seg == "**":
            if idx == 0 and idx + 1 < total:
                pieces.append(r"(?:.+/)?")
            elif idx == total - 1:
                pieces.append(r"/.*")
            else:
                pieces.append(r"/(?:.+/)?")
        else:
            if idx > 0 and segments[idx - 1] != "**":
                pieces.append("/")
            pieces.append(_compile_segment(seg))
        idx += 1

    if dir_only:
        pieces.append(r"/.+$")
    elif not last_has_wild and segments[-1] != "**":
        pieces.append(r"(?:/.*)?$")
    else:
        pieces.append("$")

    return re.compile("".join(pieces))


# ---------------------------------------------------------------- CODEOWNERS parser


SECTION_HEADER_RE = re.compile(r"^\^?\[([^\]]+)\](?:\[\d+\])?(.*)$")


def tokenize_codeowners_line(line):
    """Split a CODEOWNERS rule line into unescaped tokens, stopping at unescaped `#` comments."""
    s = line.lstrip()
    if not s or s.startswith("#"):
        return []
    tokens = []
    cur = []
    in_token = False
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            cur.append(s[i + 1])
            in_token = True
            i += 2
            continue
        if ch in (" ", "\t"):
            if in_token:
                tokens.append("".join(cur))
                cur = []
                in_token = False
            i += 1
            continue
        if ch == "#" and not in_token:
            break
        cur.append(ch)
        in_token = True
        i += 1
    if in_token:
        tokens.append("".join(cur))
    return tokens


def parse_codeowners_text(text, registry=None):
    """Parse CODEOWNERS content into ordered rules: [{pattern, regex, owners, line_no, has_section_default}]."""
    reg = registry or OwnerRegistry()
    rules = []
    section_defaults = []

    for line_no, raw_line in enumerate((text or "").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        sec_m = SECTION_HEADER_RE.match(stripped)
        if sec_m:
            rest = sec_m.group(2)
            # Only treat as a GitLab section header if `]` is at EOL or followed by whitespace / `#`.
            if rest == "" or rest[0] in (" ", "\t", "#"):
                tail_tokens = tokenize_codeowners_line(rest)
                section_defaults = []
                for idx_tok, tok in enumerate(tail_tokens):
                    if is_valid_owner_handle(tok):
                        key = reg.register(tok)
                        if key:
                            section_defaults.append((key, line_no, idx_tok))
                continue

        tokens = tokenize_codeowners_line(raw_line)
        if not tokens:
            continue
        pat = tokens[0]
        rx = compile_codeowners_pattern(pat)
        if rx is None:
            continue

        explicit = []
        for idx_tok, tok in enumerate(tokens[1:]):
            if is_valid_owner_handle(tok):
                key = reg.register(tok)
                if key:
                    explicit.append((key, line_no, idx_tok))

        if explicit:
            eff_owners = explicit
        elif tokens[1:]:
            eff_owners = []
        elif section_defaults:
            eff_owners = list(section_defaults)
        else:
            # Explicit rule with zero owners clears CODEOWNERS ownership for matching paths.
            eff_owners = []

        rules.append({
            "pattern": pat,
            "regex": rx,
            "owners": eff_owners,
            "line_no": line_no,
        })
    return rules


def load_codeowners(repo_path, rev, registry=None, merge_all=False, locations=CODEOWNERS_LOCATIONS):
    """Discover and parse CODEOWNERS from standard locations. Returns (chosen_path, rules)."""
    reg = registry or OwnerRegistry()
    found_paths = []
    combined_rules = []
    line_offset = 0
    for loc in locations:
        content = read_repo_file(repo_path, rev, loc)
        if content is None:
            continue
        found_paths.append(loc)
        parsed = parse_codeowners_text(content, registry=reg)
        if line_offset:
            for r in parsed:
                r["line_no"] += line_offset
                r["owners"] = [(k, ln + line_offset, ti) for (k, ln, ti) in r["owners"]]
        combined_rules.extend(parsed)
        line_offset += len(content.splitlines()) + 1
        if not merge_all:
            break
    chosen = ",".join(found_paths) if found_paths else None
    return chosen, combined_rules


def match_codeowners(rules, rel_path):
    """Evaluate CODEOWNERS rules with last-matching-rule-wins semantics.

    Returns list of (canonical_key, rank_tuple) for rel_path.
    """
    matched = []
    for r in rules:
        if r["regex"].search(rel_path):
            matched = [(k, (1, 0, ln, ti)) for (k, ln, ti) in r["owners"]]
    return matched


# ---------------------------------------------------------------- Hierarchical OWNERS parser


YAML_OWNER_KEYS = frozenset(("owners", "approvers", "reviewers"))
YAML_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
PER_FILE_RE = re.compile(r"^per-file\s+(.+?)\s*=\s*(.+)$", re.I)


def _split_owner_tokens(raw_rhs):
    parts = []
    for chunk in raw_rhs.replace(",", " ").split():
        cleaned = chunk.strip().strip("\"'")
        if cleaned:
            parts.append(cleaned)
    return parts


def parse_owners_text(text, registry=None):
    """Parse a single OWNERS file.

    Returns {
      "noparent": bool,
      "owners": [(key, line_no, token_idx), ...],
      "per_file": [{"regex": rx, "noparent": bool, "owners": [(key, line_no, token_idx), ...]}, ...],
    }
    """
    reg = registry or OwnerRegistry()
    noparent = False
    dir_owners = []
    per_file_rules = []
    yaml_section = None

    for line_no, raw_line in enumerate((text or "").splitlines(), start=1):
        no_comment = raw_line.split("#", 1)[0].rstrip()
        stripped = no_comment.strip()
        if not stripped:
            continue

        if re.match(r"^set\s+noparent$", stripped, re.I):
            noparent = True
            yaml_section = None
            continue

        pf_m = PER_FILE_RE.match(stripped)
        if pf_m:
            yaml_section = None
            glob_str = pf_m.group(1).strip()
            rhs = pf_m.group(2).strip()
            rx = compile_codeowners_pattern("/" + glob_str.lstrip("/"))
            if rx is None:
                continue
            if re.match(r"^set\s+noparent$", rhs, re.I):
                per_file_rules.append({"regex": rx, "noparent": True, "owners": []})
            else:
                pf_owners = []
                for tidx, tok in enumerate(_split_owner_tokens(rhs)):
                    if is_valid_owner_handle(tok):
                        k = reg.register(tok)
                        if k:
                            pf_owners.append((k, line_no, tidx))
                per_file_rules.append({"regex": rx, "noparent": False, "owners": pf_owners})
            continue

        ym = YAML_KEY_RE.match(stripped)
        if ym and not stripped.startswith("@"):
            ykey = ym.group(1).lower()
            yval = ym.group(2).strip()
            if ykey in ("noparent", "no_parent_owners") and yval.lower() == "true":
                noparent = True
                yaml_section = None
                continue
            yaml_section = ykey
            if ykey in YAML_OWNER_KEYS and yval:
                if yval.startswith("[") and yval.endswith("]"):
                    yval = yval[1:-1]
                for tidx, tok in enumerate(_split_owner_tokens(yval)):
                    if is_valid_owner_handle(tok):
                        k = reg.register(tok)
                        if k:
                            dir_owners.append((k, line_no, tidx))
            continue

        if stripped.startswith("- ") or stripped == "-":
            item_val = stripped[1:].strip().strip("\"'")
            if yaml_section in YAML_OWNER_KEYS or yaml_section is None:
                for tidx, tok in enumerate(_split_owner_tokens(item_val)):
                    if is_valid_owner_handle(tok):
                        k = reg.register(tok)
                        if k:
                            dir_owners.append((k, line_no, tidx))
            continue

        yaml_section = None
        if stripped.lower().startswith(("include ", "file:")):
            continue
        for tidx, tok in enumerate(_split_owner_tokens(stripped)):
            if is_valid_owner_handle(tok):
                k = reg.register(tok)
                if k:
                    dir_owners.append((k, line_no, tidx))

    return {
        "noparent": noparent,
        "owners": dir_owners,
        "per_file": per_file_rules,
    }


def resolve_hierarchical_owners(rel_path, owners_loader):
    """Walk OWNERS from rel_path's directory up to repo root (nearest-first, stopping at noparent).

    Returns list of (canonical_key, rank_tuple).
    """
    parts = rel_path.strip("/").split("/")
    dirs = ["/".join(parts[:i]) for i in range(len(parts) - 1, -1, -1)]

    collected = []
    for d in dirs:
        depth = 0 if d == "" else len(d.split("/"))
        owners_path = "OWNERS" if d == "" else (d + "/OWNERS")
        parsed = owners_loader(owners_path)
        if parsed is None:
            continue

        rel_to_dir = rel_path if d == "" else rel_path[len(d) + 1:]
        pf_matched_owners = []
        pf_noparent = False
        for pf in parsed["per_file"]:
            if pf["regex"].search(rel_to_dir):
                if pf["noparent"]:
                    pf_noparent = True
                for (k, ln, ti) in pf["owners"]:
                    # Subtract 100000 from line_no rank so per-file beats directory-wide in same OWNERS.
                    pf_matched_owners.append((k, (0, -depth, ln - 100000, ti)))

        collected.extend(pf_matched_owners)
        if pf_noparent:
            break

        for (k, ln, ti) in parsed["owners"]:
            collected.append((k, (0, -depth, ln, ti)))

        if parsed["noparent"]:
            break

    return collected


class RepoOwnerResolver(object):
    """Combines hierarchical per-directory OWNERS and repo-level CODEOWNERS."""

    def __init__(self, repo_path, rev, base_rev=None, merge_codeowners=False):
        self.repo_path = repo_path
        self.rev = rev
        self.base_rev = base_rev
        self.registry = OwnerRegistry()
        self.codeowners_path, self.codeowners_rules = load_codeowners(
            repo_path, rev, registry=self.registry, merge_all=merge_codeowners
        )
        self._owners_cache = {}

    def _load_owners_at(self, owners_rel_path, use_base=False):
        cache_key = (owners_rel_path, bool(use_base))
        if cache_key in self._owners_cache:
            return self._owners_cache[cache_key]
        rev = self.base_rev if use_base else self.rev
        text = read_repo_file(self.repo_path, rev, owners_rel_path, fallback_fs=not use_base)
        parsed = parse_owners_text(text, registry=self.registry) if text is not None else None
        self._owners_cache[cache_key] = parsed
        return parsed

    def resolve_file(self, rel_path, exists_at_head=True):
        """Return (ordered_canonical_keys, {canonical_key: best_rank_tuple})."""
        hier = resolve_hierarchical_owners(
            rel_path, lambda p: self._load_owners_at(p, use_base=False)
        )
        if not hier and not exists_at_head and self.base_rev:
            hier = resolve_hierarchical_owners(
                rel_path, lambda p: self._load_owners_at(p, use_base=True)
            )
        co = match_codeowners(self.codeowners_rules, rel_path)

        ordered_keys = []
        ranks = {}
        for k, rtuple in (hier + co):
            if k not in ranks:
                ordered_keys.append(k)
                ranks[k] = rtuple
            elif rtuple < ranks[k]:
                ranks[k] = rtuple
        return ordered_keys, ranks


# ---------------------------------------------------------------- Test pairing & layers


def is_test_or_fixture(rel_path):
    parts = rel_path.split("/")
    dir_parts = [p.lower() for p in parts[:-1]]
    if any(d in TEST_DIR_NAMES for d in dir_parts):
        return True
    base = parts[-1]
    low = base.lower()
    if low.startswith(("test_", "test-")):
        return True
    if re.search(r"(?:_test|_tests|-test|-tests|_spec|-spec|_fixture|_fixtures)\.[^.]+$", low):
        return True
    if re.search(r"\.(?:test|spec|fixture|fixtures)\.[^.]+$", low):
        return True
    if re.match(r"^(?:Test[A-Z].*|.+Tests?)\.(?:java|kt|scala|cs|groovy)$", base):
        return True
    return False


def extract_stems(rel_path, is_test=False):
    base = posixpath.basename(rel_path)
    root, _ = posixpath.splitext(base)
    if not root:
        return set()
    if not is_test:
        stems = {root.lower()}
        if root.lower() in ("__init__", "index", "mod", "main"):
            parent = posixpath.basename(posixpath.dirname(rel_path)).lower()
            if parent and parent not in GENERIC_ROOT_DIRS:
                stems.add(parent)
        return stems

    stems = set()
    cur = root
    while True:
        nxt = re.sub(r"\.(?:test|spec|fixture|fixtures)$", "", cur, flags=re.I)
        if nxt == cur:
            break
        cur = nxt
    candidates = [cur]
    stripped = re.sub(r"^(?:test_|test-)", "", cur, flags=re.I)
    stripped = re.sub(r"(?:_tests?|-tests?|_specs?|-specs?|_fixtures?|-fixtures?)$", "", stripped, flags=re.I)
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


def logical_pkg_segments(rel_path):
    parts = [p.lower() for p in rel_path.split("/")[:-1] if p]
    filtered = [p for p in parts if p not in TEST_DIR_NAMES and p not in GENERIC_ROOT_DIRS]
    return filtered


def common_prefix_len(seq_a, seq_b):
    n = min(len(seq_a), len(seq_b))
    i = 0
    while i < n and seq_a[i] == seq_b[i]:
        i += 1
    return i


def match_test_to_source(test_path, source_files, src_meta):
    """Return best-matching changed source file for test_path, or None."""
    if not source_files:
        return None
    t_stems = extract_stems(test_path, is_test=True)
    t_pkg = logical_pkg_segments(test_path)
    t_dir_parts = test_path.split("/")[:-1]

    best_sf = None
    best_score = None

    for sf in source_files:
        s_stems, s_pkg, s_dir_parts = src_meta[sf]
        pkg_overlap = common_prefix_len(t_pkg, s_pkg)
        raw_dir_overlap = common_prefix_len(t_dir_parts, s_dir_parts)
        same_exact_dir = int(t_dir_parts == s_dir_parts and len(t_dir_parts) > 0)

        exact_stem = bool(t_stems & s_stems)
        prefix_stem = False
        if not exact_stem:
            for ts in t_stems:
                for ss in s_stems:
                    if len(ss) >= 3 and (ts.startswith(ss + "_") or ts.startswith(ss + "-")):
                        prefix_stem = True
                        break
                if prefix_stem:
                    break

        pkg_stem_match = bool(s_stems & set(t_pkg))

        if exact_stem:
            tier = 4
        elif prefix_stem:
            tier = 3
        elif pkg_stem_match or pkg_overlap > 0 or same_exact_dir:
            tier = 2
        else:
            continue

        # Higher tuple wins; negate sf index for deterministic lexicographical tie-break.
        score = (tier, pkg_overlap, same_exact_dir, raw_dir_overlap)
        if best_score is None or score > best_score:
            best_score = score
            best_sf = sf

    return best_sf


def build_atomic_units(changed_files, rename_pairs=()):
    """Group changed files into indivisible atomic units (renames, D/F replacements, source+test pairs)."""
    file_set = set(changed_files)
    parent_map = {f: f for f in changed_files}

    def find(x):
        while parent_map[x] != x:
            parent_map[x] = parent_map[parent_map[x]]
            x = parent_map[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent_map[rb] = ra
            else:
                parent_map[ra] = rb

    # 1. Pair git renames so old_path and new_path stay together.
    for old_p, new_p in rename_pairs:
        if old_p in file_set and new_p in file_set:
            union(old_p, new_p)

    # 2. Pair file <-> directory replacements (e.g. `foo` replaced by `foo/bar.py`),
    # checking path prefixes directly so siblings like `foo-bar.py` never cut short the scan.
    sorted_files = sorted(changed_files)
    for f in sorted_files:
        parts = f.split("/")
        for k in range(1, len(parts)):
            pref = "/".join(parts[:k])
            if pref in file_set:
                union(pref, f)

    source_files = [f for f in sorted_files if not is_test_or_fixture(f)]
    test_files = [f for f in sorted_files if is_test_or_fixture(f)]

    src_meta = {
        sf: (extract_stems(sf, is_test=False), logical_pkg_segments(sf), sf.split("/")[:-1])
        for sf in source_files
    }

    # 3. Pair each test/fixture file with its owning changed source file.
    unmatched_tests = []
    for tf in test_files:
        matched_sf = match_test_to_source(tf, source_files, src_meta)
        if matched_sf is not None:
            union(matched_sf, tf)
        else:
            unmatched_tests.append(tf)

    # If there is only a single source unit in the whole diff, attach shared test helpers (e.g. conftest.py).
    if source_files and unmatched_tests:
        src_roots = {find(sf) for sf in source_files}
        if len(src_roots) == 1:
            sole_src = source_files[0]
            for tf in unmatched_tests:
                union(sole_src, tf)

    clusters = {}
    for f in sorted_files:
        clusters.setdefault(find(f), []).append(f)

    units = []
    for root in sorted(clusters.keys()):
        u_files = sorted(clusters[root])
        u_sources = [f for f in u_files if not is_test_or_fixture(f)]
        u_tests = [f for f in u_files if is_test_or_fixture(f)]
        primary = u_sources if u_sources else u_files
        units.append({
            "files": u_files,
            "source_files": u_sources,
            "test_files": u_tests,
            "primary_files": primary,
        })
    return units


def file_layer_rank(rel_path):
    """Return layer rank: 0=foundational, 1=middle/default, 2=surface, 3=docs."""
    base = posixpath.basename(rel_path)
    low_base = base.lower()
    _, ext = posixpath.splitext(low_base)

    if low_base in FOUNDATIONAL_FILES or base in FOUNDATIONAL_FILES:
        return 0
    if ext in (".proto", ".sql", ".graphql", ".avsc"):
        return 0

    parts = [p.lower() for p in rel_path.split("/")[:-1] if p]
    meaningful = [p for p in parts if p not in GENERIC_ROOT_DIRS]
    check_parts = meaningful if meaningful else parts

    if any(p in DOCS_SEGMENTS for p in check_parts) or ext in (".md", ".rst", ".adoc"):
        return 3
    if any(p in FOUNDATIONAL_SEGMENTS for p in check_parts):
        return 0
    if any(p in SURFACE_SEGMENTS for p in check_parts) or ext in (".tsx", ".jsx", ".css", ".scss", ".html"):
        return 2
    if any(p in MIDDLE_SEGMENTS for p in check_parts):
        return 1
    return 1


def unit_sort_key(unit):
    primary = unit["primary_files"]
    layer = min(file_layer_rank(f) for f in primary)
    first_dir = min(posixpath.dirname(f) for f in primary)
    return (layer, first_dir, primary[0])


# ---------------------------------------------------------------- Minimal set-cover reviewers


def minimal_covering_reviewers(files, file_owners_keys, file_owner_ranks, registry):
    """Greedy deterministic set-cover of owners covering every owned file in `files`."""
    owned_files = [f for f in files if file_owners_keys.get(f)]
    if not owned_files:
        return []

    best_rank = {}
    owner_to_files = {}
    for f in owned_files:
        ranks_f = file_owner_ranks.get(f) or {}
        for k in file_owners_keys[f]:
            owner_to_files.setdefault(k, set()).add(f)
            rk = ranks_f.get(k, (9, 0, 999999, 0))
            if k not in best_rank or rk < best_rank[k]:
                best_rank[k] = rk

    uncovered = set(owned_files)
    chosen_keys = []
    remaining_owners = sorted(owner_to_files.keys(), key=lambda k: (best_rank[k], k))

    while uncovered and remaining_owners:
        best_k = None
        best_key = None
        for k in remaining_owners:
            cov = len(owner_to_files[k] & uncovered)
            if cov <= 0:
                continue
            cand_key = (-cov, best_rank[k], k)
            if best_key is None or cand_key < best_key:
                best_key = cand_key
                best_k = k
        if best_k is None:
            break
        chosen_keys.append(best_k)
        uncovered -= owner_to_files[best_k]
        remaining_owners.remove(best_k)

    return registry.display_list(chosen_keys)


def collect_ordered_owners(files, file_owners_keys, file_owner_ranks, registry):
    best_rank = {}
    for f in files:
        ranks_f = file_owner_ranks.get(f) or {}
        for k in file_owners_keys.get(f) or ():
            rk = ranks_f.get(k, (9, 0, 999999, 0))
            if k not in best_rank or rk < best_rank[k]:
                best_rank[k] = rk
    ordered_keys = sorted(best_rank.keys(), key=lambda k: (best_rank[k], k))
    return registry.display_list(ordered_keys)


# ---------------------------------------------------------------- Slice grouping & planning


def _unit_owner_signature(unit, file_owners_keys):
    keys = []
    seen = set()
    for f in unit["primary_files"]:
        for k in file_owners_keys.get(f) or ():
            if k not in seen:
                seen.add(k)
                keys.append(k)
    if not keys:
        for f in unit["files"]:
            for k in file_owners_keys.get(f) or ():
                if k not in seen:
                    seen.add(k)
                    keys.append(k)
    return frozenset(keys)


def _nearest_owned_bucket_idx(unit, buckets):
    """Find closest owned bucket by shared directory depth, or sole owned bucket."""
    if not buckets:
        return None
    if len(buckets) == 1:
        return 0

    u_dirs = [f.split("/")[:-1] for f in unit["primary_files"]]
    best_idx = None
    best_score = None

    for b_idx, bucket in enumerate(buckets):
        max_shared = 0
        exact_dir = 0
        for ud in u_dirs:
            for bu in bucket["units"]:
                for bf in bu["primary_files"]:
                    bd = bf.split("/")[:-1]
                    sh = common_prefix_len(ud, bd)
                    if sh > max_shared:
                        max_shared = sh
                    if ud == bd and len(ud) > 0:
                        exact_dir = 1
        if max_shared > 0 or exact_dir > 0:
            score = (max_shared, exact_dir, -b_idx)
            if best_score is None or score > best_score:
                best_score = score
                best_idx = b_idx

    return best_idx


def _describe_slice_title(files, owners, part_idx=None, part_total=None):
    src_files = [f for f in files if not is_test_or_fixture(f)]
    focus = src_files if src_files else files
    if len(focus) == 1:
        area = focus[0]
    else:
        split_dirs = [f.split("/")[:-1] for f in focus]
        common = split_dirs[0]
        for d in split_dirs[1:]:
            common = common[:common_prefix_len(common, d)]
        if common:
            area = "/".join(common)
        else:
            tops = dedup_preserve([f.split("/")[0] for f in focus])
            area = ", ".join(tops[:2]) + (" (+%d)" % (len(tops) - 2) if len(tops) > 2 else "")

    title = "Update %s" % area
    if owners:
        owner_tag = ", ".join(owners[:2]) + (", ..." if len(owners) > 2 else "")
        title = "%s (%s)" % (title, owner_tag)
    if part_total and part_total > 1 and part_idx is not None:
        title = "%s [%d/%d]" % (title, part_idx, part_total)
    return title


def _chunk_units_by_max_files(units, max_files):
    """Split an ordered list of atomic units into file lists of <= max_files."""
    sorted_units = sorted(units, key=unit_sort_key)
    chunks = []
    cur_files = []

    for u in sorted_units:
        u_files = u["files"]
        if len(u_files) > max_files:
            if cur_files:
                chunks.append(sorted(cur_files))
                cur_files = []
            # Only split a single unit when that unit alone exceeds max_files.
            ordered_u = list(u["primary_files"]) + [f for f in u_files if f not in set(u["primary_files"])]
            for start in range(0, len(ordered_u), max_files):
                chunks.append(sorted(ordered_u[start:start + max_files]))
            continue

        if cur_files and len(cur_files) + len(u_files) > max_files:
            chunks.append(sorted(cur_files))
            cur_files = list(u_files)
        else:
            cur_files.extend(u_files)

    if cur_files:
        chunks.append(sorted(cur_files))
    return chunks


def compute_split_plan(repo_path, base_name=None, head_name="HEAD", max_files=15, merge_codeowners=False):
    if max_files < 1:
        raise ValueError("max_files must be >= 1")
    clean_base, base_ref, base_sha, head_sha = resolve_base_and_head(repo_path, base_name, head_name)
    changed_files, rename_pairs = diff_changed_files(repo_path, base_sha, head_sha)
    head_entries = read_tree_entries(repo_path, head_sha)

    resolver = RepoOwnerResolver(
        repo_path, head_sha, base_rev=base_sha, merge_codeowners=merge_codeowners
    )
    registry = resolver.registry

    file_owners_keys = {}
    file_owner_ranks = {}
    file_owners_display = {}
    for f in changed_files:
        keys, ranks = resolver.resolve_file(f, exists_at_head=(f in head_entries))
        file_owners_keys[f] = keys
        file_owner_ranks[f] = ranks
        file_owners_display[f] = registry.display_list(keys)

    all_owners = collect_ordered_owners(changed_files, file_owners_keys, file_owner_ranks, registry)
    top_reviewers = minimal_covering_reviewers(changed_files, file_owners_keys, file_owner_ranks, registry)

    if not changed_files:
        return {
            "repo": portable_path(repo_path),
            "base": clean_base,
            "base_ref": base_ref,
            "base_sha": base_sha,
            "head": head_name,
            "head_sha": head_sha,
            "max_files": max_files,
            "changed_files": [],
            "codeowners_path": resolver.codeowners_path,
            "file_owners": {},
            "owners": [],
            "reviewers": [],
            "needs_split": False,
            "reason": "no changed files",
            "slices": [],
        }

    units = build_atomic_units(changed_files, rename_pairs=rename_pairs)
    unit_sigs = [_unit_owner_signature(u, file_owners_keys) for u in units]
    non_empty_sigs = dedup_preserve([sig for sig in unit_sigs if sig])

    has_disjoint_owners = False
    for i, s1 in enumerate(non_empty_sigs):
        for s2 in non_empty_sigs[i + 1:]:
            if s1.isdisjoint(s2):
                has_disjoint_owners = True
                break
        if has_disjoint_owners:
            break

    over_max_files = len(changed_files) > max_files
    needs_split = over_max_files or has_disjoint_owners

    reasons = []
    if has_disjoint_owners:
        reasons.append("disjoint owner groups (%d)" % len(non_empty_sigs))
    if over_max_files:
        reasons.append("changed files (%d) exceed max_files (%d)" % (len(changed_files), max_files))
    reason_text = "; ".join(reasons) if reasons else (
        "single slice sufficient (%d/%d files)" % (len(changed_files), max_files)
    )

    if not needs_split:
        s1_title = _describe_slice_title(changed_files, top_reviewers or all_owners)
        slices = [{
            "id": "S1",
            "title": s1_title,
            "files": list(changed_files),
            "owners": all_owners,
            "reviewers": top_reviewers,
            "base_slice": None,
        }]
    else:
        # Merge owned units that share at least one common owner across the bucket.
        owned_buckets = []
        unowned_units = []
        for u, sig in zip(units, unit_sigs):
            if not sig:
                unowned_units.append(u)
                continue
            placed = False
            for b in owned_buckets:
                common = b["common_owners"] & sig
                if common:
                    b["common_owners"] = common
                    b["units"].append(u)
                    placed = True
                    break
            if not placed:
                owned_buckets.append({"common_owners": set(sig), "units": [u]})

        still_unowned = []
        for u in unowned_units:
            b_idx = _nearest_owned_bucket_idx(u, owned_buckets)
            if b_idx is not None:
                owned_buckets[b_idx]["units"].append(u)
            else:
                still_unowned.append(u)

        all_buckets = list(owned_buckets)
        if still_unowned:
            all_buckets.append({"common_owners": set(), "units": still_unowned})

        # Sort buckets bottom-up by layer, then directory, then first path.
        all_buckets.sort(key=lambda b: min(unit_sort_key(u) for u in b["units"]))

        raw_slice_files = []
        for b in all_buckets:
            chunks = _chunk_units_by_max_files(b["units"], max_files)
            total_parts = len(chunks)
            for p_idx, chunk in enumerate(chunks, start=1):
                raw_slice_files.append((chunk, p_idx, total_parts))

        slices = []
        for idx, (s_files, p_idx, p_tot) in enumerate(raw_slice_files, start=1):
            sid = "S%d" % idx
            prev_sid = "S%d" % (idx - 1) if idx > 1 else None
            s_owners = collect_ordered_owners(s_files, file_owners_keys, file_owner_ranks, registry)
            s_reviewers = minimal_covering_reviewers(s_files, file_owners_keys, file_owner_ranks, registry)
            s_title = _describe_slice_title(
                s_files, s_reviewers or s_owners, part_idx=p_idx, part_total=p_tot
            )
            slices.append({
                "id": sid,
                "title": s_title,
                "files": s_files,
                "owners": s_owners,
                "reviewers": s_reviewers,
                "base_slice": prev_sid,
            })

    return {
        "repo": portable_path(repo_path),
        "base": clean_base,
        "base_ref": base_ref,
        "base_sha": base_sha,
        "head": head_name,
        "head_sha": head_sha,
        "max_files": max_files,
        "changed_files": changed_files,
        "codeowners_path": resolver.codeowners_path,
        "file_owners": file_owners_display,
        "owners": all_owners,
        "reviewers": top_reviewers,
        "needs_split": needs_split,
        "reason": reason_text,
        "slices": slices,
    }


# ---------------------------------------------------------------- Stack rendering & branch materialization


def render_stack_block(slices, active_idx):
    """Render crisp `## Stack` markdown block for slice `active_idx`."""
    lines = ["## Stack", ""]
    for idx, sl in enumerate(slices):
        pr_num = sl.get("pr_number")
        pr_url = sl.get("pr_url")
        if pr_num is not None and pr_url:
            ref = "[#%s](%s)" % (pr_num, pr_url)
        elif pr_num is not None:
            ref = "#%s" % pr_num
        else:
            ref = "`%s`" % (sl.get("branch") or sl.get("id") or ("S%d" % (idx + 1)))

        title = (sl.get("title") or sl.get("id") or "").strip()
        state = (sl.get("state") or "").strip().lower()
        state_suffix = " (merged)" if state == "merged" else ""
        here_suffix = " 👈 THIS PR" if idx == active_idx else ""
        if title:
            lines.append("%d. %s — %s%s%s" % (idx + 1, ref, title, state_suffix, here_suffix))
        else:
            lines.append("%d. %s%s%s" % (idx + 1, ref, state_suffix, here_suffix))
    return "\n".join(lines)


def refresh_all_stack_bodies(slices_doc):
    slices = slices_doc.get("slices") or []
    for idx, sl in enumerate(slices):
        sl["pr_body_stack"] = render_stack_block(slices, idx)
    return slices_doc


def _read_commit_identity(repo_path, commit_sha):
    code, out, _ = git_run(repo_path, "log", "-1", "--format=%an%n%ae", commit_sha)
    if code == 0:
        lines = [l.strip() for l in out.splitlines()]
        if len(lines) >= 2 and lines[0] and lines[1]:
            return lines[0], lines[1]
    return "Factory", "factory@localhost"


def _checked_out_branches(repo_path):
    code, out, _ = git_run(repo_path, "worktree", "list", "--porcelain")
    if code != 0:
        return set()
    active = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("branch refs/heads/"):
            active.add(s[len("branch refs/heads/"):])
    return active


def apply_split_plan(repo_path, base_name, source_branch, plan_doc, branch_prefix=None):
    """Materialize stacked slice branches cleanly via temporary GIT_INDEX_FILE and verify tip tree."""
    src_branch = (source_branch or "").strip()
    if src_branch.startswith("refs/heads/"):
        src_branch = src_branch[len("refs/heads/"):]
    if not src_branch:
        raise ValueError("source_branch must be non-empty")
    if src_branch == "HEAD":
        ab_code, ab_out, _ = git_run(repo_path, "rev-parse", "--abbrev-ref", "HEAD")
        if ab_code == 0 and ab_out.strip() and ab_out.strip() != "HEAD":
            src_branch = ab_out.strip()

    clean_base, _, base_sha, source_head = resolve_base_and_head(repo_path, base_name, src_branch)
    actual_files, _ = diff_changed_files(repo_path, base_sha, source_head)

    plan_slices = plan_doc.get("slices") if isinstance(plan_doc, dict) else None
    if not isinstance(plan_slices, list) or not plan_slices:
        raise ValueError("split plan contains no slices")

    planned_all = []
    seen = set()
    duplicates = []
    for sl in plan_slices:
        for f in sl.get("files") or []:
            planned_all.append(f)
            if f in seen:
                duplicates.append(f)
            seen.add(f)

    if duplicates:
        raise ValueError("DUPLICATE_FILES in plan slices: %s" % ", ".join(sorted(set(duplicates))))

    actual_set = set(actual_files)
    missing = sorted(actual_set - seen)
    extra = sorted(seen - actual_set)
    if missing or extra:
        parts = []
        if missing:
            parts.append("MISSING_FILES: " + ", ".join(missing))
        if extra:
            parts.append("EXTRA_FILES: " + ", ".join(extra))
        raise ValueError("; ".join(parts))

    source_entries = read_tree_entries(repo_path, source_head)
    code_st, src_tree_out, err_st = git_run(repo_path, "rev-parse", "--verify", source_head + "^{tree}")
    if code_st != 0 or not src_tree_out.strip():
        raise ValueError("cannot read source tree: %s" % err_st.strip())
    source_tree_sha = src_tree_out.strip()

    active_wt_branches = _checked_out_branches(repo_path)
    author_name, author_email = _read_commit_identity(repo_path, source_head)

    tmp_dir = tempfile.mkdtemp(prefix="split-pr-index-")
    idx_file = os.path.join(tmp_dir, "index")
    git_env = {
        "GIT_INDEX_FILE": idx_file,
        "GIT_AUTHOR_NAME": author_name,
        "GIT_AUTHOR_EMAIL": author_email,
        "GIT_COMMITTER_NAME": author_name,
        "GIT_COMMITTER_EMAIL": author_email,
    }

    try:
        rc, _, rerr = git_run(repo_path, "read-tree", base_sha, env=git_env)
        if rc != 0:
            raise ValueError("git read-tree failed: %s" % rerr.strip())

        parent_sha = base_sha
        last_tree_sha = None
        built_slices = []

        for idx, sl in enumerate(plan_slices):
            sid = str(sl.get("id") or ("S%d" % (idx + 1)))
            suffix = sid.lower()
            if branch_prefix is not None:
                bname = "%s%s" % (branch_prefix, suffix)
            elif src_branch == "HEAD":
                bname = "slice-%s-%s" % (source_head[:7], suffix)
            else:
                bname = "%s-%s" % (src_branch, suffix)

            if bname == src_branch:
                raise ValueError("slice branch %r collides with source_branch" % bname)
            if bname in active_wt_branches:
                raise ValueError("slice branch %r is currently checked out in a worktree" % bname)

            s_files = list(sl.get("files") or [])
            to_delete = [f for f in s_files if f not in source_entries]
            to_upsert = [f for f in s_files if f in source_entries]

            # Apply deletions before additions in case a path switched between file and directory.
            for start in range(0, len(to_delete), 100):
                batch = to_delete[start:start + 100]
                uc, _, uerr = git_run(
                    repo_path, "update-index", "--force-remove", "--", *batch, env=git_env
                )
                if uc != 0:
                    raise ValueError("git update-index --force-remove failed: %s" % uerr.strip())

            for start in range(0, len(to_upsert), 50):
                batch = to_upsert[start:start + 50]
                args = ["update-index", "--add"]
                for f in batch:
                    mode, _, blob_sha = source_entries[f]
                    args.extend(["--cacheinfo", "%s,%s,%s" % (mode, blob_sha, f)])
                uc, _, uerr = git_run(repo_path, *args, env=git_env)
                if uc != 0:
                    raise ValueError("git update-index --cacheinfo failed: %s" % uerr.strip())

            wc, wout, werr = git_run(repo_path, "write-tree", env=git_env)
            if wc != 0 or not wout.strip():
                raise ValueError("git write-tree failed: %s" % werr.strip())
            tree_sha = wout.strip()
            last_tree_sha = tree_sha

            title = str(sl.get("title") or sid).strip()
            msg = "%s: %s" % (sid, title) if not title.startswith(sid + ":") else title
            cc, cout, cerr = git_run(
                repo_path, "-c", "commit.gpgsign=false",
                "commit-tree", tree_sha, "-p", parent_sha, "-m", msg, env=git_env
            )
            if cc != 0 or not cout.strip():
                raise ValueError("git commit-tree failed: %s" % cerr.strip())
            commit_sha = cout.strip()

            base_branch_for_slice = clean_base if idx == 0 else built_slices[idx - 1]["branch"]
            built_slices.append({
                "id": sid,
                "title": title,
                "branch": bname,
                "base_branch": base_branch_for_slice,
                "head_sha": commit_sha,
                "files": s_files,
                "owners": list(sl.get("owners") or []),
                "reviewers": list(sl.get("reviewers") or []),
                "pr_number": None,
                "pr_url": None,
                "state": "pending",
                "pr_body_stack": "",
            })
            parent_sha = commit_sha

        if last_tree_sha != source_tree_sha:
            raise ValueError(
                "TREE_MISMATCH: last slice tree %s != source branch tree %s"
                % (last_tree_sha, source_tree_sha)
            )

        # Write refs/heads/<branch> only after byte-identical tree check passes.
        for sl in built_slices:
            rc_ref, _, err_ref = git_run(
                repo_path, "update-ref", "refs/heads/" + sl["branch"], sl["head_sha"]
            )
            if rc_ref != 0:
                raise ValueError("git update-ref failed for %s: %s" % (sl["branch"], err_ref.strip()))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    slices_doc = {
        "source_branch": src_branch,
        "base": clean_base,
        "base_sha": base_sha,
        "source_head": source_head,
        "tip_head": built_slices[-1]["head_sha"],
        "verified_identical": True,
        "slices": built_slices,
    }
    return refresh_all_stack_bodies(slices_doc)


def _parse_kv_pairs(raw_items):
    pairs = []
    for raw in raw_items or []:
        for token in raw.split(","):
            tok = token.strip()
            if not tok:
                continue
            if "=" not in tok:
                raise ValueError("expected ID=VALUE in %r" % tok)
            k, v = tok.split("=", 1)
            pairs.append((k.strip(), v.strip()))
    return pairs


def update_and_render_stack(slices_doc, set_prs=(), set_urls=(), set_states=()):
    if not isinstance(slices_doc, dict) or not isinstance(slices_doc.get("slices"), list):
        raise ValueError("invalid slices.json document")
    by_id = {str(s.get("id")): s for s in slices_doc["slices"] if isinstance(s, dict)}

    for sid, raw_num in _parse_kv_pairs(set_prs):
        if sid not in by_id:
            raise ValueError("unknown slice id %r" % sid)
        by_id[sid]["pr_number"] = int(raw_num)
        if by_id[sid].get("state") in (None, "", "pending"):
            by_id[sid]["state"] = "open"

    for sid, raw_url in _parse_kv_pairs(set_urls):
        if sid not in by_id:
            raise ValueError("unknown slice id %r" % sid)
        by_id[sid]["pr_url"] = raw_url or None

    for sid, raw_state in _parse_kv_pairs(set_states):
        if sid not in by_id:
            raise ValueError("unknown slice id %r" % sid)
        by_id[sid]["state"] = raw_state

    return refresh_all_stack_bodies(slices_doc)


# ---------------------------------------------------------------- CLI


def record_stack(run_dir, choice, why, alternative):
    """Put "one PR or a stack" in the run's ledger; `run_dir` is a run only when it holds status.json."""
    if os.path.isfile(os.path.join(run_dir, "status.json")):
        decisionlib.log(run_dir, "pr", "script", role="split_pr.py", topic="split", replace=True,
                        round_n=decisionlib.load_status(run_dir).get("round"),
                        question="One pull request or a stack?", choice=choice, alternatives=[alternative], why=why)


def cmd_plan(a):
    out_path = os.path.abspath(expand_path(a.out))
    run_dir = os.path.dirname(out_path)
    repo_path = os.path.abspath(expand_path(a.repo, run_dir=run_dir))
    if not os.path.isdir(repo_path):
        print("missing repository at " + repo_path, file=sys.stderr)
        return 1
    try:
        plan_doc = compute_split_plan(
            repo_path,
            base_name=a.base,
            head_name=a.head,
            max_files=a.max_files,
            merge_codeowners=bool(a.merge_codeowners),
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    write_whole(out_path, json.dumps(plan_doc, indent=2) + "\n")
    if plan_doc["changed_files"] and not plan_doc["needs_split"]:  # a plan that wants a split is decided at gate `split` or by `apply`
        record_stack(run_dir, "one pull request", plan_doc["reason"], "a stack")
    print(json.dumps({
        "ok": True,
        "needs_split": plan_doc["needs_split"],
        "reason": plan_doc["reason"],
        "changed_files": len(plan_doc["changed_files"]),
        "slices": len(plan_doc["slices"]),
        "owners": plan_doc["owners"],
        "reviewers": plan_doc["reviewers"],
        "out": portable_path(out_path),
    }, indent=2))
    return 0


def cmd_apply(a):
    out_path = os.path.abspath(expand_path(a.out))
    run_dir = os.path.dirname(out_path)
    plan_path = os.path.abspath(expand_path(a.plan, run_dir=run_dir))
    repo_path = os.path.abspath(expand_path(a.repo, run_dir=run_dir))
    if not os.path.isdir(repo_path):
        print("missing repository at " + repo_path, file=sys.stderr)
        return 1
    if not os.path.exists(plan_path):
        print("missing split plan at " + plan_path, file=sys.stderr)
        return 1
    try:
        plan_doc = load_json(plan_path)
        slices_doc = apply_split_plan(
            repo_path,
            base_name=a.base,
            source_branch=a.source_branch,
            plan_doc=plan_doc,
            branch_prefix=a.branch_prefix,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    write_whole(out_path, json.dumps(slices_doc, indent=2) + "\n")
    record_stack(run_dir, "%d stacked pull requests" % len(slices_doc["slices"]), plan_doc.get("reason"),
                 "one pull request")
    print(json.dumps({
        "ok": True,
        "verified_identical": slices_doc["verified_identical"],
        "source_branch": slices_doc["source_branch"],
        "tip_head": slices_doc["tip_head"],
        "slices": [
            {"id": s["id"], "branch": s["branch"], "base_branch": s["base_branch"], "head_sha": s["head_sha"]}
            for s in slices_doc["slices"]
        ],
        "out": portable_path(out_path),
    }, indent=2))
    return 0


def cmd_render_stack(a):
    slices_path = os.path.abspath(expand_path(a.slices))
    out_path = os.path.abspath(expand_path(a.out)) if a.out else slices_path
    if not os.path.exists(slices_path):
        print("missing slices.json at " + slices_path, file=sys.stderr)
        return 1
    try:
        doc = load_json(slices_path)
        updated = update_and_render_stack(
            doc,
            set_prs=a.set_pr or [],
            set_urls=a.set_url or [],
            set_states=a.set_state or [],
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    write_whole(out_path, json.dumps(updated, indent=2) + "\n")
    print(json.dumps(updated, indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="compute split-plan.json and minimal covering reviewers")
    p_plan.add_argument("--repo", required=True, help="repository checkout path")
    p_plan.add_argument("--base", default=None, help="base branch name (default: auto-detect origin/HEAD, main, or master)")
    p_plan.add_argument("--head", default="HEAD", help="head commit or branch (default HEAD)")
    p_plan.add_argument("--max-files", type=int, default=15, help="maximum files per slice (default 15)")
    p_plan.add_argument("--merge-codeowners", action="store_true", help="merge all present CODEOWNERS files")
    p_plan.add_argument("--out", required=True, help="output split-plan.json path")
    p_plan.set_defaults(fn=cmd_plan)

    p_apply = sub.add_parser("apply", help="materialize stacked slice branches and write slices.json")
    p_apply.add_argument("--repo", required=True, help="repository checkout path")
    p_apply.add_argument("--base", default=None, help="base branch name (default: auto-detect origin/HEAD, main, or master)")
    p_apply.add_argument("--source-branch", required=True, help="source branch containing the built diff")
    p_apply.add_argument("--plan", required=True, help="input split-plan.json path")
    p_apply.add_argument("--out", required=True, help="output slices.json path")
    p_apply.add_argument("--branch-prefix", help="optional prefix for slice branches (e.g. feat-)")
    p_apply.set_defaults(fn=cmd_apply)

    p_render = sub.add_parser("render-stack", help="update PR metadata and re-render pr_body_stack")
    p_render.add_argument("--slices", required=True, help="slices.json path")
    p_render.add_argument("--set-pr", action="append", help="comma-separated ID=NUMBER pairs (e.g. S1=101,S2=102)")
    p_render.add_argument("--set-url", action="append", help="comma-separated ID=URL pairs")
    p_render.add_argument("--set-state", action="append", help="comma-separated ID=STATE pairs (e.g. S1=merged)")
    p_render.add_argument("--out", help="optional output path (defaults to --slices)")
    p_render.set_defaults(fn=cmd_render_stack)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
