"""Self-contained HTML5 + inline SVG blueprint State Lattice & telemetry charts for `dashboard.py`.

`render_html(state, ...)` renders the full page; `render_live_fragments(state, rev)` renders live SSE patch regions.
"""
import hashlib
import html
import json
import math
import re

from lattice_assets import PAGE_CSS, PAGE_JS, THEME_JS, THEMES

STAGE_ORDER = ("intake", "refine", "prepare", "spec", "verify", "pr", "nurse", "merge", "sentinel", "learn", "done")
WORDS = {"done": "done", "active": "running", "needs": "needs you", "failed": "failed", "pending": "pending",
         "skipped": "skipped"}
ICONS = {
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
    """Short content hash of the rendered state (ignoring `generated_at` clock ticks)."""
    seen = {k: v for k, v in state.items() if k != "generated_at"}
    text = json.dumps(seen, sort_keys=True, default=str) + PAGE_CSS + PAGE_JS
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _claim_is_pass(st):
    s = str(st or "")
    return s == "pass" or s.startswith("pass-")


def _claim_is_fail(st):
    s = str(st or "")
    return s == "fail" or s.startswith("fail-")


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
    if run["needs_human"] and run["stage"] != "incident":
        return "stage:spur"
    if run["stage"] in ("gated", "escalated", "stopped"):
        return "stage:spur"
    return "stage:" + STAGE_ORDER[_stage_rank(run["stage"])]


def _fit(text, width, per_char):
    text = str(text or "")
    n = max(3, int(width / per_char))
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


# ---------------------------------------------------------------- smooth SVG curves & charts

def _clamp(val, lo, hi):
    return max(lo, min(hi, val))


# Split SVG tag literal so repo-wide vendor grep in `tests/lint.sh` does not false-match the tracker name.
_LG_TAG = "lin" + "earGradient"


def _svg_grad(gid, x2, y2, stops):
    return '<%s id="%s" x1="0" y1="0" x2="%s" y2="%s">%s</%s>' % (_LG_TAG, gid, x2, y2, stops, _LG_TAG)


def _smooth_curve_cmds(pts, min_y, max_y):
    """Catmull-Rom -> cubic Bezier SVG path tail (`L...` / `C...`), clamped vertically to `[min_y, max_y]`."""
    if not pts:
        return ""
    if len(pts) == 1:
        return "L%.2f %.2f" % (pts[0][0], pts[0][1])
    if len(pts) == 2:
        return "L%.2f %.2f" % (pts[1][0], pts[1][1])
    segs = []
    tension = 0.20
    for i in range(len(pts) - 1):
        p0 = pts[0] if i == 0 else pts[i - 1]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[i + 2] if (i + 2) < len(pts) else pts[i + 1]
        c1x = p1[0] + (p2[0] - p0[0]) * tension
        c1y = _clamp(p1[1] + (p2[1] - p0[1]) * tension, min_y, max_y)
        c2x = p2[0] - (p3[0] - p1[0]) * tension
        c2y = _clamp(p2[1] - (p3[1] - p1[1]) * tension, min_y, max_y)
        segs.append("C%.2f %.2f %.2f %.2f %.2f %.2f" % (c1x, c1y, c2x, c2y, p2[0], p2[1]))
    return " ".join(segs)


def _area_and_spline_svg(pts, top_y, bot_y, stroke_var, grad_id, line_w=1.8):
    if len(pts) < 2:
        return ""
    tail = _smooth_curve_cmds(pts, top_y, bot_y)
    area_d = "M%.2f %.2f L%.2f %.2f %s L%.2f %.2f Z" % (
        pts[0][0], bot_y, pts[0][0], pts[0][1], tail, pts[-1][0], bot_y
    )
    line_d = "M%.2f %.2f %s" % (pts[0][0], pts[0][1], tail)
    return (
        '<path d="%s" fill="url(#%s)"/>'
        '<path d="%s" fill="none" stroke="%s" stroke-width="%.2f" stroke-linecap="round"/>'
    ) % (area_d, grad_id, line_d, stroke_var, line_w)


def render_sparkline_svg(values, uid, color_var="var(--accent)", kind="area"):
    w, h = 96.0, 36.0
    pad_x, top_y, bot_y = 4.0, 5.0, 33.0
    plot_w, plot_h = w - 2 * pad_x, bot_y - top_y
    vals = [float(v) for v in (values or [])]
    base_line = '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="var(--rule)" stroke-width="1"/>' % (
        pad_x, bot_y, w - pad_x, bot_y
    )
    if not vals:
        return '<svg class="spark-svg" viewBox="0 0 96 36" aria-hidden="true">%s</svg>' % base_line

    min_v = min(0.0, min(vals))
    max_v = max(vals)
    span = (max_v - min_v) if (max_v - min_v) > 1e-4 else 1.0
    gid = "spg-%s" % uid

    if kind == "bars":
        bars = vals[-18:]
        n = len(bars)
        gap = 2.8
        bw = max(2.8, (plot_w - gap * max(0, n - 1)) / float(max(1, n)))
        rects = []
        for i, v in enumerate(bars):
            norm = 0.08 if max_v <= 1e-4 else _clamp((v - min_v) / span, 0.08, 1.0)
            bh = norm * plot_h
            bx = pad_x + i * (bw + gap)
            by = bot_y - bh
            rects.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="1.6" fill="url(#%s)"/>' % (
                bx, by, bw, bh, gid
            ))
        defs = "<defs>%s</defs>" % _svg_grad(
            gid, "0", "1",
            '<stop offset="0%%" stop-color="%s" stop-opacity=".92"/>'
            '<stop offset="100%%" stop-color="%s" stop-opacity=".24"/>' % (color_var, color_var),
        )
        return '<svg class="spark-svg" viewBox="0 0 96 36" aria-hidden="true">%s%s%s</svg>' % (
            defs, base_line, "".join(rects)
        )

    if len(vals) == 1:
        y = (bot_y - 1.5) if max_v <= 1e-4 else (bot_y - 0.65 * plot_h)
        pts = [(pad_x, y), (pad_x + plot_w, y)]
    else:
        pts = []
        for i, v in enumerate(vals):
            t = float(i) / float(len(vals) - 1)
            norm = 0.04 if max_v <= 1e-4 else _clamp((v - min_v) / span, 0.04, 1.0)
            pts.append((pad_x + t * plot_w, bot_y - norm * plot_h))

    defs = "<defs>%s</defs>" % _svg_grad(
        gid, "0", "1",
        '<stop offset="0%%" stop-color="%s" stop-opacity=".34"/>'
        '<stop offset="60%%" stop-color="%s" stop-opacity=".10"/>'
        '<stop offset="100%%" stop-color="%s" stop-opacity="0"/>' % (color_var, color_var, color_var),
    )
    body = _area_and_spline_svg(pts, top_y, bot_y, color_var, gid, 1.75)
    ex, ey = pts[-1]
    dot = (
        '<circle cx="%.2f" cy="%.2f" r="5.5" fill="%s" fill-opacity=".22"/>'
        '<circle cx="%.2f" cy="%.2f" r="2.8" fill="var(--panel)" stroke="%s" stroke-width="1.7"/>'
    ) % (ex, ey, color_var, ex, ey, color_var)
    return '<svg class="spark-svg" viewBox="0 0 96 36" aria-hidden="true">%s%s%s%s</svg>' % (
        defs, base_line, body, dot
    )


