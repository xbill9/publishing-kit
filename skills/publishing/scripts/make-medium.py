#!/usr/bin/env python3
"""Convert a dev.to-flavoured article into Medium-ready HTML.

Medium's importer **strips markdown tables entirely** and reflows monospace
blocks, so anything that depends on alignment has to become an image. This
script finds both, renders them to PNG at 2x, and emits HTML two ways:

    <slug>-hosted.html   USE THIS ONE, for paste and for import. <img src>
                         rewritten to absolute public URLs (--img-base), which
                         Medium fetches and re-hosts. Requires the images be
                         committed AND pushed first. Measured 2026-08-31 on a
                         real paste: 7 of 7 images survived and were re-hosted
                         under Medium's 0* prefix.

    <slug>-embed.html    NEVER PASTE THIS INTO MEDIUM. Every image is inlined as
                         a base64 data: URI, and Medium silently strips data:
                         URIs on paste -- 4 of 4 images lost, measured
                         2026-08-30, with no error, no placeholder and no
                         broken-image icon. Useful only where a genuinely
                         self-contained single file is wanted for something
                         other than Medium.

    THIS DOCSTRING SAID THE OPPOSITE until 2026-08-31, describing the embed
    variant as the one to paste. The code was already right -- it prints
    "USE THIS -> hosted" and "not this -> embed" -- so the contradiction lived
    only here, where someone reading the script would have found it first.

Usage:
    ./make-medium.py article.md [outdir] [--img-base URL] [--cover FILE]

outdir defaults to medium/ beside the article. The cover defaults to the local
file named by the front matter's cover_image.

Also writes <outdir>/img/*.png so the hosted variant has something to point at,
and copies the article's own local images there.
"""

from __future__ import annotations

import base64
import html
import mimetypes
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from urllib.parse import unquote

from PIL import Image, ImageDraw, ImageFont

from bodytext import fence_kinds

SCALE = 2  # render at 2x for crisp display on high-DPI screens

# Liberation Sans/Mono are metric-compatible with Arial/Courier, so rendered
# tables sit next to Medium's own type without looking like a screenshot from a
# different machine. DejaVu Sans is wide and utilitarian by comparison.
SANS = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
SANS_B = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
SANS_I = "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf"
SANS_BI = "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf"
MONO = "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"
MONO_B = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"

# Diagrams stay on DejaVu Sans Mono: it is the only face here with full
# box-drawing coverage, and the borders fall apart without it.
DIAGRAM_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"

FG = (26, 26, 26)
MUTED = (110, 110, 110)
RULE = (208, 208, 208)
HDR_BG = (245, 245, 245)
ALT_BG = (252, 252, 252)
BG = (255, 255, 255)


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size * SCALE)


def display_width(s: str) -> int:
    return sum(
        2 if unicodedata.east_asian_width(c) in ("W", "F")
        else 0 if unicodedata.combining(c)
        else 1
        for c in s
    )


# --------------------------------------------------------------------------
# inline markdown -> (text, bold, mono, ital) runs
# --------------------------------------------------------------------------

# Longest delimiter first: ***x*** before **x** before *x*, or the bold
# branch swallows a bold-italic and renders its leftover asterisks.
#
# An underscore opens or closes italic only at a word edge, as in CommonMark
# (and as dev.to renders it). MEASURED 2026-10-28: without the lookarounds a
# quantization name in a table cell, Q5_K_M, rendered as "Q5" + italic "K" + "M"
# with both underscores gone, while dev.to showed the same cell as Q5_K_M.
#
# MEASURED 2026-10-31: the rest of CommonMark's flanking rule was missing, so a
# table's `4 * 1024 * 1024` rendered as "4 " + italic " 1024 " + " 1024". An opener
# needs a non-space after it and a closer a non-space before it, and \w replaces
# the ASCII classes so `é_x_é` stays literal.
TOKEN = re.compile(
    r"(\*\*\*(?=\S).+?(?<=\S)\*\*\*"
    r"|\*\*(?=\S).+?(?<=\S)\*\*"
    r"|(?<!\w)__(?=\S).+?(?<=\S)__(?!\w)"
    r"|(?<!\*)\*(?![\s*])[^*\n]+?(?<![\s*])\*(?!\*)"
    r"|(?<![\w_])_(?![\s_])[^\n]+?(?<![\s_])_(?![\w_])"
    r"|`[^`]+`)"
)

