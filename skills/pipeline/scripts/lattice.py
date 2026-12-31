"""The HTML page of dashboard.py: one self-contained file with an inline SVG graph per run.

render_html(state) is the only entry point. Everything a person reads is
rendered here, so the page works without its script; the script (PAGE_JS) adds
zoom, pan, the detail drawer, filters, kept state and live reload. A block
with data-nodes="stage:spec wave:P1" is what the drawer shows for those nodes.
"""
import hashlib
import html
import json
import re

from lattice_assets import PAGE_CSS, PAGE_JS, THEME_JS

STAGE_ORDER = ("intake", "refine", "prepare", "spec", "verify", "pr", "nurse", "merge", "sentinel", "learn", "done")
WORDS = {"done": "done", "active": "running", "needs": "needs you", "failed": "failed", "pending": "pending",
         "skipped": "skipped"}
ICONS = {  # drawn around 0,0 in a 14 px box, so a state is never colour alone
    "done": '<path d="M-5 0 L-1.5 4 L5.5 -4"/>',
    "active": '<circle r="5.5"/><circle class="dot" r="2.4"/>',
    "needs": '<path d="M0 -6 L0 1.5 M0 5 L0 5.4"/>',
    "failed": '<path d="M-4.5 -4.5 L4.5 4.5 M4.5 -4.5 L-4.5 4.5"/>',
    "pending": '<circle r="4.5"/>',
    "skipped": '<path d="M-5 0 L5 0"/>',
}


def esc(val):
    return html.escape(str(val if val is not None else ""), quote=True)


def safe_json_for_script(data):
    raw = json.dumps(data, separators=(",", ":"))
    for char in "&<>\u2028\u2029":
        raw = raw.replace(char, "\\u%04x" % ord(char))
    return raw


def revision(state):
    """A short id of what the page shows; the time it was rendered does not count."""
    seen = {k: v for k, v in state.items() if k != "generated_at"}
    text = json.dumps(seen, sort_keys=True, default=str) + PAGE_CSS + PAGE_JS
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


# ---------------------------------------------------------------- graph

GUTTER, GAP, PAD = 216, 44, 24
MIN_WIDTH = 1420


def _stage_rank(stage, guarded=None):
    if stage in ("gated", "escalated", "stopped"):
        return STAGE_ORDER.index(guarded if guarded in STAGE_ORDER else "verify")
    if stage == "incident":
        return STAGE_ORDER.index("sentinel")
    return STAGE_ORDER.index(stage) if stage in STAGE_ORDER else 2


def stage_state(node, run):
    cur = run["stage"]
    if cur == "none":
        return "pending"
    if node == "refine" and not run.get("refined") and (cur == "done" or _stage_rank(cur) > 1):
        return "skipped"
    if cur == "done":
        return "done"
    at = _stage_rank(cur, run["decision"].get("next_stage") if cur == "gated" else None)
    n = STAGE_ORDER.index(node)
    if n != at:
        return "done" if n < at else "pending"
    if cur in ("escalated", "incident"):
        return "failed"
    return "needs" if cur == "gated" else "pending" if cur == "stopped" else "active"


def current_node(run):
    """The node to look at first."""
    if run["needs_human"] and run["stage"] != "incident":
        return "stage:spur"
    if run["stage"] in ("gated", "escalated", "stopped"):
        return "stage:spur"
    return "stage:" + STAGE_ORDER[_stage_rank(run["stage"])]


def _fit(text, width, per_char):
    text = str(text or "")
    n = max(3, int(width / per_char))
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _ring(cx, cy, pct, label):
    r = 15
    around = 2 * 3.14159 * r
    return ('<circle class="ring-bg" cx="%.1f" cy="%.1f" r="%d"/>'
            '<circle class="ring-fg" cx="%.1f" cy="%.1f" r="%d" stroke-dasharray="%.1f %.1f" transform="rotate(-90 %.1f %.1f)"/>'
            '<text class="ring-lbl" x="%.1f" y="%.1f" text-anchor="middle">%s</text>') % (
                cx, cy, r, cx, cy, r, around * max(0, min(100, pct)) / 100.0, around, cx, cy, cx, cy + 3.4, esc(label))


