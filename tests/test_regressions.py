#!/usr/bin/env python3
"""Regressions the dogfood article cannot catch, because it never trips them.

The article exercises the happy path. Each test here is one input that shipped
wrong or was found wrong, with the failing input kept as the control. Stdlib only,
no network, no writes outside a temporary directory.

    python3 -m unittest discover -s tests -v
"""

import contextlib
import importlib.util
import io
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "publishing" / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


import bodytext  # noqa: E402

facts, medium, builder, prose, links, devto = map(load, (
    "check-facts", "make-medium", "make-builder", "check-prose", "check-links",
    "publish-devto"))


def run(script, *args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPTS / f"{script}.py"), *map(str, args)],
                          cwd=cwd, capture_output=True, text=True)


class Fences(unittest.TestCase):
    def kinds(self, *lines):
        return bodytext.fence_kinds(list(lines))

    def test_tilde(self):
        self.assertEqual(self.kinds("~~~", "x", "~~~", "y"), ["open", "body", "close", ""])

    def test_longer_fence_holds_a_shorter_one(self):
        self.assertEqual(self.kinds("````", "```", "x", "```", "````"),
                         ["open", "body", "body", "body", "close"])

    def test_other_marker_does_not_close(self):
        self.assertEqual(self.kinds("```", "~~~", "```"), ["open", "body", "close"])

    def test_unclosed_runs_to_the_end(self):
        self.assertEqual(self.kinds("```", "x"), ["open", "body"])

    def test_inline_triple_backticks_are_not_a_fence(self):
        self.assertEqual(self.kinds("```x```", "y"), ["", ""])


class Unwrap(unittest.TestCase):
    def same(self, text):
        self.assertEqual(bodytext.unwrap(text), text)

    def test_control_a_wrapped_paragraph_does_join(self):
        self.assertEqual(bodytext.unwrap("a\nb"), "a b")

    def test_tilde_fence(self):
        self.same("~~~\nline1\nline2\n~~~")

    def test_nested_fence(self):
        self.same("````\n```\nline1\nline2\n```\n````")

    def test_reference_definitions(self):
        self.same("[a]: http://x\n[b]: http://y")

    def test_paren_list(self):
        self.same("1) one\n2) two")

    def test_nested_quote(self):
        self.same("> > a\n> > b")

    def test_hard_break(self):
        self.assertEqual(bodytext.unwrap("a  \nb\nc"), "a  \nb c")

    def test_hard_wrapped_ignores_a_tilde_block(self):
        self.assertEqual(bodytext.hard_wrapped("~~~\na\nb\n~~~\n"), [])

    def test_hard_wrapped_control(self):
        self.assertEqual(len(bodytext.hard_wrapped("a\nb\n")), 1)


class Facts(unittest.TestCase):
    def traced(self, claim, evidence):
        return facts.key(facts.numbers(claim)) in facts.key(facts.numbers(evidence))

    def test_numbers_do_not_run_together(self):
        self.assertFalse(self.traced("123.4 ms", "latency 12 then 3.4 ms"))
        self.assertFalse(self.traced("47 of 62", "rows 147 and 629"))
        self.assertFalse(self.traced("4.35 s", "4.355"))

    def test_control_real_matches_still_trace(self):
        self.assertTrue(self.traced("15,360 MiB", "memory 15360"))
        self.assertTrue(self.traced("47 of 62", "47 / 62 paragraphs"))
        self.assertTrue(self.traced("v0.26.0", "version 0.26.0"))

    def test_binary_evidence_is_not_read(self):
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            (d / "a.bin").write_bytes(b"\xff\xfe 123.4 \x00")
            (d / "b.txt").write_text("ok 1")
            self.assertEqual([f.name for f, *_ in facts.load_evidence([d])], ["b.txt"])

    def test_scientific_notation_is_one_number(self):
        # Each spelling of the paper's p-value is the same number as the JSON float.
        for s in ("4.2e-9", "4.2e-09", "4.2 × 10⁻⁹", "4.2×10^-9", "4.2 times ten to the minus nine"):
            self.assertEqual(facts.numbers(f"p = {s}."), ["4.2e-9"], s)
        self.assertTrue(self.traced("4.2 × 10⁻⁹", json.dumps({"p": 4.2e-09})))

    def test_control_dimensions_are_not_scientific(self):
        self.assertEqual(facts.numbers("1920x1080 and 1920×1080"), ["1920", "1080", "1920", "1080"])
        self.assertEqual(facts.numbers("sha 1e10ab"), ["1", "10"])


# Records in the shape research-kit's math-sandbox writes, taken from its Gemma 4
# LoopBreaker run: the paper's Fisher p does not reproduce, and in the Wilson
# record only the upper bound is wrong (39.5 and 31.5 round correctly).
AUDIT = {"equations": [
    {"id": "E8_fisher_trap25", "paper_value": 4.2e-09, "computed": 7.178606491749204e-09,
     "verdict": "MISMATCH"},
    {"id": "E6_rate_T1_row3", "paper_value": {"rate_pct": 39.5, "ci": [31.5, 48.1]},
     "computed": {"rate_pct": 39.535, "wilson_ci": [31.518, 48.157]}, "verdict": "MISMATCH"},
    {"id": "E3_dilution_bits", "paper_value": 4.51, "computed": {"a": 3.585, "b": 4.0589},
     "verdict": "NOT CHECKABLE"},
    {"id": "E5", "paper_value": 24.0, "computed": 24.031, "verdict": "VERIFIED"},
]}


