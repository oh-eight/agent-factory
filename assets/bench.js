// The saved benchmark result (benchmark/results/2026-12-12-sum-command on main):
// one run of the sum ticket on the toy repo, before (b213fbe) and after (81c71d7)
// the delta verify rounds and the light path.
export const BENCH = {
  date: '2026-12-12',
  ticket: 'add a sum command that adds its integer arguments',
  before: { ref: 'b213fbe', cost_usd: 50.14, wall_min: 122.1, api_min: 135.9, spawns: 51, claims: 15, rounds: 4, attempts: 698, findings: 14 },
  after: { ref: '81c71d7', cost_usd: 10.40, wall_min: 18.5, api_min: 20.9, spawns: 14, claims: 5, rounds: 1, attempts: 34, findings: 2 },
};

export const METRICS = [
  { key: 'cost_usd', label: 'Cost of the run', fmt: (v) => '$' + v.toFixed(2) },
  { key: 'wall_min', label: 'Wall-clock minutes', fmt: (v) => v.toFixed(1) },
  { key: 'rounds', label: 'Verify rounds to clean', fmt: (v) => String(v) },
  { key: 'claims', label: 'Claims in the spec', fmt: (v) => String(v) },
  { key: 'attempts', label: 'Verifier attempts', fmt: (v) => String(v) },
  { key: 'spawns', label: 'Agents spawned', fmt: (v) => String(v) },
];

// Renders one block per metric: a before bar and an after bar on the same
// scale. Bars start at zero width; call grow() to animate them in.
export function renderBench(el, keys = METRICS.map((m) => m.key)) {
  el.classList.add('bench');
  el.innerHTML = keys.map((k) => {
    const m = METRICS.find((x) => x.key === k);
    const b = BENCH.before[k], a = BENCH.after[k], max = Math.max(a, b);
    return `<div class="bm" role="img" aria-label="${m.label}: ${m.fmt(b)} before, ${m.fmt(a)} after">
      <div class="bm-h"><span>${m.label}</span><span class="bm-x">${(b / a).toFixed(1)}× less</span></div>
      <div class="bm-r b"><i style="--w:${(b / max) * 100}%"></i><span>${m.fmt(b)}</span></div>
      <div class="bm-r a"><i style="--w:${(a / max) * 100}%"></i><span>${m.fmt(a)}</span></div>
    </div>`;
  }).join('');
  return {
    bars: el.querySelectorAll('.bm-r i'),
    grow() { el.classList.add('grown'); },
  };
}
