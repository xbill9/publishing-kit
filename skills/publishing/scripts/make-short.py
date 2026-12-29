#!/usr/bin/env python3
r"""Render a short announcement post for Bluesky or X, and refuse to ship a broken one.

The LinkedIn post (make-linkedin.py) has 3,000 characters. These two have 300 and
280, so the post is the hook, one line of description when it fits, the article's
link and the repo. Everything that is not about length is the LinkedIn post's
check, called from make-linkedin.py rather than copied: links filled in, https,
settled and answering; no markdown; no template scaffolding; no pseudo-bold.

    make-short.py <article>.md --site bluesky|x [--links links.txt] [--url key=URL ...]
                  [--link KEY] [--hook "..."] [--template FILE] [--no-fetch] [--no-write]

Writes `bluesky-<stem>.txt` or `x-<stem>.txt` beside the article and prints the
site's compose link, which opens the composer with the text filled in. Nothing is
posted until Post is pressed in that composer. MEASURED 2026-12-29, signed in on
both: `bsky.app/intent/compose?text=` and `x.com/intent/post?text=` each opened
the composer holding the text, unposted.

HOW EACH SITE COUNTS
--------------------
Bluesky: the post record's text is at most 300 graphemes and 3,000 bytes
(lexicon app.bsky.feed.post, atproto 6470e09). Its web composer counts a link
shortened: a 106-character URL counted 31 (MEASURED 2026-12-29: 221 left for 154
graphemes). How it shortens was seen on that one URL only, so this script counts
every URL at its full length -- a post that passes here passes there.
Graphemes are approximated without a segmentation library: a combining mark,
ZWJ, variation selector or skin-tone modifier adds nothing, and two regional
indicators make one flag. That can only overcount.

X: twitter-text config v3 (last pushed 2024-04-26): 280 weighted characters,
every URL 23, a code point inside its four Latin/punctuation ranges weighs 1 and
any other weighs 2. MEASURED 2026-12-29 in the composer: a 46-character title,
two newlines and a 106-character URL filled the counter to 72 of 280 -- the URL
counted 23 and the composer appended one space after the trailing URL. That space
is counted here.

THE LINK CARD
-------------
Bluesky built a card with the page's image from the first link in the composer
(MEASURED 2026-12-29), so the article's cover arrives with the link and no image
is attached. X showed no card in the composer; what the posted tweet shows is
not measured. Neither post carries an upload.

The post's own URL goes in links.txt as `bluesky =` or `x =` once it is posted.
check-links.py then asks each site's public API whether the post exists, because
both pages answer 200 for any post id.
"""

import argparse
import importlib.util
import pathlib
import re
import sys
import unicodedata
from urllib.parse import quote

from bodytext import links_path

_LI = pathlib.Path(__file__).resolve().parent / "make-linkedin.py"
_spec = importlib.util.spec_from_file_location("make_linkedin", _LI)
li = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(li)

URL = re.compile(r"https?://\S+")

# twitter-text config/v3.json at 30e2430: weight 100 inside these, 200 outside.
X_RANGES = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
X_URL = 23

SITES = {
    "bluesky": {"name": "Bluesky", "limit": 300, "bytes": 3000,
                "compose": "https://bsky.app/intent/compose?text="},
    "x": {"name": "X", "limit": 280, "bytes": None,
          "compose": "https://x.com/intent/post?text="},
}

# Which write-up the post links when --link is not given: the first one present.
LINK_ORDER = ("devto", "devto-gde", "devto-aws", "builder", "medium", "substack")

DEFAULT_TEMPLATE = ("{hook}\n\n[[description]]{description}\n\n[[/description]]{link}\n"
                    "[[repo]]\nGitHub: {repo}\n[[/repo]]\n")


def graphemes(s):
    """Upper bound on user-perceived characters, stdlib only (see the header)."""
    n, ri = 0, 0
    for c in s:
        cp = ord(c)
        if unicodedata.combining(c) or cp == 0x200D or 0xFE00 <= cp <= 0xFE0F \
                or 0x1F3FB <= cp <= 0x1F3FF:
            continue
        if 0x1F1E6 <= cp <= 0x1F1FF:  # regional indicator: a pair is one flag
            ri += 1
            if ri % 2 == 0:
                continue
        n += 1
    return n


def x_length(s):
    """Weighted length as X's composer counts it, plus the space it appends after
    a trailing URL (MEASURED 2026-12-29, see the header)."""
    n = 0
    for part in re.split(r"(https?://\S+)", s):
        if URL.fullmatch(part):
            n += X_URL
            continue
        n += sum(1 if any(lo <= ord(c) <= hi for lo, hi in X_RANGES) else 2 for c in part)
    if URL.search(s.rstrip().rsplit(None, 1)[-1] if s.strip() else ""):
        n += 1
    return n


