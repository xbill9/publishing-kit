#!/usr/bin/env python3
r"""Render a LinkedIn post draft for an article, with links, and refuse to ship a broken one.

LinkedIn is the fourth destination and it is the one that takes NO markup. The
other three all render some. This script converts an article's front matter and
summary into a post the composer will show correctly, and fails on the four
things that go wrong silently.

WHY THIS IS A FILE AND NOT AN API CALL
--------------------------------------
LinkedIn's Posts API cannot create a draft. `lifecycleState` documents DRAFT as
"content that's accessible only to the author and is not yet published", and then
says PUBLISHED "is the only accepted field during creation" -- DRAFT is a state
you can read back, never one you can post into. So there is no equivalent of
dev.to's `published: false` here, and the safe artifact is a text file you paste
into the composer, which does have drafts. Anything that posts for you is
publishing, not drafting.
  https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api

WHAT THE POST FIELD ACTUALLY SUPPORTS
-------------------------------------
Post text is the `commentary` field in LinkedIn's `little` format, whose entire
element set is: plain text, mentions, hashtags. No bold, no italics, no lists, no
link markup. A markdown `**bold**` or `[label](url)` reaches the reader as its own
punctuation.
  https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/little-text-format

That page also carries the rule that costs an API poster a malformed post:

    "All reserved characters need to be escaped with a backslash, even if those
     characters are not used in one of the supported elements or templates."

Reserved: |  {  }  @  [  ]  (  )  <  >  #  \  *  _  ~

An article body is full of them. `--api` emits the escaped variant; the default
output is for the composer, which takes plain text and needs no escaping.

NO UNICODE PSEUDO-BOLD. The 𝗠𝗔𝗧𝗛𝗘𝗠𝗔𝗧𝗜𝗖𝗔𝗟 𝗕𝗢𝗟𝗗 trick is the usual workaround for
having no bold. A screen reader announces those code points one at a time or
skips them, so the headline of your post is the part that stops being readable.
This script refuses to emit them.

THE SHAPE OF THE POST IS A TEMPLATE, NOT CODE
---------------------------------------------
An announcement post is the same five moves every time, and writing them out again
per article is how they drift. `templates/linkedin-post.txt` holds the shape:

    {hook}          the first line, checked against the fold
    {description}   the article's own description, markdown stripped
    {bullets}       the article's Summary bullets, one per line
    {links}         one labelled link per destination

Wrap anything that should disappear when its value is empty in a block:

    [[bullets]]
    What is in it:

    {bullets}
    [[/bullets]]

An article with no Summary then drops the lead-in line with the bullets, instead
of stranding it above the links.

Swap that one file and every post changes shape. Nothing else here depends on it,
which is the same arrangement `references/house-style.md` has with the articles. A
missing template falls back to the built-in default, so the script still runs
standalone.

    make-linkedin.py <article>.md [--out FILE] [--links links.txt]
                     [--url key=URL ...] [--hook "..."] [--template FILE] [--api]

`links.txt` is `key = url`, one per line, `#` comments. A value of PENDING is
carried into the output as a visible placeholder AND fails the run, so a draft
with an unpublished link in it cannot be posted by accident. A value of SKIP
means the article is deliberately not published there; that destination is left
out of the post (bodytext.skipped).

EVERY POST LINKS THE GITHUB REPO
--------------------------------
Standing rule from the author, 2026-11-10: the post carries the article's GitHub
repository as a `GitHub:` link after the write-ups. With no `repo` key in
links.txt, the script reads the article's own git origin and uses that when it is
on github.com; with no `repo` key and no GitHub origin it fails. `repo = SKIP`
leaves the link out for an article that has no public repo.

THE COVER IMAGE COMES WITH THE POST
-----------------------------------
Every article already has a cover (check-article.py fails without one), and a
post with the article's own art beside it is the one people stop on. So the
image is part of the artifact, not a step to remember: beside the text this
writes `linkedin-<stem>-cover.jpg`, taken from the article's cover.

Which cover: `--cover FILE` if given, else the local file named by the
article's `cover_image:` URL (its basename, looked up beside the article --
covers are content-addressed, so the name is exact), else a
`builder-cover*.jpg` beside it. A cover that cannot be found FAILS the run
rather than shipping a text-only post silently; `--no-cover` opts out.

Geometry: 1200x627, the 1.91:1 landscape size LinkedIn's image guidance uses
for shared images and link previews. That figure is NOT measured here. The
cover is FITTED, never cropped -- the dev.to cover is 2.381:1 and carries its
title as lettering, so a centre crop would cut the words -- and padded with
the median colour of its own border so the bars read as background.

The composer takes the image as an upload (the media button), not a URL, so
the file is what gets attached; see references/linkedin.md.
"""