class Graph:
    """Collects nodes and edges of one run and turns them into an SVG."""

    def __init__(self, run, live=True):
        self.run, self.live = run, live
        self.nodes, self.edges, self.under, self.at = [], [], [], {}
        self.uid = re.sub(r"[^A-Za-z0-9_-]", "-", run["key"])
        self.counts, self.review = {}, {}
        for d in run.get("decisions") or []:
            if d["kind"] in ("decision", "gap") and not d["superseded_by"]:
                for n in d["nodes"]:
                    self.counts[n] = self.counts.get(n, 0) + 1
                    self.review[n] = self.review.get(n, 0) + bool(d["mark"])

    def node(self, node_id, x, y, w, h, title, info, state, rings=(), small=False, about=""):
        self.at[node_id] = (x, y, w, h, state)
        n = self.counts.get(node_id, 0)
        room = w - 32 - 38 * len(rings)
        label = "%s, %s" % (title, WORDS[state])
        label += ", " + (about or str(info)) if about or info else ""
        label += ", " + plural(n, "decision") if n else ""
        parts = ['<rect class="box" x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%d"/>' % (x, y, w, h, 14 if small else 18),
                 '<g class="icon" transform="translate(%.1f %.1f)">%s</g>' % (x + 22, y + 21, ICONS[state]),
                 '<text class="word" x="%.1f" y="%.1f">%s</text>' % (x + 35, y + 25, WORDS[state].upper())]
        if n:
            parts.append('<g class="count%s"><path d="M%.1f %.1f l5 5 l-5 5 l-5 -5 z"/><text x="%.1f" y="%.1f">%d</text></g>' % (
                " review" if self.review.get(node_id) else "", x + w - 34, y + 16, x + w - 25, y + 25, n))
        if small:
            parts.append('<text class="name-s" x="%.1f" y="%.1f">%s</text>' % (x + 16, y + 50, esc(_fit(title, room, 7.9))))
        else:
            parts.append('<text class="name" x="%.1f" y="%.1f">%s</text>' % (x + 16, y + 57, esc(_fit(title, room, 11.5))))
            parts.append('<text class="info" x="%.1f" y="%.1f">%s</text>' % (x + 16, y + 78, esc(_fit(info, room, 7.4))))
        for i, (pct, text) in enumerate(rings):
            parts.append(_ring(x + w - 30 - 38 * (len(rings) - 1 - i), y + h - 33, pct, text))
        attrs = ('tabindex="0" role="button" data-run="%s" data-node="%s" data-title="%s" data-state="%s" aria-label="%s"' % (
            esc(self.run["key"]), esc(node_id), esc(title), esc(WORDS[state]), esc(label))
            if self.live else 'aria-hidden="true"')
        self.nodes.append('<g class="node st-%s" %s>%s</g>' % (state, attrs, "".join(parts)))

    def _path(self, d, cls):
        self.edges.append('<path class="edge%s" d="%s" marker-end="url(#%s-%s)"/>' % (
            " " + cls if cls else "", d, "done" if cls == "is-done" else "loop" if cls == "is-loop" else "arr", self.uid))

    def link(self, a, b):
        """Left to right, with a smooth bend when the two are at different heights."""
        ax, ay, aw, ah, ast = self.at[a]
        bx, by, _, bh, bst = self.at[b]
        x1, y1, x2, y2 = ax + aw, ay + ah / 2.0, bx - 5, by + bh / 2.0
        bend = min(x1 + (x2 - x1) / 2.0, x2 - GAP / 2.0)
        far = max(x1, x2 - 2 * GAP)  # a long one runs straight and bends at the end, clear of the columns between
        done = ast in ("done", "skipped") and bst != "pending"
        self._path("M%.1f %.1f H%.1f C%.1f %.1f %.1f %.1f %.1f %.1f" % (
            x1, y1, far, max(bend, x2 - GAP), y1, max(bend, x2 - GAP), y2, x2, y2), "is-done" if done else "")

    def down(self, a, b, y):
        """From the end of one lane to the start of the next, through the space between them at `y`."""
        ax, ay, aw, ah, ast = self.at[a]
        bx, by, bw, _, bst = self.at[b]
        x1, x2, r = ax + aw / 2.0 + 30, bx + bw / 2.0, 12
        s = -1 if x2 < x1 else 1
        self._path("M%.1f %.1f V%.1f q0 %d %d %d H%.1f q%d 0 %d %d V%.1f" % (
            x1, ay + ah, y - r, r, s * r, r, x2 - s * r, s * r, s * r, r, by - 5),
            "is-done" if ast == "done" and bst != "pending" else "")

    def back(self, a, b, y, label):
        """The feedback loop: out of the bottom of `a`, back into the bottom of `b`."""
        ax, ay, aw, ah, _ = self.at[a]
        bx, by, bw, bh, _ = self.at[b]
        x1, x2, r = ax + aw / 2.0 - 10, bx + bw / 2.0, 12
        if a == b:
            x2 = x1 - 60
        self._path("M%.1f %.1f V%.1f q0 %d %d %d H%.1f q%d 0 %d %d V%.1f" % (
            x1, ay + ah, y - r, r, -r, r, x2 + r, -r, -r, -r, by + bh + 5), "is-loop")
        self.edges.append('<text class="loop-lbl" x="%.1f" y="%.1f" text-anchor="middle">%s</text>' % (
            (x1 + x2) / 2.0, y + 17 if a == b else y - 8, esc(label)))

    def lane(self, y, h, title, note, width):
        self.under.append(
            '<g class="lane"><rect x="8" y="%.1f" width="%.1f" height="%.1f" rx="26"/>'
            '<text class="lane-title" x="32" y="%.1f"%s>%s</text><text class="lane-note" x="32" y="%.1f">%s</text></g>' % (
                y, width - 16, h, y + 46,
                ' textLength="172" lengthAdjust="spacingAndGlyphs"' if len(title) > 8 else "",  # whatever the font, it fits
                esc(title), y + 66, esc(note)))

    def svg(self, width, height, label):
        marks = "".join(
            '<marker id="%s-%s" class="m-%s" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" '
            'orient="auto"><path d="M1 1 L9 5 L1 9 z"/></marker>' % (m, esc(self.uid), m) for m in ("arr", "done", "loop"))
        return ('<svg class="lattice-svg" viewBox="0 0 %d %d" data-w="%d" data-h="%d" data-current="%s" role="group" '
                'aria-label="%s"><defs>%s</defs>%s%s%s</svg>') % (
                    width, height, width, height, esc(current_node(self.run)), esc(label), marks,
                    "".join(self.under), "".join(self.edges), "".join(self.nodes))


