"""Style, 7-theme palette presets, and live SSE/sidecar script for `lattice.py`.

Self-contained: loads zero external fonts, files, or URLs.
"""

THEMES = (
    ("obsidian-slate", "Obsidian Slate"),
    ("bamboo-forest", "Bamboo Forest"),
    ("tokyo-night", "Tokyo Night"),
    ("catppuccin-mocha", "Catppuccin Mocha"),
    ("nordic-frost", "Nordic Frost"),
    ("drafting-vellum", "Drafting Vellum"),
    ("solarized-paper", "Solarized Paper"),
)

_OBSIDIAN_SLATE = """
  color-scheme: dark;
  --bg: #0b0e14; --panel: #11161f; --lane: #141b26; --box: #11161f; --raise: #171e2a;
  --ink: #e6ecf5; --soft: #9aa7b8; --softer: #7d8b9e;
  --rule: #1e2736; --rule-2: #2b374b;
  --accent: #38bdf8; --accent-soft: rgba(56,189,248,.13);
  --done: #2dd4bf; --done-soft: rgba(45,212,191,.13);
  --active: #38bdf8;
  --needs: #f59e0b; --needs-soft: rgba(245,158,11,.13);
  --failed: #f43f5e; --failed-soft: rgba(244,63,94,.14);
  --hot: #38bdf8; --on-hot: #081018; --on-mark: #0b0e14;
  --grid-dot: rgba(125,139,158,.14);
"""

_BAMBOO_FOREST = """
  color-scheme: dark;
  --bg: #0a100d; --panel: #101915; --lane: #131e19; --box: #101915; --raise: #16231d;
  --ink: #e4f0ea; --soft: #97b2a4; --softer: #7a9688;
  --rule: #1c2d25; --rule-2: #284035;
  --accent: #34d399; --accent-soft: rgba(52,211,153,.13);
  --done: #10b981; --done-soft: rgba(16,185,129,.14);
  --active: #34d399;
  --needs: #fbbf24; --needs-soft: rgba(251,191,36,.13);
  --failed: #fb7185; --failed-soft: rgba(251,113,133,.14);
  --hot: #34d399; --on-hot: #06140e; --on-mark: #0a100d;
  --grid-dot: rgba(122,150,136,.14);
"""

_TOKYO_NIGHT = """
  color-scheme: dark;
  --bg: #0f111a; --panel: #161926; --lane: #1a1e2e; --box: #161926; --raise: #1e2233;
  --ink: #c0caf5; --soft: #9aa5ce; --softer: #737aa2;
  --rule: #23283d; --rule-2: #2f3652;
  --accent: #7aa2f7; --accent-soft: rgba(122,162,247,.14);
  --done: #73daca; --done-soft: rgba(115,218,202,.13);
  --active: #7aa2f7;
  --needs: #e0af68; --needs-soft: rgba(224,175,104,.14);
  --failed: #f7768e; --failed-soft: rgba(247,118,142,.14);
  --hot: #7aa2f7; --on-hot: #0d1018; --on-mark: #0f111a;
  --grid-dot: rgba(115,122,162,.15);
"""

_CATPPUCCIN_MOCHA = """
  color-scheme: dark;
  --bg: #11111b; --panel: #181825; --lane: #1c1c2b; --box: #181825; --raise: #1e1e2e;
  --ink: #cdd6f4; --soft: #a6adc8; --softer: #7f849c;
  --rule: #27273a; --rule-2: #35374b;
  --accent: #89b4fa; --accent-soft: rgba(137,180,250,.14);
  --done: #94e2d5; --done-soft: rgba(148,226,213,.13);
  --active: #89b4fa;
  --needs: #f9e2af; --needs-soft: rgba(249,226,175,.14);
  --failed: #f38ba8; --failed-soft: rgba(243,139,168,.14);
  --hot: #89b4fa; --on-hot: #11111b; --on-mark: #11111b;
  --grid-dot: rgba(127,132,156,.15);
"""

_NORDIC_FROST = """
  color-scheme: dark;
  --bg: #191d24; --panel: #222832; --lane: #262d38; --box: #222832; --raise: #2b3340;
  --ink: #eceff4; --soft: #bbc3d0; --softer: #8895a7;
  --rule: #303846; --rule-2: #3e495b;
  --accent: #88c0d0; --accent-soft: rgba(136,192,208,.14);
  --done: #a3be8c; --done-soft: rgba(163,190,140,.14);
  --active: #88c0d0;
  --needs: #ebcb8b; --needs-soft: rgba(235,203,139,.14);
  --failed: #bf616a; --failed-soft: rgba(191,97,106,.16);
  --hot: #88c0d0; --on-hot: #151920; --on-mark: #191d24;
  --grid-dot: rgba(136,149,167,.15);
"""

_DRAFTING_VELLUM = """
  color-scheme: light;
  --bg: #f3f5f8; --panel: #ffffff; --lane: #f8fafc; --box: #ffffff; --raise: #eaeff5;
  --ink: #0f172a; --soft: #334155; --softer: #526277;
  --rule: #dde3ec; --rule-2: #cbd5e1;
  --accent: #0284c7; --accent-soft: rgba(2,132,199,.10);
  --done: #0d9488; --done-soft: rgba(13,148,136,.10);
  --active: #0284c7;
  --needs: #b45309; --needs-soft: rgba(180,83,9,.10);
  --failed: #e11d48; --failed-soft: rgba(225,29,72,.10);
  --hot: #0284c7; --on-hot: #ffffff; --on-mark: #ffffff;
  --grid-dot: rgba(82,98,119,.14);
"""

_SOLARIZED_PAPER = """
  color-scheme: light;
  --bg: #fdf6e3; --panel: #fffdf7; --lane: #f7f0dc; --box: #fffdf7; --raise: #eee8d5;
  --ink: #073642; --soft: #3b5359; --softer: #657b83;
  --rule: #e4decb; --rule-2: #d5ceb8;
  --accent: #268bd2; --accent-soft: rgba(38,139,210,.11);
  --done: #2aa198; --done-soft: rgba(42,161,152,.11);
  --active: #268bd2;
  --needs: #b58900; --needs-soft: rgba(181,137,0,.12);
  --failed: #dc322f; --failed-soft: rgba(220,50,47,.11);
  --hot: #268bd2; --on-hot: #ffffff; --on-mark: #ffffff;
  --grid-dot: rgba(101,123,131,.15);
"""