# DejaVu has no emoji glyphs and NotoColorEmoji is a 109px-only bitmap font, so
# emoji inside a rendered table come out as tofu. Strip them; the surrounding
# words already carry the meaning.
#
# The Arrows block (U+2190-U+21FF) is deliberately NOT in this class. It was,
# and it silently ate the arrow out of every before/after cell -- "5 -> 0"
# rendered as "5 0", which reads as a measurement rather than as damage. The
# faces used here (Liberation Sans and Mono, both checked with
# `fc-list ':charset=2192'`) do have the glyph, so there was never a tofu
# problem to solve. Emoji-presentation arrows still go, because the variation
# selector and keycap below are matched in their own right.
EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF"
    "\U00002B00-\U00002BFF️⃣]+"
)


def strip_emoji(s: str) -> str:
    return re.sub(r"\s{2,}", " ", EMOJI.sub("", s)).strip()


def runs(cell: str):
    """Split a table cell into styled runs.

    Handles **bold**, *italic*, _italic_ and `code`. Italic matters because a
    cell quoting a source -- a release note, a manual -- is the common case in
    a comparison table, and an unhandled *...* renders its own asterisks
    rather than falling back to plain text.
    """
    out = []
    # split() with one group alternates: odd indexes are matched tokens. Text
    # that merely looks delimited, `* 1024 *`, sits at an even index and stays.
    for idx, part in enumerate(TOKEN.split(strip_emoji(cell))):
        if not part:
            continue
        if idx % 2 == 0:
            out.append((part, False, False, False))
        elif part.startswith("***"):
            out.append((part[3:-3], True, False, True))
        elif part.startswith(("**", "__")):
            out.append((part[2:-2], True, False, False))
        elif part.startswith("`"):
            out.append((part[1:-1], False, True, False))
        else:
            out.append((part[1:-1], False, False, True))
    # A cell that was ONLY emoji strips to nothing. Falling back to the raw cell
    # put the emoji straight back and drew it as tofu (MEASURED 2026-10-02: a
    # "Fits?" column of bare ❌/🟢 rendered as three empty boxes). Render it
    # empty and say so; the fix is a word beside the emoji in the source.
    if not out and cell.strip():
        print(f"   WARN  table cell {cell.strip()!r} is only emoji; rendered empty -- "
              "put a word beside it in the source", file=sys.stderr)
    return out or [("", False, False, False)]


# --------------------------------------------------------------------------
# table rendering
# --------------------------------------------------------------------------

def parse_table(block: list[str]) -> tuple[list[str], list[list[str]]]:
    rows, seen = [], 0
    for line in block:
        line = line.strip()
        if not line.startswith("|"):
            continue
        seen += 1
        # Only an unescaped pipe divides cells, in code spans too, as GFM says.
        cells = re.split(r"(?<!\\)\|", line[1:])
        if len(cells) > 1 and not cells[-1].strip():
            cells.pop()
        cells = [c.strip().replace("\\|", "|") for c in cells]
        if seen == 2 and all(re.fullmatch(r":?-+:?", c) for c in cells):
            continue  # the separator, which is one dash at the least
        rows.append(cells)
    return rows[0], rows[1:]


def table_alt(header: list[str], body: list[list[str]]) -> str:
    """Alt text for a table rendered to PNG, built from its own column names.

    A table that becomes an image has no text left for a screen reader, and
    "table" -- what this used to emit for every one of them -- describes
    nothing. Medium keeps alt text through import but drops it on paste, where
    it has to be set again in the editor (references/medium.md); either way it
    is the only accessible form these tables have. Falls back to the first
    column's labels when the header row is empty, which is how a transposed
    table is shaped.
    """
    # \u25cf/\u25d0/\u25cb are demoji()'s stand-ins for medals; it is a visual marker in the
    # rendered table and pure noise read aloud, so it does not belong in alt.
    clean = lambda c: re.sub(r"[`*\[\]\u25cf\u25d0\u25cb]", "", c).strip()
    cells = [clean(c) for c in header if clean(c)]
    if not cells:
        cells = [clean(r[0]) for r in body[:4] if r and clean(r[0])]
    label = ", ".join(cells)
    return f"Table: {label}"[:180] if label else "table"