def render_graph(r, live=True):
    g = Graph(r, live)
    pkgs, slices = r.get("waves") or [], r.get("slices") or []
    groups = {}
    for p in pkgs:
        groups.setdefault(p["parallel_group"], []).append(p)
    columns = [groups[k] for k in sorted(groups)]
    pw, ph = 184, 66

    build_w = 180 + GAP + (len(columns) * (pw + GAP) if columns else 230 + GAP) + 190 + GAP + 200
    ship = (("pr", 144), ("nurse", 254), ("merge", 150), ("sentinel", 206), ("learn", 128), ("done", 120))
    ship_w = sum(w for _, w in ship) + 34 * (len(ship) - 1)
    width = max(MIN_WIDTH, GUTTER + max(build_w, ship_w) + PAD + 8)

    # PLAN
    top, nh = 8, 96
    plan_h = nh + 2 * PAD
    y = top + PAD
    g.lane(top, plan_h, "PLAN", "what to build", width)
    step = (width - GUTTER - PAD - 8 - 3 * 240) / 2.0
    for i, (name, info) in enumerate((
            ("intake", r["mode"]), ("refine", "" if r["stage"] == "none" else "asked a person" if r.get("refined") else "not needed"),
            ("prepare", "size %s · rigor %s" % (r["size"], r["rigor"]) if r["size"] else ""))):
        g.node("stage:" + name, GUTTER + i * (240 + min(step, 90)), y, 240, nh, name, info, stage_state(name, r))
    g.link("stage:intake", "stage:refine")
    g.link("stage:refine", "stage:prepare")

    # BUILD & VERIFY
    top += plan_h + 34
    rows = max([len(c) for c in columns] or [1])
    loops = r["round"] > 1 or r.get("lane")
    body = max(nh, rows * ph + (rows - 1) * 16)
    build_h = body + 2 * PAD + (22 if columns else 0) + (40 if loops else 0)
    mid = top + PAD + (22 if columns else 0) + body / 2.0
    g.lane(top, build_h, "BUILD & VERIFY", "round %d" % r["round"], width)
    spare = (width - GUTTER - PAD - 8 - build_w) / float(len(columns or [1]) + 2)
    gap = GAP + max(0.0, spare)
    x = GUTTER
    spec = stage_state("spec", r)
    live_claims = sum(1 for c in r["claims"] if c.get("live"))
    g.node("stage:spec", x, mid - nh / 2.0, 180, nh, "spec", plural(live_claims, "claim") if live_claims else "no claims yet", spec)
    x += 180 + gap
    if columns:
        ready = set((r.get("wave_summary") or {}).get("ready") or [])
        for i, col in enumerate(columns):
            g.under.append('<text class="wave-hdr" x="%.1f" y="%.1f" text-anchor="middle">WAVE %d</text>' % (
                x + pw / 2.0, top + PAD + 6, i))
            py = mid - (len(col) * ph + (len(col) - 1) * 16) / 2.0
            for p in col:
                raw = p["status"]
                state = {"done": "done", "failed": "failed", "running": "active", "skipped": "skipped"}.get(raw, "pending")
                g.node("wave:" + p["id"], x, py, pw, ph, ("%s %s" % (p["id"], p["title"])).strip(), "", state, small=True,
                       about="wave %d%s" % (i, ", ready to build" if p["id"] in ready else ""))
                py += ph + 16
            x += pw + gap
    else:
        g.node("stage:build", x, mid - nh / 2.0, 230, nh, "build", "one package" if live_claims else "",
               "pending" if spec == "active" and not live_claims else spec)
        x += 230 + gap
    g.node("stage:verify", x, mid - nh / 2.0, 190, nh, "verify", ("round %d %s" % (r["round"], (r.get("verdict") or "") if r.get("verdict_round") == r["round"] else "")).strip(),
           stage_state("verify", r))
    x += 190 + gap
    waiting = str(r["waiting_on"] or "")
    title = "escalated" if r["stage"] == "escalated" else "gate " + waiting[5:] if waiting.startswith("gate ") else "gate"
    g.node("stage:spur", x, mid - nh / 2.0, 200, nh, title, "waits for an answer" if r["needs_human"] else "stopped"
           if r["stage"] == "stopped" else "nothing waiting", "needs" if r["needs_human"] else "pending")

    if columns:
        ids = {p["id"] for p in pkgs}
        needed = {d for p in pkgs for d in p["depends_on"]}
        for p in pkgs:
            deps = [d for d in p["depends_on"] if d in ids and d != p["id"]]
            for d in deps or ["stage:spec"]:
                g.link(d if d == "stage:spec" else "wave:" + d, "wave:" + p["id"])
            if p["id"] not in needed:
                g.link("wave:" + p["id"], "stage:verify")
        first = "wave:" + columns[0][-1]["id"]
    else:
        g.link("stage:spec", "stage:build")
        g.link("stage:build", "stage:verify")
        first = "stage:build"
    g.link("stage:verify", "stage:spur")
    g.down("stage:prepare", "stage:spec", top - 17)
    if loops:
        lane = r.get("lane")
        g.back("stage:verify", {"fix": first, "verify": "stage:verify"}.get(lane, "stage:spec"), top + build_h - 24,
               "round %d%s" % (r["round"], ", %s lane" % lane if lane else ""))

    # SHIP
    top += build_h + 34
    sh = 88
    body = max(nh, len(slices) * sh + (len(slices) - 1) * 20) if slices else nh
    ship_h = body + 2 * PAD
    mid = top + PAD + body / 2.0
    g.lane(top, ship_h, "SHIP", "to production", width)
    nurse, review = r["nurse"], r["review"]
    ci = 100 if nurse["done"] else 25 if nurse["passes"] else 0
    sanity = 100 if r["sanity"]["verdict"] == "MATCH" else 50 if r["sanity"]["verdict"] else 0
    wanted = max(1, review["required_approvals"])
    rev = 100 if review["approvals"] >= wanted else int(review["approvals"] * 100 / wanted)
    rollout, soak = r["sentinel"].get("rollout"), r["sentinel"].get("soak") or {}
    soaked = soak.get("pct", 100 if r["stage"] in ("learn", "done") else 0)
    pr = r["pr"]
    infos = {
        "pr": "#%s" % pr["number"] if pr.get("number") else "not open yet",
        "merge": "merged" if pr.get("merged_sha") else "not merged",
        "sentinel": "%d/%d live%s" % (rollout["settled_count"], rollout["total"], " " + rollout["active_env"]
                                      if rollout.get("active_env") else "") if rollout else "%d%% watched" % soaked,
        "learn": "lessons", "done": "",
    }
    gap = 34 + (width - GUTTER - PAD - 8 - ship_w) / float(len(ship) - 1)
    x = GUTTER
    for name, w in ship:
        if name == "nurse" and slices:
            sy = mid - (len(slices) * sh + (len(slices) - 1) * 20) / 2.0
            for s in slices:
                merged, opened = s["state"].lower() == "merged", s["state"].lower() == "open"
                g.node("slice:" + s["id"], x, sy, w, sh, s["id"] + (" #%s" % s["pr_number"] if s.get("pr_number") else ""),
                       ", ".join(s["reviewers"]) or s["state"], "done" if merged else "active" if opened else "pending",
                       rings=[(100 if merged else v if opened else 0, t) for v, t in ((ci, "CI"), (sanity, "SAN"), (rev, "REV"))],
                       about="%s, %s" % (s["title"], s["state"]))
                sy += sh + 20
        elif name == "nurse":
            g.node("stage:nurse", x, mid - nh / 2.0, w, nh, "nurse", r["sanity"]["verdict"] or "CI, review", stage_state("nurse", r),
                   rings=((ci, "CI"), (sanity, "SAN"), (rev, "REV")),
                   about="CI %d%%, sanity %s, %d of %d approvals" % (
                       ci, r["sanity"]["verdict"] or "pending", review["approvals"], review["required_approvals"]))
        else:
            g.node("stage:" + name, x, mid - nh / 2.0, w, nh, name, infos[name], stage_state(name, r),
                   rings=((soaked, "OK"),) if name == "sentinel" else (),
                   about=rollout["summary"] if name == "sentinel" and rollout else "")
        x += w + gap
    middle = ["slice:" + s["id"] for s in slices] or ["stage:nurse"]
    for m in middle:
        g.link("stage:pr", m)
        g.link(m, "stage:merge")
    for a, b in zip(middle, middle[1:]):
        ax, ay, aw, ah, _ = g.at[a]
        g._path("M%.1f %.1f V%.1f" % (ax + aw / 2.0, ay + ah, g.at[b][1] - 5), "")
    for a, b in (("merge", "sentinel"), ("sentinel", "learn"), ("learn", "done")):
        g.link("stage:" + a, "stage:" + b)
    g.down("stage:verify", "stage:pr", top - 17)
    return g.svg(width, top + ship_h + 8, "Graph of run %s" % r["key"])


