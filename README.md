# publishing-kit

A Codex- and Claude Code-compatible skill and toolchain for publishing a technical
article to **AWS Builder Center**, **dev.to**, **Medium** and **Substack**, and announcing it on
**LinkedIn**.

Four destinations, four different artifacts — not four copies of one. They
disagree about tables, about code blocks, and about cover images, and **every
disagreement fails silently.** You get a plausible-looking file that the
destination quietly mangles, and you find out after publishing.

This packages the workarounds, the generators, and two checks that fail loudly
instead.

## Install in Codex

```
codex plugin marketplace add xbill9/publishing-kit
codex plugin add publishing@publishing-kit
```

For a manual install, copy `skills/publishing/` into
`${CODEX_HOME:-~/.codex}/skills/publishing/`.

Invoke it as `$publishing`, or describe a technical-article publishing task and
let Codex select it automatically. Browser-only steps require a Codex environment
with browser automation; the generators, checks, and dev.to API workflow run from
the shell.

### Antigravity (`agy`)

Install directly via the `agy` CLI:

```bash
agy plugin install /path/to/publishing-kit
```

Or copy `skills/publishing/` into your workspace at `.agents/skills/publishing/` (or global `~/.gemini/config/skills/publishing/`).

### Claude Code

The existing Claude plugin remains supported. One step, on Claude Code 2.1.275 or later:

```
/plugin install publishing --marketplace xbill9/publishing-kit
```

On earlier versions, add the marketplace first:

```
/plugin marketplace add xbill9/publishing-kit
/plugin install publishing
```

Or copy `skills/publishing/` into `~/.claude/skills/`.

## Requirements

