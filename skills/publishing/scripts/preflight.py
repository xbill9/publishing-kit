#!/usr/bin/env python3
"""Run every check for an article, in one command, with one exit code.

The checks in this kit accumulated one at a time, and by the fourth one the
procedure was five commands with different flags that had to be remembered in the
right order. A checklist you have to remember is a checklist you half-run: this
session shipped an article whose own figures were stale while every check it
happened to run came back green.

    preflight.py <article>.md [--live] [--repo-root ..] [--evidence evidence/]

  check-facts.py    every number traces to an artifact
  check-prose.py    no banned phrasing: work narrative, contrast lines, filler,
                    internal jargon (the list is in references/house-style.md)
  check-article.py  cover, geometry, crop, committed, front matter, wraps, links
  check-links.py    --live only: fetch every URL and compare bytes to disk, and
                    every rendered link the way Builder Center's gate checks it
  make-linkedin.py  the announcement's links resolve
  make-short.py     the Bluesky / X post fits and its links resolve, for each
                    site whose <site>-<stem>.txt sits beside the article

--live needs the network and is the only check that sees what a reader sees.
Everything else reasons about local state, and local state has been wrong.
"""

import argparse
import pathlib
import subprocess
import sys

from bodytext import links_path

HERE = pathlib.Path(__file__).resolve().parent


def run(label, argv):
    print(f"\n{'=' * 62}\n{label}\n{'=' * 62}")
    r = subprocess.run([sys.executable] + argv, capture_output=True, text=True)
    out = (r.stdout or "").rstrip()
    if out:
        print(out)
    if r.stderr.strip():
        print(r.stderr.rstrip())
    return r.returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("article")
    ap.add_argument("--repo-root", default=None,
                    help="default: the git repo containing the article")
    ap.add_argument("--evidence", default=None,
                    help="default: <article dir>/evidence")
    ap.add_argument("--live", action="store_true",
                    help="also fetch every published URL and compare bytes")
    ap.add_argument("--pinned", action="store_true",
                    help="with --live, resolve at HEAD's sha to bypass the CDN cache")
    a = ap.parse_args()

    art_path = pathlib.Path(a.article).resolve()
    art = str(pathlib.Path(a.article))
    results = {}

    # Both defaults used to be relative to the *current directory* ("..",
    # "evidence/"), so they were correct only when run from the scripts
    # directory. From anywhere else check-article.py reported a committed cover
    # as uncommitted, and check-facts.py read an evidence directory that was not
    # there and printed a clean "0 untraced". Anchor them to the article.
    repo_root = a.repo_root
    if repo_root is None:
        r = subprocess.run(["git", "-C", str(art_path.parent),
                            "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(f"{art}: not inside a git repo; pass --repo-root")
        repo_root = r.stdout.strip()

    evidence = a.evidence
    if evidence is None:
        evidence = str(art_path.parent / "evidence")

    print(f"article:   {art_path}")
    print(f"repo-root: {repo_root}")
    print(f"evidence:  {evidence}")

    results["facts"] = run("check-facts.py — every number traces to an artifact",
                           [str(HERE / "check-facts.py"), art, "--evidence", evidence])
    results["prose"] = run("check-prose.py — banned phrasing, from references/house-style.md",
                           [str(HERE / "check-prose.py"), art])
    results["article"] = run("check-article.py — cover, crop, committed, wraps, links",
                             [str(HERE / "check-article.py"), art, "--repo-root", repo_root])
    if a.live:
        argv = [str(HERE / "check-links.py"), art]
        if a.pinned:
            argv.append("--pinned")
        results["links"] = run("check-links.py — what the destination actually fetches", argv)

    linkedin = links_path(art)
    if linkedin.exists():
        # --no-write: a check that rebuilds the artifact it is checking will
        # quietly replace it with whatever the DEFAULT flags produce, which is how
        # a 1,476-character post became a 468-character one and got committed.
        # --no-fetch without --live: nothing here fetches a published URL then.
        results["linkedin"] = run("make-linkedin.py — the announcement's links resolve",
                                  [str(HERE / "make-linkedin.py"), art, "--no-write"]
                                  + ([] if a.live else ["--no-fetch"]))
        # The short posts are checked once one has been made: the file beside the
        # article is the sign that the article goes to that site.
        for site in ("bluesky", "x"):
            if (art_path.parent / f"{site}-{art_path.stem}.txt").exists():
                results[site] = run(f"make-short.py --site {site} — fits, links resolve",
                                    [str(HERE / "make-short.py"), art, "--site", site,
                                     "--no-write"] + ([] if a.live else ["--no-fetch"]))

    print(f"\n{'=' * 62}\nSUMMARY\n{'=' * 62}")
    for k, v in results.items():
        print(f"  {'PASS' if v == 0 else 'FAIL'}  {k}")
    bad = [k for k, v in results.items() if v]
    if bad:
        print(f"\n{len(bad)} check(s) failed: {', '.join(bad)}")
    else:
        print("\nall checks passed")
    if not a.live:
        print("\nNOTE: --live was not run. Nothing here fetched a published URL,")
        print("and local state has been wrong before. Run --live before publishing.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
