"""Style and script of the dashboard page (lattice.py puts them inline; the page loads no font, file or address)."""

_DARK = """
  color-scheme: dark;
  --bg: #0a0a0a; --hero: radial-gradient(120% 120% at 12% 8%, #2a1656 0%, #160b30 38%, #0a0a0a 78%);
  --panel: #110d18; --lane: rgba(255,255,255,.03); --box: #1b1623; --raise: #221b2d;
  --ink: #fff; --soft: rgba(255,255,255,.7); --softer: rgba(255,255,255,.56);
  --rule: rgba(255,255,255,.12); --rule-2: #6b6478;
  --done: #2be8c4; --active: #c49bff; --needs: #f5d060; --failed: #ff6f9c;
  --hot: #9640ec; --on-hot: #fff; --on-mark: #0a0a0a;
"""
_LIGHT = """
  color-scheme: light;
  --bg: #fff; --hero: radial-gradient(120% 120% at 12% 8%, #efe6fd 0%, #f8f5fc 42%, #fff 78%);
  --panel: #f8f5fc; --lane: rgba(123,63,228,.045); --box: #fff; --raise: #f1ebfa;
  --ink: #0a0a0a; --soft: #5b5663; --softer: #6a6473;
  --rule: rgba(10,10,10,.13); --rule-2: #8a8396;
  --done: #00735f; --active: #7b3fe4; --needs: #8a5a00; --failed: #c2185b;
  --hot: #7b3fe4; --on-hot: #fff; --on-mark: #fff;
"""