# ---------------------------------------------------------------- text blocks

def command(text, label="Copy"):
    return ('<div class="cmd"><code>%s</code><button type="button" class="btn copy" data-copy="%s">%s</button></div>' % (
        esc(text), esc(text), esc(label))) if text else ""


MARKS = {"assumption": "assumption", "default": "default taken", "gap": "not logged", "none": "nothing to decide"}


def decision_item(d):
    old = bool(d["superseded_by"])
    review = bool(d["mark"] in ("assumption", "default", "gap") and not old)
    who = {"human": "a person", "default": "nobody was asked"}.get(d["by"], d["role"] or d["by"])
    head = [t for t in (d["stage"], "round %d" % d["round"] if d["round"] else "", (d["ts"] or "")[:16].replace("T", " "), who) if t]
    if d["kind"] in ("gap", "none"):
        what = '<p class="d-q">%s</p>' % esc(
            "No decision on %s was logged." % d["topic"] if d["kind"] == "gap" else "%s: %s" % (d["topic"], d["why"]))
    else:
        what = '<p class="d-q">%s</p><p class="d-c">%s</p>' % (esc(d["question"]), esc(d["choice"]))
        if d["why"]:
            what += '<p class="d-w">%s</p>' % esc(d["why"])
        if d["alternatives"]:
            what += '<p class="d-w">Not taken: %s</p>' % esc("; ".join(d["alternatives"]))
    chips = '<span class="chip c-%s">%s</span>' % (d["mark"], MARKS[d["mark"]]) if d["mark"] else ""
    if old:
        chips += '<span class="chip c-old">superseded by %s</span>' % esc(d["superseded_by"])
    if d["supersedes"]:
        chips += '<span class="chip">replaces %s</span>' % esc(d["supersedes"])
    if d["derived"]:
        chips += '<span class="chip" title="Not in decisions.jsonl">from %s</span>' % (
            "config.json" if d["stage"] == "config" else "status.json" if d["stage"] != "intake" else "intake.md")
    return ('<li class="decision%s%s" data-stage="%s" data-review="%d" data-nodes="%s">'
            '<div class="d-meta">%s<span>%s</span> %s</div>%s%s</li>') % (
                " is-old" if old else "", " m-" + d["mark"] if d["mark"] else "", esc(d["stage"]), review,
                esc(" ".join(d.get("nodes") or ())), '<span class="d-id">%s</span>' % esc(d["id"]) if d["id"] else "", esc(" · ".join(head)), chips, what, command(d["change"], "Copy change"))