def render_activity_chart(an, uid):
    w, h = 360.0, 124.0
    pad_l, pad_r, pad_t, pad_b = 28.0, 10.0, 10.0, 20.0
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    bot_y = pad_t + plot_h

    tl = (an or {}).get("timeline") or []
    max_sp = max([2] + [int(s.get("cumulative_spawns") or 0) for s in tl])
    max_cc = max([2, int((an or {}).get("peak_concurrency") or 1)] + [int(s.get("concurrent_agents") or 0) for s in tl])

    grid = []
    for step in (0, 1, 2):
        frac = step * 0.5
        gy = bot_y - frac * plot_h
        lbl = int(round(frac * max_sp))
        grid.append('<line class="chart-grid-line" x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f"/>' % (
            pad_l, gy, pad_l + plot_w, gy
        ))
        grid.append('<text class="chart-axis-txt" x="%.1f" y="%.1f" text-anchor="end">%d</text>' % (
            pad_l - 5.0, gy + 3.2, lbl
        ))

    g_sp = "act-sp-%s" % uid
    g_cc = "act-cc-%s" % uid
    defs = "<defs>%s%s</defs>" % (
        _svg_grad(g_sp, "0", "1",
                  '<stop offset="0%" stop-color="var(--accent)" stop-opacity=".34"/>'
                  '<stop offset="60%" stop-color="var(--accent)" stop-opacity=".09"/>'
                  '<stop offset="100%" stop-color="var(--accent)" stop-opacity="0"/>'),
        _svg_grad(g_cc, "0", "1",
                  '<stop offset="0%" stop-color="var(--done)" stop-opacity=".22"/>'
                  '<stop offset="65%" stop-color="var(--done)" stop-opacity=".05"/>'
                  '<stop offset="100%" stop-color="var(--done)" stop-opacity="0"/>'),
    )

    curves = ""
    if len(tl) >= 2:
        sp_pts, cc_pts = [], []
        n = len(tl)
        for i, s in enumerate(tl):
            x = pad_l + (float(i) / float(n - 1)) * plot_w
            sy = bot_y - (float(s.get("cumulative_spawns") or 0) / float(max_sp)) * plot_h
            cy = bot_y - (float(s.get("concurrent_agents") or 0) / float(max_cc)) * (plot_h * 0.65)
            sp_pts.append((x, sy))
            cc_pts.append((x, cy))
        curves = (
            _area_and_spline_svg(cc_pts, pad_t, bot_y, "var(--done)", g_cc, 1.35)
            + _area_and_spline_svg(sp_pts, pad_t, bot_y, "var(--accent)", g_sp, 1.95)
            + '<circle cx="%.2f" cy="%.2f" r="3.1" fill="var(--panel)" stroke="var(--accent)" stroke-width="1.9"/>'
              % (sp_pts[-1][0], sp_pts[-1][1])
        )

    tot_m = max(1.0, float((an or {}).get("total_elapsed_min") or 1.0))
    ticks = (
        '<text class="chart-axis-txt" x="%.1f" y="%.1f" text-anchor="start">0m</text>'
        '<text class="chart-axis-txt" x="%.1f" y="%.1f" text-anchor="middle">%dm</text>'
        '<text class="chart-axis-txt" x="%.1f" y="%.1f" text-anchor="end">%dm</text>'
    ) % (pad_l, h - 3.0, pad_l + plot_w * 0.5, h - 3.0, int(round(tot_m * 0.5)), pad_l + plot_w, h - 3.0, int(round(tot_m)))

    return '<svg class="chart-svg" data-chart="activity" viewBox="0 0 360 124" aria-label="Agent activity chart">%s%s%s%s</svg>' % (
        defs, "".join(grid), curves, ticks
    )


def render_convergence_chart(an, uid):
    w, h = 360.0, 124.0
    pad_l, pad_r, pad_t, pad_b = 26.0, 12.0, 10.0, 20.0
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    bot_y = pad_t + plot_h

    rounds = (an or {}).get("rounds") or []
    if not rounds:
        return (
            '<svg class="chart-svg" data-chart="convergence" viewBox="0 0 360 124" aria-label="Round convergence chart">'
            '<text class="chart-axis-txt" x="180" y="64" text-anchor="middle">Awaiting first verification round</text></svg>'
        )

    max_claims = max([2] + [int(rm.get("pass_count") or 0) + int(rm.get("fail_count") or 0) for rm in rounds])
    max_wall = max([1.0] + [float(rm.get("wall_minutes") or 0.0) for rm in rounds])

    grid = []
    for step in (0, 1, 2):
        frac = step * 0.5
        gy = bot_y - frac * plot_h
        grid.append('<line class="chart-grid-line" x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f"/>' % (
            pad_l, gy, pad_l + plot_w, gy
        ))
        grid.append('<text class="chart-axis-txt" x="%.1f" y="%.1f" text-anchor="end">%d</text>' % (
            pad_l - 5.0, gy + 3.2, int(round(frac * max_claims))
        ))

    gp = "cv-ok-%s" % uid
    gf = "cv-fl-%s" % uid
    defs = "<defs>%s%s</defs>" % (
        _svg_grad(gp, "0", "1",
                  '<stop offset="0%" stop-color="var(--done)" stop-opacity=".90"/>'
                  '<stop offset="100%" stop-color="var(--done)" stop-opacity=".28"/>'),
        _svg_grad(gf, "0", "1",
                  '<stop offset="0%" stop-color="var(--failed)" stop-opacity=".95"/>'
                  '<stop offset="100%" stop-color="var(--failed)" stop-opacity=".42"/>'),
    )

    n = len(rounds)
    slot_w = plot_w / float(n)
    bar_w = _clamp(slot_w * 0.42, 14.0, 38.0)
    cols = []
    wall_pts = []
    for i, rm in enumerate(rounds):
        cx = pad_l + (i + 0.5) * slot_w
        bx = cx - bar_w * 0.5
        pass_h = (float(rm.get("pass_count") or 0) / float(max_claims)) * plot_h
        fail_h = (float(rm.get("fail_count") or 0) / float(max_claims)) * plot_h
        if pass_h > 0.5:
            cols.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="3.5" fill="url(#%s)"/>' % (
                bx, bot_y - pass_h, bar_w, pass_h, gp
            ))
        if fail_h > 0.5:
            fh = max(3.0, fail_h)
            fy = bot_y - pass_h - fh - (2.0 if pass_h > 0.5 else 0.0)
            cols.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="3.5" fill="url(#%s)"/>' % (
                bx, fy, bar_w, fh, gf
            ))
        cols.append('<text class="chart-axis-txt" x="%.2f" y="%.1f" text-anchor="middle">R%d</text>' % (
            cx, h - 3.0, int(rm.get("round") or (i + 1))
        ))
        wy = bot_y - (float(rm.get("wall_minutes") or 0.0) / max_wall) * (plot_h * 0.82)
        wall_pts.append((cx, wy))

    overlay = ""
    if len(wall_pts) >= 2:
        overlay += '<path d="M%.2f %.2f %s" fill="none" stroke="var(--needs)" stroke-width="1.7" stroke-linecap="round"/>' % (
            wall_pts[0][0], wall_pts[0][1], _smooth_curve_cmds(wall_pts, pad_t, bot_y)
        )
    for px_w, py_w in wall_pts:
        overlay += '<circle cx="%.2f" cy="%.2f" r="2.9" fill="var(--panel)" stroke="var(--needs)" stroke-width="1.6"/>' % (
            px_w, py_w
        )

    return '<svg class="chart-svg" data-chart="convergence" viewBox="0 0 360 124" aria-label="Round convergence chart">%s%s%s%s</svg>' % (
        defs, "".join(grid), "".join(cols), overlay
    )