# Medium shows a story image at most ~700 CSS px wide, and these PNGs are drawn at
# SCALE. A table wider than MAX_TABLE_W is shrunk to fit, so its type shrinks with
# it: MEASURED 2026-09-24, a five-row comparison table rendered 4,319 px wide, which
# at 700 px is type about 5 px tall. Cells wrap at word boundaries instead, so the
# table grows down rather than out and the type stays near body size.
MAX_TABLE_W = 1600


def render_table(header: list[str], body: list[list[str]], path: Path) -> None:
    fs = 15
    f_reg, f_bold = font(SANS, fs), font(SANS_B, fs)
    f_ital, f_bi = font(SANS_I, fs), font(SANS_BI, fs)
    f_mono, f_mono_b = font(MONO, fs - 1), font(MONO_B, fs - 1)
    pad_x, pad_y = 14 * SCALE, 10 * SCALE
    line_h = int((fs + 7) * SCALE)

    probe = Image.new("RGB", (1, 1))
    d = ImageDraw.Draw(probe)

    def pick(bold: bool, mono: bool, ital: bool = False):
        if mono:
            # no italic mono face is used: a code span reads as code already,
            # and the oblique makes a narrow column harder to scan
            return f_mono_b if bold else f_mono
        if ital:
            return f_bi if bold else f_ital
        return f_bold if bold else f_reg

    def run_w(text: str, bold: bool, mono: bool, ital: bool = False) -> int:
        return int(d.textlength(text, font=pick(bold, mono, ital)))

    def pieces(cell: str, hdr: bool):
        # words with their trailing space, each carrying its run's style;
        # header cells render bold, so they are measured bold
        out = []
        for text, b, m, i in runs(cell):
            for w in re.findall(r"\S+\s*|\s+", text):
                out.append((w, b or hdr, m, i))
        return out

    def natural(cell: str, hdr: bool) -> int:
        return sum(run_w(t, b, m, i) for t, b, m, i in pieces(cell, hdr))

    def longest_word(cell: str, hdr: bool) -> int:
        return max([run_w(t.rstrip(), b, m, i) for t, b, m, i in pieces(cell, hdr)] or [0])

    def wrap(cell: str, hdr: bool, width: int):
        lines, cur, cur_w = [], [], 0
        for t, b, m, i in pieces(cell, hdr):
            w = run_w(t, b, m, i)
            if cur and cur_w + run_w(t.rstrip(), b, m, i) > width:
                lines.append(cur)
                cur, cur_w = [], 0
                t = t.lstrip()
                w = run_w(t, b, m, i)
                if not t:
                    continue
            cur.append((t, b, m, i))
            cur_w += w
        if cur:
            lines.append(cur)
        return lines or [[]]

    ncols = len(header)
    grid = [header] + body
    cell = lambda r, i: r[i] if i < len(r) else ""
    nat = [max(natural(cell(r, i), ri == 0) for ri, r in enumerate(grid)) for i in range(ncols)]
    floor_w = [max(longest_word(cell(r, i), ri == 0) for ri, r in enumerate(grid)) for i in range(ncols)]
    budget = MAX_TABLE_W - 2 * pad_x * ncols
    text_w = list(nat)
    if sum(nat) > budget:
        # cap the widest columns at one common width, never below a column's longest word
        lo, hi = 0, max(nat)
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if sum(max(min(n, mid), f) for n, f in zip(nat, floor_w)) > budget:
                hi = mid
            else:
                lo = mid
        text_w = [max(min(n, lo), f) for n, f in zip(nat, floor_w)]
    widths = [w + 2 * pad_x for w in text_w]

    wrapped = [[wrap(cell(r, i), ri == 0, text_w[i]) for i in range(ncols)] for ri, r in enumerate(grid)]
    row_h = int((fs + 12) * SCALE)  # one-line row, as before wrapping existed
    heights = [row_h + (max(len(c) for c in row) - 1) * line_h for row in wrapped]
    W = sum(widths)
    H = sum(heights) + 2 * SCALE

    img = Image.new("RGB", (W, H), BG)
    dr = ImageDraw.Draw(img)

    y = 0
    for ri, row in enumerate(wrapped):
        is_hdr = ri == 0
        rh = heights[ri]
        if is_hdr:
            dr.rectangle([0, y, W, y + rh], fill=HDR_BG)
        elif ri % 2 == 0:
            dr.rectangle([0, y, W, y + rh], fill=ALT_BG)
        x = 0
        for ci in range(ncols):
            ly = y + pad_y - 1 * SCALE
            for line in row[ci]:
                cx = x + pad_x
                for text, bold, mono, ital in line:
                    fnt = pick(bold, mono, ital)
                    col = MUTED if (mono and not is_hdr and not bold) else FG
                    dr.text((cx, ly), text, font=fnt, fill=col)
                    cx += int(dr.textlength(text, font=fnt))
                ly += line_h
            x += widths[ci]
        dr.line([0, y, W, y], fill=RULE, width=SCALE)
        y += rh
    dr.line([0, y, W, y], fill=RULE, width=SCALE)
    # header underline, heavier
    dr.line([0, heights[0], W, heights[0]], fill=(150, 150, 150), width=SCALE)

    img.save(path)