def length(site, s):
    return x_length(s) if site == "x" else graphemes(s)


def load_template(explicit):
    if explicit:
        return pathlib.Path(explicit).read_text()
    shipped = pathlib.Path(__file__).resolve().parent.parent / "templates" / "short-post.txt"
    return shipped.read_text() if shipped.exists() else DEFAULT_TEMPLATE


def build(site, article, links, link_key, hook, template):
    """(post, link_key, description_dropped). The description goes first when over."""
    text = article.read_text()
    fm = li.front_matter(text)
    hook = hook or li.strip_markdown(li.field(fm, "title")) or article.stem
    key = link_key or next((k for k in LINK_ORDER if k in links), None)
    values = {"hook": hook, "description": li.strip_markdown(li.field(fm, "description")),
              "link": links.get(key, "") if key else "", "repo": links.get("repo", "")}
    post = li.render(template, values)
    dropped = False
    if values["description"] and length(site, post) > SITES[site]["limit"]:
        post = li.render(template, dict(values, description=""))
        dropped = True
    return post, key, dropped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("article")
    ap.add_argument("--site", required=True, choices=sorted(SITES))
    ap.add_argument("--out")
    ap.add_argument("--links", help="default: <article>.links.txt beside it, else links.txt")
    ap.add_argument("--url", action="append", default=[])
    ap.add_argument("--link", help=f"links.txt key the post links; default: the first of "
                                   f"{', '.join(LINK_ORDER)}")
    ap.add_argument("--hook", help="first line; default: the article's title")
    ap.add_argument("--template", help="post shape; defaults to templates/short-post.txt")
    ap.add_argument("--no-fetch", action="store_true",
                    help="check links are filled in without fetching them")
    ap.add_argument("--no-write", action="store_true",
                    help="run the checks without touching the file (preflight)")
    a = ap.parse_args()
    site = SITES[a.site]

    src = pathlib.Path(a.article).resolve()
    lf = (links_path(src) if not a.links else
          src.parent / a.links if not pathlib.Path(a.links).is_absolute() else a.links)
    declared = set()
    links = li.read_links(lf, a.url, declared)
    for k in li.SELF_KEYS:
        links.pop(k, None)
    if "repo" not in declared:
        gh = li.github_repo(src)
        if gh:
            links["repo"] = gh
    out = pathlib.Path(a.out) if a.out else src.parent / f"{a.site}-{src.stem}.txt"

    print(f"\n{src.name} -> {out.name} ({site['name']})")

    post, key, dropped = build(a.site, src, links, a.link, a.hook, load_template(a.template))
    if a.link and a.link not in links:
        li.fail(f"--link {a.link}: no such key in {pathlib.Path(lf).name}")
    elif not key:
        li.fail(f"no write-up to link: links.txt has none of {', '.join(LINK_ORDER)}")
    else:
        li.ok(f"links the {key} write-up")
    if "repo" not in links:
        li.warn("no GitHub link: no repo line in links.txt and no github.com origin")

    # Only what the post carries is checked: an unused dev.to copy does not fail it.
    used = {k: links[k] for k in (key, "repo") if k and k in links}
    li.check_links(used, a.no_fetch)

    n = length(a.site, post)
    if n > site["limit"]:
        li.fail(f"post counts {n} on {site['name']}, over its {site['limit']}; "
                f"shorten the hook (--hook)")
    else:
        li.ok(f"post counts {n} of {site['limit']}"
              + (" (URLs at full length)" if a.site == "bluesky" else " (URLs as 23)"))
    if dropped:
        li.warn("the description did not fit, so the post goes out without it")
    if site["bytes"] and len(post.encode()) > site["bytes"]:
        li.fail(f"post is {len(post.encode())} bytes, over {site['name']}'s {site['bytes']}")

    li.check_plain(post, site["name"])

    if a.no_write:
        li.ok(f"checked without writing ({out.name} left alone)")
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(post)

    print(f"\n--- {out.name} ---\n{post}")
    print(f"compose link (opens the composer filled in; posts nothing):\n"
          f"{site['compose']}{quote(post.rstrip(), safe='')}")
    print(f"\n{len(li.FAILS)} fail, {len(li.WARNS)} warn")
    if li.FAILS:
        print("\nThe file was written so you can read it. It is not postable.")
    return 1 if li.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