PAGE_CSS = """
:root {""" + _DARK + """
  --display: "Bebas Neue", Oswald, "Avenir Next Condensed", "Roboto Condensed", "Arial Narrow", Impact, sans-serif;
  --mono: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  --text: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
}
@media (prefers-color-scheme: light) { :root:not([data-theme="dark"]) {""" + _LIGHT + """} }
:root[data-theme="light"] {""" + _LIGHT + """}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 15px/1.5 var(--text); }
body::before { content: ""; position: absolute; inset: 0 0 auto; height: 620px; background: var(--hero); z-index: -1; }
.top, main { padding: 0 24px; max-width: 2200px; margin: 0 auto; }
h1, h2, h3, h4 { font-family: var(--display); font-weight: 700; text-transform: uppercase; line-height: .95; margin: 0; letter-spacing: .01em; }
h1 { font-size: 52px; } h2 { font-size: 34px; } h3 { font-size: 24px; } h4 { font-size: 20px; }
p { margin: 0; } .soft, .run-sum { color: var(--soft); }
code, .meta, .live, .kpi span, .tag, .d-meta, .path, .zoom-pct { font-family: var(--mono); }
code { font-size: 13px; }
:focus-visible { outline: 3px solid var(--active); outline-offset: 2px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }

.top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 14px; padding-top: 26px; padding-bottom: 18px; }
.meta { color: var(--softer); font-size: 13px; margin-top: 8px; overflow-wrap: anywhere; }
.top-side { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.live { display: inline-flex; align-items: center; gap: 8px; font-size: 13px; color: var(--soft); }
.live i { width: 9px; height: 9px; border-radius: 50%; border: 2px solid var(--softer); }
.live.is-live i { background: var(--done); border-color: var(--done); }
.live.is-stale { color: var(--needs); } .live.is-stale i { border-color: var(--needs); border-radius: 0; }

.btn, .pill, .n-key { font: 600 13px/1.2 var(--text); color: var(--ink); background: var(--lane); border: 1px solid var(--rule-2);
  border-radius: 999px; padding: 8px 14px; cursor: pointer; }
.btn:hover, .pill:hover, .n-key:hover { border-color: var(--active); }
.pill[aria-pressed="true"], .is-hot { background: var(--hot); border-color: var(--hot); color: var(--on-hot); }
.pill b { font-weight: 600; opacity: .75; margin-left: 3px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }

.kpis { display: flex; flex-wrap: wrap; gap: 8px 36px; padding: 14px 0 20px; border-top: 1px solid var(--rule); }
.kpi { display: flex; align-items: baseline; gap: 9px; }
.kpi b { font: 700 32px/1 var(--display); } .kpi span { font-size: 13px; color: var(--soft); }
.kpi.is-needs b { color: var(--needs); }

.needs { border: 1px solid var(--needs); border-radius: 20px; padding: 18px 20px; margin-bottom: 20px; background: var(--panel); }
.needs h2 { font-size: 26px; color: var(--needs); }
.needs ul { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 440px), 1fr)); gap: 4px 32px; }
.needs li { padding-top: 14px; min-width: 0; }
.n-top { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 6px; }
span.n-key { cursor: default; } .n-on { color: var(--needs); font-weight: 600; font-size: 14px; }
.cmd { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
.cmd code { flex: 0 1 auto; min-width: 0; overflow-wrap: anywhere; background: var(--raise); border-radius: 8px; padding: 6px 10px; }
.cmd .btn { flex: none; padding: 6px 12px; }

.pick { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px; margin-bottom: 18px; }
.run-hdr { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; }
.run-sum { margin: 6px 0 14px; max-width: 90ch; }
.tag { font-size: 13px; color: var(--soft); }
.badge { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; font-size: 14px; }
.badge svg { width: 14px; height: 14px; }
.run-hdr .badge.st-done { color: var(--done); } .run-hdr .badge.st-active { color: var(--active); }
.run-hdr .badge.st-needs { color: var(--needs); } .run-hdr .badge.st-failed { color: var(--failed); }

.graph { position: relative; border: 1px solid var(--rule); border-radius: 28px; background: var(--panel); overflow: hidden; }
.view { height: clamp(440px, 72vh, 860px); cursor: grab; touch-action: pan-y; border-radius: 28px; user-select: none; -webkit-user-select: none; -webkit-tap-highlight-color: transparent; }
.canvas { position: relative; }
.view:focus-visible { outline-offset: -4px; }
.view.is-drag { cursor: grabbing; }
.lattice-svg { width: 100%; height: 100%; display: block; }
.tools { display: flex; justify-content: flex-end; align-items: center; gap: 6px; padding: 10px 14px; border-bottom: 1px solid var(--rule); }
.tools .btn { min-width: 38px; } .zoom-pct { font-size: 13px; color: var(--softer); margin-right: 6px; }
.hint { position: absolute; left: 50%; bottom: 16px; transform: translateX(-50%); background: var(--ink); color: var(--bg);
  border-radius: 999px; padding: 7px 16px; font-size: 13px; opacity: 0; pointer-events: none; transition: opacity .2s; text-align: center; }
.hint.is-on { opacity: 1; }

.lane rect { fill: var(--lane); stroke: var(--rule); }
.lane-title { font: 700 28px/1 var(--display); fill: var(--ink); text-transform: uppercase; }
.lane-note, .wave-hdr, .loop-lbl { font: 500 12.5px var(--mono); fill: var(--softer); }
.edge { fill: none; stroke: var(--rule-2); stroke-width: 2; }
.edge.is-done { stroke: var(--done); } .edge.is-loop { stroke: var(--active); stroke-dasharray: 7 5; }
marker path { fill: var(--rule-2); } .m-done path { fill: var(--done); } .m-loop path { fill: var(--active); }
.loop-lbl { fill: var(--active); }
.node { --c: var(--rule-2); --t: var(--soft); outline: none; }
.node[role] { cursor: pointer; }
.st-done { --c: var(--done); --t: var(--done); } .st-active { --c: var(--active); --t: var(--active); }
.st-needs { --c: var(--needs); --t: var(--needs); } .st-failed { --c: var(--failed); --t: var(--failed); }
.box { fill: var(--box); stroke: var(--c); stroke-width: 1.5; }
.st-active .box, .st-needs .box, .st-failed .box { stroke-width: 3; }
.st-skipped .box { stroke-dasharray: 5 5; }
.node[role]:hover .box { fill: var(--raise); }
.node.is-on .box { fill: var(--raise); stroke-width: 4; }
.node:focus-visible .box { stroke: var(--ink); stroke-width: 4; }
.icon { fill: none; stroke: var(--t, currentColor); stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round; }
.badge .icon { stroke: currentColor; } .icon .dot { fill: var(--t, currentColor); stroke: none; } .badge .dot { fill: currentColor; }
.word { font: 600 12px var(--mono); letter-spacing: .06em; fill: var(--t); }
.name { font: 700 27px/1 var(--display); fill: var(--ink); text-transform: uppercase; }
.name-s { font: 600 15px var(--text); fill: var(--ink); }
.info { font: 500 12.5px var(--mono); fill: var(--soft); }
.count path { fill: var(--softer); } .count text { font: 600 12.5px var(--mono); fill: var(--soft); }
.count.review path { fill: var(--needs); }
.ring-bg, .ring-fg { fill: none; stroke-width: 3.5; } .ring-bg { stroke: var(--rule); } .ring-fg { stroke: var(--done); }
.ring-lbl { font: 600 9.5px var(--mono); fill: var(--soft); }
@media (prefers-reduced-motion: no-preference) {
  .node.st-active .dot { animation: beat 2.4s ease-in-out infinite; }
  @keyframes beat { 50% { opacity: .25; } }
}

.drawer { position: absolute; right: 0; top: 0; bottom: 0; width: min(430px, 100%); overflow: auto; overscroll-behavior: contain;
  background: var(--panel); border-left: 1px solid var(--rule-2); padding: 18px 20px 26px; }
.drawer h2 { font-size: 30px; padding-right: 84px; } .drawer h3 { font-size: 20px; margin: 22px 0 8px; }
.drawer .close { position: sticky; top: 0; float: right; background: var(--raise); }
.drawer .cmd { flex-wrap: wrap; }

.cols { display: grid; grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr); gap: 36px; margin: 28px 0 8px; }
.block { margin-bottom: 26px; } .block > h3 { margin-bottom: 14px; }
details.block { border-top: 1px solid var(--rule); padding-top: 12px; margin-bottom: 12px; }
summary { cursor: pointer; font-weight: 600; } summary b { color: var(--softer); font-weight: 500; margin-left: 4px; }
.block ul, .drawer ul { margin: 8px 0; padding-left: 20px; } .block li, .drawer li { overflow-wrap: anywhere; margin-bottom: 5px; }
.ask { font-weight: 600; margin: 8px 0; } .path { font-size: 12.5px; color: var(--soft); overflow-wrap: anywhere; margin-top: 4px; }

.ledger, .drawer .ledger { list-style: none; margin: 14px 0 0; padding: 0; }
.block .decision, .drawer .decision { position: relative; padding: 0 0 20px 24px; margin: 0; border-left: 2px solid var(--rule); }
.decision::before { content: ""; position: absolute; left: -7px; top: 5px; width: 12px; height: 12px; border-radius: 50%;
  background: var(--bg); border: 2px solid var(--rule-2); }
.decision.m-assumption::before, .decision.m-default::before { background: var(--needs); border-color: var(--needs); transform: rotate(45deg); border-radius: 0; }
.decision.m-gap::before { border-color: var(--failed); border-style: dashed; }
.decision:last-child { border-color: transparent; }
.d-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; font-size: 12.5px; color: var(--softer); }
.d-id { color: var(--ink); font-weight: 600; }
.d-q { color: var(--soft); margin-top: 3px; } .d-c { font-weight: 600; font-size: 16px; } .d-w { color: var(--soft); font-size: 14px; }
.chip { border: 1px solid var(--rule-2); border-radius: 6px; padding: 1px 7px; font-size: 12px; color: var(--soft); }
.c-assumption, .c-default { background: var(--needs); border-color: var(--needs); color: var(--on-mark); font-weight: 600; }
.c-gap { border: 1px dashed var(--failed); color: var(--failed); }
.is-old .chip { background: none; border-color: var(--rule-2); color: var(--soft); font-weight: 400; }
.decision.is-old::before { background: var(--rule-2); border-color: var(--rule-2); }
.is-old .d-c { text-decoration: line-through; font-weight: 500; color: var(--soft); }
.bars { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 18px 24px; }
.bar-top { display: flex; justify-content: space-between; gap: 8px; font-size: 14px; } .bar small { color: var(--softer); font-size: 12.5px; }
.track { height: 6px; border-radius: 3px; background: var(--rule); margin: 6px 0 4px; overflow: hidden; }
.track i { display: block; height: 100%; background: var(--active); } .is-high .track i { background: var(--failed); }
.home { border-top: 1px solid var(--rule); padding: 28px 0 40px; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 460px), 1fr)); gap: 12px 36px; align-items: start; }
.epic { margin-bottom: 18px; }
.stackbar { display: flex; gap: 2px; height: 10px; margin: 8px 0 6px; } .stackbar i { border-radius: 3px; background: var(--rule-2); }
.stackbar .b-done { background: var(--done); } .stackbar .b-running { background: var(--active); } .stackbar .b-gated { background: var(--needs); }

@media (max-width: 1000px) { .cols { grid-template-columns: minmax(0, 1fr); gap: 8px; } }
@media (max-width: 640px) {
  .top, main { padding-left: 14px; padding-right: 14px; }
  h1 { font-size: 42px; } .kpis { gap: 10px 22px; } .kpi b { font-size: 26px; }
  .graph, .view { border-radius: 18px; } .view { height: clamp(400px, 66vh, 620px); }
  .btn, .pill, .n-key { padding: 10px 14px; }
  .drawer { top: auto; left: 0; width: 100%; height: 66%; border-left: 0; border-top: 1px solid var(--rule-2); border-radius: 18px 18px 0 0; }
}
"""