# --------------------------------------------------------------------------
# monospace / diagram rendering
# --------------------------------------------------------------------------

def render_mono(lines: list[str], path: Path) -> None:
    fs = 13
    f = font(DIAGRAM_MONO, fs)
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    ch = probe.textlength("M", font=f)
    line_h = int(fs * 1.45 * SCALE)
    pad = 18 * SCALE

    cols = max(display_width(l) for l in lines)
    W = int(cols * ch) + 2 * pad
    H = line_h * len(lines) + 2 * pad

    img = Image.new("RGB", (W, H), (250, 250, 250))
    dr = ImageDraw.Draw(img)
    dr.rectangle([0, 0, W - 1, H - 1], outline=RULE, width=SCALE)
    for i, line in enumerate(lines):
        dr.text((pad, pad + i * line_h), line, font=f, fill=FG)
    img.save(path)


# --------------------------------------------------------------------------
# driver
# --------------------------------------------------------------------------

BOX = set("┌┐└┘├┤┬┴┼─│")


# Emoji have no glyph in Liberation Sans, so PIL renders them as tofu boxes. The
# dev.to source uses medal emoji to rank rows, and rendering those tables to PNG
# turned the whole Rank column into empty squares -- visible only by looking at
# the output, which is why step one of shipping an image is opening it.
#
# Substitute rather than switch fonts: NotoColorEmoji is a CBDT bitmap face that
# PIL will only draw at one fixed size with embedded_color, and mixing faces
# inside a table cell to get three glyphs is not worth it.
#
# A medal ALONE is a rank, so it becomes its ordinal. A medal BESIDE something is
# a "this one won" marker, so it becomes a bullet the face actually has, one per
# medal: filled, empty, half (Liberation draws the half circle small, so it
# goes to the rarest medal). MEASURED 2026-11-15: one bullet for all three drew
# a gold 0.9841 and two silver 0.9803 as the same mark, a three-way tie that the
# dev.to table does not show. Liberation Sans has all three glyphs.
_MEDALS = {"\U0001F947": "1", "\U0001F948": "2", "\U0001F949": "3"}
_MARKS = {"\U0001F947": "\u25cf", "\U0001F948": "\u25cb", "\U0001F949": "\u25d0"}


def demoji(cell: str) -> str:
    text = cell.strip()
    if text and all(ch in _MEDALS or ch.isspace() for ch in text):
        return " ".join(_MEDALS[ch] for ch in text if ch in _MEDALS)
    for medal, mark in _MARKS.items():
        text = text.replace(medal, mark)
    return text.strip()