def decision_list(rows):
    return '<ol class="ledger">%s</ol>' % "".join(map(decision_item, rows))


def _ledger(r):
    rows = r["decisions"]
    stages, n_review = [], 0
    for d in rows:
        if d["stage"] and d["stage"] not in stages:
            stages.append(d["stage"])
        n_review += d["mark"] in ("assumption", "default", "gap") and not d["superseded_by"]
    chips = [("all", "All", len(rows)), ("review", "To review", n_review)]
    chips += [(s, "PR" if s == "pr" else s.capitalize(), sum(d["stage"] == s for d in rows)) for s in stages]
    if not rows:
        body = '<p class="soft">Nothing has been decided yet.</p>'
    else:
        body = '<div class="chips" role="group" aria-label="Filter decisions by stage">%s</div>%s' % (
            "".join('<button type="button" class="pill" data-stage-filter="%s" aria-pressed="%s">%s <b>%d</b></button>' % (
                esc(k), "true" if k == "all" else "false", esc(t), n) for k, t, n in chips), decision_list(rows))
    if r.get("decisions_damaged"):
        body += '<p class="soft">%s in decisions.jsonl could not be read or have a wrong field.</p>' % plural(r["decisions_damaged"], "line")
    return '<section class="block decisions" data-list="Decisions"><h3>Decisions</h3>%s</section>' % body


def _section(name, title, body, nodes="", count=None):
    """A foldable block; `nodes` are those whose drawer shows it whole, items may carry their own."""
    return ('<details class="block" data-sec="%s" data-list="%s"%s><summary>%s%s</summary>%s</details>' % (
        name, esc(title), ' data-nodes="%s"' % esc(nodes) if nodes else "", esc(title),
        " <b>%d</b>" % count if count is not None else "", body)) if body else ""


def _items(rows):
    """[(nodes, text)] as a list whose items the drawer can pick."""
    return "<ul>%s</ul>" % "".join(
        "<li%s>%s</li>" % (' data-nodes="%s"' % esc(n) if n else "", esc(t)) for n, t in rows) if rows else ""