PAGE_CSS = """
:root {""" + _OBSIDIAN_SLATE + """
  --mono: "JetBrains Mono", "SF Mono", "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  --text: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
}
:root[data-theme="obsidian-slate"], :root[data-theme="dark"] {""" + _OBSIDIAN_SLATE + """}
:root[data-theme="bamboo-forest"] {""" + _BAMBOO_FOREST + """}
:root[data-theme="tokyo-night"] {""" + _TOKYO_NIGHT + """}
:root[data-theme="catppuccin-mocha"] {""" + _CATPPUCCIN_MOCHA + """}
:root[data-theme="nordic-frost"] {""" + _NORDIC_FROST + """}
:root[data-theme="drafting-vellum"], :root[data-theme="light"] {""" + _DRAFTING_VELLUM + """}
:root[data-theme="solarized-paper"] {""" + _SOLARIZED_PAPER + """}

* { box-sizing: border-box; }
[hidden] { display: none !important; }
html, body { min-height: 100%; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 13.5px/1.48 var(--text); display: flex; flex-direction: column; min-height: 100vh; }
h1, h2, h3, h4 { font-family: var(--text); font-weight: 600; line-height: 1.25; margin: 0; letter-spacing: -0.015em; }
h1 { font-size: 14.5px; } h2 { font-size: 19px; } h3 { font-size: 13.2px; } h4 { font-size: 13.5px; }
p { margin: 0; } .soft, .run-sum { color: var(--soft); }
code, .meta, .live, .tag, .d-meta, .path, .zoom-pct, .mono { font-family: var(--mono); }
code { font-size: 12px; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }

.top-bar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px 16px; min-height: 52px; padding: 8px 28px; border-bottom: 1px solid var(--rule); background: var(--bg); position: sticky; top: 0; z-index: 20; }
.top-left, .top-right { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.brand { display: inline-flex; align-items: center; gap: 8px; font-weight: 600; font-size: 14px; }
.brand-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--done); }
.brand-dot.is-alert { background: var(--failed); }
.prof-pill { font: 500 11.5px/1 var(--mono); color: var(--softer); background: var(--panel); border: 1px solid var(--rule); border-radius: 6px; padding: 5px 8px; }
.mode-seg { display: inline-flex; align-items: center; background: var(--panel); border: 1px solid var(--rule); border-radius: 8px; padding: 2px; gap: 2px; }
.seg-btn { font: 500 12px/1 var(--text); color: var(--softer); background: transparent; border: 0; border-radius: 6px; height: 28px; padding: 0 11px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
.seg-btn[aria-pressed="true"] { background: var(--raise); color: var(--ink); font-weight: 600; }
.seg-btn b { font: 600 11px/1 var(--mono); color: var(--softer); }
.seg-btn.has-alert b { color: var(--failed); }
.fleet-stat { font: 500 11.8px/1 var(--mono); color: var(--softer); padding-right: 4px; }

.btn, .pill, .n-key, .theme-sel { font: 500 12px/1 var(--text); color: var(--ink); background: var(--panel); border: 1px solid var(--rule); border-radius: 8px; height: 32px; padding: 0 11px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; transition: background-color .15s ease, border-color .15s ease; }
.btn:hover, .pill:hover, .n-key:hover, .theme-sel:hover { background: var(--raise); border-color: var(--rule-2); }
.pill[aria-pressed="true"], .btn[aria-pressed="true"], .is-hot { background: var(--accent-soft); border-color: var(--accent); color: var(--ink); font-weight: 600; }
.pill b { font: 600 11px/1 var(--mono); color: var(--softer); }
.theme-sel { padding-right: 8px; font-weight: 500; }
.poll-pill { font-family: var(--mono); font-size: 11.6px; }
.poll-pill i, .live i { width: 6.5px; height: 6.5px; border-radius: 50%; background: var(--done); display: inline-block; flex: none; }
.poll-pill.is-paused i, .live.is-stale i { background: var(--needs); }
.poll-pill.is-paused { color: var(--needs); }
.poll-pill.is-flash { background: var(--done-soft); border-color: var(--done); }
.live { display: inline-flex; align-items: center; gap: 7px; font-size: 11.6px; color: var(--softer); padding: 0 6px; }
.live:not(.is-live):not(.is-stale) i { background: transparent; border: 1.5px solid var(--softer); }

main { flex: 1 0 auto; width: 100%; max-width: 1520px; margin: 0 auto; padding: 10px 28px 20px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }

.kpis { display: flex; flex-wrap: wrap; gap: 6px 20px; padding: 6px 14px; margin-bottom: 9px; background: var(--panel); border: 1px solid var(--rule); border-radius: 9px; align-items: center; }
.kpi { display: inline-flex; align-items: baseline; gap: 6px; }
.kpi b { font: 600 13.5px/1 var(--mono); color: var(--ink); }
.kpi span { font-size: 11.5px; color: var(--softer); }
.kpi.is-needs b { color: var(--needs); }

.needs { border: 1px solid var(--needs); border-radius: 10px; padding: 8px 14px; margin-bottom: 9px; background: var(--needs-soft); }
.needs h2 { font-size: 12.8px; color: var(--needs); margin-bottom: 4px; }
.needs ul { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 400px), 1fr)); gap: 6px 22px; }
.needs li { min-width: 0; padding-top: 5px; border-top: 1px solid var(--rule); font-size: 12.4px; }
.n-top { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 3px; }
span.n-key { cursor: default; }
.n-on { color: var(--needs); font: 600 11.4px/1 var(--mono); }

.pick { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px 12px; margin-bottom: 9px; }
.pill.run-pill { height: 28px; padding: 0 10px; font-family: var(--mono); font-size: 11.6px; }

.run { display: flex; flex-direction: column; gap: 10px; }
.run-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 10px 16px; }
.run-hdr-col { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.run-hdr { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.run-key-lbl { font: 600 13.5px/1 var(--mono); color: var(--ink); }
.run-title { font-size: 20px; font-weight: 600; color: var(--ink); margin: 0; letter-spacing: -0.015em; }
.run-branch { font: 400 11.6px/1.3 var(--mono); color: var(--softer); }
.tag { font: 500 11.2px/1 var(--mono); color: var(--softer); background: var(--panel); border: 1px solid var(--rule); border-radius: 6px; padding: 4px 7px; }
.badge { display: inline-flex; align-items: center; gap: 5px; font: 600 11.5px/1 var(--mono); border-radius: 6px; padding: 4px 8px; background: var(--raise); }
.badge svg { width: 11px; height: 11px; }
.badge.st-done { color: var(--done); background: var(--done-soft); }
.badge.st-active { color: var(--accent); background: var(--accent-soft); }
.badge.st-needs { color: var(--needs); background: var(--needs-soft); }
.badge.st-failed { color: var(--failed); background: var(--failed-soft); }

.cmd { display: inline-flex; align-items: center; gap: 8px; background: var(--panel); border: 1px solid var(--rule); border-radius: 9px; padding: 4px 5px 4px 11px; max-width: 100%; }
.cmd code { flex: 0 1 auto; min-width: 0; overflow-wrap: anywhere; color: var(--soft); }
.cmd .btn { height: 24px; padding: 0 9px; border-radius: 6px; font-size: 11.4px; background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 600; }
.cmd .btn:hover { background: var(--accent); color: var(--on-hot); }

.q-banner { display: flex; align-items: center; gap: 12px; padding: 9px 15px; border-radius: 10px; background: var(--needs-soft); border: 1px solid var(--needs); font-size: 13px; }
.q-banner.is-danger { background: var(--failed-soft); border-color: var(--failed); }
.q-bar { width: 3px; align-self: stretch; min-height: 18px; border-radius: 2px; background: var(--needs); flex: none; }
.q-banner.is-danger .q-bar { background: var(--failed); }

.graph { position: relative; border: 1px solid var(--rule); border-radius: 12px; background: var(--panel); overflow: hidden; }
.tools { position: absolute; right: 10px; top: 8px; z-index: 5; display: inline-flex; align-items: center; gap: 4px; background: var(--bg); border: 1px solid var(--rule); border-radius: 7px; padding: 2px 4px; opacity: .78; transition: opacity .15s; }
.graph:hover .tools, .tools:focus-within { opacity: 1; }
.tools .btn { height: 22px; min-width: 24px; padding: 0 6px; border: 0; border-radius: 5px; font-size: 11px; background: transparent; }
.tools .btn:hover { background: var(--raise); }
.zoom-pct { font-size: 10.5px; color: var(--softer); padding: 0 4px; }
.view { width: 100%; height: clamp(188px, 22vh, 228px); cursor: grab; touch-action: pan-y; user-select: none; -webkit-user-select: none; }
.view.is-tall { height: clamp(224px, 25vh, 260px); }
.view.is-drag { cursor: grabbing; }
.canvas { position: relative; }
.lattice-svg { width: 100%; height: 100%; display: block; }
.hint { position: absolute; left: 50%; bottom: 10px; transform: translateX(-50%); background: var(--raise); color: var(--ink); border: 1px solid var(--accent); border-radius: 999px; padding: 4px 12px; font-size: 11.5px; opacity: 0; pointer-events: none; transition: opacity .2s; text-align: center; }
.hint.is-on { opacity: 1; }

.zone-card { fill: var(--lane); stroke: var(--rule); stroke-width: 1; }
.lane-title { font: 600 10.6px/1 var(--mono); fill: var(--ink); letter-spacing: .04em; opacity: .88; }
.wave-hdr { font: 500 9.6px var(--mono); fill: var(--softer); }
.loop-lbl { font: 600 9.8px var(--mono); fill: var(--needs); }
.edge { fill: none; stroke: var(--rule-2); stroke-width: 1.25; }
.edge.is-done { stroke: var(--done); stroke-width: 1.65; opacity: .85; }
.edge.is-active { stroke: var(--accent); stroke-width: 2; }
.edge.is-glow { stroke: var(--accent); stroke-width: 5.5; opacity: .18; }
.edge.is-loop { stroke: var(--needs); stroke-width: 1.5; stroke-dasharray: 6 4; }
.edge.is-spur { stroke: var(--needs); stroke-width: 1.5; stroke-dasharray: 4 3; }
.edge.is-alert { stroke: var(--failed); stroke-width: 1.6; stroke-dasharray: 4 3; }
marker path { fill: var(--rule-2); }
.m-done path { fill: var(--done); } .m-active path { fill: var(--accent); }
.m-loop path { fill: var(--needs); } .m-alert path { fill: var(--failed); }
.comet { fill: var(--ink); filter: drop-shadow(0 0 4px var(--accent)); pointer-events: none; }

.node { --c: var(--rule-2); --t: var(--softer); outline: none; }
.node[role] { cursor: pointer; }
.st-done { --c: var(--done); --t: var(--done); }
.st-active { --c: var(--accent); --t: var(--accent); }
.st-needs { --c: var(--needs); --t: var(--needs); }
.st-failed { --c: var(--failed); --t: var(--failed); }
.node .box { fill: var(--box); stroke: var(--c); stroke-width: 1.2; transition: fill .14s, stroke .14s; }
.st-done .box { fill: var(--done-soft); stroke-opacity: .72; }
.st-active .box { fill: var(--accent-soft); stroke-width: 1.85; }
.st-needs .box { fill: var(--needs-soft); stroke-width: 1.85; }
.st-failed .box { fill: var(--failed-soft); stroke-width: 1.9; }
.st-pending .box { opacity: .72; }
.st-skipped .box { opacity: .48; stroke-dasharray: 4 3; }
.node[role]:hover .box { fill: var(--raise); stroke: var(--accent); }
.node.is-on .box { stroke: var(--accent); stroke-width: 2.3; }
.node:focus-visible .box { stroke: var(--ink); stroke-width: 2.4; }
.node-halo { fill: var(--c); opacity: .14; pointer-events: none; }
.name { font: 600 11.5px/1 var(--text); fill: var(--ink); }
.st-pending .name, .st-pending .info { opacity: .65; }
.name-s { font: 600 10.6px/1 var(--mono); fill: var(--ink); }
.info { font: 400 9.4px/1 var(--mono); fill: var(--softer); }
.done-pip { fill: var(--done); }
.claim-track { fill: var(--rule); }
.claim-prog { fill: var(--accent); }
.claim-prog.is-full { fill: var(--done); }
.round-dot { fill: var(--softer); }
.round-dot.is-done { fill: var(--done); } .round-dot.is-fail { fill: var(--failed); } .round-dot.is-active { fill: var(--accent); }
.count path { fill: var(--rule-2); } .count text { font: 600 8.8px var(--mono); fill: var(--soft); }
.count.review path { fill: var(--needs); }
.ring-bg, .ring-fg { fill: none; stroke-width: 2.1; }
.ring-bg { stroke: var(--rule-2); } .ring-fg { stroke: var(--accent); } .ring-fg.is-done { stroke: var(--done); }
.ring-lbl { font: 600 7.4px var(--mono); fill: var(--softer); }
.icon { fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
.icon .dot { fill: currentColor; stroke: none; }

@media (prefers-reduced-motion: no-preference) {
  .st-active .node-halo { animation: pulseHalo 2.4s ease-in-out infinite; }
  @keyframes pulseHalo { 50% { opacity: .26; } }
}
@media (prefers-reduced-motion: reduce) { .comet { display: none; } }

.drawer { position: absolute; right: 0; top: 0; bottom: 0; width: min(420px, 100%); z-index: 10; overflow: auto; overscroll-behavior: contain; background: var(--panel); border-left: 1px solid var(--rule-2); padding: 14px 18px 20px; box-shadow: -8px 0 24px rgba(0,0,0,.28); }
.drawer h2 { font-size: 16px; padding-right: 72px; } .drawer h3 { font-size: 12.5px; color: var(--softer); margin: 16px 0 6px; text-transform: uppercase; letter-spacing: .04em; }
.drawer .close { position: sticky; top: 0; float: right; height: 26px; font-size: 11.5px; background: var(--raise); }
.drawer .cmd { flex-wrap: wrap; margin-top: 6px; }

.stat-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }
.stat-card { background: var(--panel); border: 1px solid var(--rule); border-radius: 11px; padding: 12px 16px; display: flex; flex-direction: column; gap: 7px; min-width: 0; }
.stat-split { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.stat-lbl { font-size: 11.8px; font-weight: 500; color: var(--softer); }
.stat-val { font: 600 18.5px/1.15 var(--mono); color: var(--ink); margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.spark-svg { width: 96px; height: 36px; flex: none; display: block; overflow: visible; }
.track { height: 3px; border-radius: 2px; background: var(--rule); overflow: hidden; }
.track i { display: block; height: 100%; background: var(--accent); }
.stat-card.is-ok .track i { background: var(--done); }
.stat-card.is-high .track i { background: var(--failed); }
.stat-sub { font-size: 11.2px; color: var(--softer); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.chart-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
.chart-card { background: var(--panel); border: 1px solid var(--rule); border-radius: 11px; padding: 13px 16px; display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.chart-hdr { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.chart-title { font-size: 12.8px; font-weight: 600; color: var(--ink); }
.chart-leg { display: inline-flex; align-items: center; gap: 10px; font: 400 10.8px/1 var(--mono); color: var(--softer); }
.leg-item { display: inline-flex; align-items: center; gap: 5px; }
.leg-dot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; }
.chart-svg { width: 100%; height: 124px; display: block; overflow: visible; }
.chart-grid-line { stroke: var(--rule); stroke-width: 1; }
.chart-axis-txt { font: 400 9.5px var(--mono); fill: var(--softer); }
.chart-role-txt { font: 500 10.3px var(--mono); fill: var(--ink); }

.cols { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr); gap: 16px; align-items: start; }
.card-panel { background: var(--panel); border: 1px solid var(--rule); border-radius: 11px; padding: 14px 18px; }
.block { margin-bottom: 14px; } .block:last-child { margin-bottom: 0; }
.block > h3 { margin-bottom: 10px; font-size: 13.5px; }
details.block { border-top: 1px solid var(--rule); padding-top: 11px; margin-bottom: 11px; }
details.block:first-child { border-top: 0; padding-top: 0; }
summary { cursor: pointer; font-weight: 600; font-size: 13px; list-style: none; display: flex; align-items: center; justify-content: space-between; }
summary::-webkit-details-marker { display: none; }
summary b { font: 500 11px/1 var(--mono); color: var(--softer); background: var(--raise); padding: 3px 7px; border-radius: 999px; }
.block ul, .drawer ul { margin: 8px 0 0; padding-left: 18px; font-size: 12.8px; }
.block li, .drawer li { overflow-wrap: anywhere; margin-bottom: 5px; color: var(--soft); }
.ask { font-weight: 600; margin: 6px 0; color: var(--ink); }
.path { font-size: 11.8px; color: var(--softer); overflow-wrap: anywhere; margin-top: 4px; }

.ledger, .drawer .ledger { list-style: none; margin: 12px 0 0; padding: 0; }
.block .decision, .drawer .decision { position: relative; padding: 0 0 14px 20px; margin: 0; border-left: 1.5px solid var(--rule-2); }
.decision::before { content: ""; position: absolute; left: -5.5px; top: 4px; width: 9px; height: 9px; border-radius: 50%; background: var(--panel); border: 2px solid var(--rule-2); }
.decision.m-assumption::before, .decision.m-promise::before, .decision.m-default::before { background: var(--needs); border-color: var(--needs); transform: rotate(45deg); border-radius: 0; }
.decision.m-gap::before { border-color: var(--failed); border-style: dashed; }
.decision:last-child { border-color: transparent; padding-bottom: 2px; }
.d-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; font-size: 11.5px; color: var(--softer); }
.d-id { color: var(--ink); font-weight: 600; }
.d-q { color: var(--soft); margin-top: 2px; font-size: 12.6px; }
.d-c { font-weight: 600; font-size: 13.5px; color: var(--ink); }
.d-w { color: var(--softer); font-size: 12.2px; }
.chip { border: 1px solid var(--rule-2); border-radius: 5px; padding: 1px 6px; font-size: 11px; color: var(--softer); }
.c-assumption, .c-promise, .c-default { background: var(--needs-soft); border-color: var(--needs); color: var(--needs); font-weight: 600; }
.c-gap { border: 1px dashed var(--failed); color: var(--failed); }
.is-old .chip { background: none; border-color: var(--rule-2); color: var(--softer); font-weight: 400; }
.decision.is-old::before { background: var(--rule-2); border-color: var(--rule-2); }
.is-old .d-c { text-decoration: line-through; font-weight: 500; color: var(--softer); }

.home { margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--rule); display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 440px), 1fr)); gap: 14px; align-items: start; }
.home > .block, .home > details.block { background: var(--panel); border: 1px solid var(--rule); border-radius: 11px; padding: 14px 18px; margin: 0; }
.epic { margin-bottom: 14px; } .epic:last-child { margin-bottom: 0; }
.stackbar { display: flex; gap: 2px; height: 6px; margin: 7px 0 5px; } .stackbar i { border-radius: 2px; background: var(--rule-2); }
.stackbar .b-done { background: var(--done); } .stackbar .b-running { background: var(--accent); } .stackbar .b-gated { background: var(--needs); }

.foot-bar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px 16px; min-height: 32px; padding: 6px 28px; border-top: 1px solid var(--rule); font: 400 11px/1.3 var(--mono); color: var(--softer); background: var(--bg); }

@media (max-width: 1120px) {
  .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .chart-grid { grid-template-columns: minmax(0, 1fr); }
  .cols { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 640px) {
  .top-bar, main, .foot-bar { padding-left: 14px; padding-right: 14px; }
  .stat-grid { grid-template-columns: minmax(0, 1fr); }
  .drawer { top: auto; left: 0; width: 100%; height: 68%; border-left: 0; border-top: 1px solid var(--rule-2); }
}
"""