# MEDIUM HAS EXACTLY TWO HEADING SIZES. `#` and `##` both render as the big one;
# `###` and smaller both render as the small one. A 21-section article written
# with `##` therefore renders as 21 TITLES, which looks unhinged and is invisible
# until you view it on Medium.
#
# So every section heading is demoted to `####`, and the document's `#` title is
# DROPPED: Medium never fills its Title field from pasted content anyway, and the
# orphaned h1 just leaves a stray empty block at the top.
#
# MEASURED 2026-10-31: any line starting with `#` used to count as a heading, so
# `#1 in the ranking` and `#gemma #ai` were deleted as titles, and only here: GFM
# needs a space after the hashes, so dev.to shows them as paragraphs. Now only a
# real ATX heading matches, and only a title-position H1 drops; a later H1 is a
# section like any other.
ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))??(?:[ \t]+#+)?[ \t]*$")


def demote_headings(lines: list[str]) -> list[str]:
    out, seen_body = [], False
    for line, kind in zip(lines, fence_kinds(lines)):
        m = None if kind else ATX.match(line)
        if m:
            if len(m.group(1)) == 1 and not seen_body:
                seen_body = True
                continue          # title is a separate field; drop it
            out.append("#### " + (m.group(2) or "").strip())
        else:
            out.append(line)
        seen_body = seen_body or bool(line.strip())
    return out


# --------------------------------------------------------------------------
# Medium's paste handler and code blocks
# --------------------------------------------------------------------------

# MEASURED 2026-09-08, pasting a 38-code-block article: the draft came back with
# 64 code blocks, 19 of them empty. Medium inserts an empty code block wherever
# two code blocks are adjacent, and splits one code block into several at any
# blank line -- adding an empty block at each split. Neither is visible in the
# HTML you hand it, and an empty code block is a grey gap in the published story.
#
# Both are worth fixing here rather than in the article, because both are
# artefacts of Medium's editor and neither reproduces on dev.to or Builder
# Center. In particular "command, then its output" -- two adjacent fenced blocks
# -- is the house style's dominant shape, so this fires on almost every article.

# A code block as pandoc emits it, highlighted (wrapped in div.sourceCode) or not.
_PRE_PAIR = re.compile(
    r"(?P<open>(?:<div[^>]*>)?<pre[^>]*><code[^>]*>)"
    r"(?P<a>.*?)</code></pre>(?P<adiv></div>)?\s*"
    r"(?:<div[^>]*>)?<pre[^>]*><code[^>]*>"
    r"(?P<b>.*?)</code></pre>(?P<bdiv></div>)?",
    re.S,
)

def merge_adjacent_code(h: str) -> str:
    """Join code blocks with nothing between them into one block.

    Medium would otherwise put an empty code block in the gap. Merging is the
    honest rendering as well: on Medium a command block and its output block
    are two identical grey boxes with no language label between them, so one
    box reading like a terminal transcript loses nothing.
    """
    while True:
        m = _PRE_PAIR.search(h)
        if not m:
            return h
        merged = (m.group("open") + m.group("a") + "\n" + m.group("b")
                  + "</code></pre>" + (m.group("adiv") or ""))
        h = h[:m.start()] + merged + h[m.end():]


def protect_blank_lines(lines: list[str]) -> list[str]:
    """Stop Medium splitting one code block at its blank lines.

    A blank line inside a fence is a paragraph break to Medium's paste handler,
    which ends the code block and starts another with an empty one in between.
    A line holding a single space is not, and is invisible in a monospace block.

    This runs on the markdown, not on pandoc's HTML: a blank line inside a
    highlighted block comes out of pandoc as a `<span>` carrying a line anchor,
    so there is no blank line left in the HTML to find. An earlier version of
    this looked for one and silently matched nothing.
    """
    return [" " if (kind == "body" and not line.strip()) else line
            for line, kind in zip(lines, fence_kinds(lines))]


# pandoc 3.8 deprecated --no-highlight; older ones do not have the replacement.
NO_HIGHLIGHT = ("--syntax-highlighting=none" if "--syntax-highlighting" in subprocess.run(
    ["pandoc", "--help"], capture_output=True, text=True).stdout else "--no-highlight")


def convert(src: Path, outdir: Path, img_base: str = "", cover: Path | None = None) -> Path:
    text = src.read_text()

    # strip YAML front matter, keep title/description
    title, desc = src.stem, ""
    if text.startswith("---"):
        end = text.index("\n---", 3)
        fm, text = text[3:end], text[end + 4:]
        for line in fm.splitlines():
            if line.startswith("title:"):
                title = line.split(":", 1)[1].strip().strip('"')
            elif line.startswith("description:"):
                desc = line.split(":", 1)[1].strip().strip('"')

    slug = re.sub(r"[^a-z0-9]+", "-", src.stem.lower()).strip("-")
    imgdir = outdir / "img"
    imgdir.mkdir(parents=True, exist_ok=True)

    lines = protect_blank_lines(demote_headings(text.split("\n")))
    kinds = fence_kinds(lines)
    out: list[str] = []
    n_tab = n_dia = 0
    i = 0
    while i < len(lines):
        line = lines[i]

        # fenced block?
        if kinds[i] == "open":
            j = i + 1
            while j < len(lines) and kinds[j] == "body":
                j += 1
            block = lines[i + 1:j]
            if block and any(any(c in BOX for c in l) for l in block):
                n_dia += 1
                name = f"{slug}-diagram-{n_dia}.png"
                render_mono(block, imgdir / name)
                out += ["", f"![diagram](img/{name})", ""]
            else:
                out += lines[i:j + 1]
            i = j + 1
            continue

        # markdown table?
        if line.strip().startswith("|") and i + 1 < len(lines) and re.match(
            r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]
        ):
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            hdr, body = parse_table(lines[i:j])
            hdr = [demoji(c) for c in hdr]
            body = [[demoji(c) for c in row] for row in body]
            n_tab += 1
            name = f"{slug}-table-{n_tab}.png"
            render_table(hdr, body, imgdir / name)
            out += ["", f"![{table_alt(hdr, body)}](img/{name})", ""]
            i = j
            continue

        out.append(line)
        i += 1

    md = "\n".join(out)
    # dev.to's liquid embed tag ({% embed <url> %}) means nothing outside dev.to;
    # pandoc passes it through as literal text around a link. Keep the URL as a
    # paragraph of its own, which is what Medium and Substack turn into a link.
    md = re.sub(r"^\{%[ \t]*embed[ \t]+(\S+)[ \t]*%\}[ \t]*$", r"\1", md, flags=re.M)
    tmp = outdir / f"{slug}.tmp.md"
    tmp.write_text(md)

    base = outdir / f"{slug}.tmp.html"
    subprocess.run(
        # --no-highlight: MEASURED 2026-09-08. Medium appends an empty code
        # block after every code block pandoc has syntax-highlighted, and after
        # none of the plain ones -- 18 of 24 blocks in one article, each a 66px
        # grey box in the rendered story, confirmed on the draft's own /p/<id>
        # view rather than assumed. The per-line <span> markup is what triggers
        # it, and Medium throws that markup away regardless: its editor re-runs
        # its own language auto-detection on paste. So the highlighting buys
        # nothing here and costs a gap after most blocks.
        ["pandoc", "-f", "gfm", "-t", "html5", "--standalone", NO_HIGHLIGHT,
         "--metadata", f"title={title}", "-o", str(base), str(tmp)],
        check=True,
    )
    tmp.unlink()

    h = base.read_text()
    base.unlink()

    # Medium inserts an empty code block between two adjacent ones
    h = merge_adjacent_code(h)

    # MEDIUM MAKES THE FIRST IMAGE IN THE BODY THE STORY COVER. Without this the
    # cover becomes whatever table happened to render first -- a screenshot of a
    # price table -- while the actual cover art, which only ever lived in dev.to
    # front matter, never reaches Medium at all. Nothing warns you.
    #
    # House layout: title, then the one-paragraph summary, then the cover. The
    # summary carries no image, so the cover is still the first image and still
    # becomes the story's cover art. An article that opens with anything but a
    # paragraph gets the cover at the top instead.
    if cover and cover.exists():
        dst = outdir / "img" / cover.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if cover.resolve() != dst.resolve():
            dst.write_bytes(cover.read_bytes())
        fig = f'<figure><img src="img/{cover.name}" alt="{html.escape(title)}" /></figure>'
        h = re.sub(r'<header id="title-block-header".*?</header>\s*', "", h, flags=re.S)
        m = re.search(r"<body>\s*<p>.*?</p>", h, flags=re.S)
        if m:
            h = h[:m.end()] + "\n" + fig + h[m.end():]
        else:
            h = h.replace("<body>", f"<body>\n{fig}", 1)

    # pandoc repeats the title in a header block; Medium supplies its own.
    #
    # MEASURED 2026-09-08: hiding it is not enough. This used to add hidden to
    # the header and leave the <h1> in place, on the assumption that Medium
    # honours the attribute. It does not -- the paste handler reads the markup,
    # not the rendering, so the h1 arrived as a body heading and the story
    # carried its own title twice, once as the real title and once as a heading
    # under the cover. Removing it by hand afterwards costs a real click and 73
    # backspaces, because Medium discards DOM edits. Strip the block instead.
    h = re.sub(r'<header id="title-block-header".*?</header>\s*', "", h, flags=re.S)
    if desc:
        h = h.replace("</title>",
                      f'</title>\n  <meta name="description" content="{html.escape(desc)}" />')
    # Preview styling only — Medium restyles everything on paste. This just
    # stops the local preview looking like a 1998 pandoc default.
    h = h.replace("</head>", """  <style>
    body{font-family:-apple-system,'Segoe UI',Roboto,'Liberation Sans',Arial,sans-serif;
         font-size:18px;line-height:1.58;max-width:42em;color:#242424;}
    h1,h2,h3,h4{font-weight:700;line-height:1.25;margin-top:1.8em;}
    h4{font-size:1.25em;}
    img{max-width:100%;height:auto;display:block;margin:1.6em 0;}
    pre{background:#f7f7f7;border:1px solid #e6e6e6;border-radius:4px;
        padding:12px 14px;overflow-x:auto;font-size:14px;line-height:1.45;}
    code{font-family:'Liberation Mono',Menlo,Consolas,monospace;}
    :not(pre)>code{background:#f2f2f2;padding:1px 5px;border-radius:3px;font-size:.9em;}
    blockquote{border-left:3px solid #ddd;margin-left:0;padding-left:1em;color:#555;}
    hr{border:0;border-top:1px solid #e6e6e6;margin:2.4em 0;}
  </style>
</head>""")

    # The article's own local images join the rendered ones in <outdir>/img, so
    # both variants resolve them the same way. MEASURED 2026-10-31: only the embed
    # variant handled them, and `![shot](screenshot.png)` left -hosted.html, the
    # one marked USE THIS, with a relative src no destination can fetch.
    def localize(m: re.Match) -> str:
        ref = unquote(m.group(1))
        if ref.startswith(("http://", "https://", "data:")):
            return m.group(0)
        cand = src.parent / ref
        if not cand.exists():
            cand = outdir / ref
        if not cand.exists():
            print(f"   ! missing image, left as-is: {ref}", file=sys.stderr)
            return m.group(0)
        dst = imgdir / cand.name
        if cand.resolve() != dst.resolve():
            if dst.exists() and dst.read_bytes() != cand.read_bytes():
                sys.exit(f"two different images named {cand.name}: rename one")
            dst.write_bytes(cand.read_bytes())
        return f'src="img/{cand.name}"'

    h = re.sub(r'src="([^"]+)"', localize, h)

    # 1. self-contained: every local image inlined as a data: URI.
    def inline(m: re.Match) -> str:
        ref = m.group(1)
        if ref.startswith(("http://", "https://", "data:")):
            return m.group(0)
        cand = outdir / ref
        if not cand.exists():
            return m.group(0)
        mime = mimetypes.guess_type(cand.name)[0] or "image/jpeg"
        b64 = base64.b64encode(cand.read_bytes()).decode()
        return f'src="data:{mime};base64,{b64}"'

    embed = re.sub(r'src="([^"]+)"', inline, h)
    p_embed = outdir / f"{slug}-embed.html"
    p_embed.write_text(embed)

    # 2. hosted: absolute URLs for import-by-URL flows
    p_hosted = outdir / f"{slug}-hosted.html"
    p_hosted.write_text(h.replace('src="img/', f'src="{img_base}'))

    print(f"{src.name}: {n_tab} tables, {n_dia} diagrams")
    # The guidance printed here USED to say "paste the embed variant", and that
    # is wrong: Medium silently strips data: URI images on paste, so the embed
    # variant loses every image with no error and no placeholder.
    print(f"   USE THIS   -> {p_hosted}  (paste or import; needs medium/img committed AND pushed)")
    print(f"   not this   -> {p_embed}   ({p_embed.stat().st_size // 1024} KB; "
          f"data: URIs, Medium drops them all on paste)")
    print("   Medium never fills its Title field from pasted content -- set the title separately.")
    return p_embed