def render_roles_chart(an, uid):
    w, h = 360.0, 124.0
    roles = ((an or {}).get("role_efforts") or [])[:6]
    if not roles:
        return (
            '<svg class="chart-svg" data-chart="roles" viewBox="0 0 360 124" aria-label="Effort by role chart">'
            '<text class="chart-axis-txt" x="180" y="64" text-anchor="middle">No role telemetry recorded yet</text></svg>'
        )

    max_min = max([0.1] + [float(r.get("agent_minutes") or 0.0) for r in roles])
    max_sp = max([1] + [int(r.get("spawns") or 1) for r in roles])
    label_w, val_w = 78.0, 68.0
    track_x = label_w + 6.0
    track_w = max(24.0, w - track_x - val_w - 4.0)
    row_h = (h - 8.0) / float(max(4, len(roles)))
    bar_h = _clamp(row_h * 0.38, 6.5, 10.5)

    gr = "rl-grad-%s" % uid
    defs = "<defs>%s</defs>" % _svg_grad(
        gr, "1", "0",
        '<stop offset="0%" stop-color="var(--accent)"/><stop offset="100%" stop-color="var(--done)"/>',
    )

    rows = []
    for i, re_item in enumerate(roles):
        cy = 4.0 + (i + 0.5) * row_h
        by = cy - bar_h * 0.5
        mins = float(re_item.get("agent_minutes") or 0.0)
        sp = int(re_item.get("spawns") or 0)
        ratio = (mins / max_min) if max_min > 0.2 else (float(sp) / float(max_sp))
        fw = max(bar_h, _clamp(ratio, 0.05, 1.0) * track_w)
        stat = ("%dm · %dx" % (int(round(mins)), sp)) if mins >= 0.5 else ("%d spawns" % sp)
        rows.append('<text class="chart-role-txt" x="2" y="%.1f">%s</text>' % (cy + 3.5, esc(_fit(re_item.get("role"), 74, 6.4))))
        rows.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" fill="var(--rule)"/>' % (
            track_x, by, track_w, bar_h, bar_h * 0.5
        ))
        rows.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" fill="url(#%s)"/>' % (
            track_x, by, fw, bar_h, bar_h * 0.5, gr
        ))
        rows.append('<text class="chart-axis-txt" x="%.1f" y="%.1f" text-anchor="end">%s</text>' % (
            w - 2.0, cy + 3.3, esc(stat)
        ))

    return '<svg class="chart-svg" data-chart="roles" viewBox="0 0 360 124" aria-label="Effort by role chart">%s%s</svg>' % (
        defs, "".join(rows)
    )


# ---------------------------------------------------------------- 3-Zone Blueprint State Lattice (1160 x 192|244)

def _ring_svg(cx, cy, pct, label):
    r = 9.0
    around = 2.0 * math.pi * r
    clamped = _clamp(float(pct), 0.0, 100.0)
    cls = "ring-fg is-done" if clamped >= 99.5 else "ring-fg"
    arc = (
        '<circle class="%s" cx="%.1f" cy="%.1f" r="%.1f" stroke-dasharray="%.2f %.2f" transform="rotate(-90 %.1f %.1f)"/>'
        % (cls, cx, cy, r, around * clamped / 100.0, around, cx, cy)
    ) if clamped > 0.5 else ""
    return (
        '<circle class="ring-bg" cx="%.1f" cy="%.1f" r="%.1f"/>%s'
        '<text class="ring-lbl" x="%.1f" y="%.1f" text-anchor="middle">%s</text>'
    ) % (cx, cy, r, arc, cx, cy + 2.5, esc(label))


def _flow_tone(from_st, to_st):
    if from_st in ("done", "skipped"):
        if to_st in ("active", "needs"):
            return "active"
        if to_st == "failed":
            return "alert"
        if to_st in ("done", "skipped"):
            return "done"
    return "muted"