import argparse
import importlib.util
import pathlib
import re
import statistics
import subprocess
import sys

from bodytext import links_path, skipped

# LinkedIn image-share geometry. Third-party consensus and LinkedIn's ad-spec
# pages agree on 1.91:1 at 1200x627; not measured against a live post.
LI_W, LI_H = 1200, 627

# LinkedIn's own docs give no number for the commentary limit -- only the error
# FIELD_LENGTH_TOO_LONG. 3,000 is the figure every third-party counter agrees on
# and it is NOT first-party. Treated as a hard stop because overshooting it is a
# rejected post either way.
MAX_CHARS = 3000

# Where the feed truncates with "...see more". Also third-party, and it moves with
# screen and font size: ~140 mobile, ~210 desktop. The hook is checked against the
# mobile figure and warned against the desktop one.
FOLD_MOBILE = 140
FOLD_DESKTOP = 210

# little's reserved set, first-party. Escaped for --api even outside an element.
RESERVED = "|{}@[]()<>#\\*_~"

# Two dev.to entries routed to two organizations are two different URLs. Labelling
# both of them "dev.to" ships a post with the same word against two links.
LABELS = {
    "devto": "dev.to",
    "live": "Live demo",
    "devto-gde": "dev.to (Google Developer Experts)",
    "devto-aws": "dev.to (AWS Community Builders)",
    "builder": "AWS Builder Center",
    "medium": "Medium",
    "substack": "Substack",
    "devcommunity": "AMD Developer Community",
    "companion": "Companion article",
    "benchmark": "Benchmark on Kaggle",
    "challenge": "The challenge",
    "repo": "Source",
}

DEFAULT_TEMPLATE = ("{hook}\n\n{description}\n\n"
                    "[[bullets]]What is in it:\n\n{bullets}\n[[/bullets]]\n{links}\n")

FAILS, WARNS = [], []
# The link verdict lives in check-links.py, as for make-slack.py and make-gchat.py.
# MEASURED 2026-10-05: this file reported "5 link(s) resolved" for a post carrying
# a dev.to URL that answered 404 to the public, because "resolved" meant only
# "not PENDING". It now fetches, unless --no-fetch (preflight without --live).
_CL = pathlib.Path(__file__).resolve().parent / "check-links.py"
_spec = importlib.util.spec_from_file_location("check_links", _CL)
cl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cl)


def fail(m):
    FAILS.append(m)
    print(f"  FAIL  {m}")


def warn(m):
    WARNS.append(m)
    print(f"  WARN  {m}")


def ok(m):
    print(f"  ok    {m}")


def front_matter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return m.group(1) if m else ""


def field(fm, key):
    m = re.search(rf'^{key}:\s*"?(.*?)"?\s*$', fm, re.M)
    return m.group(1) if m else ""


def strip_markdown(s):
    """LinkedIn renders none of it, so anything left behind ships as punctuation."""
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)   # links keep their label
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"(?<!\w)[*_]([^*_]+)[*_](?!\w)", r"\1", s)
    s = s.replace("`", "")
    return re.sub(r"\s+", " ", s).strip()