# Runs in <head>, before anything is drawn, so a kept theme does not flash.
THEME_JS = """
try { var t = localStorage.getItem("factory-theme"); if (t === "dark" || t === "light") document.documentElement.setAttribute("data-theme", t); } catch (e) {}
"""

PAGE_JS = """
(function () {
  "use strict";
  var root = document.documentElement;
  function all(sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }
  function one(sel, el) { return (el || document).querySelector(sel); }
  function make(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    return el;
  }
  function say(text) { one("#say").textContent = text; }

  // Kept state. Storage can be missing or full; the page then just starts fresh.
  var KEY = "factory:" + location.pathname;
  var kept = {};
  try { kept = JSON.parse(sessionStorage.getItem(KEY)) || {}; } catch (e) {}
  if (typeof kept !== "object") kept = {};
  kept.views = kept.views || {};
  function keep() {
    kept.scroll = window.scrollY;
    kept.open = all("details[open][data-sec]").map(secId);
    var a = document.activeElement;
    kept.focus = a && a.classList && a.classList.contains("node") ? [a.dataset.run, a.dataset.node] : null;
    try { sessionStorage.setItem(KEY, JSON.stringify(kept)); } catch (e) {}
  }
  function secId(d) {
    var run = d.closest(".run");
    return (run ? run.dataset.runKey : "") + "/" + d.dataset.sec;
  }

  // Theme
  var themeBtn = one("#theme-toggle");
  function isDark() {
    var t = root.getAttribute("data-theme");
    return t ? t === "dark" : !(window.matchMedia && matchMedia("(prefers-color-scheme: light)").matches);
  }
  function nameTheme() { themeBtn.textContent = isDark() ? "Light theme" : "Dark theme"; }
  themeBtn.addEventListener("click", function () {
    var t = isDark() ? "light" : "dark";
    root.setAttribute("data-theme", t);
    try { localStorage.setItem("factory-theme", t); } catch (e) {}
    nameTheme();
  });
  nameTheme();

  // Graph: k is CSS pixels per graph unit, x and y the graph point at the top left.
  var MIN_READABLE = 0.74, MAX_ZOOM = 3;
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
    fitScale: function () { var s = this.size(); return Math.min(s.w / this.w, s.h / this.h, 1.6) * 0.975; },
    minScale: function () { return Math.min(this.fitScale(), MIN_READABLE) * 0.8; },
    node: function (id) { return all(".node[data-node]", this.svg).filter(function (n) { return n.dataset.node === id; })[0]; },
    box: function (id) { var n = this.node(id); return n && n.querySelector(".box").getBBox(); },
    centre: function (cx, cy, k) { var s = this.size(); this.v = { k: k, x: cx - s.w / k / 2, y: cy - s.h / k / 2 }; },
    fit: function () { this.centre(this.w / 2, this.h / 2, this.fitScale()); },
    first: function () {
      var k = this.fitScale();
      if (k >= MIN_READABLE) return this.fit();
      var b = this.box(this.svg.dataset.current);
      this.centre(b ? b.x + b.width / 2 : this.w / 2, b ? b.y + b.height / 2 : this.h / 2, MIN_READABLE);
    },
    // Keep the graph in reach: its edge never goes past the middle of the panel, and it is centred on an axis it fits in.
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
      one(".zoom-pct", this.panel).textContent = Math.round(v.k * 100) + "%";
    },
    // The first time a run is on screen, and whenever the panel changes size.
    show: function () {
      var s = this.size(), was = kept.views[this.key];
      if (!s.w) return;
      if (this.touched && this.v) this.centre(this.v.x + this.lastW / this.v.k / 2, this.v.y + this.lastH / this.v.k / 2, this.v.k);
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
    // Zoom around a point of the panel; says whether anything changed.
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
      say("Zoom " + Math.round(this.v.k * 100) + " percent");
    },
    // Move just enough to have the node clear of the panel edge and of the open drawer.
    reveal: function (id) {
      var b = this.box(id), s = this.size(), v = this.v, m = 24;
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
      // A plain wheel scrolls the page until the graph was clicked; with Ctrl or Cmd (also a trackpad pinch) it always zooms.
      view.addEventListener("wheel", function (ev) {
        var forced = ev.ctrlKey || ev.metaKey;
        if (!forced && !self.engaged) { self.tell("Click the graph to zoom with the wheel, or hold Ctrl or Cmd"); return; }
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
          dragged = dragging = true;  // capture only now: earlier, a click would land on the panel and not on the node
          hold(ev.pointerId);
          view.classList.add("is-drag");
        }
        self.points[ev.pointerId] = p;
        self.pan(p.x - last.x, ev.pointerType === "touch" ? 0 : p.y - last.y);  // one finger up or down scrolls the page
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

    // The drawer shows copies of the blocks below the graph that belong to the node.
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
  all(".graph").forEach(function (p) { graphs[p.dataset.graph] = new Graph(p); });

  // Run selector and filters
  var runs = all(".run[data-run-key]");
  function pickRun(key) {
    kept.run = key;
    runs.forEach(function (r) { r.hidden = r.dataset.runKey !== key; });
    all(".run-pill").forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.selectRun === key); });
    if (graphs[key]) graphs[key].show();
  }
  function filter(name, stay) {
    kept.filter = name;
    all("[data-filter]").forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.filter === name); });
    var hits = [];
    all(".run-pill").forEach(function (b) {
      b.hidden = name !== "all" && b.dataset.category !== name;
      if (!b.hidden) hits.push(b.dataset.selectRun);
    });
    one(".no-match").hidden = hits.length > 0;
    var best = ["needs-you", "active", "done"].map(function (c) { return one('.run-pill[data-category="' + c + '"]:not([hidden])'); }).filter(Boolean)[0];
    pickRun(hits.indexOf(stay) >= 0 ? stay : best && best.dataset.selectRun);
  }
  function stageFilter(run, name) {
    var list = one(".decisions", run), btn = all("[data-stage-filter]", list);
    if (!btn.some(function (b) { return b.dataset.stageFilter === name; })) name = "all";
    btn.forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.stageFilter === name); });
    all(".decision", list).forEach(function (d) {
      d.hidden = !(name === "all" || (name === "review" ? d.dataset.review === "1" : d.dataset.stage === name));
    });
    kept.stage = kept.stage || {};
    kept.stage[run.dataset.runKey] = name;
  }

  function copied(btn, ok) {
    var was = btn.dataset.was || btn.textContent;
    btn.dataset.was = was;
    btn.textContent = ok ? "Copied" : "Select and copy";
    setTimeout(function () { btn.textContent = was; }, 1500);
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
    else if (b.dataset.filter) filter(b.dataset.filter, kept.run);
    else if (b.dataset.stageFilter) stageFilter(b.closest(".run"), b.dataset.stageFilter);
    else if (b.dataset.selectRun) {
      if (!b.classList.contains("run-pill")) {
        filter("all", b.dataset.selectRun);
        one(".pick").scrollIntoView({ block: "start" });
      } else pickRun(b.dataset.selectRun);
    }
  });

  // Put back what a reload would lose
  if (runs.length) {
    var known = { all: 1, "needs-you": 1, active: 1, done: 1 };
    filter(known[kept.filter] ? kept.filter : "all", kept.run);
    runs.forEach(function (r) { stageFilter(r, (kept.stage || {})[r.dataset.runKey]); });
    if (kept.node && kept.node[0] === kept.run && graphs[kept.run]) graphs[kept.run].open(kept.node[1], false);
  } else if (graphs.none) graphs.none.show();
  (kept.open || []).forEach(function (id) { all("details[data-sec]").forEach(function (d) { if (secId(d) === id) d.open = true; }); });
  if (kept.focus && graphs[kept.focus[0]]) {
    var f = graphs[kept.focus[0]].node(kept.focus[1]);
    restoring = true;
    if (f) f.focus({ preventScroll: true });
    restoring = false;
  }
  if (kept.scroll) { try { history.scrollRestoration = "manual"; } catch (e) {} window.scrollTo(0, kept.scroll); }
  window.addEventListener("pagehide", keep);
  window.addEventListener("resize", function () { Object.keys(graphs).forEach(function (k) { graphs[k].show(); }); });

  // Live reload. A page opened from a file cannot fetch, but it can load a script: the watcher writes one that calls
  // factoryRevision with the revision of the page on disk. Without that script the page just stays as it is.
  var mine = root.dataset.rev, sidecar = root.dataset.sidecar, live = one("#live"), ready = one("#update-ready");
  var beat = null, waiting = null, misses = 0, poll = null;
  function clock(ms) { return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
  function showLive() {
    var text = "rendered " + live.dataset.at, cls = "";
    if (beat && beat.live) {
      var old = Date.now() - beat.at > Math.max(15000, beat.every * 4000);
      cls = old ? "is-stale" : "is-live";
      text = old ? "Stale: no update since " + clock(beat.at) : "Live, checked " + clock(beat.at);
    } else if (beat) text = "Not live, rendered " + clock(beat.at);
    live.className = "live " + cls;
    live.lastElementChild.textContent = text;
    live.title = cls === "is-live" || !live.dataset.watch ? "" : "Follow live with: " + live.dataset.watch;
  }
  function quiet() {
    var s = window.getSelection && getSelection();
    return !dragging && Date.now() > busyUntil && !(s && !s.isCollapsed && String(s));
  }
  function reload(now) {
    if (!waiting || (!now && !quiet())) { ready.hidden = !waiting; return; }
    // A page that is still old after a reload (a cached copy) must not reload for the same revision again.
    if (!now && kept.tried === waiting) { ready.hidden = false; return; }
    kept.tried = waiting;
    keep();
    location.reload();
  }
  window.factoryRevision = function (rev, at, every, isLive) {
    beat = { at: +at || 0, every: +every || 2, live: !!isLive };
    waiting = rev && rev !== mine ? rev : null;
    if (!waiting) { ready.hidden = true; kept.tried = null; }
    showLive();
    reload(false);
  };
  function ask() {
    clearTimeout(poll);
    if (document.hidden) return;  // asked again when the tab is shown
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
  if (sidecar && mine) {
    ready.addEventListener("click", function () { reload(true); });
    document.addEventListener("visibilitychange", function () { if (!document.hidden) ask(); });
    setInterval(function () { showLive(); if (waiting) reload(false); }, 1000);
    ask();
  }
})();
"""
