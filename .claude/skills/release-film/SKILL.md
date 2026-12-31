---
name: release-film
description: Make the release film and update the site after an agent-factory version is published. Writes releases/vX.Y.Z.html on the gh-pages branch (a short animated page in the site's style, one scene per change), adds the version to the changelog page, points the explainer at it, checks it in a browser, and pushes gh-pages. Use when a v* tag has been released, or when asked to make, redo or fix a release film or the release pages of the site.
---

# Release film

The site lives on the `gh-pages` branch and GitHub Pages serves it as is:
an explainer (`index.html`), a changelog (`changelog/index.html`) and one
film per release (`releases/vX.Y.Z.html`). This skill adds a release to it.
Run it from the root of a main checkout, after the release workflow has
published `vX.Y.Z`.

## 1. Check the release and the site checkout

```bash
gh release view vX.Y.Z --json tagName,publishedAt,isDraft
git worktree list | rg gh-pages || git worktree add .pages gh-pages
git -C .pages pull --ff-only
```

Work in `.pages` (keep it out of main's index: `.pages/` belongs in
`.git/info/exclude`). If the release isn't published yet, stop and say so;
a film for a tag that may still move is a film that may need redoing.

## 2. Read what changed

- The version's section of `CHANGELOG.md`.
- `git log --oneline vPREV..vX.Y.Z` and `git diff --stat vPREV..vX.Y.Z`, then
  the changed skills, scripts and README sections themselves.
- `benchmark/results/` for a run that compares the two versions.

Pick a title (two to five words, sentence case: "Shorter loops") and one
sentence that says what the release does for a user. Decide which changes
get a scene; see [references/film-guide.md](references/film-guide.md).

## 3. Scaffold

```bash
python3 .claude/skills/release-film/scripts/scaffold.py new X.Y.Z \
  --title "Shorter loops" --summary "One sentence for the changelog."
```

This writes the film's title and credits scenes around one example scene,
adds the changelog entry with the notes from `CHANGELOG.md`, updates the
explainer's latest-release button, poster, film list and install command and
the guide's install command, and links the previous film to the new one. `--theme` picks the colours; by default
the film takes the next theme after the previous one. `--force` rewrites a
film that exists.

## 4. Write the scenes

Replace the example scene (marked `release-film:todo`) with the real ones,
following [references/film-guide.md](references/film-guide.md). Each
`<section class="scene">` gets a matching `Film.run` entry. Every fact,
number, command and output must match the repository; no vendor, employer or
personal names. Then:

```bash
python3 .claude/skills/release-film/scripts/scaffold.py check X.Y.Z
```

`check` also fails while the explainer or the guide still names another
version as the latest. If a release changes what the explainer or the guide
says (a stage, a setting, a default, the dashboard), update that text too, and
the homepage animation (`assets/loop3d.js`) when the loop itself changed.

## 5. Look at it

Serve `.pages` locally and go through the film scene by scene, the read mode
(`?read`) at desktop and 375 px widths, the changelog entry and the
explainer's release section. Fix what's clipped, overlapping or wrong. The
checklist is at the end of the film guide.

## 6. Publish

```bash
git -C .pages add -A
git -C .pages commit -m "Release film for vX.Y.Z"
git -C .pages push origin gh-pages
```

Pushing publishes the site, so confirm with the person first unless they
already asked for it. Pages rebuilds in about a minute; check that
`https://oh-eight.github.io/agent-factory/releases/vX.Y.Z.html` returns 200.
