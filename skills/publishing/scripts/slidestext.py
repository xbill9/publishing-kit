"""Turn a Google Slides presentation read into markdown that check-prose can lint.

    check-prose.py deck.json        # a saved presentations.get / read_presentation result

A deck is prose too, and its habits differ from an article's: a period after
every headline, a question answered by a one-word fragment ("Does it still work
after a prompt change?  Evals."), and two-sentence aphorisms ("A demo answers
once. Production answers every time."). MEASURED 2026-12-04: a 21-slide talk
deck read as machine-written to its author, and check-prose passed its text
with 0 fail, because nothing put the slide text in front of it and no rule
looked for slide habits.

The read must include text runs and their style; a field mask that is enough:

    slides(objectId,pageElements(objectId,shape(placeholder,
      text.textElements.textRun(content,style(fontSize,fontFamily)))))

Each slide becomes a `<!-- slide N -->` marker, its headline as a `####`
heading, code as a fenced block (so it is never linted), and every other
paragraph on its own line with a blank line after it, so one slide line is one
paragraph to the rules.

The headline is the text set at 24 pt or more; the lines of one headline box
are joined ("Agents to" + "Production"). Code is a box set in a monospace
family, or, when the box inherits its font from a placeholder and the read
carries no family, a box where most lines look like code. Both are heuristics
about one template family (the GDE 2026 deck); a deck that sets headlines
under 24 pt gets its headline linted as body text, which still runs every rule
except the headline one.
"""

import json
import re

HEADLINE_PT = 24
MONO = re.compile(r"mono|courier|consol|menlo|code", re.I)
CODE_LINE = re.compile(
    r"^\s{2,}\S"                                  # indented
    r"|[=({\[,\\]\s*$|^\s*[)}\]]"                 # open or close a call, a continued line
    r"|^\s*#\s"                                   # a shell or python comment
    r"|^\s*(gcloud|git|cd|make|docker|python3?|pip3?|curl|npm|npx|uv|kubectl|export)\b"
    r"|^\s*(def|class|import|from|return|async|await)\b")


def _paragraphs(shape):
    """[(text, max font size or None, font family or None)] per paragraph of a shape."""
    out, cur, size, fam = [], "", None, None
    for el in (shape.get("text") or {}).get("textElements", []):
        run = el.get("textRun")
        if not run:
            continue
        style = run.get("style") or {}
        pt = (style.get("fontSize") or {}).get("magnitude")
        if pt is not None:
            size = max(size or 0, pt)
        fam = fam or style.get("fontFamily")
        parts = run.get("content", "").split("\n")
        for i, part in enumerate(parts):
            cur += part
            if i < len(parts) - 1:
                out.append((cur, size, fam))
                cur, size, fam = "", None, None
    if cur.strip():
        out.append((cur, size, fam))
    return out


def _is_code(paras):
    if any(f and MONO.search(f) for _, _, f in paras):
        return True
    if any(f for _, _, f in paras):
        return False
    lines = [t for t, _, _ in paras if t.strip()]
    return len(lines) >= 3 and sum(bool(CODE_LINE.search(t)) for t in lines) * 2 >= len(lines)


def to_markdown(presentation):
    """(markdown, [first line number of slide 1, slide 2, ...])."""
    if "content" in presentation and "slides" not in presentation:
        presentation = presentation["content"]
    lines, starts = [], []
    for n, slide in enumerate(presentation.get("slides", []), 1):
        starts.append(len(lines) + 1)
        lines += [f"<!-- slide {n} -->", ""]
        heads, body = [], []
        for el in slide.get("pageElements", []):
            paras = _paragraphs(el.get("shape") or {})
            if not any(t.strip() for t, _, _ in paras):
                continue
            if _is_code(paras):
                body += ["```", *[t for t, _, _ in paras], "```", ""]
                continue
            big = [t.strip() for t, s, _ in paras if s and s >= HEADLINE_PT and t.strip()]
            if big:
                heads.append(" ".join(big))
            for t, s, _ in paras:
                if t.strip() and not (s and s >= HEADLINE_PT):
                    body += [t.strip(), ""]
        lines += [f"#### {h}" for h in heads] + ([""] if heads else []) + body
    return "\n".join(lines) + "\n", starts


def is_presentation(text):
    try:
        d = json.loads(text)
    except ValueError:
        return False
    return isinstance(d, dict) and ("slides" in d or "slides" in (d.get("content") or {}))