THEME_JS = """
try {
  var t = localStorage.getItem("factory-theme");
  if (t === "dark") t = "obsidian-slate";
  else if (t === "light") t = "drafting-vellum";
  if (t) document.documentElement.setAttribute("data-theme", t);
} catch (e) {}
"""

PAGE_JS = """
(function () {
  "use strict";
  var root = document.documentElement;
  var THEME_IDS = ["obsidian-slate", "bamboo-forest", "tokyo-night", "catppuccin-mocha", "nordic-frost", "drafting-vellum", "solarized-paper"];
  function all(sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }
  function one(sel, el) { return (el || document).querySelector(sel); }
  function make(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    return el;
  }
  function say(text) { var el = one("#say"); if (el) el.textContent = text; }

  var KEY = "factory:" + location.pathname;
  var kept = {};
  try { kept = JSON.parse(sessionStorage.getItem(KEY)) || {}; } catch (e) {}
  if (typeof kept !== "object" || !kept) kept = {};
  kept.views = kept.views || {};
  function secId(d) {
    var run = d.closest(".run");
    return (run ? run.dataset.runKey : "") + "/" + d.dataset.sec;
  }
  function keep() {
    kept.scroll = window.scrollY;
    kept.open = all("details[open][data-sec]").map(secId);
    var a = document.activeElement;
    kept.focus = a && a.classList && a.classList.contains("node") ? [a.dataset.run, a.dataset.node] : null;
    try { sessionStorage.setItem(KEY, JSON.stringify(kept)); } catch (e) {}
  }

  // 7-preset theme selector + `t` / `Shift+T` keyboard cycling
  var themeSel = one("#theme-select");
  function currentTheme() {
    var t = root.getAttribute("data-theme");
    return THEME_IDS.indexOf(t) >= 0 ? t : "obsidian-slate";
  }
  function applyTheme(t) {
    if (THEME_IDS.indexOf(t) < 0) t = "obsidian-slate";
    root.setAttribute("data-theme", t);
    if (themeSel && themeSel.value !== t) themeSel.value = t;
    try { localStorage.setItem("factory-theme", t); } catch (e) {}
  }
  function cycleTheme(delta) {
    var idx = THEME_IDS.indexOf(currentTheme());
    var nxt = (idx + delta + THEME_IDS.length) % THEME_IDS.length;
    applyTheme(THEME_IDS[nxt]);
  }
  if (themeSel) {
    themeSel.value = currentTheme();
    themeSel.addEventListener("change", function () { applyTheme(themeSel.value); });
  }

  // Overview (`Pulse & config`) vs `Runs` mode toggle
  var overviewMode = !!kept.overview;
  function applyMode(nextOverview) {
    overviewMode = !!nextOverview;
    kept.overview = overviewMode;
    var runsWrap = one("#runs-workspace"), homeWrap = one("#home-root");
    all("[data-mode]").forEach(function (b) {
      b.setAttribute("aria-pressed", (b.dataset.mode === "pulse") === overviewMode ? "true" : "false");
    });
    if (runsWrap && homeWrap) {
      runsWrap.hidden = overviewMode;
      homeWrap.hidden = false;
    }
    if (!overviewMode && kept.run && graphs[kept.run]) graphs[kept.run].show();
  }

  var MIN_READABLE = 0.72, MAX_ZOOM = 3;
  var busyUntil = 0, dragging = false, restoring = false;
  function busy(ms) { busyUntil = Math.max(busyUntil, Date.now() + ms); }

  function Graph(panel) {
    var self = this;
    this.panel = panel;
    this.key = panel.dataset.graph;
    this.view = one(".view", panel);
    this.svg = one("svg", this.view);
    this.drawer = one(".drawer", panel);
    this.hint = one(".hint", panel);
    this.w = +this.svg.dataset.w;
    this.h = +this.svg.dataset.h;
    this.v = null;
    this.touched = false;
    this.engaged = false;
    this.points = {};
    all("[data-zoom]", panel).forEach(function (b) {
      b.addEventListener("click", function () { self.tool(b.dataset.zoom); });
    });
    this.listen();
  }
  Graph.prototype = {
    size: function () { return { w: this.view.clientWidth, h: this.view.clientHeight }; },
    fitScale: function () { var s = this.size(); return Math.min(s.w / this.w, s.h / this.h, 1.5) * 0.985; },
    minScale: function () { return Math.min(this.fitScale(), MIN_READABLE) * 0.8; },
    node: function (id) { return all(".node[data-node]", this.svg).filter(function (n) { return n.dataset.node === id; })[0]; },
    box: function (id) { var n = this.node(id); return n && n.querySelector(".box").getBBox(); },
    centre: function (cx, cy, k) { var s = this.size(); this.v = { k: k, x: cx - s.w / k / 2, y: cy - s.h / k / 2 }; },
    fit: function () { this.centre(this.w / 2, this.h / 2, this.fitScale()); },
    first: function () { this.fit(); },
    clamp: function () {
      var s = this.size(), v = this.v;
      v.k = Math.min(MAX_ZOOM, Math.max(this.minScale(), v.k));
      [["x", "w"], ["y", "h"]].forEach(function (a) {
        var seen = s[a[1]] / v.k, total = this[a[1]];
        v[a[0]] = Math.min(total - seen / 2, Math.max(-seen / 2, v[a[0]]));
      }, this);
    },
    draw: function () {
      var s = this.size();
      if (!s.w || !this.v) return;
      this.clamp();
      var v = this.v;
      this.svg.setAttribute("viewBox", [v.x, v.y, s.w / v.k, s.h / v.k].map(function (n) { return n.toFixed(2); }).join(" "));
      var zp = one(".zoom-pct", this.panel);
      if (zp) zp.textContent = Math.round(v.k * 100) + "%";
    },
    show: function () {
      var s = this.size(), was = kept.views[this.key];
      if (!s.w) return;
      if (this.touched && this.v && this.lastW) this.centre(this.v.x + this.lastW / this.v.k / 2, this.v.y + this.lastH / this.v.k / 2, this.v.k);
      else if (was && [was.cx, was.cy, was.k].every(isFinite)) { this.touched = true; this.centre(was.cx, was.cy, was.k); }
      else this.first();
      this.lastW = s.w; this.lastH = s.h;
      this.draw();
    },
    moved: function () {
      var s = this.size();
      this.touched = true;
      this.draw();
      kept.views[this.key] = { cx: this.v.x + s.w / this.v.k / 2, cy: this.v.y + s.h / this.v.k / 2, k: this.v.k };
      busy(1500);
    },
    pan: function (dx, dy) { this.v.x -= dx / this.v.k; this.v.y -= dy / this.v.k; this.moved(); },
    zoom: function (by, px, py) {
      var s = this.size(), v = this.v, was = v.k;
      if (px === undefined) { px = s.w / 2; py = s.h / 2; }
      var k = Math.min(MAX_ZOOM, Math.max(this.minScale(), was * by));
      if (Math.abs(k - was) < 0.0005) return false;
      v.x += px / was - px / k; v.y += py / was - py / k; v.k = k;
      this.moved();
      return true;
    },
    tool: function (name) {
      if (name === "in") this.zoom(1.25);
      if (name === "out") this.zoom(0.8);
      if (name === "fit") { this.fit(); this.moved(); }
      if (name === "reset") {
        this.close(false);
        delete kept.views[this.key];
        this.touched = false;
        this.first(); this.draw();
      }
      if (this.v) say("Zoom " + Math.round(this.v.k * 100) + " percent");
    },
    reveal: function (id) {
      var b = this.box(id), s = this.size(), v = this.v, m = 18;
      if (!b || !v) return;
      var right = s.w, bottom = s.h;
      if (!this.drawer.hidden) {
        var d = this.drawer.getBoundingClientRect(), p = this.view.getBoundingClientRect();
        if (d.width < p.width - 40) right = d.left - p.left; else bottom = d.top - p.top;
      }
      var x = (b.x - v.x) * v.k, y = (b.y - v.y) * v.k, w = b.width * v.k, h = b.height * v.k, dx = 0, dy = 0;
      if (x + w > right - m) dx = right - m - x - w;
      if (x + dx < m) dx = m - x;
      if (y + h > bottom - m) dy = bottom - m - y - h;
      if (y + dy < m) dy = m - y;
      if (dx || dy) this.pan(dx, dy);
    },
    tell: function (text) {
      var h = this.hint;
      if (!h) return;
      h.textContent = text;
      h.classList.add("is-on");
      clearTimeout(this.hintTimer);
      this.hintTimer = setTimeout(function () { h.classList.remove("is-on"); }, 1600);
    },
    listen: function () {
      var self = this, view = this.view, start = null, pinch = null, dragged = false;
      function at(ev) { var r = view.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; }
      function pair() {
        var p = Object.keys(self.points).map(function (k) { return self.points[k]; });
        return p.length < 2 ? null : { x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2,
          d: Math.max(20, Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y)) };
      }
      view.addEventListener("wheel", function (ev) {
        var forced = ev.ctrlKey || ev.metaKey;
        if (!forced && !self.engaged) return;
        var p = at(ev), step = ev.deltaY * (ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? 400 : 1);
        var changed = self.zoom(Math.exp(-Math.max(-120, Math.min(120, step)) * (ev.ctrlKey ? 0.01 : 0.0022)), p.x, p.y);
        if (changed || forced) ev.preventDefault();
      }, { passive: false });
      view.addEventListener("pointerdown", function (ev) {
        if (ev.pointerType === "mouse" && ev.button !== 0) return;
        var p = at(ev);
        self.points[ev.pointerId] = p;
        self.engaged = true;
        dragged = false;
        start = p;
        pinch = pair();
        if (pinch) { dragged = true; Object.keys(self.points).forEach(function (id) { hold(+id); }); }
      });
      function hold(id) { try { view.setPointerCapture(id); } catch (e) {} }
      view.addEventListener("pointermove", function (ev) {
        var last = self.points[ev.pointerId];
        if (!last) return;
        var p = at(ev);
        if (pinch) {
          self.points[ev.pointerId] = p;
          var now = pair();
          self.pan(now.x - pinch.x, now.y - pinch.y);
          self.zoom(now.d / pinch.d, now.x, now.y);
          pinch = now;
          return;
        }
        if (!dragged) {
          if (!start || Math.hypot(p.x - start.x, p.y - start.y) < 5) return;
          dragged = dragging = true;
          hold(ev.pointerId);
          view.classList.add("is-drag");
        }
        self.points[ev.pointerId] = p;
        self.pan(p.x - last.x, ev.pointerType === "touch" ? 0 : p.y - last.y);
      });
      function end(ev) {
        delete self.points[ev.pointerId];
        pinch = pair();
        if (!Object.keys(self.points).length) { dragging = false; start = null; view.classList.remove("is-drag"); }
      }
      view.addEventListener("pointerup", end);
      view.addEventListener("pointercancel", end);
      view.addEventListener("pointerleave", function (ev) { if (ev.pointerType === "mouse" && !dragging) { self.engaged = false; end(ev); } });
      view.addEventListener("touchmove", function (ev) { if (ev.touches.length > 1 && ev.cancelable) ev.preventDefault(); }, { passive: false });
      view.addEventListener("click", function (ev) {
        if (dragged) { dragged = false; ev.stopPropagation(); ev.preventDefault(); return; }
        var n = ev.target.closest(".node[data-node]");
        if (n) self.open(n.dataset.node, true);
      }, true);
      view.addEventListener("dragstart", function (ev) { ev.preventDefault(); });
      view.addEventListener("focusin", function (ev) {
        var n = ev.target.closest(".node[data-node]");
        if (n && !restoring && n.matches(":focus-visible")) self.reveal(n.dataset.node);
      });
      this.panel.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape") { self.engaged = false; if (!self.drawer.hidden) { self.close(true); ev.preventDefault(); } return; }
        if (ev.ctrlKey || ev.metaKey || ev.altKey || !view.contains(ev.target)) return;
        var n = ev.target.closest(".node[data-node]"), move = { ArrowLeft: [70, 0], ArrowRight: [-70, 0], ArrowUp: [0, 70], ArrowDown: [0, -70] }[ev.key];
        if (n && (ev.key === "Enter" || ev.key === " ")) self.open(n.dataset.node, true);
        else if (move) self.pan(move[0], move[1]);
        else if (ev.key === "+" || ev.key === "=") self.tool("in");
        else if (ev.key === "-") self.tool("out");
        else if (ev.key === "0") self.tool("fit");
        else return;
        ev.preventDefault();
      });
    },
    open: function (id, focus) {
      var n = this.node(id), d = this.drawer, run = this.panel.closest(".run");
      if (!n) return;
      all(".node.is-on", this.svg).forEach(function (o) { o.classList.remove("is-on"); });
      n.classList.add("is-on");
      d.textContent = "";
      var x = make("button", "btn close", "Close"), self = this;
      x.type = "button";
      x.addEventListener("click", function () { self.close(true); });
      d.appendChild(x);
      d.appendChild(make("h2", "", n.dataset.title));
      d.appendChild(make("p", "soft", n.getAttribute("aria-label").split(", ").slice(1).join(", ")));
      var any = false;
      all("[data-list]", run).forEach(function (sec) {
        if (d.contains(sec)) return;
        var whole = (sec.dataset.nodes || "").split(" ").indexOf(id) >= 0;
        var parts = whole ? Array.prototype.slice.call(sec.children).filter(function (c) { return c.tagName !== "SUMMARY"; })
          : all("[data-nodes]", sec).filter(function (c) { return c.dataset.nodes.split(" ").indexOf(id) >= 0; });
        if (!parts.length) return;
        any = true;
        d.appendChild(make("h3", "", sec.dataset.list));
        var to = d;
        if (!whole) to = d.appendChild(make(sec.classList.contains("decisions") ? "ol" : "ul", sec.classList.contains("decisions") ? "ledger" : ""));
        parts.forEach(function (c) { var copy = c.cloneNode(true); copy.hidden = false; to.appendChild(copy); });
      });
      if (!any) d.appendChild(make("p", "soft", "Nothing recorded for this step yet."));
      d.hidden = false;
      d.scrollTop = 0;
      kept.node = [this.key, id];
      if (focus) { this.reveal(id); say(n.getAttribute("aria-label") + ". Details open."); }
    },
    close: function (focus) {
      var on = one(".node.is-on", this.svg);
      if (on) { on.classList.remove("is-on"); if (focus) on.focus({ preventScroll: true }); }
      this.drawer.hidden = true;
      kept.node = null;
    }
  };

  var graphs = {};
  function bindGraphs() {
    graphs = {};
    all(".graph").forEach(function (p) { graphs[p.dataset.graph] = new Graph(p); });
  }

  function pickRun(key) {
    var runs = all(".run[data-run-key]");
    if (!runs.length) { if (graphs.none) graphs.none.show(); return; }
    if (!key || !runs.some(function (r) { return r.dataset.runKey === key; })) {
      key = runs[0].dataset.runKey;
    }
    kept.run = key;
    runs.forEach(function (r) { r.hidden = r.dataset.runKey !== key; });
    all(".run-pill").forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.selectRun === key ? "true" : "false"); });
    if (graphs[key]) graphs[key].show();
  }
  function stepRun(delta) {
    var vis = all(".run-pill:not([hidden])").map(function (b) { return b.dataset.selectRun; });
    if (!vis.length) return;
    var idx = vis.indexOf(kept.run);
    var nxt = idx < 0 ? 0 : (idx + delta + vis.length) % vis.length;
    pickRun(vis[nxt]);
  }
  function filter(name, stay) {
    var runs = all(".run[data-run-key]");
    kept.filter = name;
    all("[data-filter]").forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.filter === name ? "true" : "false"); });
    if (!runs.length) { if (graphs.none) graphs.none.show(); return; }
    var hits = [];
    all(".run-pill").forEach(function (b) {
      b.hidden = name !== "all" && b.dataset.category !== name;
      if (!b.hidden) hits.push(b.dataset.selectRun);
    });
    var nm = one(".no-match");
    if (nm) nm.hidden = hits.length > 0;
    var best = ["needs-you", "active", "done"].map(function (c) { return one('.run-pill[data-category="' + c + '"]:not([hidden])'); }).filter(Boolean)[0];
    pickRun(hits.indexOf(stay) >= 0 ? stay : best && best.dataset.selectRun);
  }
  function stageFilter(run, name) {
    var list = one(".decisions", run);
    if (!list) return;
    var btn = all("[data-stage-filter]", list);
    if (!btn.some(function (b) { return b.dataset.stageFilter === name; })) name = "all";
    btn.forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.stageFilter === name ? "true" : "false"); });
    all(".decision", list).forEach(function (d) {
      d.hidden = !(name === "all" || (name === "review" ? d.dataset.review === "1" : d.dataset.stage === name));
    });
    kept.stage = kept.stage || {};
    kept.stage[run.dataset.runKey] = name;
  }

  function restoreViewState() {
    bindGraphs();
    var known = { all: 1, "needs-you": 1, active: 1, done: 1 };
    var runs = all(".run[data-run-key]");
    if (runs.length) {
      filter(known[kept.filter] ? kept.filter : "all", kept.run);
      runs.forEach(function (r) { stageFilter(r, (kept.stage || {})[r.dataset.runKey]); });
      if (kept.node && kept.node[0] === kept.run && graphs[kept.run]) graphs[kept.run].open(kept.node[1], false);
    } else if (graphs.none) graphs.none.show();
    (kept.open || []).forEach(function (id) { all("details[data-sec]").forEach(function (d) { if (secId(d) === id) d.open = true; }); });
    applyMode(overviewMode);
  }

  function copied(btn, ok) {
    var was = btn.dataset.was || btn.textContent;
    btn.dataset.was = was;
    btn.textContent = ok ? "Copied" : "Select and copy";
    setTimeout(function () { btn.textContent = was; }, 1400);
  }
  function copy(btn) {
    var text = btn.dataset.copy;
    function old() {
      var t = make("textarea"), ok = false;
      t.value = text; t.style.position = "fixed"; t.style.opacity = "0";
      document.body.appendChild(t); t.select();
      try { ok = document.execCommand("copy"); } catch (e) {}
      t.remove(); btn.focus();
      copied(btn, ok);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function () { copied(btn, true); }, old);
    else old();
  }

  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("button");
    if (!b) return;
    if (b.dataset.copy) copy(b);
    else if (b.dataset.mode) applyMode(b.dataset.mode === "pulse");
    else if (b.dataset.filter) { applyMode(false); filter(b.dataset.filter, kept.run); }
    else if (b.dataset.stageFilter) stageFilter(b.closest(".run"), b.dataset.stageFilter);
    else if (b.dataset.selectRun) {
      applyMode(false);
      if (!b.classList.contains("run-pill")) {
        filter("all", b.dataset.selectRun);
        var pk = one(".pick"); if (pk) pk.scrollIntoView({ block: "start" });
      } else pickRun(b.dataset.selectRun);
    }
  });

  restoreViewState();
  if (kept.focus && graphs[kept.focus[0]]) {
    var f = graphs[kept.focus[0]].node(kept.focus[1]);
    restoring = true;
    if (f) f.focus({ preventScroll: true });
    restoring = false;
  }
  if (kept.scroll) { try { history.scrollRestoration = "manual"; } catch (e) {} window.scrollTo(0, kept.scroll); }
  window.addEventListener("pagehide", keep);
  window.addEventListener("resize", function () { Object.keys(graphs).forEach(function (k) { graphs[k].show(); }); });

  // Live SSE mode (`dashboard.py --serve`) + static file sidecar fallback (`dashboard.py --watch`)
  var isServe = root.dataset.serve === "1";
  var curPollMs = +(root.dataset.pollMs || 250), curPaused = false, curDemo = root.dataset.demo === "1";
  var flashTimer = null;

  function sendControl(body) {
    if (!isServe || !window.fetch) return;
    fetch("/api/control", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) { return r.json(); })
      .then(applySnapshot)
      .catch(function () {});
  }
  function cyclePoll() {
    if (!isServe) return;
    if (curDemo) { sendControl({ action: "toggle_demo" }); return; }
    if (curPaused) sendControl({ action: "set_poll", poll_ms: 250, paused: false });
    else if (curPollMs === 250) sendControl({ action: "set_poll", poll_ms: 100, paused: false });
    else if (curPollMs <= 100) sendControl({ action: "set_poll", poll_ms: 1000, paused: false });
    else sendControl({ action: "set_poll", paused: true });
  }

  var pollBtn = one("#poll-btn"), rescanBtn = one("#rescan-btn"), demoBtn = one("#demo-btn"), footStats = one("#foot-stats");
  if (pollBtn) pollBtn.addEventListener("click", cyclePoll);
  if (rescanBtn) rescanBtn.addEventListener("click", function () { sendControl({ action: "rescan" }); });
  if (demoBtn) demoBtn.addEventListener("click", function () { sendControl({ action: "toggle_demo" }); });

  function renderServeChrome(snap, flashed) {
    curPollMs = snap.poll_ms || 250;
    curPaused = !!snap.paused;
    curDemo = !!snap.demo;
    var cad = curDemo ? "Demo" : (curPaused ? "Paused" : (curPollMs >= 1000 ? (curPollMs / 1000) + "s" : curPollMs + "ms"));
    if (pollBtn) {
      pollBtn.hidden = curDemo;
      pollBtn.classList.toggle("is-paused", curPaused);
      var lbl = one("span", pollBtn);
      if (lbl) lbl.textContent = cad;
      if (flashed) {
        pollBtn.classList.add("is-flash");
        clearTimeout(flashTimer);
        flashTimer = setTimeout(function () { pollBtn.classList.remove("is-flash"); }, 1200);
      }
    }
    if (demoBtn) {
      demoBtn.textContent = curDemo ? "Demo" : "Live";
      demoBtn.setAttribute("aria-pressed", curDemo ? "false" : "true");
    }
    if (snap.state && snap.state.kpis) {
      var fs = one("#fleet-stat");
      if (fs) fs.textContent = "$" + Number(snap.state.kpis.fleet_cost_usd || 0).toFixed(2) + " · " + (snap.state.kpis.fleet_spawns || 0) + " spawns";
      var rc = one("#runs-count");
      if (rc) rc.textContent = (snap.state.runs || []).length;
    }
    if (footStats) {
      var tag = curDemo ? "demo fixtures" : (curPaused ? "poll paused" : ("poll " + cad));
      var st = "SSE live  ·  " + tag + "  ·  " + Number(snap.scan_ms || 0).toFixed(1) + " ms scan";
      if (!curDemo && snap.changed) st += "  ·  sync " + snap.changed;
      footStats.textContent = st;
    }
  }

  function applySnapshot(snap) {
    if (!snap || !snap.views) return;
    var changedRev = snap.rev && snap.rev !== root.dataset.rev;
    renderServeChrome(snap, changedRev);
    if (!changedRev) return;
    var sel = window.getSelection && getSelection();
    if (dragging || (sel && !sel.isCollapsed && String(sel))) return;
    keep();
    root.dataset.rev = snap.rev;
    var pairs = [["#kpis-root", snap.views.kpis_html], ["#needs-root", snap.views.needs_html],
                 ["#picks-root", snap.views.picks_html], ["#runs-root", snap.views.runs_html],
                 ["#home-root", snap.views.home_html]];
    pairs.forEach(function (p) { var el = one(p[0]); if (el && p[1] !== undefined) el.innerHTML = p[1]; });
    var dataEl = one("#factory-lattice-data");
    if (dataEl && snap.state) dataEl.textContent = JSON.stringify(snap.state);
    restoreViewState();
    window.scrollTo(0, kept.scroll || 0);
  }

  if (isServe && window.EventSource) {
    var es = new EventSource("/events");
    es.addEventListener("snapshot", function (ev) {
      try { applySnapshot(JSON.parse(ev.data)); } catch (e) {}
    });
  }

  // Global keyboard shortcuts
  document.addEventListener("keydown", function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var tg = ev.target && ev.target.tagName;
    if (tg === "INPUT" || tg === "TEXTAREA" || tg === "SELECT") return;
    if (ev.target && ev.target.closest && ev.target.closest(".view") && ev.key === "0") return;
    if (ev.key === "0") { applyMode(!overviewMode); ev.preventDefault(); }
    else if (ev.key === "1") { applyMode(false); filter("all", kept.run); }
    else if (ev.key === "2") { applyMode(false); filter("needs-you", kept.run); }
    else if (ev.key === "3") { applyMode(false); filter("active", kept.run); }
    else if (ev.key === "4") { applyMode(false); filter("done", kept.run); }
    else if (ev.key === "[") { applyMode(false); stepRun(-1); ev.preventDefault(); }
    else if (ev.key === "]") { applyMode(false); stepRun(1); ev.preventDefault(); }
    else if (ev.key === "t") { cycleTheme(1); ev.preventDefault(); }
    else if (ev.key === "T") { cycleTheme(-1); ev.preventDefault(); }
    else if (ev.key === "c" && kept.run) {
      var rSec = one('.run[data-run-key="' + kept.run + '"]');
      var cpBtn = rSec && one(".run-top [data-copy], [data-copy]", rSec);
      if (cpBtn) copy(cpBtn);
    } else if (isServe && ev.key === "p") {
      if (!curDemo) sendControl({ action: "set_poll", paused: !curPaused });
      ev.preventDefault();
    } else if (isServe && ev.key === "r") {
      sendControl({ action: "rescan" });
      ev.preventDefault();
    } else if (isServe && ev.key === "d") {
      sendControl({ action: "toggle_demo" });
      ev.preventDefault();
    }
  });

  // Static file:// sidecar reload (`dashboard.py --watch`)
  var mine = root.dataset.rev, sidecar = root.dataset.sidecar, live = one("#live"), ready = one("#update-ready");
  var beat = null, waiting = null, misses = 0, poll = null;
  function clock(ms) { return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
  function showLive() {
    if (!live) return;
    var text = "rendered " + live.dataset.at, cls = "";
    if (beat && beat.live) {
      var old = Date.now() - beat.at > Math.max(15000, beat.every * 4000);
      cls = old ? "is-stale" : "is-live";
      text = old ? "Stale: no update since " + clock(beat.at) : "Live · " + clock(beat.at);
    } else if (beat) text = "Snapshot · " + clock(beat.at);
    live.className = "live " + cls;
    live.lastElementChild.textContent = text;
    live.title = cls === "is-live" || !live.dataset.watch ? "" : "Follow live with: " + live.dataset.watch;
  }
  function quiet() {
    var s = window.getSelection && getSelection();
    return !dragging && Date.now() > busyUntil && !(s && !s.isCollapsed && String(s));
  }
  function reload(now) {
    if (!ready) return;
    if (!waiting || (!now && !quiet())) { ready.hidden = !waiting; return; }
    if (!now && kept.tried === waiting) { ready.hidden = false; return; }
    kept.tried = waiting;
    keep();
    location.reload();
  }
  window.factoryRevision = function (rev, at, every, isLive) {
    beat = { at: +at || 0, every: +every || 2, live: !!isLive };
    waiting = rev && rev !== mine ? rev : null;
    if (!waiting) { if (ready) ready.hidden = true; kept.tried = null; }
    showLive();
    reload(false);
  };
  function ask() {
    clearTimeout(poll);
    if (document.hidden) return;
    var s = document.createElement("script");
    function next(missed) {
      s.remove();
      misses = missed ? misses + 1 : 0;
      clearTimeout(poll);
      poll = setTimeout(ask, misses ? Math.min(60000, 3000 * Math.pow(2, misses)) : 3000);
    }
    s.src = sidecar + "?" + Date.now();
    s.onload = function () { next(false); };
    s.onerror = function () { next(true); };
    document.body.appendChild(s);
  }
  if (!isServe && sidecar && mine && live) {
    if (ready) ready.addEventListener("click", function () { reload(true); });
    document.addEventListener("visibilitychange", function () { if (!document.hidden) ask(); });
    setInterval(function () { showLive(); if (waiting) reload(false); }, 1000);
    ask();
  }
})();
"""