def _sections(r):
    out = []
    here = current_node(r)
    dec = r["decision"]
    step = _items([("", t) for t in (
        "%s: %s" % (dec.get("action") or "none", dec.get("reason") or ""),
        "next stage: %s" % dec["next_stage"] if dec.get("next_stage") and dec["next_stage"] != r["stage"] else "",
        "blocked by: %s" % "; ".join(map(str, dec.get("blockers") or [])) if dec.get("blockers") else "",
        r["last_event"] and "last event: %s %s" % (r["last_ts"], r["last_event"])) if t])
    ask = '<p class="ask">%s</p>' % esc(r["question"]) if r["question"] else ""
    out.append(_section("next", "Next step", ask + step + (
        command(r["resume_cmd"], "Copy Resume Command") if r["stage"] != "done" else ""), here))
    claims = [c for c in r["claims"] if c.get("live")]
    out.append(_section("claims", "Spec claims", _items([
        ("", "%s [%s, %s stakes, %s] %s%s%s" % (
            c["id"], c["type"] or "untyped", c.get("stakes") or "high", c["status"], c["title"],
            ". Asked for by: " + c["origin"] if c.get("origin") and not c.get("drop") else "",
            ". Bounds: " + c["bounds"] if c["bounds"] else "")) for c in claims]),
        "stage:spec stage:verify", len(claims)))
    added = [c for c in claims if c.get("drop")]
    out.append(_section("added", "Added by an agent, not in the ticket", "".join(
        "<p>%s</p>%s" % (esc("%s %s. %s" % (c["id"], c["title"], c["origin"])), command(c["drop"], "Copy the command that drops it"))
        for c in added), "stage:spec", len(added)))
    for key, title in (("open_problems", "Open problems"), ("known_limits", "Known limits")):
        rows = r.get(key) or []
        out.append(_section(key.split("_")[0], title, _items([
            ("", "%s %s: %s" % (f["claim"], f["id"], f["observed"] or f["title"])) for f in rows]), "stage:verify stage:pr", len(rows)))
    out.append(_section("waves", "Work packages", _items([
        ("wave:" + p["id"], "%s %s, wave %d, %s%s%s" % (
            p["id"], p["title"], p["parallel_group"], p["status"],
            ". Needs " + ", ".join(map(str, p["depends_on"])) if p["depends_on"] else "",
            ". Files: " + ", ".join(map(str, p["files"])) if p["files"] else "")) for p in r["waves"]]), count=len(r["waves"])))
    out.append(_section("slices", "Stacked pull requests", _items([
        ("slice:%s stage:pr" % s["id"], "%s%s %s, %s. %s on %s%s%s" % (
            s["id"], " #%s" % s["pr_number"] if s["pr_number"] else "", s["title"], s["state"], s["branch"], s["base_branch"],
            ". Reviewers: " + ", ".join(map(str, s["reviewers"])) if s["reviewers"] else "",
            ". Files: " + ", ".join(map(str, s["files"])) if s["files"] else "")) for s in r["slices"]]), count=len(r["slices"])))
    found = [("", "%s (%s, %s) %s: %s" % (f["id"], f["severity"], f["triage"], f["fingerprint"], f["observed"])) for f in r["findings"]]
    found += [("", "%s on %s, %s, rounds %s" % (l["fingerprint"], l["claim"], l["status"], ", ".join(map(str, l["rounds"]))))
              for l in r["ledger"]]
    out.append(_section("findings", "Verifier findings", _items(found), "stage:verify", len(found)))
    rl = r["sentinel"].get("rollout")
    if rl:
        out.append(_section("rollout", "Rollout Environments", "<p>%s</p>" % esc(rl["summary"]) + _items([
            ("", "%s%s%s" % (e["label"], ", version " + e["version"] if e["version"] else "",
                             ", " + plural(e["passes"], "pass").replace("passs", "passes") if e["passes"] else ""))
            for e in rl["environments"]]), "stage:sentinel"))
    pp = r.get("pain_points")
    if pp:
        out.append(_section("pain", "Pain Points", _items([
            ("", "retrospector: %s. %s" % ("run" if pp["should_run_retrospector"] else "skip", pp["reason"])),
            ("", "strong: %d, recurring: %d" % (pp["strong_count"], pp["recurring_count"]))] + [
            ("", "%s [%s, %d] %s" % (m["fingerprint"], "strong" if m["strong"] else "soft", m["count"], m["signature"]))
            for m in pp["summaries"]]), "stage:learn"))
    out.append(_section("files", "State files", "".join(
        '<p class="path">%s</p>' % esc(p) for p in r["artifacts"]), count=len(r["artifacts"])))
    return "".join(out)


def _bar(label, value, note, pct):
    pct = max(0, min(100, int(pct)))
    return ('<div class="bar%s"><div class="bar-top"><span>%s</span><b>%s</b></div>'
            '<div class="track"><i style="width:%d%%"></i></div><small>%s</small></div>') % (
                " is-high" if pct >= 85 else "", esc(label), esc(value), pct, esc(note))


def _budgets(r):
    c, iso = r["costs"], r["costs"]["by_isolation"]
    capped, rebased = c["max_cost_usd"] > 0, c["rebased"]
    return '<section class="block"><h3>Budget</h3><div class="bars">%s</div></section>' % "".join((
        _bar("Spend", "$%.2f / $%.2f" % (c["cost_usd"], c["max_cost_usd"]) if capped else "$%.2f, no cap" % c["cost_usd"],
             "rebased window, lifetime $%.2f" % c["lifetime_cost_usd"] if rebased else "whole run",
             c["cost_usd"] * 100.0 / c["max_cost_usd"] if capped else 0),
        _bar("Agent spawns", "%d / %d" % (c["spawns"], c["max_spawns"]),
             "subagent %d, subsession %d, same session %d%s" % (
                 iso["subagent"], iso["subsession"], iso["same-session"],
                 ", lifetime %d" % c["lifetime_spawns"] if rebased else ""), c["spawns"] * 100.0 / max(1, c["max_spawns"])),
        _bar("Active minutes", "%d / %d" % (c["wall_minutes"], c["max_wall_minutes"]),
             "lifetime %d" % c["lifetime_wall_minutes"] if rebased else "waits for people not counted",
             c["wall_minutes"] * 100.0 / max(1, c["max_wall_minutes"])),
        _bar("Rounds", "%d / %d" % (c["round"], c["max_rounds"]),
             "round %d in total" % c["lifetime_round"] if rebased else "rigor %s" % r["rigor"],
             c["round"] * 100.0 / max(1, c["max_rounds"]))))


def run_state(r):
    """(state, word) of a whole run."""
    if r["needs_human"]:
        return ("failed" if r["stage"] == "incident" else "needs"), r["waiting_on"] or "needs you"
    if r["stage"] == "done":
        return "done", "done"
    return ("pending" if r["stage"] in ("stopped", "gated", "escalated") else "active"), r["stage"]


