#!/usr/bin/env python3
"""Scaffold and check the release film for a published agent-factory version.

  scaffold.py new X.Y.Z --title "Shorter loops" --summary "One sentence." [--theme pink]
  scaffold.py check X.Y.Z

`new` reads the version's section of CHANGELOG.md and, in the site checkout
(the gh-pages worktree, default .pages):

  - writes releases/vX.Y.Z.html from the template: a title scene, one example
    scene marked release-film:todo, and the closing credits;
  - adds the version's entry to changelog/index.html, notes and all;
  - points the explainer's latest-release button, poster, film list and
    install command, and the guide's install command, at the new version;
  - adds a "Next:" link to the previous film's credits.

It writes the facts and the frame. The scenes in between are yours to write.

`check` fails while the film still has a todo marker, a placeholder, a
scene without a timeline entry, or a home path. For the newest film it also
fails while the explainer or the guide points at another version.

Standard library only; python3 3.8 or newer.
"""
import argparse
import html
import re
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "assets" / "template.html"
REPO = "https://github.com/oh-eight/agent-factory"

# Accent, second accent, and the two background stops of the film gradient.
# Releases take them in this order; --theme picks one by name.
THEMES = [
    ("purple", "#C49BFF", "#E8256E", "#2A1656", "#160B30"),
    ("teal", "#00C9A7", "#C49BFF", "#0F3A36", "#10142A"),
    ("gold", "#F5D060", "#E8256E", "#3A2A0A", "#1A1208"),
    ("pink", "#FF5C93", "#C49BFF", "#3A0B1F", "#160A14"),
    ("orange", "#FF9A4D", "#00C9A7", "#3A1F0A", "#160E08"),
    ("sky", "#6CC4FF", "#F5D060", "#0A2A3A", "#0A1218"),
]

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

# Where the site names the latest version, besides the marked blocks: page,
# what it is, and a pattern whose second group is the version.
PINS = [
    ("index.html", "the 'Watch the latest release' button", r'(href="releases/v)(\d+\.\d+\.\d+)(\.html">Watch the latest release)'),
    ("index.html", "the install command", r"(git checkout v)(\d+\.\d+\.\d+)()"),
    ("guide/index.html", "the install command", r"(git checkout v)(\d+\.\d+\.\d+)()"),
]


def die(msg):
    print(f"scaffold: {msg}", file=sys.stderr)
    sys.exit(1)


def vkey(v):
    return tuple(int(x) for x in v.split("."))


def changelog_section(path, version):
    """Returns (date, markdown body) of the `## [version] - date` section."""
    text = path.read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\] - (\d{{4}}-\d{{2}}-\d{{2}})\s*$", text, re.M)
    if not m:
        die(f"{path} has no '## [{version}] - YYYY-MM-DD' section")
    rest = text[m.end():]
    end = re.search(r"^## |^\[[^\]]+\]: ", rest, re.M)
    return date.fromisoformat(m.group(1)), (rest[: end.start()] if end else rest).strip()


def inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', s)


def md_to_html(md):
    """The subset CHANGELOG.md uses: ### headings, - bullets, paragraphs."""
    out, items, para = [], [], []

    def flush():
        if items:
            out.append("      <ul>\n" + "".join(f"        <li>{inline(i)}</li>\n" for i in items) + "      </ul>")
            items.clear()
        if para:
            out.append(f'      <p class="muted">{inline(" ".join(para))}</p>')
            para.clear()

    for line in md.splitlines():
        if not line.strip():
            flush() if para else None
            continue
        if line.startswith("### "):
            flush()
            out.append(f"      <h3>{inline(line[4:].strip())}</h3>")
        elif line.startswith("- "):
            if para:
                flush()
            items.append(line[2:].strip())
        elif items and line.startswith("  "):
            items[-1] += " " + line.strip()
        else:
            if items:
                flush()
            para.append(line.strip())
    flush()
    return "\n".join(out)


def films(site):
    found = {}
    for p in (site / "releases").glob("v*.html"):
        v = p.stem[1:]
        if VERSION_RE.match(v):
            found[v] = p
    return found


def pick_theme(name, prev_film):
    if name:
        for t in THEMES:
            if t[0] == name:
                return t
        die(f"unknown theme '{name}'; one of: {', '.join(t[0] for t in THEMES)}")
    if prev_film:
        m = re.search(r"--accent:\s*(#[0-9A-Fa-f]{6})", prev_film.read_text(encoding="utf-8"))
        if m:
            accents = [t[1].lower() for t in THEMES]
            if m.group(1).lower() in accents:
                return THEMES[(accents.index(m.group(1).lower()) + 1) % len(THEMES)]
    return THEMES[0]


