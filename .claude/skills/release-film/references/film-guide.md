# Writing a release film

A film is one HTML page in the site checkout, `releases/vX.Y.Z.html`, built
from a few `<section class="scene">` elements and one GSAP timeline per scene.
`assets/film.js` strings them together, adds the chapter bar, the keyboard
controls and the read-as-a-page mode. Nothing is built; the page loads GSAP
and three.js from CDNs.

## Story

Aim for 5 to 9 scenes and 40 to 70 seconds:

1. Title (from the template): version, date, the one-sentence summary.
2. One scene per change a user would notice, biggest first. Fold small fixes
   into one scene or leave them to the changelog; a patch release can be
   three scenes long.
3. Evidence when there is some: a benchmark, a before and after count, the
   command that now exists.
4. Credits (from the template): the release's title as the line, the
   install command, links.

Each scene says one thing. Headline (`.mid`, uppercase display face) states
the change; the sentence under it (`.sub`) says why a user cares; one thing
moves to show it. Facts come from the changelog section, the diff between the
tags (`git diff vPREV vX.Y.Z --stat`, then the skills and scripts that
changed) and the skills' own words. Check every number, command and output
against the repository: a mock terminal shows what the command really prints.

Write the copy like the rest of the site: plain verbs, sentence case in the
source (the CSS uppercases headings), no hype, no vendor or employer names,
no personal paths.

## film.js

```js
Film.run([{ hold: 2, build(tl, q, el, H) { ... } }, ...]);
```

- One entry per scene, in page order, each starting with `{ hold:`.
- `tl` is the scene's own timeline; it starts after the scene fades in.
  `hold` is how long the finished scene rests before fading out.
- `q(sel)` selects inside the scene; `el` is the section.
- `H.type(tl, el, text, cps)` types text into a `<pre>`.
- `H.count(tl, el, from, to, fmt, dur, at)` counts a number.
- `H.words(el)` splits an element into word spans for staggered reveals.
- `tl.call(fn)` runs a side effect (add a class, grow a chart). Calls fire in
  read mode and on chapter jumps, because both seek with events on.

Animate *from* the finished state (`tl.from(...)`), so the HTML on its own
is the end frame: read mode and reduced motion show exactly that.

## Scene kit (assets/film.css)

| Class | Use |
| --- | --- |
| `.scene.center` | centred scene (title, credits) |
| `.tag` | small mono line above a headline, in the accent |
| `.big`, `.mid`, `.sub` | display title, scene headline, the sentence |
| `.cols` | two columns: copy on the left, a terminal or figure on the right |
| `.term` > `.bar` + `pre` | a terminal; `.hl .c .ok .bad .warn .k` colour spans |
| `.chips` > `span` (`.hot`) | a row of pill labels |
| `.row` > `.card` (`.op`, `h3`, `p`) | two to four cards |
| `.credits` | the links line under the credits |

Film-specific styles go in the page's `<style>` block. Look at the existing
films before inventing a device:

- `v0.1.0.html`: lit stage tiles (`.stagelist`), persona cards, a capability
  map.
- `v0.2.0.html`: claim tiles with a counter, lane cards with a travelling dot,
  chips that change colour, the benchmark (`renderBench` from
  `assets/bench.js`, grown with `tl.call(() => bench.grow())`).
- `v0.2.1.html`: a four-step track with a fill line and failure marks, typed
  terminals.

The background is `mountLoop` from `assets/loop3d.js` with the theme's
accent. `token: true` sends the dot round the ring, which suits a film about
the loop itself; leave it off when the scenes carry the story.

## Themes

`scaffold.py` gives each release the next theme after the previous film's,
so neighbouring films never share a colour. Pass `--theme` to choose:
purple, teal, gold, pink, orange, sky. A theme sets `--accent`, the two
gradient stops `--film-a` and `--film-b`, and the ring's second colour.

## Check it

Serve the site (`python3 -m http.server 8765 --directory .pages`) and open
the film. A hidden or background browser tab throttles the timeline, so to
inspect a scene seek with events on:

```js
Film.master.pause(); Film.master.seek(Film.starts[i] + 3, false);
```

- `Film.starts.length` is the number of scenes plus one (the end).
- Every scene at its end frame: nothing clipped, nothing overlapping the
  control bar, terminal text wraps.
- `?read` shows every scene stacked and finished; check it at 375 px wide.
- The console has no errors.