def _badge(state, word):
    return '<span class="badge st-%s"><svg viewBox="-8 -8 16 16" aria-hidden="true"><g class="icon">%s</g></svg>%s</span>' % (
        state, ICONS[state], esc(word))


def _category(r):
    return "needs-you" if r["needs_human"] else "done" if r["stage"] == "done" else "active"


TOOLS = (("out", "−", "Zoom out"), ("in", "+", "Zoom in"), ("fit", "Fit", "Show the whole graph"),
         ("reset", "Reset", "Back to the first view"))


def _panel(svg, key):
    tools = "".join('<button type="button" class="btn" data-zoom="%s" aria-label="%s" title="%s">%s</button>' % (k, t, t, s)
                    for k, s, t in TOOLS)
    return ('<div class="graph" data-graph="%s"><div class="tools"><output class="zoom-pct" aria-label="Zoom level"></output>%s</div>'
            '<div class="canvas"><div class="view" tabindex="0" role="group" aria-label="Run graph. Arrow keys move it, plus and minus zoom, 0 fits it. '
            'Tab goes through the nodes, Enter opens one.">%s</div>'
            '<p class="hint" aria-hidden="true"></p>'
            '<aside class="drawer" hidden aria-label="Details of the selected node"></aside></div></div>') % (esc(key), tools, svg)


def _run_section(r):
    state, word = run_state(r)
    return ('<section class="run" data-run-key="%s" data-category="%s"><div class="run-hdr"><h2>%s</h2>%s'
            '<span class="tag">%s</span><span class="tag">rigor %s</span><span class="tag">round %d</span></div>'
            '<p class="run-sum">%s</p>%s<div class="cols"><div>%s</div><div>%s%s</div></div></section>') % (
                esc(r["key"]), _category(r), esc(r["key"]), _badge(state, word), esc(r["mode"]), esc(r["rigor"]), r["round"],
                esc(r["summary"]), _panel(render_graph(r), r["key"]), _ledger(r), _budgets(r), _sections(r))


def _nothing(front_door):
    empty = {"key": "none", "stage": "none", "mode": "", "size": "", "rigor": "", "round": 1, "claims": [], "decision": {},
             "needs_human": False, "waiting_on": None, "nurse": {"done": False, "passes": 0}, "sanity": {"verdict": None},
             "review": {"approvals": 0, "required_approvals": 0}, "sentinel": {}, "pr": {}}
    svg = render_graph(empty, live=False)
    return '<section class="run" data-category="all"><p class="run-sum">No runs yet. Start one with <code>%s &lt;input&gt;</code>.</p>%s</section>' % (
        esc(front_door), _panel(svg, "none"))


def _needs(state):
    if not state["needs_you"]:
        return ""
    keys = {r["key"] for r in state["runs"]}
    return '<section class="needs" aria-label="Needs you"><h2>Needs you</h2><ul>%s</ul></section>' % "".join(
        '<li><div class="n-top">%s<span class="n-on">%s</span></div><p>%s</p>%s</li>' % (
            '<button type="button" class="n-key" data-select-run="%s">%s</button>' % (esc(n["key"]), esc(n["key"]))
            if n["key"] in keys else '<span class="n-key">%s</span>' % esc(n["key"]),
            esc(n["waiting_on"]), esc(n["question"]), command(n["resume_cmd"])) for n in state["needs_you"])


def _home(state):
    out = []
    if state["home_decisions"]:
        out.append('<section class="block"><h3>Factory defaults</h3><p class="soft">What setup and <code>config</code> decided for '
                   'every run.</p>%s</section>' % decision_list(state["home_decisions"]))
    if state["epics"]:
        rows = []
        for e in state["epics"]:
            counts = [(k, e[k]) for k in ("done", "running", "gated", "ready", "blocked")]
            total = max(1, sum(n for _, n in counts))
            rows.append('<div class="epic"><div class="run-hdr"><h4>%s</h4><span class="tag">%s</span></div><p>%s</p>'
                        '<div class="stackbar" aria-hidden="true">%s</div><p class="soft">%s</p>%s</div>' % (
                            esc(e["key"]), esc(e["stage"]), esc(e["summary"]),
                            "".join('<i class="b-%s" style="width:%.2f%%"></i>' % (k, n * 100.0 / total) for k, n in counts if n),
                            ", ".join("%d %s" % (n, k) for k, n in counts),
                            _section("epic-" + re.sub(r"\W", "-", e["key"]), "Decisions", decision_list(e["decisions"]),
                                     count=len(e["decisions"])) if e["decisions"] else ""))
        out.append('<section class="block"><h3>Epics</h3>%s</section>' % "".join(rows))
    out.append(_section("gaps", "Gaps", _items([("", g) for g in state["gaps"]]), count=len(state["gaps"])))
    out.append(_section("learned", "Learned since last view", _items([("", l) for l in state["learned"]]), count=len(state["learned"])))
    return '<div class="home">%s</div>' % "".join(out) if any(out) else ""