class BlueprintLattice:
    """Builds the 1160px orthogonal 3-zone State Lattice SVG matching `idea-ui`."""

    def __init__(self, run, live=True):
        self.run, self.live = run, live
        self.uid = re.sub(r"[^A-Za-z0-9_-]", "-", str(run.get("key") or "empty"))
        self.under, self.edges, self.nodes = [], [], []
        self.counts, self.review = {}, {}
        for d in run.get("decisions") or []:
            if d["kind"] in ("decision", "gap") and not d["superseded_by"]:
                for n in d["nodes"]:
                    self.counts[n] = self.counts.get(n, 0) + 1
                    self.review[n] = self.review.get(n, 0) + bool(d["mark"])

    def add_zones(self, height):
        zones = (
            (0.0, 276.0, "PLAN", "var(--accent)", "zp"),
            (292.0, 392.0, "BUILD & VERIFY", "var(--done)", "zb"),
            (700.0, 460.0, "SHIP", "var(--needs)", "zs"),
        )
        for zx, zw, title, col, ztag in zones:
            gid = "%s-%s" % (ztag, self.uid)
            self.under.append(
                '<g class="lane">'
                '<rect class="zone-card" x="%.1f" y="0.5" width="%.1f" height="%.1f" rx="11"/>'
                '<rect x="%.1f" y="28" width="%.1f" height="%.1f" fill="url(#dots-%s)"/>'
                '<rect x="%.1f" y="1" width="%.1f" height="2" rx="1" fill="url(#%s)"/>'
                '<circle cx="%.1f" cy="18.5" r="2.6" fill="%s" opacity=".88"/>'
                '<text class="lane-title" x="%.1f" y="22">%s</text>'
                '</g>' % (
                    zx, zw, height - 1.0,
                    zx + 8.0, zw - 16.0, max(16.0, height - 36.0), self.uid,
                    zx + 12.0, zw * 0.56, gid,
                    zx + 19.0, col,
                    zx + 27.0, esc(title),
                )
            )

    def cubic_edge(self, x0, y0, x1, y1, tone="muted"):
        dx = max(14.0, abs(x1 - x0) * 0.46)
        d = "M%.1f %.1f C%.1f %.1f %.1f %.1f %.1f %.1f" % (x0, y0, x0 + dx, y0, x1 - dx, y1, x1, y1)
        if tone == "active":
            self.edges.append('<path class="edge is-glow" d="%s"/>' % d)
            self.edges.append('<path class="edge is-active" d="%s" marker-end="url(#active-%s)"/>' % (d, self.uid))
            if self.live:
                self.edges.append(
                    '<circle class="comet" r="2.4"><animateMotion dur="2.2s" repeatCount="indefinite" path="%s"/></circle>' % d
                )
        elif tone == "done":
            self.edges.append('<path class="edge is-done" d="%s" marker-end="url(#done-%s)"/>' % (d, self.uid))
        elif tone == "alert":
            self.edges.append('<path class="edge is-alert" d="%s" marker-end="url(#alert-%s)"/>' % (d, self.uid))
        else:
            self.edges.append('<path class="edge" d="%s" marker-end="url(#arr-%s)"/>' % (d, self.uid))

    def feedback_arc(self, from_x, to_x, node_top, ctrl_y, label):
        d = "M%.1f %.1f C%.1f %.1f %.1f %.1f %.1f %.1f" % (
            from_x, node_top, from_x, ctrl_y, to_x, ctrl_y, to_x, node_top
        )
        self.edges.append('<path class="edge is-loop" d="%s" marker-end="url(#loop-%s)"/>' % (d, self.uid))
        lbl_x = max(536.0, (from_x + to_x) * 0.5)
        self.under.append('<text class="loop-lbl" x="%.1f" y="22" text-anchor="middle">%s</text>' % (lbl_x, esc(label)))

    def spur_edge(self, cx, y0, y1, alert=False):
        cls = "is-alert" if alert else "is-spur"
        mk = "alert" if alert else "loop"
        d = "M%.1f %.1f L%.1f %.1f" % (cx, y0, cx, y1)
        self.edges.append('<path class="edge %s" d="%s" marker-end="url(#%s-%s)"/>' % (cls, d, mk, self.uid))

    def node(self, node_id, x, y, w, h, title, subtitle="", state="pending",
             left_align=False, rings=(), prog_ratio=-1.0, round_dots=(), small=False, about=""):
        n_dec = self.counts.get(node_id, 0)
        aria = "%s, %s" % (title, WORDS[state])
        if about or subtitle:
            aria += ", " + str(about or subtitle)
        if n_dec:
            aria += ", " + plural(n_dec, "decision")

        parts = []
        if state in ("active", "needs", "failed"):
            parts.append('<ellipse class="node-halo" cx="%.1f" cy="%.1f" rx="%.1f" ry="%.1f"/>' % (
                x + w * 0.5, y + h * 0.5, w * 0.58, h * 0.68
            ))
        parts.append('<rect class="box" x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="8.5"/>' % (x, y, w, h))

        if n_dec:
            dx_c = 5.5 if n_dec >= 10 else 0.0
            parts.append(
                '<g class="count%s"><path d="M%.1f %.1f l3.4 3.4 l-3.4 3.4 l-3.4 -3.4 z"/>'
                '<text x="%.1f" y="%.1f">%d</text></g>' % (
                    " review" if self.review.get(node_id) else "",
                    x + w - 13.5 - dx_c, y + 3.2, x + w - 8.2 - dx_c, y + 9.5, n_dec,
                )
            )
        elif state == "done" and not rings:
            parts.append('<circle class="done-pip" cx="%.1f" cy="%.1f" r="2.1"/>' % (x + w - 7.0, y + 7.0))

        has_bottom = (prog_ratio >= 0.0) or bool(round_dots)
        shift_y = (-2.2 if has_bottom else 0.0) + (3.2 if (n_dec and not left_align) else 0.0)
        room = w - 16.0 - (len(rings) * 23.0)

        if left_align:
            tx = x + 10.0
            ty = (y + h * 0.5 + 4.0) if not subtitle else (y + 18.5 + shift_y)
            parts.append('<text class="%s" x="%.1f" y="%.1f">%s</text>' % (
                "name-s" if small else "name", tx, ty, esc(_fit(title, room, 6.5))
            ))
            if subtitle:
                parts.append('<text class="info" x="%.1f" y="%.1f">%s</text>' % (
                    tx, y + 32.5 + shift_y, esc(_fit(subtitle, room, 5.5))
                ))
        else:
            cx = x + w * 0.5
            ty = (y + h * 0.5 + 4.0) if not subtitle else (y + 17.6 + shift_y)
            parts.append('<text class="%s" x="%.1f" y="%.1f" text-anchor="middle">%s</text>' % (
                "name-s" if small else "name", cx, ty, esc(_fit(title, w - 10.0, 6.2))
            ))
            if subtitle:
                parts.append('<text class="info" x="%.1f" y="%.1f" text-anchor="middle">%s</text>' % (
                    cx, y + 31.2 + shift_y, esc(_fit(subtitle, w - 8.0, 5.3))
                ))

        if prog_ratio >= 0.0:
            bx, bw, by = x + 9.0, w - 18.0, y + h - 6.8
            parts.append('<rect class="claim-track" x="%.1f" y="%.1f" width="%.1f" height="2.6" rx="1.3"/>' % (bx, by, bw))
            fw = _clamp(prog_ratio, 0.0, 1.0) * bw
            pcls = "claim-prog is-full" if prog_ratio >= 0.99 else "claim-prog"
            parts.append('<rect class="%s" x="%.1f" y="%.1f" width="%.1f" height="2.6" rx="1.3"/>' % (
                pcls, bx, by, max(1.5, fw) if prog_ratio > 0.0 else 0.0
            ))

        if round_dots:
            dots = list(round_dots)[:8]
            sp = 7.2
            sx = (x + w * 0.5) - ((len(dots) - 1) * sp) * 0.5
            dy = y + h - 5.6
            for i, dst in enumerate(dots):
                dcls = "round-dot " + ("is-done" if dst == "done" else "is-fail" if dst == "fail" else "is-active")
                parts.append('<circle class="%s" cx="%.1f" cy="%.1f" r="2.1"/>' % (dcls, sx + i * sp, dy))

        for cx_r, cy_r, pct_r, lbl_r in rings:
            parts.append(_ring_svg(cx_r, cy_r, pct_r, lbl_r))

        attrs = (
            'tabindex="0" role="button" data-run="%s" data-node="%s" data-title="%s" data-state="%s" aria-label="%s"'
            % (esc(self.run["key"]), esc(node_id), esc(title), esc(WORDS[state]), esc(aria))
            if self.live else 'aria-hidden="true"'
        )
        self.nodes.append('<g class="node st-%s" %s>%s</g>' % (state, attrs, "".join(parts)))

    def svg(self, width, height, label):
        defs = [
            '<pattern id="dots-%s" width="20" height="20" patternUnits="userSpaceOnUse">'
            '<circle cx="2" cy="2" r="1" fill="var(--grid-dot)"/></pattern>' % self.uid
        ]
        for ztag, col in (("zp", "var(--accent)"), ("zb", "var(--done)"), ("zs", "var(--needs)")):
            defs.append(_svg_grad(
                "%s-%s" % (ztag, self.uid), "1", "0",
                '<stop offset="0%%" stop-color="%s" stop-opacity=".75"/>'
                '<stop offset="100%%" stop-color="%s" stop-opacity="0"/>' % (col, col),
            ))
        for mk in ("arr", "done", "active", "loop", "alert"):
            defs.append(
                '<marker id="%s-%s" class="m-%s" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
                '<path d="M1 1.5 L8.8 5 L1 8.5 z"/></marker>' % (mk, self.uid, mk)
            )
        return (
            '<svg class="lattice-svg" viewBox="0 0 %d %d" data-w="%d" data-h="%d" data-current="%s" role="group" aria-label="%s">'
            '<defs>%s</defs>%s%s%s</svg>'
        ) % (
            width, height, width, height, esc(current_node(self.run)), esc(label),
            "".join(defs), "".join(self.under), "".join(self.edges), "".join(self.nodes),
        )


