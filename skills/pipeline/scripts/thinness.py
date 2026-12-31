#!/usr/bin/env python3
"""Mechanical thinness scorer (T1-T8) for ticket-refiner.

Rules: ticket-refiner/references/thinness.md.
Scores human-written text only; machine-drafted lines and assumptions are stripped first.
"""
import argparse
import json
import os
import re
import sys
from collections import OrderedDict

CHECK_ORDER = ("T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8")

DERIVED_TAG_RE = re.compile(r"\((?:inferred|drafted|assumed)\)", re.I)
ASSUMPTIONS_HEAD_RE = re.compile(r"^#{1,3}\s*(?:assumptions|derived)\s*:?\s*$", re.I)
ANY_HEAD_RE = re.compile(r"^#{1,3}\s+\S")
TEMPLATE_HEAD_RE = re.compile(
    r"^#{1,6}\s*(?:brief|problem|summary|context|approach|out of scope|open questions|"
    r"acceptance criteria|criteria|description|links|sources|notes)\s*:?\s*$",
    re.I,
)

STOP_ANSWERS = {
    "",
    "enough",
    "enough write it up with your best guesses",
    "write it up with your best guesses",
    "skip",
}

OUTCOME_SIGNALS = (
    re.compile(
        r"(?:<|<=|>|>=|\b(?:under|within|below|at most|at least|fewer than|less than|more than|up to))\s*"
        r"\d+(?:\.\d+)?\s*(?:ms|s|sec|seconds?|m|min|minutes?|h|hours?|kb|mb|gb|tb|bytes?|%|percent|"
        r"rows?|items?|requests?|rps|qps|errors?|retries|attempts|lines|chars|characters|columns|px)?\b",
        re.I,
    ),
    re.compile(
        r"\b(?:p50|p90|p95|p99|\d+(?:\.\d+)?\s*(?:ms|s|sec|seconds|min|minutes|kb|mb|gb|tb|%|percent|rps|qps))\b",
        re.I,
    ),
    re.compile(
        r"\b(?:exit(?:s|\s+code|\s+status)?\s+\d+|status(?:\s+code)?\s+\d{3}|http\s+\d{3}|"
        r"(?:0|zero)\s+errors?)\b",
        re.I,
    ),
    re.compile(r"\bno\s+longer\b", re.I),
    re.compile(r"\b(?:a\s+user|users|callers|clients|operators|admins|visitors|members)\s+can\b", re.I),
    re.compile(
        r"\b(?:returns|shows|prints|outputs|rejects|exits|writes|renders|emits|redirects\s+to|responds\s+with)"
        r"\s+[A-Za-z0-9`'\"/<-]",
        re.I,
    ),
    re.compile(
        r"\b(?:is|are)\s+(?:refused|rejected|accepted|hidden|disabled|enabled|written|created|removed|deleted)\b",
        re.I,
    ),
    re.compile(r"\bexists\s+at\b", re.I),
    re.compile(r"\benabled\s+for\b", re.I),
    re.compile(r"\ba\s+(?:page|doc|document|report)\s+under\b", re.I),
    re.compile(r"\ba\s+table\s+of\b", re.I),
    re.compile(r"\bexpected(?:\s+behavio(?:u)?r)?\s*:\s*\S+", re.I),
)

FLUFF_PATTERNS = (
    re.compile(r"^code\s+is\s+clean(?:er)?\.?$", re.I),
    re.compile(r"\bcode\s+is\s+clean\b", re.I),
    re.compile(r"\bclean\s+up\s+(?:the\s+)?code\b", re.I),
    re.compile(r"\bis\s+refactored\b|^refactor(?:\s+code|\s+it)?\.?$", re.I),
    re.compile(r"\bhandles?\s+errors?\s+(?:well|properly|gracefully|correctly)\.?$", re.I),
    re.compile(r"^(?:code\s+)?(?:is|are|well)\s+tested\.?$", re.I),
    re.compile(r"^(?:add|write|include|has)\s+(?:unit\s+|integration\s+|more\s+)?tests?\.?$", re.I),
    re.compile(r"^(?:it\s+|everything\s+)?works?(?:\s+(?:properly|correctly|well|fine|as\s+expected))?\.?$", re.I),
)