class AuditVerdicts(unittest.TestCase):
    def check(self, article, ledger=None):
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            (d / "a.md").write_text(article)
            (d / "ev").mkdir()
            (d / "ev" / "audit.json").write_text(json.dumps(AUDIT))
            (d / "ev" / "paper.md").write_text("p = 4.2e-9; 39.5% [31.5, 48.1]; 4.51 bits; 24.0%")
            if ledger:
                (d / "CLAIMS.md").write_text(ledger)
            return run("check-facts", d / "a.md", "--evidence", d / "ev")

    def test_disputed_paper_number_fails_though_it_is_in_the_evidence(self):
        for claim in ("Fisher p = 4.2 × 10⁻⁹.", "upper bound 48.1%.", "recovering 4.51 bits"):
            r = self.check(claim + "\n")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("DISPUTED", r.stdout)

    def test_control_verified_and_correctly_rounded_numbers_trace(self):
        r = self.check("It resolves 39.5% of tasks, CI from 31.5% up; end to end 24.0%.\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("DISPUTED", r.stdout)

    def test_ledger_caveat_acknowledges(self):
        art = "The paper prints Fisher p = 4.2e-9; it recomputes to 7.18e-9.\n"
        r = self.check(art, "## DISPUTED\n\n| 4.2e-9 | paper's value, recomputed beside it |\n")
        self.assertIn("NOTED", r.stdout)
        self.assertNotIn("DISPUTED scientific 4.2e-9", r.stdout)
        # Control: the same ledger row under another heading acknowledges nothing.
        r = self.check(art, "## Notes\n\n| 4.2e-9 | paper's value |\n")
        self.assertIn("DISPUTED", r.stdout)


# Records from research-kit's audits of this kit's walk-through (2026-11-16), each of
# which disputed a claim it says nothing about: a small integer in the record equal
# to one number in the claim.
COLLIDERS = {"equations": [
    {"id": "C27a_exit_code", "statement": "check-facts it exits 1.", "paper_value": 1,
     "computed": None, "verdict": "NOT CHECKABLE"},
    {"id": "C18b_covers_no_numbers", "statement": "both covers carry no numbers",
     "paper_value": {"numbers_on_covers": 0}, "computed": None, "verdict": "NOT CHECKABLE"},
    {"id": "C20_each_of_11", "statement": "each of the 11 links was matched",
     "paper_value": {"matched": 11, "n": 11}, "computed": {"matched": 10, "n": 11}, "verdict": "MISMATCH"},
    {"id": "M1_95_columns", "statement": "the repo copy stays readable at 95 columns",
     "paper_value": 95, "computed": None, "verdict": "NOT CHECKABLE"},
    {"id": "M5_source_shape", "statement": "4 <pre> blocks, lines 2/2/1/4",
     "paper_value": {"pre_lines": [2, 2, 1, 4]}, "computed": {"pre_lines": [2, 2, 5]}, "verdict": "MISMATCH"},
    # The real disputes in the same audits, which must still fail.
    {"id": "E3_medium_0_of_4", "statement": "0 of 4 survived; from real URLs, 4 of 4",
     "paper_value": {"data_uri": [0, 4], "hosted": [4, 4]}, "computed": None, "verdict": "NOT CHECKABLE"},
    {"id": "D3_card_width", "statement": "320px is the size a dev.to cover is seen at",
     "paper_value": 320, "computed": None, "verdict": "NOT CHECKABLE"},
]}


class AuditCollisions(unittest.TestCase):
    def check(self, article, name="a.md"):
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            (d / name).write_text(article)
            (d / "ev").mkdir()
            (d / "ev" / "audit.json").write_text(json.dumps(COLLIDERS))
            (d / "ev" / "notes.txt").write_text("1000/420 = 2.381:1; 95px a side; 10 of 11; 1px border; 0 of 4")
            return run("check-facts", d / name, "--evidence", d / "ev")

    def test_a_shared_small_number_is_not_a_dispute(self):
        for claim in ("The proxy crops at 2.381:1.", "It loses 95px a side.",
                      "10 of 11 links matched.", "A 1px border."):
            r = self.check(claim + "\n")
            self.assertNotIn("DISPUTED", r.stdout, claim)
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_control_the_records_own_claims_still_fail(self):
        for claim in ("0 of 4 survived.", "and 4 of 4 from real URLs.", "a 320px card."):
            r = self.check(claim + "\n")
            self.assertIn("DISPUTED", r.stdout, claim)
            self.assertEqual(r.returncode, 1, r.stdout)

    def test_stylesheet_lengths_are_not_claims(self):
        page = "<html><style>td{border:1px solid;padding:6px 4px}</style><p>a 320px card</p></html>"
        r = self.check(page, "index.html")
        self.assertNotIn("1px", r.stdout)
        self.assertIn("DISPUTED", r.stdout)  # control: the visible claim is still read


class Medium(unittest.TestCase):
    def cells(self, cell):
        return [(t, b, i) for t, b, _, i in medium.runs(cell)]

    def plain(self, cell):
        self.assertEqual("".join(t for t, *_ in medium.runs(cell)), cell)
        self.assertFalse(any(b or m or i for _, b, m, i in medium.runs(cell)))

    def test_literal_delimiters(self):
        for c in ("4 * 1024 * 1024", "a _ b _ c", "Q5_K_M", "é_x_é", "* 1024 *"):
            self.plain(c)

    def test_control_real_emphasis(self):
        self.assertEqual(self.cells("*x*"), [("x", False, True)])
        self.assertEqual(self.cells("_x_"), [("x", False, True)])
        self.assertEqual(self.cells("__init__"), [("init", True, False)])
        self.assertEqual(self.cells("**x**"), [("x", True, False)])

    def test_escaped_pipe(self):
        hdr, body = medium.parse_table(["| a | b |", "| - | - |", r"| x \| y | 2 |"])
        self.assertEqual(hdr, ["a", "b"])
        self.assertEqual(body, [["x | y", "2"]])

    def test_data_row_of_dashes_survives(self):
        _, body = medium.parse_table(["| a |", "|---|", "| - |"])
        self.assertEqual(body, [["-"]])

    def test_headings(self):
        keep = ["#1 in the ranking", "#gemma #ai", "##nospace"]
        self.assertEqual(medium.demote_headings(keep), keep)
        self.assertEqual(medium.demote_headings(["~~~", "# c", "~~~"]), ["~~~", "# c", "~~~"])
        self.assertEqual(medium.demote_headings(["# T", "## S", "p", "# Later"]),
                         ["#### S", "p", "#### Later"])

    def test_hosted_has_no_relative_images(self):
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            from PIL import Image
            Image.new("RGB", (4, 4)).save(d / "shot.png")
            (d / "a.md").write_text("---\ntitle: T\n---\n\nHi\n\n![s](shot.png)\n")
            with contextlib.redirect_stdout(io.StringIO()):
                medium.convert(d / "a.md", d / "medium", "https://x.invalid/")
            html = (d / "medium" / "a-hosted.html").read_text()
            self.assertIn('src="https://x.invalid/shot.png"', html)
            self.assertTrue((d / "medium" / "img" / "shot.png").exists())

    def test_cover_comes_from_front_matter(self):
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            (d / "cover.aaaa.jpg").write_bytes(b"old")
            (d / "cover.zzzz.jpg").write_bytes(b"new")
            (d / "a.md").write_text("---\ncover_image: https://x/cover.zzzz.jpg\n---\n")
            self.assertEqual(medium.default_cover(d / "a.md").name, "cover.zzzz.jpg")

    def test_help(self):
        self.assertEqual(run("make-medium", "--help").returncode, 0)
        self.assertEqual(run("make-medium", "-h").returncode, 0)


class Freshness(unittest.TestCase):
    """check-article, against a real git repo, with the two holes as controls."""

    ARTICLE = ("---\ntitle: T\npublished: false\ndescription: D\ntags: a\n"
               "cover_image: https://x.invalid/{cover}\n---\n\nHello there.\n\n"
               "| a | b |\n| --- | --- |\n| 1 | {cell} |\n")

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = d = pathlib.Path(self.t.name)
        from PIL import Image
        Image.new("RGB", (1376, 578), "white").save(d / "cover.aaaa.jpg")
        Image.new("RGB", (1376, 578), "red").save(d / "cover.zzzz.jpg")
        (d / "a.md").write_text(self.ARTICLE.format(cover="cover.zzzz.jpg", cell="100 ms"))
        self.git("init", "-q")
        self.build()

    def git(self, *a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                       cwd=self.d, check=True, capture_output=True)

    def build(self, *extra):
        subprocess.run([sys.executable, str(SCRIPTS / "make-medium.py"), "a.md", "medium",
                        "--img-base=https://x.invalid/medium/img/", *extra],
                       cwd=self.d, check=True, capture_output=True)
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")

    def check(self):
        return run("check-article", self.d / "a.md").stdout

    def test_control_fresh_passes(self):
        self.assertIn("matches a fresh build", self.check())

    def test_changed_table_cell_is_stale(self):
        (self.d / "a.md").write_text(self.ARTICLE.format(cover="cover.zzzz.jpg", cell="999 ms"))
        self.assertIn("draws different image", self.check())

    def test_wrong_cover_is_stale(self):
        self.build("--cover=cover.aaaa.jpg")
        self.assertIn("is stale", self.check())

    def test_count_check(self):
        for phrase, flagged in (("one of the scripts", False), ("44 against the scripts", False),
                                ("99 small scripts", True)):
            stale = re.compile(r"\b(99|44|one)\s+"
                               r"(?:(?!(?:of|or|to|against|in|on|for|from|by|with)\b)\w+\s+){0,2}"
                               r"scripts\b")
            self.assertEqual(bool(stale.search(phrase)), flagged, phrase)
        self.assertIn("(?!(?:of|or|to|against", (SCRIPTS / "check-article.py").read_text())

    def test_relative_image_fails(self):
        h = self.d / "medium" / "a-hosted.html"
        h.write_text(h.read_text().replace("</body>", '<img src="s.png" /></body>'))
        self.assertIn("relative image", self.check())


class Builder(unittest.TestCase):
    def test_wrapped_disclaimer(self):
        wrapped = builder.DISCLAIMER.replace("author ", "author\n")
        self.assertNotIn("opinions", builder.convert(f"Body.\n\n*{wrapped}*\n", "T", ""))

    def test_tilde_block_is_not_a_table(self):
        self.assertEqual(builder.widest_table("~~~\n| a | b | c |\n~~~\n"), 0)


class Prose(unittest.TestCase):
    def test_a_phrase_split_by_a_wrap_is_found(self):
        got = prose.paragraphs("---\ntitle: x\n---\n\nThis is the\nfirst line.\n")
        body = [t for t, spans in got if spans[0][0] == 0 and "first" in t]
        self.assertEqual(body, ["This is the first line."])

    def test_control_a_list_item_does_not_join(self):
        self.assertEqual(len(prose.paragraphs("- one\n- two\n")), 2)


def _slide(*boxes):
    """A presentations.get slide: each box is (lines, font size or None, family or None)."""
    els = []
    for lines, pt, fam in boxes:
        style = {}
        if pt:
            style["fontSize"] = {"magnitude": pt, "unit": "PT"}
        if fam:
            style["fontFamily"] = fam
        els.append({"shape": {"text": {"textElements": [
            {"textRun": {"content": line + "\n", "style": style}} for line in lines]}}})
    return {"pageElements": els}


# The deck the author called "too AI", MEASURED 2026-12-04: check-prose passed it.
OLD_DECK = {"slides": [
    _slide((["Agents to", "Production."], 67, "Google Sans")),
    _slide((["The Messy Middle."], 47, "Google Sans"),
           (["A demo answers once. Production answers every time.",
             "Does it still work after a prompt change?  Evals.",
             "What does the user see?  A2UI: the agent sends the UI."], 14, "Google Sans Text")),
    _slide((["Agent-Built UI."], 47, "Google Sans"),
           (["A2UI rides in A2A DataParts (application/a2ui+json)."], 14, "Google Sans Text")),
]}
NEW_DECK = {"slides": [
    _slide((["Agents to", "Production"], 67, "Google Sans")),
    _slide((["After the Demo"], 47, "Google Sans"),
           (["Evals for each agent, to check a prompt or model change.",
             "What does a run cost? About 4 cents per course, measured on one run."],
            14, "Google Sans Text")),
    _slide((["A2UI Over A2A"], 47, "Google Sans"),
           (["Each course is two A2UI messages, sent as A2A DataParts."], 14, "Google Sans Text"),
           # code inherits its font from a placeholder: no family in the read
           (["make demo   # agents on 8001-8004", "x = f(", "    1,", ")",
             "Does it work?  Yes."], None, None)),
]}


class Slides(unittest.TestCase):
    def check(self, deck):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "deck.json"
            p.write_text(json.dumps({"content": deck}))
            return run("check-prose", p)

    def test_old_deck_fails_every_slide_rule(self):
        r = self.check(OLD_DECK)
        self.assertEqual(r.returncode, 1, r.stdout)
        for hit in ("Production.", "?  Evals.", "?  A2UI: the agent sends the UI.",
                    "answers once. Production answers every time.", "Messy Middle", "rides in"):
            self.assertIn(hit, r.stdout)
        self.assertIn("slide 3:", r.stdout)

    def test_control_rewritten_deck_passes(self):
        r = self.check(NEW_DECK)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_headline_lines_join_and_code_is_fenced(self):
        import slidestext
        md, starts = slidestext.to_markdown(NEW_DECK)
        self.assertIn("#### Agents to Production\n", md)
        self.assertIn("```\nmake demo", md)
        self.assertEqual(len(starts), 3)

    def test_a_plain_markdown_json_is_not_a_deck(self):
        import slidestext
        self.assertFalse(slidestext.is_presentation('{"title": "x"}'))


class Links(unittest.TestCase):
    def test_any_branch_maps_to_disk(self):
        d = pathlib.Path("/r/art")
        for ref in ("main", "master", "a" * 40):
            u = f"https://raw.githubusercontent.com/u/r/{ref}/art/img/x.png"
            self.assertEqual(links.local_for(u, d), d / "img/x.png")

    def test_a_missing_linkedin_article_is_not_a_200(self):
        gone = (200, "https://www.linkedin.com/top-content/?trk=article_not_found", ["x"])
        there = (200, "https://www.linkedin.com/pulse/a-real-slug-abc12/", [])
        self.assertIn("article-not-found", links.verdict("https://www.linkedin.com/pulse/gone/", gone)[0])
        self.assertIsNone(links.verdict("https://www.linkedin.com/pulse/a-real-slug-abc12/", there))

    def test_parentheses_stay_in_the_url(self):
        u = "https://en.wikipedia.org/wiki/Foo_(bar)"
        self.assertEqual(links.MD_LINK.findall(f"[x]({u})"), [u])
        self.assertEqual(links.NAIVE_URL.findall(f"see {u}"), [u])


class Announce(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = pathlib.Path(self.t.name)
        (self.d / "a.md").write_text("---\ntitle: T\ndescription: D\n---\n\nHello.\n\n~~~\ncode here\n~~~\n")

    def test_gchat_honours_skip(self):
        (self.d / "links.txt").write_text("devto-gde = PENDING\nmedium = SKIP\n")
        run("make-gchat", self.d / "a.md")
        post = (self.d / "gchat-a.txt").read_text()
        self.assertNotIn("SKIP", post)
        self.assertNotIn("code here", post)

    def test_advocu_skip_falls_back(self):
        (self.d / "links.txt").write_text("devto-gde = SKIP\ndevto = https://localhost:1/x\n")
        run("make-advocu", self.d / "a.md", "--no-cover", "--date", "2026-01-01")
        sheet = (self.d / "advocu-a.md").read_text()
        self.assertIn("https://localhost:1/x", sheet)
        self.assertNotIn("SKIP", sheet)


class AdvocuDraft(unittest.TestCase):
    """The API is faked: a real run would leave a draft nobody can delete by API."""

    URL = "https://dev.to/gde/x-1"

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = pathlib.Path(self.t.name)
        (self.d / "a.md").write_text("---\ntitle: Title\ndescription: Desc\ntags: python\n---\n\nBody\n")
        (self.d / "links.txt").write_text(f"devto-gde = {self.URL}\n")
        self.m = load("make-advocu")
        self.m.cl.fetch_chain = lambda *a, **k: (200,)
        self.m.cl.verdict = lambda *a, **k: None
        self.m.api_key = lambda *a, **k: "k"
        self.calls, self.listing, self.post = [], [[]], {"id": "abc123"}

        def api(method, path, key, body=None):
            self.calls.append((method, path, body))
            if method == "GET":
                return {"content": self.listing[int(re.search(r"page=(\d+)", path).group(1))]}
            if isinstance(self.post, Exception):
                raise self.post
            return self.post
        self.m.api = api

    def main(self, *extra):
        argv = ["make-advocu.py", str(self.d / "a.md"), "--no-cover", "--date", "2026-01-01", *extra]
        self.m.FAILS.clear(); self.m.WARNS.clear()
        with unittest.mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            return self.m.main()

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]

    def sheet(self):
        return (self.d / "advocu-a.md").read_text()

    def test_draft_posts_every_field_and_no_image(self):
        self.assertEqual(self.main("--draft", "--tag", "AI - Gemma"), 0)
        (_, path, body), = self.posts()
        self.assertEqual(path, "/activity-drafts/content-creation")
        self.assertEqual(body, {"contentType": "Articles", "title": "Title", "description": "Desc",
                                "metrics": {"readers": 3000}, "activityDate": "2026-01-01",
                                "activityUrl": self.URL, "private": False, "tags": ["AI - Gemma"]})
        self.assertIn("draft id: abc123", self.sheet())

    def test_article_tags_are_not_sent(self):
        self.main("--draft")
        self.assertNotIn("tags", self.posts()[0][2])

    def test_second_draft_refused_and_id_kept(self):
        self.assertEqual(self.main("--draft"), 0)
        self.assertEqual(self.main("--draft"), 1)
        self.assertEqual(len(self.posts()), 1)
        self.assertIn("draft id: abc123", self.sheet())
        self.assertEqual(self.main("--draft", "--again"), 0)
        self.assertEqual(len(self.posts()), 2)

    def test_plain_rerun_keeps_the_id(self):
        self.main("--draft")
        self.assertEqual(self.main(), 0)
        self.assertIn("draft id: abc123", self.sheet())

    def test_filed_on_page_two_is_found(self):
        other = {"data": {"activityUrl": "https://dev.to/gde/other"}}
        self.listing = [[other] * 100, [{"activityId": "zz", "data": {"activityUrl": self.URL + "/"}}]]
        self.assertEqual(self.main("--draft"), 1)
        self.assertEqual(self.posts(), [])
        self.assertEqual(len(self.calls), 2)

    def test_api_failure_exits_2_with_the_sheet(self):
        self.post = self.m.ApiError("HTTP 500 from POST")
        self.assertEqual(self.main("--draft"), 2)
        self.assertNotIn("draft id:", self.sheet())
        self.assertIn(self.URL, self.sheet())

    def test_failing_sheet_posts_nothing(self):
        (self.d / "links.txt").write_text("devto-gde = PENDING\n")
        self.assertEqual(self.main("--draft"), 1)
        self.assertEqual(self.calls, [])


class DevtoNumberCheck(unittest.TestCase):
    """publish-devto.py ran check-article.py only, so a number an audit disputes
    stopped preflight.py and was posted by --create anyway."""

    def article(self, d, text, ledger=None, evidence=True):
        a = d / "a.md"
        a.write_text(text)
        if evidence:
            (d / "evidence").mkdir()
            (d / "evidence" / "audit.json").write_text(json.dumps(AUDIT))
            (d / "evidence" / "paper.md").write_text("p = 4.2e-9; 39.5% [31.5, 48.1]")
        if ledger:
            (d / "CLAIMS.md").write_text(ledger)
        return a

    def test_disputed_number_fails_the_number_check(self):
        with tempfile.TemporaryDirectory() as t:
            rc, out = devto.number_check(self.article(pathlib.Path(t), "Fisher p = 4.2e-9.\n"))
            self.assertEqual(rc, 1, out)
            self.assertIn("DISPUTED", out)

    def test_control_noted_and_clean_numbers_pass(self):
        with tempfile.TemporaryDirectory() as t:
            a = self.article(pathlib.Path(t), "Fisher p = 4.2e-9.\n", "## DISPUTED\n\n| 4.2e-9 | kept |\n")
            self.assertEqual(devto.number_check(a)[0], 0)
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(devto.number_check(self.article(pathlib.Path(t), "It resolves 39.5%.\n"))[0], 0)

    def test_missing_evidence_fails(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(devto.number_check(self.article(pathlib.Path(t), "p = 4.2e-9\n", evidence=False))[0], 1)

    def test_preflight_refuses_on_the_number_check_alone(self):
        ok = subprocess.CompletedProcess([], 0, "check-article: 0 fail", "")
        with unittest.mock.patch.object(devto.subprocess, "run", return_value=ok), \
             unittest.mock.patch.object(devto, "number_check", return_value=(1, "  DISPUTED x")), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                devto.preflight(pathlib.Path("a.md"), force=False)
            self.assertIn("check-facts", str(e.exception))
            devto.preflight(pathlib.Path("a.md"), force=True)  # control: --force still overrides


class DevtoUpdate(unittest.TestCase):
    """The API is faked: a real run would touch a live article."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.art = pathlib.Path(self.t.name) / "a.md"
        self.art.write_text("---\ntitle: T\npublished: false\n---\n\nBody\npublished: false\n")
        self.puts = []
        devto.preflight = lambda *a: None

    def go(self, *argv, live=(1,), draft=(2,), lost=False, orgs=True):
        def call(method, path, payload=None):
            if method == "PUT":
                self.puts.append(payload)
                return 200, {"id": 1, "title": "T", "published": True}
            if method == "POST":
                self.puts.append(payload)
                return 201, {"id": 9, "title": "T"}
            if path.startswith("/organizations/"):
                return (200, {"id": 5}) if orgs else (404, {})
            ids = draft if "unpublished" in path else ([] if lost and self.puts else live)
            return 200, [{"id": i} for i in ids]
        devto.call = call
        sys.argv = ["publish-devto", *argv]
        with contextlib.redirect_stdout(io.StringIO()):
            return devto.main()

    def sent(self):
        return self.puts[-1]["article"]["body_markdown"]

    def test_live_article_stays_live(self):
        self.go("--update", "1", str(self.art))
        self.assertIn("published: true", self.sent().split("---")[1])
        self.assertIn("published: false", self.sent().split("---")[2], "body line left alone")

    def test_control_draft_stays_draft(self):
        self.go("--update", "2", str(self.art))
        self.assertIn("published: false", self.sent().split("---")[1])

    def test_unknown_id_refuses(self):
        with self.assertRaises(SystemExit):
            self.go("--update", "3", str(self.art))
        self.assertEqual(self.puts, [])

    def test_leaving_the_listing_fails(self):
        with self.assertRaises(SystemExit):
            self.go("--update", "1", str(self.art), lost=True)

    def test_unknown_org_stops_before_create(self):
        with self.assertRaises(SystemExit):
            self.go("--create", str(self.art), "--org-slug", "nope", orgs=False)
        self.assertEqual(self.puts, [])




class BrowserHelpers(unittest.TestCase):
    def node(self, script):
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, cwd=SCRIPTS)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_gate_survives_a_second_paste(self):
        got = self.node("""
          const fs = require('fs'), vm = require('vm');
          const w = {fetch: async () => ({clone: () => ({text: async () =>
              JSON.stringify({contentIssues: {brokenLinks: {violatedFragments: ['u']}}})})})};
          w.window = w;
          class X { open() {} addEventListener() {} }
          w.XMLHttpRequest = X; w.setTimeout = setTimeout;
          const c = vm.createContext(w), src = fs.readFileSync('browser/builder-gate.js', 'utf8');
          vm.runInContext(src, c); vm.runInContext(src, c);
          w.fetch('https://a/submit-review').then(() => setTimeout(() =>
            console.log(JSON.stringify(w.gate.verdict())), 20));
        """)
        self.assertTrue(got["captured"])
        self.assertEqual(got["brokenLinks"], ["u"])

    def test_replace_body_refuses_before_clearing(self):
        src = (SCRIPTS / "browser" / "builder-editor.js").read_text()
        body = src[src.index("async function replaceBody"):]
        self.assertLess(body.index('"text is empty'), body.index("lx.update"))
        self.assertIn("setEditorState(prior)", body)

    def test_bare_underscore_url_is_found_and_a_markdown_link_is_not(self):
        got = self.node(r"""
          const fs = require('fs'), vm = require('vm');
          const w = {setTimeout}; w.window = w;
          vm.runInContext(fs.readFileSync('browser/builder-editor.js', 'utf8'), vm.createContext(w));
          const u = 'https://youtu.be/jfC_d6nq2EM', f = w.bc.bareUnderscoreUrls;
          console.log(JSON.stringify({
            bare: f('see ' + u + ' now'), link: f('[v](' + u + ')'), label: f('[' + u + '](' + u + ')'),
            image: f('![v](' + u + ')'), inline: f('`' + u + '`'),
            fence: f('```\n' + u + '\n```'), tilde: f('~~~\n' + u + '\n~~~'),
            after_fence: f('```\nx\n```\n' + u), clean: f('https://example.com/a'),
          }));
        """)
        u = "https://youtu.be/jfC_d6nq2EM"
        self.assertEqual(got.pop("bare"), [u])
        self.assertEqual(got.pop("after_fence"), [u])
        self.assertEqual(set(map(len, got.values())), {0}, got)

    def test_paste_refuses_a_bare_underscore_url_before_touching_the_editor(self):
        got = self.node(r"""
          const fs = require('fs'), vm = require('vm');
          const w = {setTimeout}; w.window = w;   // no document: reaching the editor throws
          vm.runInContext(fs.readFileSync('browser/builder-editor.js', 'utf8'), vm.createContext(w));
          w.bc.pasteOver('https://youtu.be/jfC_d6nq2EM').then((r) => console.log(JSON.stringify(r)));
        """)
        self.assertIn("[label](url)", got["refused"])

    def substack_publish(self, stored):
        return self.node(r"""
          const fs = require('fs'), vm = require('vm');
          let clicks = 0, open = true;
          const go = {innerText: 'Publish now', click() { clicks++; open = false; }};
          const box = {checked: false, closest: () => ({innerText: 'Send via email and the Substack app'})};
          const dlg = {innerText: 'Publish',
            querySelector: () => ({value: 'everyone'}),
            querySelectorAll: (q) => q === 'button' ? [go] : q.includes('checkbox') ? [box] : []};
          const w = {setTimeout, location: {pathname: '/publish/post/7', origin: 'https://x'},
            document: {querySelector: () => null,
              querySelectorAll: (q) => q === 'button' ? [] : open ? [dlg] : []},
            fetch: async () => { const s = STORED; if (s === 'throw') throw new Error('net');
              return {ok: s !== 'bad', json: async () => s === 'absent' ? {} : {should_send_email: s}}; }};
          w.window = w;
          vm.runInContext(fs.readFileSync('browser/substack-editor.js', 'utf8'), vm.createContext(w));
          w.ss.publish({email: false, audience: 'everyone'}).then((r) =>
            console.log(JSON.stringify({clicks, refused: r.refused || null})));
        """.replace("STORED", json.dumps(stored)))

    def test_no_email_publish_needs_the_saved_draft_to_agree(self):
        self.assertEqual(self.substack_publish(False), {"clicks": 1, "refused": None})
        for stored in (True, "absent", "bad", "throw"):
            got = self.substack_publish(stored)
            self.assertEqual(got["clicks"], 0, stored)
            self.assertIn("should_send_email", got["refused"], stored)

    def article_audit(self, doc, host="www.linkedin.com", path="/article/edit/7/"):
        """linkedin-article.js against a faked editor whose document is `doc`."""
        expect = {"links": ["https://a/x"], "alts": ["alt one"], "codeBlockLines": [2],
                  "headings": {"h2": 1, "h3": 0}, "headingLevels": [2], "listItems": 0,
                  "blockquotes": 1, "tables": 0, "inkChars": len("HeadQuotedab")}
        return self.node(r"""
          const fs = require('fs'), vm = require('vm');
          const ed = {editor: {getJSON: () => (DOC)}, innerText: 'x', querySelector: () => null};
          const w = {setTimeout, name: JSON.stringify({lia: 1, html: '<p>x</p>', expect: EXPECT}),
            location: {hostname: HOST, pathname: PATH},
            document: {body: {innerText: 'Draft - saved'}, querySelectorAll: () => [],
              querySelector: (q) => q.includes('ProseMirror') ? ed : null}};
          w.window = w;
          vm.runInContext(fs.readFileSync('browser/linkedin-article.js', 'utf8'), vm.createContext(w));
          Promise.all([w.lia.audit(), w.lia.paste(), w.lia.stash()]).then(([a, p, s]) =>
            console.log(JSON.stringify({problems: a.problems || null, audit: a.refused || null,
              paste: p.refused || null, stash: s.refused || null})));
        """.replace("DOC", json.dumps(doc)).replace("EXPECT", json.dumps(expect))
           .replace("HOST", json.dumps(host)).replace("PATH", json.dumps(path)))

    ARTICLE = {"type": "doc", "content": [
        {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Head"}]},
        {"type": "blockquote", "content": [{"type": "paragraph", "content": [
            {"type": "text", "text": "Quoted", "marks": [{"type": "link", "attrs": {"href": "https://a/x/"}}]}]}]},
        {"type": "codeBlock", "content": [{"type": "text", "text": "a\nb"}]},
        {"type": "figureImage", "content": [{"type": "inlineImage", "attrs": {
            "src": "https://media.licdn.com/i", "urn": "urn:li:digitalmediaAsset:1", "alt": "alt one"}}]}]}

    def test_article_audit_passes_a_matching_draft(self):
        got = self.article_audit(self.ARTICLE)
        self.assertEqual(got["problems"], [])
        self.assertIn("refusing to paste on top", got["paste"])
        self.assertIn("127.0.0.1", got["stash"])

    def test_article_audit_names_what_the_editor_dropped_or_added(self):
        doc = json.loads(json.dumps(self.ARTICLE))
        doc["content"][0]["attrs"]["level"] = 3                      # the paste's own level
        doc["content"][1]["content"][0]["content"][0]["text"] = "Quo"  # a dropped paragraph
        doc["content"][2]["content"][0]["marks"] = [{"type": "link", "attrs": {"href": "http://make-medium.py"}}]
        doc["content"][3]["content"][0]["attrs"]["alt"] = ""
        problems = " | ".join(self.article_audit(doc)["problems"])
        for want in ("0 h2, sent 1", "1 h3, sent 0", "non-space characters, sent 12",
                     "http://make-medium.py", "alt text differs"):
            self.assertIn(want, problems)

    def test_article_helpers_refuse_off_the_editor(self):
        got = self.article_audit(self.ARTICLE, host="www.linkedin.com", path="/feed/")
        self.assertIn("not on the article editor", got["audit"])
        self.assertIn("not on linkedin.com/article", got["paste"])
        got = self.article_audit(self.ARTICLE, host="evil-linkedin.com")
        self.assertIn("not on linkedin.com/article", got["paste"])

    def article_publish(self, expect, text="", disabled=False):
        return self.node(r"""
          const fs = require('fs'), vm = require('vm');
          let clicks = 0;
          const btn = (t, d) => ({innerText: t, disabled: !!d, click() { clicks++; }});
          const buttons = [btn('Dismiss'), btn('William McLean\nPost to Anyone'), btn('Publish', DISABLED)];
          const dlg = {innerText: 'Create post modal', getClientRects: () => [1],
            querySelectorAll: () => buttons, querySelector: () => ({innerText: TEXT})};
          const w = {setTimeout: (f) => f(), location: {hostname: 'www.linkedin.com', pathname: '/article/edit/7/'},
            document: {querySelectorAll: (q) => q === '[role=dialog]' ? [dlg] : [], querySelector: () => null}};
          w.window = w;
          vm.runInContext(fs.readFileSync('browser/linkedin-article.js', 'utf8'), vm.createContext(w));
          const r = w.lia.publish(EXPECT);
          console.log(JSON.stringify({clicks, refused: r.refused || null}));
        """.replace("EXPECT", json.dumps(expect)).replace("TEXT", json.dumps(text))
           .replace("DISABLED", json.dumps(disabled)))

    def test_article_publish_clicks_only_on_the_settings_it_was_told(self):
        self.assertEqual(self.article_publish({"audience": "Anyone", "postText": ""}),
                         {"clicks": 1, "refused": None})
        for expect, text, disabled in ((None, "", False), ({"audience": "Anyone"}, "", False),
                                       ({"audience": "Connections only", "postText": ""}, "", False),
                                       ({"audience": "Anyone", "postText": ""}, "typed by someone", False),
                                       ({"audience": "Anyone", "postText": ""}, "", True)):
            got = self.article_publish(expect, text, disabled)
            self.assertEqual(got["clicks"], 0, (expect, text, disabled))
            self.assertTrue(got["refused"])


class LinkedInRepo(unittest.TestCase):
    """Standing rule 2026-11-10: every LinkedIn post links the article's GitHub repo."""

    def post(self, origin, links_txt):
        d = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        if origin:
            subprocess.run(["git", "-C", str(d), "remote", "add", "origin", origin], check=True)
        art = d / "a.md"
        art.write_text('---\ntitle: "T"\ndescription: "D."\npublished: false\n---\n\nBody.\n')
        (d / "links.txt").write_text(links_txt)
        out = d / "post.txt"
        r = run("make-linkedin", art, "--no-cover", "--no-fetch", "--out", out)
        return r, (out.read_text() if out.exists() else "")

    def test_repo_comes_from_the_git_origin(self):
        r, post = self.post("git@github.com:someone/thing.git", "devto = https://dev.to/x/y\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("GitHub: https://github.com/someone/thing\n", post)

    def test_control_skip_leaves_it_out(self):
        r, post = self.post("git@github.com:someone/thing.git", "devto = https://dev.to/x/y\nrepo = SKIP\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("github.com", post)

    def test_no_github_origin_and_no_repo_line_fails(self):
        r, _ = self.post("https://gitlab.com/someone/thing.git", "devto = https://dev.to/x/y\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no GitHub link", r.stdout)

    def test_explicit_repo_line_wins(self):
        r, post = self.post("git@github.com:someone/thing.git",
                            "devto = https://dev.to/x/y\nrepo = https://github.com/other/repo\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("GitHub: https://github.com/other/repo\n", post)
        self.assertNotIn("someone/thing", post)


class ShortPosts(unittest.TestCase):
    """Bluesky and X posts: counted the way each composer counted, MEASURED 2026-12-29."""

    MEASURED = ("Streamline Publishing with a Claude Code Skill\n\nhttps://builder.aws.com/content/"
                "3IhAZMOLRPqp4a5USEUtdq6s2d2/streamline-publishing-with-a-claude-code-skill")

    @classmethod
    def setUpClass(cls):
        cls.m = load("make-short")

    def post(self, site, links_txt, desc="D."):
        d = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        art = d / "a.md"
        art.write_text(f'---\ntitle: "T"\ndescription: "{desc}"\npublished: false\n---\n\nBody.\n')
        (d / "links.txt").write_text(links_txt)
        out = d / "post.txt"
        r = run("make-short", art, "--site", site, "--no-fetch", "--out", out)
        return r, (out.read_text() if out.exists() else "")

    def test_x_counts_the_measured_post_as_72(self):
        self.assertEqual(self.m.x_length(self.MEASURED), 72)

    def test_control_x_counts_a_url_as_23_whatever_its_length(self):
        short = self.MEASURED.replace("/content/3IhAZMOLRPqp4a5USEUtdq6s2d2/streamline-publishing-with-a-claude-code-skill", "")
        self.assertEqual(self.m.x_length(short), 72)

    def test_x_weighs_cjk_double(self):
        self.assertEqual(self.m.x_length("日本"), 4)
        self.assertEqual(self.m.x_length("ab"), 2)

    def test_bluesky_counts_the_measured_post_at_full_length(self):
        self.assertEqual(self.m.graphemes(self.MEASURED), 154)

    def test_control_bluesky_flag_and_accent_are_one_each(self):
        self.assertEqual(self.m.graphemes("\U0001F1E8\U0001F1E6"), 1)
        self.assertEqual(self.m.graphemes("e\u0301"), 1)

    def test_long_description_is_dropped_to_fit(self):
        r, post = self.post("x", "devto = https://dev.to/x/y\nrepo = SKIP\n", desc="w " * 200)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("description did not fit", r.stdout)
        self.assertEqual(post, "T\n\nhttps://dev.to/x/y\n")

    def test_control_short_description_stays(self):
        r, post = self.post("bluesky", "devto = https://dev.to/x/y\nrepo = SKIP\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(post, "T\n\nD.\n\nhttps://dev.to/x/y\n")

    def test_post_urls_in_links_txt_are_not_destinations(self):
        r, post = self.post("x", "devto = https://dev.to/x/y\nrepo = SKIP\n"
                                 "bluesky = https://bsky.app/profile/a/post/b\nx = https://x.com/a/status/1\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("bsky.app", post)
        self.assertNotIn("x.com/a", post)

    def test_linkedin_does_not_drop_or_reject_the_short_post_keys(self):
        d = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        art = d / "a.md"
        art.write_text('---\ntitle: "T"\ndescription: "D."\npublished: false\n---\n\nBody.\n')
        (d / "links.txt").write_text("devto = https://dev.to/x/y\nrepo = SKIP\n"
                                     "bluesky = https://bsky.app/profile/a/post/b\n")
        r = run("make-linkedin", art, "--no-cover", "--no-fetch", "--out", d / "li.txt")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("not in the render order", r.stdout)

    def test_no_write_up_to_link_fails(self):
        r, _ = self.post("x", "repo = https://github.com/a/b\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no write-up to link", r.stdout)

    def test_post_api_answer_is_the_verdict(self):
        gone = (404, "https://publish.x.com/oembed?url=x", [])
        self.assertIn("no such post", links.verdict("https://x.com/a/status/1", gone)[0])
        self.assertIsNone(links.verdict("https://x.com/a/status/20", (200, "https://publish.x.com/oembed?url=y", [])))

    def test_control_only_post_urls_go_to_an_api(self):
        self.assertIsNotNone(links.BSKY_POST.match("https://bsky.app/profile/a.bsky.social/post/3abc"))
        self.assertIsNotNone(links.X_POST.match("https://twitter.com/a/status/20"))
        self.assertIsNone(links.X_POST.match("https://x.com/XDevelopers"))
        self.assertIsNone(links.BSKY_POST.match("https://bsky.app/profile/a.bsky.social"))


class VersionMix(unittest.TestCase):
    """2026-12-09: an article measured on google-genai 3.7.0 for eight steps and
    3.8.0 for a ninth traced every number and passed. Each case keeps its control."""

    def check(self, article, files, ledger=None):
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            (d / "a.md").write_text(article)
            (d / "ev").mkdir()
            for name, body in files.items():
                (d / "ev" / name).write_text(body)
            if ledger:
                (d / "CLAIMS.md").write_text(ledger)
            return run("check-facts", d / "a.md", "--evidence", d / "ev")

    ART = "The patched run took 0.66 s; stock took 1.25 s.\n"
    ENV = "## ENV\n- google-genai 3.8.0\n- google-adk 2.16.0\n"

    def test_evidence_from_two_releases_fails_without_env(self):
        r = self.check(self.ART, {"a.txt": "# google-genai==3.7.0\n0.66 s",
                                  "b.txt": "# google-genai==3.8.0\n1.25 s"})
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("google-genai 3.7.0", r.stdout)
        # Control: one release behind both numbers.
        r = self.check(self.ART, {"a.txt": "# google-genai==3.8.0\n0.66 s",
                                  "b.txt": "# google-genai==3.8.0\n1.25 s"})
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_latency_after_an_identifier_is_not_a_version(self):
        r = self.check(self.ART, {"a.txt": "scan -> report_digit 0.35\n0.66 s",
                                  "b.txt": "scan -> report_digit 0.61\n1.25 s"})
        self.assertNotIn("VERSION", r.stdout)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_claim_from_another_release_fails_under_env(self):
        both = "google-adk 2.16.0, google-genai {}\n0.66 s 1.25 s"
        r = self.check(self.ART, {"a.txt": both.format("3.7.0")}, self.ENV)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("records google-genai 3.7.0", r.stdout)
        r = self.check(self.ART, {"a.txt": both.format("3.8.0")}, self.ENV)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_a_file_naming_one_package_vouches_for_nothing(self):
        r = self.check(self.ART, {"a.txt": "google-adk 2.16.0\n0.66 s 1.25 s"}, self.ENV)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("no version for google-genai", r.stdout)
        # Control: a file that declares itself environment-free.
        r = self.check(self.ART, {"a.txt": "# env: none (a docs fetch)\n0.66 s 1.25 s"}, self.ENV)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_article_stating_another_release_fails(self):
        ok = {"a.txt": "google-adk 2.16.0, google-genai 3.8.0\n0.66 s 1.25 s"}
        r = self.check(self.ART + "It pulls in google-genai 3.7.0.\n", ok, self.ENV)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("article states google-genai 3.7.0", r.stdout)
        r = self.check(self.ART + "It pulls in google-genai 3.8.0.\n", ok, self.ENV)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_env_allows_a_declared_comparison(self):
        ok = {"a.txt": "google-adk 2.16.0, google-genai 3.8.0\n0.66 s 1.25 s",
              "cmp.txt": "google-adk 2.6.3 against google-adk 2.16.0, google-genai 3.8.0"}
        art = self.ART + "google-adk 2.6.3 is compared here.\n"
        r = self.check(art, ok, "## ENV\n- google-genai 3.8.0\n- google-adk 2.16.0, 2.6.3\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        r = self.check(art, ok, self.ENV)
        self.assertEqual(r.returncode, 1, r.stdout)


if __name__ == "__main__":
    unittest.main()