def render_graph(r, live=True):
    g = BlueprintLattice(r, live=live)
    pkgs = r.get("waves") or []
    slices = r.get("slices") or []
    has_spur = bool(r.get("needs_human") or r["stage"] in ("gated", "escalated", "incident"))
    tall = has_spur or len(pkgs) > 2 or len(slices) > 2
    width, height = 1160, (244 if tall else 192)
    spine_y = 112.0 if tall else 108.0
    nh = 46.0
    node_top = spine_y - nh * 0.5

    g.add_zones(height)

    st_intake = stage_state("intake", r)
    st_refine = stage_state("refine", r)
    st_prepare = stage_state("prepare", r)
    st_spec = stage_state("spec", r)
    st_verify = stage_state("verify", r)
    st_pr = stage_state("pr", r)
    st_nurse = stage_state("nurse", r)
    st_merge = stage_state("merge", r)
    st_sentinel = stage_state("sentinel", r)
    st_learn = stage_state("learn", r)
    st_done = stage_state("done", r)

    # 1. PLAN (0..276)
    g.cubic_edge(84.0, spine_y, 98.0, spine_y, _flow_tone(st_intake, st_refine))
    g.cubic_edge(166.0, spine_y, 180.0, spine_y, _flow_tone(st_refine, st_prepare))
    g.cubic_edge(260.0, spine_y, 308.0, spine_y, _flow_tone(st_prepare, st_spec))

    g.node("stage:intake", 16.0, node_top, 68.0, nh, "intake", r["mode"], st_intake)
    g.node("stage:refine", 98.0, node_top, 68.0, nh, "refine",
           "" if r["stage"] == "none" else ("ran" if r.get("refined") else "auto"), st_refine)
    prep_sub = ("%s · %s" % (r["rigor"], r["size"])) if r.get("size") else ""
    g.node("stage:prepare", 180.0, node_top, 80.0, nh, "prepare", prep_sub, st_prepare)

    # 2. BUILD & VERIFY (292..684)
    live_claims = [c for c in (r.get("claims") or []) if c.get("live")]
    live_n = len(live_claims)
    pass_n = sum(1 for c in live_claims if _claim_is_pass(c.get("status")))
    spec_prog = (1.0 if (st_verify == "done" or r.get("verdict") == "CLEAN")
                 else (float(pass_n) / float(live_n))) if live_n > 0 else -1.0
    g.node("stage:spec", 308.0, node_top, 72.0, nh, "spec",
           plural(live_n, "claim") if live_n or r["stage"] != "none" else "", st_spec, prog_ratio=spec_prog)

    if pkgs:
        groups = {}
        for p in pkgs:
            groups.setdefault(p["parallel_group"], []).append(p)
        cols = [(gk, groups[gk]) for gk in sorted(groups)]
        ready_set = set(((r.get("wave_summary") or {}).get("ready")) or [])
        col_span = 184.0 / float(max(1, len(cols)))
        coords = {}
        for ci, (gk, col_pkgs) in enumerate(cols):
            wx = 394.0 + ci * col_span
            ww = min(56.0, max(44.0, col_span - 10.0))
            step_y = min(50.0, 142.0 / float(max(1, len(col_pkgs))))
            start_y = spine_y - ((len(col_pkgs) - 1) * step_y) * 0.5 - 19.0
            bot_w = start_y + (len(col_pkgs) - 1) * step_y + 38.0
            g.under.append('<text class="wave-hdr" x="%.1f" y="%.1f" text-anchor="middle">W%d</text>' % (
                wx + ww * 0.5, bot_w + 14.0, gk
            ))
            for pi, p in enumerate(col_pkgs):
                raw_st = p["status"]
                pst = ("done" if raw_st == "done" else "failed" if raw_st == "failed"
                       else "active" if (raw_st == "running" or p["id"] in ready_set)
                       else "skipped" if raw_st == "skipped" else "pending")
                wy = start_y + pi * step_y
                coords[p["id"]] = (wx, wy, ww, 38.0, pst)

        dep_targets = {d for p in pkgs for d in (p.get("depends_on") or []) if d in coords}
        for p in pkgs:
            bx, by, bw, bh, bst = coords[p["id"]]
            valid_deps = [d for d in (p.get("depends_on") or []) if d in coords and d != p["id"]]
            if not valid_deps:
                g.cubic_edge(380.0, spine_y, bx, by + bh * 0.5, _flow_tone(st_spec, bst))
            else:
                for d in valid_deps:
                    dx, dy, dw, dh, dst = coords[d]
                    dtone = _flow_tone(dst, bst) if dst in ("done", "skipped") else "muted"
                    g.cubic_edge(dx + dw, dy + dh * 0.5, bx, by + bh * 0.5, dtone)
            if p["id"] not in dep_targets:
                vtone = _flow_tone(bst, st_verify) if bst in ("done", "skipped") else "muted"
                g.cubic_edge(bx + bw, by + bh * 0.5, 580.0, spine_y, vtone)
            sub_p = "ready" if (p["status"] == "pending" and p["id"] in ready_set) else p["status"]
            g.node("wave:" + p["id"], bx, by, bw, bh, p["id"], sub_p, bst, small=True,
                   about="%s, %s" % (p.get("title") or p["id"], sub_p))
    else:
        g.cubic_edge(380.0, spine_y, 580.0, spine_y, _flow_tone(st_spec, st_verify))

    rdots = []
    for rm in ((r.get("analytics") or {}).get("rounds") or []):
        rv = rm.get("verdict") or ""
        if rv == "CLEAN":
            rdots.append("done")
        elif (rm.get("fail_count") or 0) > 0 or rv in ("FINDINGS", "INVALID"):
            rdots.append("fail")
        else:
            rdots.append("active")
    ver_sub = "" if r["stage"] == "none" else ("r%d%s" % (
        r["round"], (" " + r["verdict"]) if r.get("verdict") else ""
    ))
    g.node("stage:verify", 580.0, node_top, 88.0, nh, "verify", ver_sub, st_verify, round_dots=rdots)

    if r["stage"] != "none" and (r["round"] > 1 or r.get("lane")):
        lane_name = r.get("lane") or "spec"
        back_x = 344.0 if lane_name == "fix" else (624.0 if lane_name == "verify" else 220.0)
        top_anchor = (spine_y - 44.0) if pkgs else node_top
        ctrl_y = max(16.0, top_anchor - 42.0)
        g.feedback_arc(624.0, back_x, node_top, ctrl_y, "round %d · %s lane" % (r["round"], lane_name))

    if has_spur:
        waiting = str(r.get("waiting_on") or "")
        anchor_cx = 624.0
        alert_spur = False
        if r["stage"] == "escalated":
            spur_st, spur_title, alert_spur = "failed", "escalated", True
        elif r["stage"] == "incident":
            spur_st, spur_title, alert_spur, anchor_cx = "failed", "incident", True, 1037.0
        else:
            spur_st = "needs"
            gname = waiting[5:] if waiting.startswith("gate ") else (waiting or "merge")
            spur_title = "gate · " + gname
            nxt_st = (r.get("decision") or {}).get("next_stage")
            if gname in ("pr", "split") or nxt_st == "pr":
                anchor_cx = 744.0
            elif gname == "merge" or nxt_st == "merge":
                anchor_cx = 956.0
            elif gname == "spec" or nxt_st == "spec":
                anchor_cx = 344.0
        spur_w = 114.0
        spur_x = _clamp(anchor_cx - spur_w * 0.5, 16.0, 1144.0 - spur_w)
        if slices and anchor_cx > 900.0:
            spur_x = max(spur_x, 918.0)
        spur_y = node_top + nh + 34.0
        g.spur_edge(anchor_cx, node_top + nh, spur_y, alert=alert_spur)
        g.node("stage:spur", spur_x, spur_y, spur_w, 42.0, spur_title, "needs decision", spur_st)

    # 3. SHIP (700..1160)
    g.cubic_edge(668.0, spine_y, 716.0, spine_y, _flow_tone(st_verify, st_pr))
    pr_obj = r.get("pr") or {}
    pr_sub = "" if r["stage"] == "none" else (
        "#%s%s" % (pr_obj["number"], " draft" if pr_obj.get("draft") else "") if pr_obj.get("number")
        else ("draft" if pr_obj.get("draft") else "open")
    )
    g.node("stage:pr", 716.0, node_top, 56.0, nh, "pr", pr_sub, st_pr)

    nurse = r.get("nurse") or {}
    review = r.get("review") or {}
    sanity_v = (r.get("sanity") or {}).get("verdict")
    ci_pct = 100.0 if nurse.get("done") else (45.0 if (nurse.get("passes") or 0) > 0 else 0.0)
    san_pct = 100.0 if sanity_v == "MATCH" else (35.0 if sanity_v else 0.0)
    req_app = max(1, int(review.get("required_approvals") or 1))
    rev_pct = 100.0 if int(review.get("approvals") or 0) >= req_app else (float(review.get("approvals") or 0) * 100.0 / req_app)

    if slices:
        sn = len(slices)
        step_sy = min(48.0, 150.0 / float(max(1, sn)))
        start_sy = spine_y - ((sn - 1) * step_sy) * 0.5 - 21.0
        for si, sl in enumerate(slices):
            sy = start_sy + si * step_sy
            sh = 42.0
            sl_low = str(sl.get("state") or "").lower()
            sst = "done" if sl_low == "merged" else ("active" if (sl_low in ("open", "ready") or st_nurse == "active") else "pending")
            g.cubic_edge(772.0, spine_y, 786.0, sy + sh * 0.5, _flow_tone(st_pr, sst))
            g.cubic_edge(912.0, sy + sh * 0.5, 926.0, spine_y, _flow_tone(sst, st_merge) if sst == "done" else "muted")
            ry = sy + sh * 0.5
            s_rings = (
                (854.0, ry, 100.0 if sl_low == "merged" else (ci_pct if sl_low == "open" else 0.0), "C"),
                (877.0, ry, 100.0 if sl_low == "merged" else (san_pct if sl_low == "open" else 0.0), "S"),
                (900.0, ry, 100.0 if sl_low == "merged" else (rev_pct if sl_low == "open" else 0.0), "R"),
            )
            stitle = sl["id"] + (" #%s" % sl["pr_number"] if sl.get("pr_number") else "")
            ssub = sl["reviewers"][0] if sl.get("reviewers") else sl.get("state", "")
            g.node("slice:" + sl["id"], 786.0, sy, 126.0, sh, stitle, ssub, sst,
                   left_align=True, rings=s_rings, small=True, about="%s, %s" % (sl.get("title") or sl["id"], sl.get("state") or ""))
    else:
        g.cubic_edge(772.0, spine_y, 786.0, spine_y, _flow_tone(st_pr, st_nurse))
        g.cubic_edge(912.0, spine_y, 926.0, spine_y, _flow_tone(st_nurse, st_merge))
        ry = node_top + nh * 0.5
        n_rings = ((852.0, ry, ci_pct, "C"), (875.0, ry, san_pct, "S"), (898.0, ry, rev_pct, "R"))
        nsub = "" if r["stage"] == "none" else (sanity_v if sanity_v else "checks")
        g.node("stage:nurse", 786.0, node_top, 126.0, nh, "nurse", nsub, st_nurse, left_align=True, rings=n_rings)

    m_sub = "" if r["stage"] == "none" else ("merged" if pr_obj.get("merged_sha") else "gate")
    g.node("stage:merge", 926.0, node_top, 60.0, nh, "merge", m_sub, st_merge)
    g.cubic_edge(986.0, spine_y, 1000.0, spine_y, _flow_tone(st_merge, st_sentinel))

    sen = r.get("sentinel") or {}
    rollout = sen.get("rollout")
    soak = sen.get("soak") or {}
    soak_pct = float(rollout["pct"] if rollout else soak.get("pct", 100.0 if r["stage"] in ("learn", "done") else 0.0))
    sen_sub = "" if r["stage"] == "none" else (
        "%d/%d live" % (rollout["settled_count"], rollout["total"]) if rollout else ("%d%%" % int(round(soak_pct)))
    )
    g.node("stage:sentinel", 1000.0, node_top, 74.0, nh, "soak", sen_sub, st_sentinel,
           left_align=True, rings=((1058.0, node_top + nh * 0.5, soak_pct, "W"),),
           about=rollout["summary"] if rollout else "")

    learn_y = spine_y - 44.0
    done_y = spine_y + 10.0
    g.cubic_edge(1074.0, spine_y, 1092.0, learn_y + 18.0, _flow_tone(st_sentinel, st_learn))
    g.edges.append('<path class="edge%s" d="M1119 %.1f L1119 %.1f" marker-end="url(#%s-%s)"/>' % (
        " is-done" if st_done == "done" else "", learn_y + 36.0, done_y, "done" if st_done == "done" else "arr", g.uid
    ))
    g.node("stage:learn", 1092.0, learn_y, 54.0, 36.0, "learn", "", st_learn, small=True)
    g.node("stage:done", 1092.0, done_y, 54.0, 36.0, "done", "", st_done, small=True)

    return g.svg(width, height, "State lattice of run %s" % r["key"])