def summary_bullets(text, n=4, section="Summary"):
    """The article's own bullets from one named section.

    Defaults to Summary, because a lifecycle write-up puts its conclusions
    there. An announcement has no Summary -- it ends in Links -- and its
    conclusions live under "What it does", so the section is a parameter rather
    than a constant. Hardcoding "Summary" produced a 468-character post from a
    9.5K article and warned about it instead of looking anywhere else.

    Source articles are hard-wrapped, so a bullet is its first line plus every
    indented continuation line under it. Taking only the first line truncates
    every bullet mid-sentence, which looks like prose and reads as a bug.
    """
    m = re.search(rf"^#+\s*{re.escape(section)}\s*$(.*?)(?=^#+\s|\Z)", text, re.S | re.M)
    if not m:
        return []
    out, buf = [], None
    for line in m.group(1).splitlines():
        b = re.match(r"^\s*[-*]\s+(.*)", line)
        if b:
            if buf is not None:
                out.append(buf)
            buf = b.group(1).strip()
        elif buf is not None and line.strip() and line.startswith((" ", "\t")):
            buf += " " + line.strip()
        elif buf is not None:
            out.append(buf)
            buf = None
    if buf is not None:
        out.append(buf)
    return [strip_markdown(b) for b in out[:n]]


def read_links(path, pairs, declared=None):
    """key -> url, SKIP and blank entries dropped. `declared`, when given, collects
    every key named at all, so a caller can tell `repo = SKIP` from no repo line."""
    links = {}
    if path and pathlib.Path(path).exists():
        for ln in pathlib.Path(path).read_text().splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            k, _, v = ln.partition("=")
            links[k.strip()] = v.strip()
    for p in pairs:
        k, _, v = p.partition("=")
        links[k.strip()] = v.strip()
    if declared is not None:
        declared.update(links)
    return {k: v for k, v in links.items() if not skipped(v)}