# The hosted variant's <img> URLs are DERIVED, never hardcoded, and this is the
# single most repeated mistake in this toolchain. A per-project copy of this
# script used to bake in its own project's path; a copy taken to a new project
# kept the old one, so every <img> in the hosted HTML pointed at another
# project's URLs -- all 404. The embed variant hides it completely, because its
# images are inlined, so the bug ships silently.
#
# Now that this script is CENTRAL rather than copied per project, deriving from
# the script's own location would be wrong too (it would resolve to "scripts").
# The only correct source is the ARTICLE's own directory.
#
# Override with --img-base=<url> whenever the images will not be served from
# <repo>/<article-dir>/medium/img/.
# DERIVED, never hardcoded. This constant used to be another project's repository,
# so every <img> in an article outside that project pointed at URLs that 404 --
# and the embed variant hid it completely, because its images are inlined. It is
# the most repeated bug in this toolchain, and it survived being written up in
# SKILL.md twice, because writing a hazard down does not remove it.
#
# The repository, branch and path are all knowable from the article's own
# location, so ask git rather than remember.
def default_img_base(src: Path, outdir: Path) -> str:
    # The images are written to <outdir>/img, so that is the path the URLs
    # must name. MEASURED 2026-09-24: an outdir other than ./medium still got
    # .../medium/img/ URLs, which 404 every image once pushed.
    d = src.resolve().parent
    try:
        def g(*args):
            return subprocess.run(["git", "-C", str(d), *args],
                                  capture_output=True, text=True).stdout.strip()
        root, url = g("rev-parse", "--show-toplevel"), g("remote", "get-url", "origin")
        branch = g("symbolic-ref", "--short", "HEAD") or "main"
        if not root or not url:
            raise RuntimeError("not a git checkout with an origin remote")
        slug = re.sub(r"^git@github\.com:|^https://github\.com/", "", url)
        slug = re.sub(r"\.git$", "", slug)
        rel = (outdir.resolve() / "img").relative_to(Path(root))
        return f"https://raw.githubusercontent.com/{slug}/{branch}/{rel}/"
    except Exception as e:
        sys.exit(f"cannot derive --img-base from git ({e}). Pass --img-base "
                 f"explicitly: a wrong base 404s every image in the hosted "
                 f"variant, and the embed variant hides it.")