The checks and API workflow use Python 3 and the standard library. Cover and
Medium image generation additionally require
[Pillow](https://pypi.org/project/pillow/) and `pandoc`. Browser-only publishing
steps require a signed-in browser automation environment.

## What it does

**Fails the build when a cover image is missing.** Every article needs one and
nothing errors locally without it — dev.to only fetches the `cover_image:` URL at
render time, so a missing or uncommitted file surfaces as a broken image on a
published post.

**Converts tables and code for Medium.** Medium's importer strips markdown tables
entirely and flattens `<pre>` to a single line. `make-medium.py` renders them to
PNG at 2x and emits a self-contained paste variant and a hosted import variant.
Substack has no tables either, so the same hosted file feeds it, adapted in the
page by `scripts/browser/substack-editor.js` (`references/substack.md`). A LinkedIn
article takes the same file through `scripts/browser/linkedin-article.js`, which
adapts it on `127.0.0.1` because the editor's page cannot parse HTML
(`references/linkedin-article.md`).

**Traces every factual claim to an artifact.** `check-facts.py` extracts prices,
measurements, versions and cloud identifiers, then reports which appear in no
evidence file you supplied. It cannot tell you a number is true — it tells you
which numbers you are asserting from memory.

## Scripts

| Script | Purpose |
|---|---|
| `preflight.py` | **Start here.** Runs every check for an article with one exit code. `--live` fetches every published URL and compares bytes. |
| `make-builder.py` | Derives the Builder Center version from the dev.to source: front matter, emoji and any AWS disclaimer out (Builder Center adds its own), title/subtitle in. Checks table width. |
| `check-links.py` | Fetches every cover and Medium image URL and compares the served bytes to disk, and fetches every article link the way Builder Center's publish gate does (no cookies): FAIL on broken links and on links that only resolve through a sign-in hop. The only check that sees what a reader sees. |
| `check-article.py` | Pre-flight. Cover exists, is referenced, is **committed**, right geometry; `published: false`; front matter complete; Medium artifacts resolve to this article's directory. Exits non-zero. |
| `check-prose.py` | Prose lint. Fails on the author's banned phrasing — narrating the work, "X is not Y" contrast lines, sincerity filler, internal jargon — from the `prose-lint` block in `references/house-style.md`. Code blocks and inline code are skipped. Run by `preflight.py`. |
| `check-facts.py` | Fact-tracing against evidence files. Exits non-zero on untraced claims. `.factsignore` records deliberate exemptions with reasons. A claim measured earlier and deliberately not re-run may cite a dated `## LOG` row in the article's ledger (`--ledger`, default `CLAIMS.md` beside it); those print as `LOG <date>` and do not fail the run. The ledger may not sit inside `--evidence`. Reads scientific notation (`4.2e-9`, `4.2 × 10⁻⁹`). A JSON object with `paper_value`, `computed` and `verdict` is an audit record: a claim equal to the paper value of a `MISMATCH` or `NOT CHECKABLE` record fails as `DISPUTED` unless a `## DISPUTED` ledger row contains it. |
| `make-medium.py` | Tables and diagrams to PNG, emits `-embed.html` (paste) and `-hosted.html` (import). |
| `make-cover.py` | Cover images. `--mode devto` (1376x578, the 2.381:1 dev.to actually displays) and `--mode builder` (1200x675, text-free per AWS guidance). `--content-address` names the file by a hash of its bytes, because dev.to proxies the cover URL rather than re-hosting it. |
| `make-linkedin.py` | LinkedIn post draft with links, plus `linkedin-<stem>-cover.jpg`: the article's cover fitted (never cropped) to 1200x627 for the post's image. Fails when no cover is found; `--cover FILE` overrides, `--no-cover` opts out. `--bullets-from` names the section its bullets come from. |

| `publish-devto.py` | Create, update, list and route dev.to articles over the REST API. Runs the pre-flight first and refuses on a FAIL. Key from `$DEV_TO_API_KEY` or `~/.devto.key`, never argv. |
| `bodytext.py` | Paragraph unwrapping, in one place. dev.to and Builder Center both render a hard-wrapped source with a break at every wrap. |
| `make-short.py` | Bluesky or X post (`--site bluesky\|x`): hook, description when it fits, one write-up link and the repo, counted the way each composer counts (300 graphemes; 280 weighted, URLs as 23). Prints a compose link that opens the composer filled in. Does not post. |
| `make-slack.py` | **Optional.** AWS Community Builders Slack announcement, in the author's own channel format. Fails on a PENDING or draft link, and on sending the GDE dev.to copy to an AWS channel. Does not post. |
| `make-gchat.py` | **Optional.** GDE Americas (Google Chat) announcement, the same shape as the Slack one. Leads with the `dev.to/gde` copy and fails on sending the aws-builders one to the Google community. Does not post. |
| `make-advocu.py` | **Optional, GDE only.** Prepares an Advocu activity sheet from a published article. `--draft` creates the draft through Advocu's Personal API (token in `$ADVOCU_API_KEY` or `~/.advocu.key`); the cover image and Submit stay in the browser. Refuses a placeholder or draft URL. Reads the publication date from dev.to, and writes reach as a labelled standing estimate rather than a counter reading that would cover one destination of five. |
| `serve-body.py` | Serves an article body on localhost so a browser can copy it into a rich-text editor. Strips the title and subtitle, prints a checksum. |
| `browser/builder-gate.js` | Paste into a Builder Center draft's preview page. Captures the publish gate's own API response and returns the exact links behind "Broken Links" / "Malicious Links", which the UI hides. Click Publish only on a draft known to fail. |
| `browser/linkedin-composer.js` | Paste into linkedin.com/feed. `window.li` helpers that open the composer, attach an image through a light-DOM proxy input (the real upload input is in a shadow root and the page's CSP blocks fetching), insert and verify the text, and post only when told to, returning the post URL from the success toast. |
| `browser/linkedin-article.js` | Evaluate on `127.0.0.1` with the Medium hosted HTML open, then again in linkedin.com/article/new. `window.lia` helpers that adapt the HTML for the article editor (two heading levels, one paragraph per quote and list item, no link around inline code), paste it, restore image alt text, set the title, upload the 16:9 cover and `audit()` the draft against the source. `publish()` clicks only on the audience and post text it was given. |
| `browser/builder-editor.js` | Paste into the Builder Center editor. `window.bc` helpers to swap links and text by select-and-paste (typing is dropped in a hidden tab), edit code blocks through their Ace dialog, upload images at a verified slot, and `audit()` a draft. Each helper refuses when its precondition fails. |

## Typical run

```bash
python3 scripts/make-cover.py --out devto-cover.jpg --mode devto \
  --headline "Your headline|second line" \
  --tile "thing-a|subtitle|\$0.42|per hour|CHEAPEST PER HOUR|orange" \
  --tile "thing-b|subtitle|\$0.60|per M tokens|CHEAPEST PER TOKEN|blue"

python3 scripts/make-medium.py devto-article.md medium

python3 scripts/check-facts.py   devto-article.md --evidence run.json logs/
python3 scripts/check-article.py devto-article.md --repo-root .
```

Commit and push before publishing — the cover and the Medium images are fetched
by URL at render time.

## Two things this exists because of

**A fix that could not propagate.** `make-medium.py` had been copied into eight
projects across four variants. One variant hardcoded its own project path into the
image base URL, so a copy taken elsewhere pointed every `<img>` at another
project's URLs — all 404 — while the paste variant hid it completely because its
images are inlined. Five copies already had the fix. The one that got copied did
not. It is one script here.

**A body that would not paste.** Getting 15 KB of markdown into AWS Builder
Center's `contenteditable` defeated three obvious routes: cross-origin `fetch` is
blocked by CSP, `wl-copy`/`xclip` hang the shell holding the selection, and
hand-transcribed base64 through a JS bridge dropped 40 characters out of 3,192 —
which base64 fails on rather than degrades. What works is letting the browser copy
for itself: `serve-body.py` puts the text on localhost (`file://` is blocked by the
extension, `http://127.0.0.1` is not), and a real Ctrl+A/Ctrl+C/Ctrl+V transfers it
with no transcription at all.

**A wrong fact that survived proof-reading.** Archiving the EC2 instance-type data
as evidence for one article surfaced that two instance families had been described
with the wrong host CPU vendor throughout the piece. Prose review had not caught it;
producing the artifact did.

## Retargeting

Voice, section order, and the opener/closing formulas live in
`skills/publishing/references/house-style.md`. Swap that one file — nothing in
`SKILL.md` or `scripts/` depends on it.

## License

Apache-2.0