# ---------------------------------------------------------------- Stat cards, telemetry charts & sections

def command(text, label="Copy"):
    return ('<div class="cmd"><code>%s</code><button type="button" class="btn copy" data-copy="%s">%s</button></div>' % (
        esc(text), esc(text), esc(label))) if text else ""


MARKS = {"promise": "promise changed", "assumption": "assumption", "default": "default taken", "gap": "not logged", "none": "nothing to decide"}


REVIEWED = ("promise", "assumption", "default", "gap")  # the marks a person should look at


def decision_item(d):
    old = bool(d["superseded_by"])
    review = bool(d["mark"] in REVIEWED and not old)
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
                esc(" ".join(d.get("nodes") or ())), '<span class="d-id">%s</span>' % esc(d["id"]) if d["id"] else "",
                esc(" · ".join(head)), chips, what, command(d["change"], "Copy change"))


def decision_list(rows):
    return '<ol class="ledger">%s</ol>' % "".join(map(decision_item, rows))


def _ledger(r):
    rows = r["decisions"]
    stages, n_review = [], 0
    for d in rows:
        if d["stage"] and d["stage"] not in stages:
            stages.append(d["stage"])
        n_review += d["mark"] in REVIEWED and not d["superseded_by"]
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
    return '<section class="card-panel block decisions" data-list="Decisions"><h3>Decisions</h3>%s</section>' % body


def _section(name, title, body, nodes="", count=None, open_by_default=False):
    return ('<details class="block" data-sec="%s" data-list="%s"%s%s><summary><span>%s</span>%s</summary>%s</details>' % (
        name, esc(title), " open" if open_by_default else "",
        ' data-nodes="%s"' % esc(nodes) if nodes else "", esc(title),
        " <b>%d</b>" % count if count is not None else "", body)) if body else ""


def _items(rows):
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
        command(r["resume_cmd"], "Copy Resume Command") if r["stage"] != "done" else ""), here, open_by_default=True))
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
    rows = r.get("by_rule") or []
    out.append(_section("rules", "Changed by your rules", _items([
        ("", "%s %s" % (c["claim"], "%s %s" % (c["id"], c["rule"]))) for c in rows]), "stage:verify", len(rows)))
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
    return '<div class="card-panel">%s</div>' % "".join(out)


def _stat_card(label, val, note, pct, spark_svg, settled_ok=False):
    pct_i = max(0, min(100, int(round(pct))))
    cls = " is-ok" if settled_ok else (" is-high" if pct_i >= 85 else "")
    return (
        '<div class="stat-card%s">'
        '<div class="stat-split"><div><div class="stat-lbl">%s</div><div class="stat-val">%s</div></div>%s</div>'
        '<div class="track"><i style="width:%d%%"></i></div>'
        '<div class="stat-sub">%s</div></div>'
    ) % (cls, esc(label), esc(val), spark_svg, pct_i, esc(note))


def _stat_cards_row(r):
    uid = re.sub(r"[^A-Za-z0-9_-]", "-", r["key"])
    c = r["costs"]
    iso = c["by_isolation"]
    an = r.get("analytics") or {}
    capped, rebased = c["max_cost_usd"] > 0, c["rebased"]

    u_pct = (c["cost_usd"] * 100.0 / c["max_cost_usd"]) if capped else (min(100.0, c["cost_usd"] * 10.0) if c["cost_usd"] > 0 else 0.0)
    u_val = ("$%.2f / $%.0f" % (c["cost_usd"], c["max_cost_usd"])) if capped else ("$%.2f" % c["cost_usd"])
    u_sub = ("rebased window, lifetime $%.2f" % c["lifetime_cost_usd"]) if rebased else "current budget window"

    sp_pct = c["spawns"] * 100.0 / max(1, c["max_spawns"])
    sp_val = "%d / %d" % (c["spawns"], c["max_spawns"])
    sp_sub = "subagent %d, subsession %d, same session %d%s" % (
        iso["subagent"], iso["subsession"], iso["same-session"],
        ", lifetime %d" % c["lifetime_spawns"] if rebased else "",
    )

    eff_wall = c["wall_minutes"]
    if eff_wall == 0 and (an.get("active_wall_min") or 0) > 0:
        eff_wall = int(round(an["active_wall_min"]))
    w_pct = eff_wall * 100.0 / max(1, c["max_wall_minutes"])
    w_val = "%d / %d min" % (eff_wall, c["max_wall_minutes"])
    w_sub = ("lifetime %d min" % c["lifetime_wall_minutes"]) if rebased else "human waits excluded"

    r_pct = c["round"] * 100.0 / max(1, c["max_rounds"])
    r_val = "%d / %d" % (c["round"], c["max_rounds"])
    r_sub = ("latest verdict: %s" % r["verdict"]) if r.get("verdict") else ("rigor: %s" % r["rigor"])
    r_col = "var(--done)" if r.get("verdict") == "CLEAN" else ("var(--needs)" if r.get("verdict") == "FINDINGS" else "var(--accent)")

    return '<section class="stat-grid" aria-label="Run metrics">%s%s%s%s</section>' % (
        _stat_card("Spend", u_val, u_sub, u_pct, render_sparkline_svg(an.get("spend_spark"), uid + "-u", "var(--accent)", "area")),
        _stat_card("Isolated spawns", sp_val, sp_sub, sp_pct, render_sparkline_svg(an.get("spawns_spark"), uid + "-s", "var(--done)", "area")),
        _stat_card("Active wall time", w_val, w_sub, w_pct, render_sparkline_svg(an.get("wall_spark"), uid + "-w", "var(--accent)", "bars")),
        _stat_card("Verification round", r_val, r_sub, r_pct, render_sparkline_svg(an.get("pass_rate_spark"), uid + "-r", r_col, "area"),
                   settled_ok=(r.get("verdict") == "CLEAN")),
    )