VAGUE_COMP_ONLY_RE = re.compile(
    r"^(?:make\s+\S+(?:\s+\S+)?\s+(?:faster|better|cleaner|simpler|nicer|quicker)|"
    r"(?:is|be|becomes?)\s+(?:faster|better|cleaner|simpler|nicer))\.?$",
    re.I,
)

ARTEFACT_RE = re.compile(
    r"\b(?:comment|page|table|report|one-pager|document|doc|csv|chart|dashboard)\b",
    re.I,
)
QUESTION_CUE_RE = re.compile(
    r"(?:\?|\b(?:whether|how\s+many|how\s+much|why|which|what|compare|baseline|verify|investigate|measure)\b)",
    re.I,
)


def write_whole(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def strip_derived(text):
    """Drop `## Assumptions` / `## Derived` sections and machine-tagged lines."""
    kept = []
    skip_section = False
    for line in text.split("\n"):
        s = line.strip()
        if ASSUMPTIONS_HEAD_RE.match(s):
            skip_section = True
            continue
        if skip_section and ANY_HEAD_RE.match(s):
            skip_section = False
        if skip_section:
            continue
        if DERIVED_TAG_RE.search(line):
            continue
        kept.append(line)
    return "\n".join(kept)


def normalize_stop(text):
    cleaned = re.sub(r"\((?:guess accepted|free text|recommended|confirmed)\)", " ", text, flags=re.I)
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", cleaned.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def strip_fenced_code(text):
    """Remove Markdown fenced code blocks (``` or ~~~) while preserving prose lines."""
    out = []
    fence = None
    for line in text.split("\n"):
        m = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence is None:
            if m:
                fence = m.group(1)
                continue
            out.append(line)
        else:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line[m.end():].strip():
                fence = None
    return "\n".join(out)


def parse_transcript(path):
    """Extract substantive human answers from transcript.md, ignoring Q<n>: lines."""
    if not path or not os.path.exists(path):
        return []
    raw = read_text(path)
    blocks = []
    cur = None
    fence = None

    for line in raw.split("\n"):
        if DERIVED_TAG_RE.search(line):
            continue
        fm = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence is not None:
            if cur is not None:
                cur.append(line)
            if fm and fm.group(1)[0] == fence[0] and len(fm.group(1)) >= len(fence) and not line[fm.end():].strip():
                fence = None
            continue
        if fm:
            fence = fm.group(1)
            if cur is not None:
                cur.append(line)
            continue
        qm = re.match(r"^\s*Q\d+\s*:(.*)$", line)
        if qm:
            if cur is not None:
                blocks.append("\n".join(cur))
                cur = None
            inline_a = re.search(r"(?:^|\s)/\s*A\d+\s*:\s*(.+)$", qm.group(1))
            if inline_a:
                cur = [inline_a.group(1)]
            continue
        am = re.match(r"^\s*(?:[-*]\s*)?A\d+\s*:\s*(.*)$", line)
        if am:
            if cur is not None:
                blocks.append("\n".join(cur))
            cur = [am.group(1)]
            continue
        if re.match(r"^#{1,6}\s+\S", line.strip()):
            if cur is not None:
                blocks.append("\n".join(cur))
                cur = None
            continue
        if cur is not None:
            cur.append(line)

    if cur is not None:
        blocks.append("\n".join(cur))

    substantive = []
    for b in blocks:
        norm = normalize_stop(b)
        if norm in STOP_ANSWERS:
            continue
        cleaned = re.sub(r"\((?:guess accepted|free text|recommended|confirmed)\)", "", b, flags=re.I).strip()
        if cleaned:
            substantive.append(cleaned)
    return substantive


def sentence_candidates(text):
    out = []
    for line in text.split("\n"):
        s = line.strip()
        if not s or TEMPLATE_HEAD_RE.match(s):
            continue
        s = re.sub(r"^#{1,6}\s+", "", s)
        s = re.sub(r"^(?:[-*]|\d+\.)\s+", "", s)
        for part in re.split(r"(?<=[.!])\s+(?=[A-Z0-9`\"'])|;\s+", s):
            p = part.strip()
            if p:
                out.append(p)
    return out


def has_outcome_signal(sentence):
    if VAGUE_COMP_ONLY_RE.match(sentence.strip()):
        return False
    return any(rx.search(sentence) for rx in OUTCOME_SIGNALS)


def is_bug_with_observed_and_expected(corpus):
    has_exp = re.search(r"(?:^|\n)\s*(?:[-*]\s*)?expected(?:\s+behavio(?:u)?r)?\s*:\s*(.+)", corpus, re.I)
    has_obs = re.search(
        r"(?:(?:^|\n)\s*(?:[-*]\s*)?(?:observed|actual|repro(?:duction)?|steps\s+to\s+reproduce)\s*:\s*\S+|"
        r"\b(?:crashes|throws|traceback|fails\s+with|instead\s+of)\b)",
        corpus,
        re.I,
    )
    if has_exp and has_obs:
        return "Expected: " + has_exp.group(1).strip()[:100]
    return None


def eval_t1(corpus, mode):
    bug_ev = is_bug_with_observed_and_expected(corpus)
    if bug_ev:
        return True, bug_ev

    if mode in ("research", "measure"):
        m_art = ARTEFACT_RE.search(corpus)
        if m_art and QUESTION_CUE_RE.search(corpus):
            return True, "%s question with artefact (%s)" % (mode, m_art.group(0))

    for sent in sentence_candidates(corpus):
        if any(p.search(sent) for p in FLUFF_PATTERNS):
            continue
        if has_outcome_signal(sent):
            return True, sent[:120]

    return False, "no observable outcome signal"


def is_fluff_ac(text):
    s = re.sub(r"^(?:[-*]|\d+\.)\s*", "", text.strip())
    s = re.sub(r"^AC-\d+\s*[:.—–-]\s*", "", s, flags=re.I).strip()
    s = re.sub(r"\((?:confirmed|guess accepted|free text|recommended)\)", "", s, flags=re.I).strip()
    if not s or s.endswith("?"):
        return True
    words = re.findall(r"[A-Za-z0-9]+", s)
    if len(words) < 2:
        return True
    if VAGUE_COMP_ONLY_RE.match(s):
        return True
    if any(p.search(s) for p in FLUFF_PATTERNS) and not has_outcome_signal(s):
        return True
    if re.search(r"\b(?:faster|better|cleaner|simpler|nicer)\b", s, re.I) and not has_outcome_signal(s):
        return True
    return False


def _split_bullets_and_prose(text):
    """Return (bullets, prose_lines) with wrapped continuation lines joined onto bullets."""
    bullets = []
    prose = []
    cur_bullet = None
    for raw_line in strip_fenced_code(text).split("\n"):
        s = raw_line.strip()
        if not s:
            if cur_bullet is not None:
                bullets.append(cur_bullet)
                cur_bullet = None
            continue
        bm = re.match(r"^\s*(?:[-*]|\d+\.)\s+(.+)$", raw_line)
        if bm:
            if cur_bullet is not None:
                bullets.append(cur_bullet)
            cur_bullet = bm.group(1).strip()
            continue
        if ANY_HEAD_RE.match(s):
            if cur_bullet is not None:
                bullets.append(cur_bullet)
                cur_bullet = None
            prose.append(raw_line)
            continue
        if cur_bullet is not None:
            cur_bullet = cur_bullet + " " + s
        else:
            prose.append(raw_line)
    if cur_bullet is not None:
        bullets.append(cur_bullet)
    return bullets, prose


def extract_valid_acs(orig_text, answers, mode):
    candidates = []
    explicit_found = False

    # 1. Explicit AC-n lines (including wrapped continuation lines) in originals and transcript answers
    for src in [orig_text] + list(answers):
        cur_ac = None
        for line in strip_fenced_code(src).split("\n"):
            s = line.strip()
            m = re.match(r"^\s*(?:[-*]\s*)?AC-\d+\s*[:.—–-]\s*(.+)$", line, re.I)
            if m:
                if cur_ac is not None:
                    candidates.append((cur_ac, True))
                explicit_found = True
                cur_ac = m.group(1).strip()
                continue
            if cur_ac is not None:
                if not s or ANY_HEAD_RE.match(s) or re.match(r"^\s*(?:[-*]|\d+\.)\s+", line):
                    candidates.append((cur_ac, True))
                    cur_ac = None
                elif re.match(r"^\s+\S", line):
                    cur_ac = cur_ac + " " + s
                else:
                    candidates.append((cur_ac, True))
                    cur_ac = None
        if cur_ac is not None:
            candidates.append((cur_ac, True))

    # 2. Bullets under ## Acceptance criteria / ## Criteria in originals (with wrapped lines joined)
    in_ac = False
    ac_sec_lines = []
    for line in strip_fenced_code(orig_text).split("\n"):
        s = line.strip()
        if re.match(r"^#{1,3}\s*(?:acceptance\s+criteria|criteria)\s*:?\s*$", s, re.I):
            in_ac = True
            continue
        if in_ac and ANY_HEAD_RE.match(s):
            in_ac = False
            continue
        if in_ac:
            ac_sec_lines.append(line)
    sec_bullets, _ = _split_bullets_and_prose("\n".join(ac_sec_lines))
    for b in sec_bullets:
        if not re.match(r"^AC-\d+\b", b, re.I):
            explicit_found = True
            candidates.append((b, True))

    # 3. Expected: lines in bug reports
    for m in re.finditer(r"(?:^|\n)\s*(?:[-*]\s*)?expected(?:\s+behavio(?:u)?r)?\s*:\s*(.+)", orig_text, re.I):
        candidates.append((m.group(1).strip(), True))

    # 4. Transcript A<n>: bullets and observable sentences (including multi-line wrapped items)
    for ans in answers:
        bullets, prose_lines = _split_bullets_and_prose(ans)
        for b in bullets:
            if not re.match(r"^AC-\d+\b", b, re.I):
                if has_outcome_signal(b) or (mode in ("research", "measure") and ARTEFACT_RE.search(b)):
                    candidates.append((b, True))
        if prose_lines:
            for sent in sentence_candidates("\n".join(prose_lines)):
                if not re.match(r"^AC-\d+\b", sent, re.I):
                    if has_outcome_signal(sent) or (mode in ("research", "measure") and ARTEFACT_RE.search(sent)):
                        candidates.append((sent, True))

    # 5. Observable sentences from original prose when explicit AC headings are absent
    if not explicit_found:
        for sent in sentence_candidates(orig_text):
            if has_outcome_signal(sent) or (mode in ("research", "measure") and ARTEFACT_RE.search(sent)):
                candidates.append((sent, False))

    valid = OrderedDict()
    rejected = 0
    for raw_c, _explicit in candidates:
        cleaned = re.sub(r"^AC-\d+\s*[:.—–-]\s*", "", raw_c, flags=re.I).strip()
        if is_fluff_ac(cleaned):
            rejected += 1
            continue
        norm = re.sub(r"\s+", " ", cleaned.lower()).rstrip(".")
        if norm not in valid:
            valid[norm] = cleaned

    return list(valid.values()), rejected


def count_prose_words(text):
    lines = []
    for line in text.split("\n"):
        if TEMPLATE_HEAD_RE.match(line.strip()):
            continue
        lines.append(line)
    s = "\n".join(lines)
    s = re.sub(r"https?://\S+", " ", s)
    s = re.sub(r"\b[A-Z][A-Z0-9]+-\d+\b", " ", s)
    s = re.sub(r"\bAC-\d+\b", " ", s)
    return len(re.findall(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?", s))


def extract_summary(explicit_summary, orig_texts):
    if explicit_summary and explicit_summary.strip():
        return explicit_summary.strip()
    for text in orig_texts:
        for line in text.split("\n"):
            m = re.match(r"^\s*summary\s*:\s*(.+)$", line, re.I)
            if m and m.group(1).strip():
                return m.group(1).strip()
        for line in text.split("\n"):
            s = line.strip()
            if not s or TEMPLATE_HEAD_RE.match(s):
                continue
            hm = re.match(r"^#\s+(?:(?:intake|ticket|brief|draft)\s*:\s*)?(.+)$", s, re.I)
            if hm and hm.group(1).strip():
                return hm.group(1).strip()
            if not s.startswith("#"):
                return re.sub(r"^(?:[-*]|\d+\.)\s+", "", s).strip()
    return ""


def eval_t4(summary):
    if not summary:
        return False, "empty summary"
    s = re.sub(r"^\[?[A-Z][A-Z0-9]+-\d+\]?\s*[:.—–-]?\s*", "", summary.strip())
    s = re.sub(r"^(?:we\s+need\s+to|please|can\s+we|should)\s+", "", s, flags=re.I).strip()
    low = s.lower().rstrip(".!?")

    if re.match(r"^(?:improve|look\s+into|clean\s*up|refactor|optimi[sz]e|tweak|revisit)\b", low):
        return False, summary[:100]

    if re.match(r"^make\b.*\b(?:better|faster|cleaner|simpler|nicer|quicker|smaller)\b", low):
        if not re.search(r"\d", low):
            return False, summary[:100]

    if re.match(r"^fix\b", low):
        rest = re.sub(r"^fix\s*", "", low).strip()
        if re.match(
            r"^(?:it|this|that|things?|stuff|"
            r"(?:the\s+|a\s+|some\s+)?(?:bugs?|issues?|problems?|errors?|failures?|flakiness|tests?))?$",
            rest,
        ):
            return False, summary[:100]

    m_hsu = re.match(r"^(handle|support|update)\b\s*(.*)$", low)
    if m_hsu:
        rest = m_hsu.group(2).strip()
        rest_words = re.findall(r"[a-z0-9]+", rest)
        if not rest_words or re.match(
            r"^(?:it|this|that|things?|stuff|more|all|"
            r"(?:the\s+|some\s+|more\s+)?(?:code|logic|service|errors?|edge\s+cases?|cases?|issues?))$",
            rest,
        ):
            return False, summary[:100]

    return True, summary[:100]


DECISION_PATTERNS = (
    re.compile(r"\btbd\b", re.I),
    re.compile(r"\beither\b[^.\n]+\bor\b", re.I),
    re.compile(r"\bdepending\s+on\b", re.I),
    re.compile(r"\bmaybe\b", re.I),
    re.compile(r"\bnot\s+sure\b", re.I),
    re.compile(r"\bwe\s+could\b", re.I),
    re.compile(r"\bshould\s+we\b", re.I),
)


def decision_lines(text, mode):
    """Lines/sentences containing unresolved human decision markers (ignoring code blocks/spans)."""
    hits = []
    prose_only = strip_fenced_code(text)
    for line in prose_only.split("\n"):
        no_code = re.sub(r"`[^`\n]+`", " ", line)
        no_url = re.sub(r"https?://\S+", "", no_code).strip()
        if not no_url or TEMPLATE_HEAD_RE.match(no_url):
            continue
        matched = any(rx.search(no_url) for rx in DECISION_PATTERNS)
        if not matched and "?" in no_url:
            if mode not in ("research", "measure"):
                matched = True
        if matched:
            hits.append(re.sub(r"https?://\S+", "", line).strip()[:120])
    return hits


def eval_t5(orig_text, answers, has_transcript, mode):
    ans_text = "\n".join(answers)
    ans_hits = decision_lines(ans_text, mode)
    if ans_hits:
        return False, ans_hits[0]

    orig_hits = decision_lines(orig_text, mode)
    if not orig_hits:
        return True, ""

    if has_transcript and len(answers) >= len(orig_hits):
        return True, "settled by %d transcript answer(s)" % len(answers)

    return False, orig_hits[0]


SURFACE_EXT_RE = re.compile(
    r"\b[\w./-]+\.(?:py|ts|tsx|js|jsx|go|rs|java|kt|rb|cs|cpp|c|h|md|sh|json|ya?ml|toml|sql|html|css|scss|proto|graphql)\b"
)
SURFACE_PATH_RE = re.compile(
    r"(?:^|[\s`'\"(])((?:src|lib|app|pkg|cmd|internal|skills|tests|web|api|services|components|pages|scripts)"
    r"/[\w./-]+)"
)
MULTI_SEG_PATH_RE = re.compile(r"\b([a-z_][\w-]*/[a-z_][\w-]*/[a-z_][\w./-]*)\b")
ROUTE_RE = re.compile(
    r"(?:(?:GET|POST|PUT|PATCH|DELETE)\s+(/[\w/{}:.-]+)|"
    r"(?:^|[\s`'\"(])(/(?:api|v\d+|auth|users|admin|health|metrics|webhooks|graphql|uploads?|files?|items?|orders?|login|logout)"
    r"(?:/[\w{}:.-]*)*))"
)
CLI_FLAG_RE = re.compile(r"(?:^|[\s`])(--[a-z0-9][a-z0-9-]+)\b")
HYPHEN_COMP_RE = re.compile(
    r"\b([a-z0-9]+-(?:service|worker|api|cli|ui|web|app|server|client|daemon|queue|router|handler|gateway))\b",
    re.I,
)
CAMEL_COMP_RE = re.compile(
    r"\b([A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)*(?:Service|Worker|Controller|Handler|Client|Repository|Manager|Modal|Dialog|Page|Router|Middleware|Store|Provider|View|Component|Engine|Queue))\b"
)
QUALIFIED_SURFACE_RE = re.compile(
    r"\b((?:browser|web|mobile|ios|android|desktop|admin|billing|checkout|login|settings|profile|search|dashboard|"
    r"account|batch|public|internal|webhook|oauth|s3|auth)\s+"
    r"(?:upload(?:er|s)?|dialog|modal|page|screen|view|endpoint|service|worker|cli|api|form|table|panel|flow|pipeline|middleware|client))\b",
    re.I,
)
USER_GROUP_RE = re.compile(
    r"\b((?:logged-out|logged-in|anonymous|free-tier|paid|enterprise|admin|internal|external|mobile|guest)\s+"
    r"(?:users?|customers?|callers?|accounts?|members?|operators?))\b",
    re.I,
)


def eval_t6(corpus, repo_names_csv):
    no_url = re.sub(r"https?://\S+", " ", corpus)

    if repo_names_csv:
        for raw_name in repo_names_csv.split(","):
            name = raw_name.strip()
            if not name:
                continue
            candidates = [name]
            if "/" in name:
                candidates.append(name.rsplit("/", 1)[-1])
            for cand in candidates:
                if cand and re.search(r"(?:^|[^A-Za-z0-9_-])" + re.escape(cand) + r"(?:$|[^A-Za-z0-9_-])", no_url, re.I):
                    return True, cand

    for rx in (
        SURFACE_EXT_RE,
        SURFACE_PATH_RE,
        MULTI_SEG_PATH_RE,
        CLI_FLAG_RE,
        HYPHEN_COMP_RE,
        CAMEL_COMP_RE,
        QUALIFIED_SURFACE_RE,
        USER_GROUP_RE,
    ):
        m = rx.search(no_url)
        if m:
            hit = next((g for g in m.groups() if g), m.group(0)).strip()
            return True, hit

    rm = ROUTE_RE.search(no_url)
    if rm:
        hit = (rm.group(1) or rm.group(2) or "").strip()
        if hit:
            return True, hit

    return False, "no surface matched"


def strip_out_of_scope(text):
    kept = []
    skip = False
    for line in text.split("\n"):
        s = line.strip()
        if re.match(r"^#{1,3}\s*out\s+of\s+scope\s*:?\s*$", s, re.I):
            skip = True
            continue
        if skip and ANY_HEAD_RE.match(s):
            skip = False
        if not skip:
            kept.append(line)
    return "\n".join(kept)


SURFACE_BUCKETS = OrderedDict([
    ("frontend", re.compile(r"\b(?:frontend|front-end|web\s+ui|browser\s+ui|react|vue|modal|dialog|\.tsx|\.jsx|\.css)\b", re.I)),
    ("backend", re.compile(r"\b(?:backend|back-end|api\s+server|rest\s+api|grpc|endpoint|microservice|controller|handler|/api/)\b", re.I)),
    ("cli", re.compile(r"\b(?:cli|command-line|subcommand|terminal\s+command)\b", re.I)),
    ("schema", re.compile(r"\b(?:schema|database|postgres|mysql|sqlite|ddl|\.sql)\b", re.I)),
    ("worker", re.compile(r"\b(?:worker|background\s+job|cron\s+job|queue\s+consumer|daemon)\b", re.I)),
    ("mobile", re.compile(r"\b(?:mobile\s+app|ios\s+app|android\s+app|\.swift|\.kt)\b", re.I)),
])


def eval_t8(corpus, ac_count, level, mode):
    if level >= 1 or mode == "epic":
        return True, "container/epic"
    if re.search(r"(?:\bis\s+an\s+epic\b|^#\s*epic\b|\btype\s*:\s*(?:epic|container)\b|\bintent\s*:\s*epic\b)", corpus, re.I | re.M):
        return True, "declared epic"

    in_scope = strip_out_of_scope(corpus)
    reasons = []

    if ac_count > 9:
        reasons.append("%d acceptance criteria (> 9)" % ac_count)

    # Migration (unless negated like "no migration" / "without migration")
    mig_cleaned = re.sub(r"\b(?:no|without(?:\s+a|\s+any)?)\s+(?:(?:\w+\s+)?migrations?)\b", "", in_scope, flags=re.I)
    if re.search(r"\bmigrations?\b", mig_cleaned, re.I):
        reasons.append("mentions migration")

    if re.search(r"\b(?:feature[- ]+)?flags?\b", in_scope, re.I) and re.search(
        r"\b(?:bake|staged\s+rollout|canary\s+rollout)\b", in_scope, re.I
    ):
        reasons.append("mentions flag plus bake/staged rollout")

    matched_buckets = [name for name, rx in SURFACE_BUCKETS.items() if rx.search(in_scope)]
    if len(matched_buckets) >= 3:
        reasons.append("3+ surfaces (%s)" % ", ".join(matched_buckets))

    if reasons:
        return False, "; ".join(reasons)
    return True, ""


def score_thinness(orig_paths, transcript_path=None, repo_names="", summary=None,
                   level=0, children_count=0, mode="code"):
    orig_texts = []
    for p in orig_paths:
        if os.path.isdir(p):
            for fname in sorted(os.listdir(p)):
                if fname.endswith(".md"):
                    orig_texts.append(strip_derived(read_text(os.path.join(p, fname))))
        elif os.path.exists(p):
            orig_texts.append(strip_derived(read_text(p)))

    orig_combined = "\n\n".join(orig_texts)
    has_transcript = transcript_path is not None and os.path.exists(transcript_path)
    answers = parse_transcript(transcript_path) if has_transcript else []
    full_corpus = orig_combined + ("\n\n" + "\n\n".join(answers) if answers else "")

    t1_ok, t1_ev = eval_t1(full_corpus, mode)
    valid_acs, rejected_acs = extract_valid_acs(orig_combined, answers, mode)
    ac_count = len(valid_acs)
    if ac_count > 0:
        t2_ok, t2_ev = True, "%d verifiable (%s)" % (ac_count, valid_acs[0][:80])
    elif rejected_acs > 0:
        t2_ok, t2_ev = False, "rejected %d unverifiable candidate(s)" % rejected_acs
    else:
        t2_ok, t2_ev = False, "0 verifiable acceptance criteria"

    word_count = count_prose_words(full_corpus)
    t3_ok = word_count >= 40
    t3_ev = "%d words" % word_count if t3_ok else "%d words (< 40)" % word_count

    eff_summary = extract_summary(summary, orig_texts)
    t4_ok, t4_ev = eval_t4(eff_summary)

    t5_ok, t5_ev = eval_t5(orig_combined, answers, has_transcript, mode)
    t6_ok, t6_ev = eval_t6(full_corpus, repo_names)

    if level >= 1:
        if word_count < 40 and children_count == 0:
            t7_ok = False
            t7_ev = "level %d container with %d words (< 40) and 0 children" % (level, word_count)
        else:
            t7_ok = True
            t7_ev = "level %d (%d words, %d children)" % (level, word_count, children_count)
    else:
        t7_ok, t7_ev = True, "level 0"

    t8_ok, t8_ev = eval_t8(full_corpus, ac_count, level, mode)

    checks = OrderedDict([
        ("T1", {"name": "outcome", "kind": "blocking", "passed": t1_ok, "evidence": t1_ev}),
        ("T2", {"name": "acceptance", "kind": "blocking", "passed": t2_ok, "evidence": t2_ev}),
        ("T3", {"name": "problem", "kind": "advisory", "passed": t3_ok, "evidence": t3_ev}),
        ("T4", {"name": "vague_verb", "kind": "advisory", "passed": t4_ok, "evidence": t4_ev}),
        ("T5", {"name": "decision", "kind": "blocking", "passed": t5_ok, "evidence": t5_ev}),
        ("T6", {"name": "surface", "kind": "advisory", "passed": t6_ok, "evidence": t6_ev}),
        ("T7", {"name": "container", "kind": "blocking", "passed": t7_ok, "evidence": t7_ev}),
        ("T8", {"name": "size", "kind": "advisory", "passed": t8_ok, "evidence": t8_ev}),
    ])

    blocking_failed = [k for k in CHECK_ORDER if checks[k]["kind"] == "blocking" and not checks[k]["passed"]]
    advisory_failed = [k for k in CHECK_ORDER if checks[k]["kind"] == "advisory" and not checks[k]["passed"]]

    if transcript_path is not None:
        ready = len(blocking_failed) == 0 and ac_count >= 3
    else:
        ready = len(blocking_failed) == 0

    return OrderedDict([
        ("ready", ready),
        ("blocking_failed", blocking_failed),
        ("advisory_failed", advisory_failed),
        ("ac_count", ac_count),
        ("word_count", word_count),
        ("checks", checks),
    ])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--original", nargs="+", required=True, help="human-written brief/ticket/source paths")
    ap.add_argument("--transcript", help="path to refine/transcript.md for post-answer re-scoring")
    ap.add_argument("--repo-names", default="", help="comma-separated repository or component names")
    ap.add_argument("--summary", help="explicit ticket summary line")
    ap.add_argument("--level", type=int, default=0, help="hierarchy level (0=leaf, >=1=container)")
    ap.add_argument("--children-count", type=int, default=0, help="existing children count for containers")
    ap.add_argument("--mode", default="code", help="ticket work mode (code, research, measure, ...)")
    ap.add_argument("--out", help="optional path to write JSON result atomically")
    a = ap.parse_args(argv)

    result = score_thinness(
        a.original,
        transcript_path=a.transcript,
        repo_names=a.repo_names,
        summary=a.summary,
        level=a.level,
        children_count=a.children_count,
        mode=a.mode,
    )
    rendered = json.dumps(result, indent=2) + "\n"
    if a.out:
        write_whole(a.out, rendered)
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