def long_date(d):
    return f"{d.day} {d.strftime('%B')} {d.year}"


def sub_once(text, pattern, repl, what, flags=0):
    new, n = re.subn(pattern, repl, text, count=1, flags=flags)
    if n != 1:
        die(f"could not find {what}")
    return new


def cmd_new(a):
    version = a.version.lstrip("v")
    if not VERSION_RE.match(version):
        die(f"'{a.version}' is not X.Y.Z")
    site = Path(a.site)
    if not (site / "changelog" / "index.html").is_file():
        die(f"{site} does not look like the site checkout (no changelog/index.html); see SKILL.md")
    day, body = changelog_section(Path(a.changelog), version)
    v = f"v{version}"
    out = site / "releases" / f"{v}.html"
    if out.exists() and not a.force:
        die(f"{out} exists; pass --force to write it again")

    older = sorted((x for x in films(site) if vkey(x) < vkey(version)), key=vkey)
    prev = older[-1] if older else None
    prev_path = site / "releases" / f"v{prev}.html" if prev else None
    name, accent, second, film_a, film_b = pick_theme(a.theme, prev_path)

    # 1. The film.
    earlier = f'Earlier: <a href="v{prev}.html">v{prev}</a> · ' if prev else ""
    film = TEMPLATE.read_text(encoding="utf-8")
    for k, val in {
        "VERSION": version, "V": v, "TITLE": html.escape(a.title), "SUMMARY": html.escape(a.summary),
        "TITLE_LOWER": html.escape(a.title[:1].lower() + a.title[1:]),
        "DATE_LONG": long_date(day), "ACCENT": accent, "SECOND": second,
        "ACCENT_URL": accent.replace("#", "%23"), "FILM_A": film_a, "FILM_B": film_b,
        "EARLIER": earlier, "REPO": REPO,
    }.items():
        film = film.replace("{{" + k + "}}", val)
    out.write_text(film, encoding="utf-8")

    # 2. The changelog entry.
    cl = site / "changelog" / "index.html"
    text = cl.read_text(encoding="utf-8")
    text = re.sub(rf'  <article class="rel" id="{re.escape(v)}">.*?</article>\n\n?', "", text, flags=re.S)
    entry = f'''  <article class="rel" id="{v}">
    <div class="side">
      <span class="ver">{v}</span>
      <time datetime="{day.isoformat()}">{long_date(day)}</time>
      <a class="poster" href="../releases/{v}.html" style="--pa:{film_a};--pc:{accent}"><span class="t">Watch: {html.escape(a.title[:1].lower() + a.title[1:])}</span><span class="ring"></span><span class="play" aria-hidden="true"></span></a>
    </div>
    <div>
      <h2>{html.escape(a.title)}</h2>
      <p class="muted">{html.escape(a.summary)}</p>
{md_to_html(body)}
      <div class="links"><a class="btn" href="../releases/{v}.html">Watch the film</a><a class="btn" href="{REPO}/releases/tag/{v}">GitHub release</a></div>
    </div>
  </article>

'''
    marker = "  <!-- release-film:entries (newest first; scaffold.py inserts here) -->\n"
    if marker not in text:
        die(f"{cl} has no release-film:entries marker")
    newest = not any(vkey(x) > vkey(version) for x in films(site) if x != version)
    if newest:
        text = text.replace(marker, marker + entry, 1)
    else:
        # An older version: place it above the first entry older than it.
        pos = None
        for m in re.finditer(r'  <article class="rel" id="v(\d+\.\d+\.\d+)">', text):
            if vkey(m.group(1)) < vkey(version):
                pos = m.start()
                break
        text = text[:pos] + entry + text[pos:] if pos is not None else text.replace("\n</div>\n</main>", "\n" + entry.rstrip() + "\n</div>\n</main>", 1)
    cl.write_text(text, encoding="utf-8")

    # 3. The explainer, only when this is the newest release.
    if newest:
        ix = site / "index.html"
        text = ix.read_text(encoding="utf-8")
        poster = f'''    <!-- release-film:poster -->
    <a class="poster" href="releases/{v}.html" aria-label="Watch the {v} release film" style="background: radial-gradient(90% 120% at 80% 0%, {film_a} 0%, #0A0A0A 70%)">
      <span class="t">Latest release, {day.day} {day.strftime('%b')} {day.year}</span>
      <span class="v">{v}</span>
      <span class="play" aria-hidden="true"></span>
    </a>
    <!-- /release-film:poster -->'''
        text = sub_once(text, r"    <!-- release-film:poster -->.*?<!-- /release-film:poster -->", lambda _: poster, "the release-film:poster block", re.S)
        if f'href="releases/{v}.html">{v}</a>:' not in text:
            item = f'        <li><a href="releases/{v}.html">{v}</a>: {html.escape(a.title[:1].lower() + a.title[1:])}</li>\n'
            text = sub_once(text, r"(        <!-- release-film:list -->\n)", lambda m: m.group(1) + item, "the release-film:list marker")
        ix.write_text(text, encoding="utf-8")
        for page, what, pattern in PINS:
            p = site / page
            text, n = re.subn(pattern, lambda m: m.group(1) + version + m.group(3), p.read_text(encoding="utf-8"))
            if not n:
                die(f"could not find {what} in {p}")
            p.write_text(text, encoding="utf-8")

        # 4. The previous film's credits.
        if prev_path:
            t = prev_path.read_text(encoding="utf-8")
            if f'href="{v}.html"' not in t:
                t = sub_once(t, r'<p class="credits">(Next: <a href="[^"]+">[^<]+</a> · )?',
                             lambda m: f'<p class="credits">Next: <a href="{v}.html">{v}</a> · ',
                             f"the credits in {prev_path}")
                prev_path.write_text(t, encoding="utf-8")

    print(f"wrote {out} (theme {name})")
    print(f"updated {cl}" + (", index.html, guide/index.html" if newest else "") + (f", {prev_path.name} credits" if newest and prev_path else ""))
    print(f"next: write the scenes in {out}, then run: scaffold.py check {version}")