def default_cover(src: Path) -> Path | None:
    """The cover the article declares; the old guess only if it declares none.

    MEASURED 2026-10-31: the first *cover*.jpg alphabetically was the superseded
    cover.77acc7c4.jpg in this kit's own article, while its front matter named
    cover.ae4d639e.jpg. Filename order knows nothing about which one is current.
    """
    m = re.search(r"^cover_image:\s*(\S+)", src.read_text(), re.M)
    if m:
        named = src.parent / m.group(1).rstrip("/").rsplit("/", 1)[-1]
        if named.exists():
            return named
    return next((c for c in sorted(src.parent.glob("*cover*.jpg"))
                 + sorted(src.parent.glob("*cover*.png"))
                 if "builder" not in c.name), None)


if __name__ == "__main__":
    if {"-h", "--help"} & set(sys.argv[1:]):
        sys.exit(print(__doc__))
    # Accept both `--flag=value` and `--flag value`. Only the first was parsed, so
    # MEASURED 2026-09-18 `--cover devto-cover.jpg` read the cover as the string
    # "--cover", found no such file, and emitted a story with NO cover -- the first
    # table became Medium's cover art -- while the path fell through as a stray
    # positional argument. No error either way.
    argv, args, flags = sys.argv[1:], [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and "=" in a:
            k, v = a.split("=", 1)
            flags[k] = v
        elif a.startswith("--"):
            if i + 1 >= len(argv) or argv[i + 1].startswith("--"):
                sys.exit(f"{a} needs a value")
            flags[a] = argv[i + 1]
            i += 1
        else:
            args.append(a)
        i += 1
    if len(args) > 2:
        sys.exit(f"unexpected arguments: {args[2:]}")
    if not args:
        sys.exit(__doc__)
    src = Path(args[0])
    outdir = Path(args[1]) if len(args) > 1 else src.resolve().parent / "medium"
    img_base = flags.get("--img-base") or default_img_base(src, outdir)
    if not img_base.endswith("/"):
        img_base += "/"  # a base without its slash glued "img" onto every filename (imgdevto-...png, 404), 2026-11-11
    cov = flags.get("--cover")
    if cov and not Path(cov).exists():
        sys.exit(f"--cover {cov}: no such file")
    cover = Path(cov) if cov else default_cover(src)
    convert(src, outdir, img_base, cover)