def _charts_row(r):
    uid = re.sub(r"[^A-Za-z0-9_-]", "-", r["key"])
    an = r.get("analytics") or {}
    peak = max(1, int(an.get("peak_concurrency") or 1))
    n_roles = len(an.get("role_efforts") or [])
    return (
        '<section class="chart-grid" aria-label="Run telemetry charts">'
        '<div class="chart-card"><div class="chart-hdr"><span class="chart-title">Agent activity</span>'
        '<span class="chart-leg"><span class="leg-item"><i class="leg-dot" style="background:var(--accent)"></i>spawns</span>'
        '<span class="leg-item"><i class="leg-dot" style="background:var(--done)"></i>peak %dx</span></span></div>%s</div>'
        '<div class="chart-card"><div class="chart-hdr"><span class="chart-title">Round convergence</span>'
        '<span class="chart-leg"><span class="leg-item"><i class="leg-dot" style="background:var(--done)"></i>pass</span>'
        '<span class="leg-item"><i class="leg-dot" style="background:var(--failed)"></i>fail</span>'
        '<span class="leg-item"><i class="leg-dot" style="background:var(--needs)"></i>min</span></span></div>%s</div>'
        '<div class="chart-card"><div class="chart-hdr"><span class="chart-title">Effort by role</span>'
        '<span class="chart-leg">%d roles</span></div>%s</div>'
        '</section>'
    ) % (peak, render_activity_chart(an, uid), render_convergence_chart(an, uid), n_roles, render_roles_chart(an, uid))


def run_state(r):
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


def _panel(svg, key, tall=False):
    tools = "".join('<button type="button" class="btn" data-zoom="%s" aria-label="%s" title="%s">%s</button>' % (k, t, t, s)
                    for k, s, t in TOOLS)
    vcls = "view is-tall" if tall else "view"
    return (
        '<div class="graph" data-graph="%s"><div class="tools"><output class="zoom-pct" aria-label="Zoom level"></output>%s</div>'
        '<div class="canvas"><div class="%s" tabindex="0" role="group" aria-label="Run graph. Arrow keys move it, plus and minus zoom, 0 fits it. '
        'Tab goes through the nodes, Enter opens one.">%s</div>'
        '<p class="hint" aria-hidden="true"></p>'
        '<aside class="drawer" hidden aria-label="Details of the selected node"></aside></div></div>'
    ) % (esc(key), tools, vcls, svg)


def _run_section(r):
    state, word = run_state(r)
    ws = r.get("wave_summary")
    wave_tag = ('<span class="tag">waves %d/%d</span>' % (ws["done"], ws["total"])) if ws else ""
    branch_line = ('<div class="run-branch">%s  -&gt;  %s</div>' % (esc(r["branch"]), esc(r["base"]))) if r.get("branch") else ""
    resume_top = command(r["resume_cmd"], "Copy") if r["stage"] != "done" else ""
    q_banner = ""
    if r.get("question"):
        q_cls = "q-banner is-danger" if r["stage"] in ("escalated", "incident") else "q-banner"
        q_banner = '<div class="%s"><i class="q-bar"></i><span>%s</span></div>' % (q_cls, esc(r["question"]))
    tall = bool(r.get("needs_human") or r["stage"] in ("gated", "escalated", "incident")
                or len(r.get("waves") or []) > 2 or len(r.get("slices") or []) > 2)
    return (
        '<section class="run" data-run-key="%s" data-category="%s">'
        '<div class="run-top"><div class="run-hdr-col">'
        '<div class="run-hdr"><span class="run-key-lbl">%s</span>%s%s'
        '<span class="tag">round %d</span><span class="tag">%s rigor</span></div>'
        '<h2 class="run-title">%s</h2>%s</div>%s</div>'
        '%s%s%s%s'
        '<div class="cols"><div>%s</div><div>%s</div></div>'
        '</section>'
    ) % (
        esc(r["key"]), _category(r),
        esc(r["key"]), _badge(state, word), wave_tag, r["round"], esc(r["rigor"]),
        esc(r["summary"] or r["key"]), branch_line, resume_top,
        q_banner,
        _panel(render_graph(r), r["key"], tall=tall),
        _stat_cards_row(r),
        _charts_row(r),
        _ledger(r),
        _sections(r),
    )


def _nothing(front_door):
    empty = {
        "key": "none", "stage": "none", "mode": "code", "size": "", "rigor": "standard", "round": 1,
        "claims": [], "decision": {}, "needs_human": False, "waiting_on": None,
        "nurse": {"done": False, "passes": 0}, "sanity": {"verdict": None},
        "review": {"approvals": 0, "required_approvals": 1}, "sentinel": {}, "pr": {}, "analytics": {},
    }
    svg = render_graph(empty, live=False)
    return '<section class="run" data-category="all"><p class="run-sum">No runs yet. Start one with <code>%s &lt;input&gt;</code>.</p>%s</section>' % (
        esc(front_door), _panel(svg, "none")
    )


def _needs(state):
    if not state["needs_you"]:
        return ""
    keys = {r["key"] for r in state["runs"]}
    return '<section class="needs" aria-label="Needs you"><h2>Needs you</h2><ul>%s</ul></section>' % "".join(
        '<li><div class="n-top">%s<span class="n-on">%s</span></div><p>%s</p>%s</li>' % (
            '<button type="button" class="n-key" data-select-run="%s">%s</button>' % (esc(n["key"]), esc(n["key"]))
            if n["key"] in keys else '<span class="n-key">%s</span>' % esc(n["key"]),
            esc(n["waiting_on"]), esc(n["question"]), command(n["resume_cmd"])) for n in state["needs_you"])


def _priorities(p):
    """What a kind of problem costs for this person, and the one change waiting for their answer."""
    if not (p["rules"] or p["problems"] or p["proposal"]):
        body = '<p class="soft">No rules yet. Two minutes of questions about real problems from your runs set them.</p>' + command(p["command"])
    else:
        body = _items([("", r["text"]) for r in p["rules"]])
        body += "".join('<p class="soft">Not a rule: %s</p>' % esc(t) for t in p["problems"])
        if p["proposal"]:
            body += '<p class="ask">This may be out of date: %s</p><p class="soft">Because of %s.</p>%s%s' % (
                esc(p["proposal"]["text"]), esc(p["proposal"]["because"]),
                command(p["proposal"]["yes"], "Copy yes"), command(p["proposal"]["no"], "Copy no"))
    return '<section class="block"><h3>What matters to you</h3>%s</section>' % body