def github_repo(article):
    """https://github.com/<owner>/<repo> for the article's git origin, or None."""
    try:
        url = subprocess.run(["git", "-C", str(pathlib.Path(article).parent), "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"^(?:https?://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
                 r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    return f"https://github.com/{m.group(1)}/{m.group(2)}" if m else None


def label(key, url):
    if key == "repo" and re.match(r"https://github\.com/", url):
        return "GitHub"
    return LABELS.get(key, key)


def escape_little(s):
    """Backslash-escape every reserved character, per the little spec."""
    return "".join("\\" + c if c in RESERVED else c for c in s)


def has_pseudo_bold(s):
    """Mathematical alphanumeric symbols read as gibberish to a screen reader."""
    return [c for c in s if 0x1D400 <= ord(c) <= 0x1D7FF]


def check_links(links, no_fetch):
    """Every link filled in, https, settled and (unless no_fetch) answering.

    make-short.py runs the same checks on the Bluesky and X posts by calling this.
    """
    pending = [k for k, v in links.items() if not v or v.upper() == "PENDING"]
    if pending:
        fail(f"{len(pending)} link(s) still PENDING: {', '.join(sorted(pending))}")
    elif no_fetch:
        ok(f"{len(links)} link(s) filled in; not fetched (--no-fetch)")
    else:
        dead = []
        for k, v in links.items():
            if not v.startswith("https://"):
                continue
            verdict = cl.verdict(v, cl.fetch_chain(v, 20))
            if verdict is None:
                continue
            if verdict[1]:
                warn(f"{k}: {verdict[0]} (dev.to/Medium bot wall, not a broken link)")
            else:
                dead.append(k)
                fail(f"{k}: {verdict[0]} -- {v}")
        if not dead:
            ok(f"{len(links)} link(s) resolved")
    for k, v in links.items():
        if v and v.upper() != "PENDING" and not v.startswith("https://"):
            fail(f"{k} is not an https URL: {v}")

    # A dev.to draft URL carries a -temp-slug-<n> suffix that is replaced when the
    # article is published. Announcing one is announcing a link that will 404.
    temp = [k for k, v in links.items() if "temp-slug" in (v or "")]
    if temp:
        fail(f"{len(temp)} link(s) are unpublished draft URLs whose slug changes on "
             f"publish: {', '.join(sorted(temp))}")
    else:
        ok("no draft URLs; every slug is settled")


def check_plain(post, site):
    """No markdown, no template scaffolding, no pseudo-bold: SITE renders the text as typed."""
    leftovers = [m for m in ("**", "](", "`", "##") if m in post]
    if leftovers:
        fail(f"markdown left in the post, which {site} renders literally: {leftovers}")
    else:
        ok(f"no markdown left; {site} renders none of it")

    # an unclosed or misspelled block marker otherwise ships as visible scaffolding
    if "[[" in post or "]]" in post:
        fail("template block markers left in the post; check [[key]] ... [[/key]] pairing")
    else:
        ok("no template scaffolding left")

    pb = has_pseudo_bold(post)
    if pb:
        fail(f"{len(pb)} Unicode pseudo-bold character(s); screen readers cannot read them")
    else:
        ok("no Unicode pseudo-bold")


# Keys in links.txt that record where an announcement itself went. Each one is a
# post's own URL, read by make-slack.py and make-gchat.py and fetched by
# check-links.py, and none is a destination any post links to.
SELF_KEYS = ("linkedin", "linkedin-article", "bluesky", "x")


def find_cover(article, fm, explicit):
    """The article's own cover, as a local file. None when there is none to use."""
    if explicit:
        p = pathlib.Path(explicit).expanduser().resolve()
        return p if p.exists() else None
    url = field(fm, "cover_image")
    if url:
        local = article.parent / url.rsplit("/", 1)[-1]
        if local.exists():
            return local
    for pattern in ("builder-cover*.jpg", "builder-cover*.png", "*cover*.jpg", "*cover*.png"):
        hits = sorted(article.parent.glob(pattern))
        if hits:
            return hits[0]
    return None


def write_linkedin_cover(src, out):
    """Fit the cover inside 1200x627 without cropping, padded with its border colour."""
    from PIL import Image  # make-cover.py already needs Pillow; only this path does here

    im = Image.open(src).convert("RGB")
    scale = min(LI_W / im.width, LI_H / im.height)
    fitted = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)

    w, h = im.size
    border = ([im.getpixel((x, 0)) for x in range(0, w, max(1, w // 64))]
              + [im.getpixel((x, h - 1)) for x in range(0, w, max(1, w // 64))]
              + [im.getpixel((0, y)) for y in range(0, h, max(1, h // 32))]
              + [im.getpixel((w - 1, y)) for y in range(0, h, max(1, h // 32))])
    fill = tuple(int(statistics.median(c[i] for c in border)) for i in range(3))

    canvas = Image.new("RGB", (LI_W, LI_H), fill)
    canvas.paste(fitted, ((LI_W - fitted.width) // 2, (LI_H - fitted.height) // 2))
    canvas.save(out, "JPEG", quality=90)
    return (w, h), fitted.size, out.stat().st_size


def load_template(explicit):
    """The post shape lives in a file so it is written once, not once per article."""
    if explicit:
        return pathlib.Path(explicit).read_text()
    shipped = pathlib.Path(__file__).resolve().parent.parent / "templates" / "linkedin-post.txt"
    if shipped.exists():
        return shipped.read_text()
    return DEFAULT_TEMPLATE


def build(article, links, hook_override, template, section="Summary"):
    text = article.read_text()
    fm = front_matter(text)
    title = strip_markdown(field(fm, "title")) or article.stem
    desc = strip_markdown(field(fm, "description"))

    hook = hook_override or title
    bullets = summary_bullets(text, section=section)

    # benchmark / challenge: a challenge entry links the benchmark it submitted and
    # the challenge page (added 2026-09-28 for the Kaggle Benchmarking Challenge).
    ordered = [k for k in ("devto", "devto-gde", "devto-aws", "builder", "medium",
                           "substack", "devcommunity", "companion", "benchmark", "challenge", "live", "repo") if k in links]
    # A key the ordering does not know is silently dropped from {links}, while the
    # resolver above still counts it as "resolved" -- so a typo like devto_gde for
    # devto-gde ships a post missing two of its four destinations and reports ok.
    unknown = [k for k in links if k not in ordered]
    if unknown:
        fail(f"link key(s) not in the render order, so they would be dropped: "
             f"{', '.join(sorted(unknown))}. Known keys: devto, devto-gde, devto-aws, "
             f"builder, medium, substack, devcommunity, companion, benchmark, challenge, live, repo.")

    values = {
        "hook": hook,
        "description": desc,
        "bullets": "\n".join(f"- {b}" for b in bullets),
        "links": "\n".join(f"{label(k, links[k])}: {links[k]}" for k in ordered),
    }

    return hook, render(template, values)


def render(template, values):
    """Fill a post template. make-short.py renders its posts with this too.

    [[key]] ... [[/key]] survives only if that value is non-empty. Without this a
    missing Summary leaves the lead-in line stranded above the links, and the
    script cannot special-case the wording -- the template owns the wording.
    """
    def block(m):
        return m.group(2) if values.get(m.group(1), "").strip() else ""

    post = re.sub(r"\[\[(\w+)\]\](.*?)\[\[/\1\]\]\n?", block, template, flags=re.S)
    post = post.format(**values)
    post = re.sub(r"\n{3,}", "\n\n", post)
    return post.strip() + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("article")
    ap.add_argument("--out")
    ap.add_argument("--links", help="default: <article>.links.txt beside it, else links.txt")
    ap.add_argument("--url", action="append", default=[])
    ap.add_argument("--hook")
    ap.add_argument("--template", help="post shape; defaults to templates/linkedin-post.txt")
    ap.add_argument("--bullets-from", default=None,
                    help="heading to take the post's bullets from (default: Summary, "
                         "or whatever linkedin.args beside the article says)")
    ap.add_argument("--no-fetch", action="store_true",
                    help="check links are filled in without fetching them (preflight without --live)")
    ap.add_argument("--no-write", action="store_true",
                    help="run the checks without touching the file. A pre-flight "
                        "must not mutate the artifact it is checking.")
    ap.add_argument("--api", action="store_true",
                    help="also write the little-escaped variant for the Posts API")
    ap.add_argument("--cover", help="image for the post; default: the article's cover_image, "
                                    "looked up beside the article")
    ap.add_argument("--no-cover", action="store_true",
                    help="text-only post; skips writing and requiring the cover image")
    a = ap.parse_args()

    src = pathlib.Path(a.article).resolve()

    # MEASURED: preflight.py regenerated this file with default flags and replaced
    # a 1,476-character post with a 468-character one, and the damaged version was
    # committed. Build flags have to outlive the command that first used them, so
    # they live beside the article.
    argsfile = src.parent / "linkedin.args"
    saved = {}
    if argsfile.exists():
        for ln in argsfile.read_text().splitlines():
            key, sep, val = ln.strip().partition("=")
            if sep and not key.strip().startswith("#"):
                saved[key.strip()] = val.strip()
    if a.bullets_from is None:
        a.bullets_from = saved.get("bullets-from", "Summary")
    # A custom hook is a build flag too; without this a pre-flight rerun puts the
    # title back above the fold (added 2026-09-28).
    if a.hook is None and "hook" in saved:
        a.hook = saved["hook"]
    lf = (links_path(src) if not a.links else
          src.parent / a.links if not pathlib.Path(a.links).is_absolute() else a.links)
    declared = set()
    links = read_links(lf, a.url, declared)
    # "linkedin" is this post's own URL, which make-slack.py and make-gchat.py read
    # out of the same links.txt. A post cannot link to itself and the URL does not
    # exist until it is posted, so the key is neither rendered nor required here.
    # "linkedin-article" is the long-form copy on linkedin.com/pulse, recorded so
    # check-links.py fetches it. The post is on the same site, so it is not rendered.
    # "bluesky" and "x" are the short posts' own URLs (make-short.py), recorded the
    # same way.
    for k in SELF_KEYS:
        links.pop(k, None)
    out = pathlib.Path(a.out) if a.out else src.parent / f"linkedin-{src.stem}.txt"

    print(f"\n{src.name} -> {out.name}")

    if not links:
        fail("no links: LinkedIn is the destination whose whole job is the link")
    # Standing rule (2026-11-10): every post links the GitHub repo. See the header.
    if "repo" not in declared:
        gh = github_repo(src)
        if gh:
            links["repo"] = gh
            ok(f"GitHub link from the article's git origin: {gh}")
        else:
            fail("no GitHub link: the article's git origin is not on github.com and links.txt "
                 "has no repo line. Add `repo = <url>`, or `repo = SKIP` for no public repo.")
    hook, post = build(src, links, a.hook, load_template(a.template), a.bullets_from)
    if not summary_bullets(src.read_text(), section=a.bullets_from):
        warn(f"no bullets under '{a.bullets_from}'; the post carries the description "
             f"only. Try --bullets-from with a heading this article actually has.")

    # 1  LINKS RESOLVE -------------------------------------------------------
    check_links(links, a.no_fetch)

    # 2  THE FOLD ------------------------------------------------------------
    if len(hook) > FOLD_DESKTOP:
        fail(f"hook is {len(hook)} chars; truncated on desktop too (~{FOLD_DESKTOP})")
    elif len(hook) > FOLD_MOBILE:
        warn(f"hook is {len(hook)} chars; cut on mobile at ~{FOLD_MOBILE}")
    else:
        ok(f"hook fits the fold: {len(hook)} chars")

    # 3  LENGTH --------------------------------------------------------------
    if len(post) > MAX_CHARS:
        fail(f"post is {len(post)} chars, over the {MAX_CHARS} limit")
    else:
        ok(f"post is {len(post)} chars of {MAX_CHARS}")

    # 4  NO MARKUP SURVIVES, 5  ACCESSIBILITY ---------------------------------
    check_plain(post, "LinkedIn")

    # 6  THE COVER -----------------------------------------------------------
    cover_out = out.with_name(f"{out.stem}-cover.jpg")
    if not a.no_write:
        # --out may name a directory that does not exist yet; the cover is written
        # before the text, so without this the first write is the one that fails.
        out.parent.mkdir(parents=True, exist_ok=True)
    if a.no_cover:
        warn("--no-cover: the post goes out without the article's image")
    else:
        cover = find_cover(src, front_matter(src.read_text()), a.cover)
        if cover is None:
            fail("no cover image found (--cover FILE, a local file matching cover_image:, "
                 "or builder-cover* beside the article); pass --no-cover for a text-only post")
        elif a.no_write:
            ok(f"cover found: {cover.name} ({cover_out.name} not written)")
        else:
            try:
                (sw, sh), (fw, fh), size = write_linkedin_cover(cover, cover_out)
                ok(f"cover {cover.name} {sw}x{sh} -> {cover_out.name} {LI_W}x{LI_H} "
                   f"(fitted {fw}x{fh}, not cropped, {size // 1024} KB)")
            except Exception as e:  # a broken image file must not look like success
                fail(f"could not render {cover.name} for LinkedIn: {e}")

    if a.no_write:
        ok(f"checked without writing ({out.name} left alone)")
    else:
        out.write_text(post)
    if a.api and not a.no_write:
        api_out = out.with_suffix(".little.txt")
        api_out.write_text(escape_little(post))
        ok(f"little-escaped variant for the Posts API -> {api_out.name}")

    print(f"\n--- above the fold ({FOLD_MOBILE} chars) ---\n{post[:FOLD_MOBILE]}")
    print(f"\n{len(FAILS)} fail, {len(WARNS)} warn")
    if FAILS:
        print("\nThe file was written so you can read it. It is not postable.")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