def render_live_fragments(state, rev=""):
    """Pre-rendered HTML fragments pushed over SSE so an open page updates in place without reloading."""
    k, runs = state["kpis"], state["runs"]
    pills = "".join(
        '<button type="button" class="pill run-pill" data-select-run="%s" data-category="%s" title="%s" aria-pressed="false">%s</button>' % (
            esc(r["key"]), _category(r), esc(r["summary"]), _badge(run_state(r)[0], r["key"])) for r in runs)
    kpis = (("Needs you", k["needs_you"], "is-needs" if k["needs_you"] else ""), ("Running", k["running"], ""),
            ("Waiting on CI or review", k["waiting"], ""), ("Done", k["done"], ""),
            ("Lifetime spend", "$%.2f" % k["fleet_cost_usd"], ""), ("Agent spawns", k["fleet_spawns"], ""))
    n_needs = sum(r["needs_human"] for r in runs)
    n_done = sum(_category(r) == "done" for r in runs)
    filters = (("all", "All", len(runs)), ("needs-you", "Needs you", n_needs), ("active", "Active", len(runs) - n_needs - n_done),
               ("done", "Done", n_done))
    return {
        "rev": rev,
        "kpis_html": "".join('<div class="kpi %s"><b>%s</b><span>%s</span></div>' % (c, esc(v), esc(t)) for t, v, c in kpis),
        "needs_html": _needs(state),
        "picks_html": ('<div class="chips" role="group" aria-label="Filter runs">%s</div>'
                       '<div class="chips" role="group" aria-label="Choose a run">%s</div>') % (
            "".join('<button type="button" class="pill" data-filter="%s" aria-pressed="%s">%s <b>%d</b></button>' % (
                f, "true" if f == "all" else "false", t, n) for f, t, n in filters), pills) if runs else "",
        "runs_html": "".join(map(_run_section, runs)) or _nothing(state["front_door"]),
        "home_html": _home(state),
    }


def render_html(state, rev="", sidecar="", watch="", serve_cfg=None):
    """The page. `rev` and `sidecar` let an open page find out that a newer one was written."""
    k, hb, runs = state["kpis"], state["heartbeat"], state["runs"]
    pills = "".join(
        '<button type="button" class="pill run-pill" data-select-run="%s" data-category="%s" title="%s" aria-pressed="false">%s</button>' % (
            esc(r["key"]), _category(r), esc(r["summary"]), _badge(run_state(r)[0], r["key"])) for r in runs)
    kpis = (("Needs you", k["needs_you"], "is-needs" if k["needs_you"] else ""), ("Running", k["running"], ""),
            ("Waiting on CI or review", k["waiting"], ""), ("Done", k["done"], ""),
            ("Lifetime spend", "$%.2f" % k["fleet_cost_usd"], ""), ("Agent spawns", k["fleet_spawns"], ""))
    n_needs = sum(r["needs_human"] for r in runs)
    n_done = sum(_category(r) == "done" for r in runs)
    filters = (("all", "All", len(runs)), ("needs-you", "Needs you", n_needs), ("active", "Active", len(runs) - n_needs - n_done),
               ("done", "Done", n_done))
    serve_attrs = ""
    if serve_cfg:
        serve_attrs = ' data-serve="1" data-poll-ms="%d" data-demo="%s"' % (
            int(serve_cfg.get("poll_ms") or 250), "1" if serve_cfg.get("demo") else "0")
    return "".join((
        '<!doctype html>\n<html lang="en" data-rev="%s" data-sidecar="%s"%s>\n<head>\n<meta charset="utf-8">\n' % (
            esc(rev), esc(sidecar), serve_attrs),
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>Factory: %s</title>\n' % esc(state["profile"]),
        "<style>%s</style>\n<script>%s</script>\n</head>\n<body>\n" % (PAGE_CSS, THEME_JS),
        '<header class="top"><div><h1>Factory</h1><p class="meta">profile %s · %s · heartbeat %s, loop %s</p></div>' % (
            esc(state["profile"]), esc(state["home"]), esc(hb["last_tick"]), esc(hb["loop"])),
        '<div class="top-side"><span class="live" id="live" role="status" data-watch="%s" data-at="%s"><i></i>'
        '<span>rendered %s</span></span>' % (esc(watch), esc(state["generated_at"]), esc(state["generated_at"])),
        '<button type="button" class="btn is-hot" id="update-ready" hidden>Update ready</button>'
        '<button id="theme-toggle" class="btn" type="button">Theme</button></div></header>\n<main>\n',
        '<section class="kpis" aria-label="Totals">%s</section>\n' % "".join(
            '<div class="kpi %s"><b>%s</b><span>%s</span></div>' % (c, esc(v), esc(t)) for t, v, c in kpis),
        _needs(state),
        '<nav class="pick" aria-label="Runs"><div class="chips" role="group" aria-label="Filter runs">%s</div>'
        '<div class="chips" role="group" aria-label="Choose a run">%s</div></nav>\n' % ("".join(
            '<button type="button" class="pill" data-filter="%s" aria-pressed="%s">%s <b>%d</b></button>' % (
                f, "true" if f == "all" else "false", t, n) for f, t, n in filters), pills) if runs else "",
        '<p class="soft no-match" hidden>No run matches this filter.</p>',
        "".join(map(_run_section, runs)) or _nothing(state["front_door"]),
        _home(state),
        '\n</main>\n<div class="sr" id="say" role="status"></div>\n',
        '<script id="factory-lattice-data" type="application/json">%s</script>\n' % safe_json_for_script(state),
        "<script>%s</script>\n</body>\n</html>\n" % PAGE_JS,
    ))