def cmd_check(a):
    version = a.version.lstrip("v")
    site = Path(a.site)
    out = site / "releases" / f"v{version}.html"
    if not out.is_file():
        die(f"{out} does not exist")
    text = out.read_text(encoding="utf-8")
    problems = []
    if "release-film:todo" in text:
        problems.append("the example scene (release-film:todo) is still there")
    for m in re.finditer(r"\{\{[A-Z_]+\}\}|\bTODO\b", text):
        problems.append(f"placeholder {m.group(0)} at line {text.count(chr(10), 0, m.start()) + 1}")
    scenes = len(re.findall(r'<section class="scene', text))
    run = text[text.find("Film.run(["):]
    entries = len(re.findall(r"\{\s*hold:", run))
    if scenes != entries:
        problems.append(f"{scenes} scenes but {entries} Film.run entries (each entry starts with '{{ hold:')")
    for m in re.finditer(r'<section class="scene[^>]*>', text):
        if "data-title=" not in m.group(0):
            problems.append(f"a scene without data-title: {m.group(0)}")
    if re.search(r"/Use" r"rs/|/home/", text):
        problems.append("a home path")
    if not any(vkey(x) > vkey(version) for x in films(site)):
        for page, what, pattern in PINS:
            found = [m.group(2) for m in re.finditer(pattern, (site / page).read_text(encoding="utf-8"))]
            if not found:
                problems.append(f"{page}: could not find {what}")
            problems += [f"{page}: {what} points at v{x}" for x in found if x != version]
    if problems:
        print("\n".join(f"check: {p}" for p in problems), file=sys.stderr)
        sys.exit(1)
    print(f"ok: {out.name}, {scenes} scenes")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new", help="write the film frame and update the site")
    n.add_argument("version")
    n.add_argument("--title", required=True, help="the release's name, sentence case: 'Shorter loops'")
    n.add_argument("--summary", required=True, help="one sentence for the changelog entry")
    n.add_argument("--theme", help=f"one of {', '.join(t[0] for t in THEMES)}; default: the next after the previous film's")
    n.add_argument("--site", default=".pages")
    n.add_argument("--changelog", default="CHANGELOG.md")
    n.add_argument("--force", action="store_true")
    c = sub.add_parser("check", help="fail while the film has placeholders or unmatched scenes")
    c.add_argument("version")
    c.add_argument("--site", default=".pages")
    a = p.parse_args()
    cmd_new(a) if a.cmd == "new" else cmd_check(a)


if __name__ == "__main__":
    main()