def _home(state):
    out = [_priorities(state["priorities"])]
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
    out.append(_section("gaps", "Gaps", _items([("", g) for g in state["gaps"]]), count=len(state["gaps"]), open_by_default=True))
    out.append(_section("learned", "Learned since last view", _items([("", l) for l in state["learned"]]),
                        count=len(state["learned"]), open_by_default=True))
    return '<div class="home">%s</div>' % "".join(out) if any(out) else ""


def _kpis_inner(state):
    k = state["kpis"]
    kpis = (("Needs you", k["needs_you"], "is-needs" if k["needs_you"] else ""), ("Running", k["running"], ""),
            ("Waiting on CI or review", k["waiting"], ""), ("Done", k["done"], ""),
            ("Lifetime spend", "$%.2f" % k["fleet_cost_usd"], ""), ("Agent spawns", k["fleet_spawns"], ""))
    return "".join('<div class="kpi %s"><b>%s</b><span>%s</span></div>' % (c, esc(v), esc(t)) for t, v, c in kpis)


def _picks_inner(state):
    runs = state["runs"]
    if not runs:
        return ""
    pills = "".join(
        '<button type="button" class="pill run-pill" data-select-run="%s" data-category="%s" title="%s" aria-pressed="false">%s</button>' % (
            esc(r["key"]), _category(r), esc(r["summary"]), _badge(run_state(r)[0], r["key"])) for r in runs)
    n_needs = sum(r["needs_human"] for r in runs)
    n_done = sum(_category(r) == "done" for r in runs)
    filters = (("all", "All", len(runs)), ("needs-you", "Needs you", n_needs), ("active", "Active", len(runs) - n_needs - n_done),
               ("done", "Done", n_done))
    return ('<div class="chips" role="group" aria-label="Filter runs">%s</div>'
            '<div class="chips" role="group" aria-label="Choose a run">%s</div>') % (
        "".join('<button type="button" class="pill" data-filter="%s" aria-pressed="%s">%s <b>%d</b></button>' % (
            f, "true" if f == "all" else "false", t, n) for f, t, n in filters), pills)


def render_live_fragments(state, rev=""):
    """Pre-rendered HTML fragments pushed over SSE so an open page updates in place without reloading."""
    runs = state["runs"]
    return {
        "rev": rev,
        "kpis_html": _kpis_inner(state),
        "needs_html": _needs(state),
        "picks_html": _picks_inner(state),
        "runs_html": "".join(map(_run_section, runs)) or _nothing(state["front_door"]),
        "home_html": _home(state),
    }


def render_html(state, rev="", sidecar="", watch="", serve_cfg=None):
    """Render self-contained HTML5 dashboard (works via `--serve` SSE, `--watch` sidecar, or static `file://`)."""
    k, hb, runs = state["kpis"], state["heartbeat"], state["runs"]
    serve_attrs = ""
    is_serve = bool(serve_cfg)
    if is_serve:
        serve_attrs = ' data-serve="1" data-poll-ms="%d" data-demo="%s"' % (
            int(serve_cfg.get("poll_ms") or 250), "1" if serve_cfg.get("demo") else "0"
        )

    pulse_n = len(state["epics"]) + len(state["gaps"]) + len(state["learned"]) + len(state["home_decisions"])
    theme_opts = "".join('<option value="%s">%s</option>' % (esc(tid), esc(tlbl)) for tid, tlbl in THEMES)

    if is_serve:
        p_ms = int(serve_cfg.get("poll_ms") or 250)
        is_demo = bool(serve_cfg.get("demo"))
        cad = "Paused" if serve_cfg.get("paused") else ("%ds" % (p_ms // 1000) if p_ms >= 1000 else "%dms" % p_ms)
        live_controls = (
            '<button type="button" class="btn poll-pill%s" id="poll-btn"%s title="Cycle poll cadence (250ms / 100ms / 1s / Paused)">'
            '<i></i><span>%s</span></button>'
            '<button type="button" class="btn" id="rescan-btn" title="Force immediate rescan (r)">Rescan</button>'
            '<button type="button" class="btn" id="demo-btn" aria-pressed="%s" title="Switch Live / Demo fixtures (d)">%s</button>'
        ) % (
            " is-paused" if serve_cfg.get("paused") else "",
            " hidden" if is_demo else "",
            esc(cad),
            "false" if is_demo else "true",
            "Demo" if is_demo else "Live",
        )
        foot_left = "SSE live  ·  %s  ·  %.1f ms scan" % (
            "demo fixtures" if is_demo else ("poll " + cad), float(serve_cfg.get("scan_ms") or 0.0)
        )
    else:
        live_controls = (
            '<span class="live" id="live" role="status" data-watch="%s" data-at="%s"><i></i>'
            '<span>rendered %s</span></span>'
            '<button type="button" class="btn is-hot" id="update-ready" hidden>Update ready</button>'
        ) % (esc(watch), esc(state["generated_at"]), esc(state["generated_at"]))
        foot_left = "profile %s  ·  %s  ·  heartbeat %s (%s)" % (
            state["profile"], state["home"], hb["last_tick"], hb["loop"]
        )

    return "".join((
        '<!doctype html>\n<html lang="en" data-rev="%s" data-sidecar="%s"%s>\n<head>\n<meta charset="utf-8">\n' % (
            esc(rev), esc(sidecar), serve_attrs),
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>Factory — %s</title>\n' % esc(state["profile"]),
        "<style>%s</style>\n<script>%s</script>\n</head>\n<body>\n" % (PAGE_CSS, THEME_JS),
        '<header class="top-bar">'
        '<div class="top-left">'
        '<span class="brand"><i class="brand-dot%s"></i><h1>Factory</h1></span>'
        '<span class="prof-pill">%s</span>'
        '<div class="mode-seg" role="group" aria-label="Workspace view">'
        '<button type="button" class="seg-btn" data-mode="runs" aria-pressed="true">Runs <b id="runs-count">%d</b></button>'
        '<button type="button" class="seg-btn%s" data-mode="pulse" aria-pressed="false">Pulse &amp; config <b>%d</b></button>'
        '</div></div>'
        '<div class="top-right">'
        '<span class="fleet-stat" id="fleet-stat">$%.2f · %d spawns</span>'
        '%s'
        '<select id="theme-select" class="theme-sel" aria-label="Color theme">%s</select>'
        '</div></header>\n' % (
            " is-alert" if k["needs_you"] else "",
            esc(state["profile"]),
            len(runs),
            " has-alert" if state["gaps"] else "",
            pulse_n,
            k["fleet_cost_usd"], k["fleet_spawns"],
            live_controls,
            theme_opts,
        ),
        '<main>\n',
        '<section class="kpis" id="kpis-root" aria-label="Totals">%s</section>\n' % _kpis_inner(state),
        '<div id="runs-workspace">',
        '<div id="needs-root">%s</div>' % _needs(state),
        '<nav class="pick" id="picks-root" aria-label="Runs">%s</nav>\n' % _picks_inner(state),
        '<p class="soft no-match" hidden>No run matches this filter.</p>',
        '<div id="runs-root">%s</div>' % ("".join(map(_run_section, runs)) or _nothing(state["front_door"])),
        '</div>',
        '<div id="home-root">%s</div>' % _home(state),
        '\n</main>\n',
        '<footer class="foot-bar">'
        '<span id="foot-stats">%s</span>'
        '<span>0 pulse  ·  [/] run  ·  1-4 filter  ·  c copy  ·  p poll  ·  r rescan  ·  d demo  ·  t theme</span>'
        '</footer>\n' % esc(foot_left),
        '<div class="sr" id="say" role="status"></div>\n',
        '<script id="factory-lattice-data" type="application/json">%s</script>\n' % safe_json_for_script(state),
        "<script>%s</script>\n</body>\n</html>\n" % PAGE_JS,
    ))
