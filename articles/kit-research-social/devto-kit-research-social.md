---
title: "Check Every Number, Then Post Everywhere: The Publishing Kit With Research Kit, Bluesky and X"
published: false
description: "The publishing kit turns one markdown article into dev.to, AWS Builder Center, Medium, Substack and LinkedIn versions. It now fails the build on any number a research-kit audit disputes, and writes Bluesky and X posts counted the way each site counts."
tags: claudecode, writing, devtools, ai
cover_image: https://raw.githubusercontent.com/xbill9/publishing-kit/main/articles/kit-research-social/cover.79aae577.jpg
---

This article provides a step by step guide to the publishing kit, a Claude Code skill and a set of Python scripts that publish one markdown article to dev.to, AWS Builder Center, Medium, Substack and LinkedIn. It covers what the kit does, how it reads the research-kit plugin's audit of an article and fails the build on any number the audit disputes, and the new short posts for Bluesky and X.

The kit, its scripts and the evidence for every number in this article are here:

[https://github.com/xbill9/publishing-kit](https://github.com/xbill9/publishing-kit)

---

#### What Does the Kit Do?

One markdown file is the source. The sites disagree about tables, code blocks, cover images and formatting, so the kit builds a separate file for each one and checks it before it goes out.

| Site | What the kit makes | How it gets there |
| --- | --- | --- |
| dev.to | the source markdown | REST API, `publish-devto.py` |
| Medium, Substack | HTML with tables and multi-line code drawn as images | paste in the browser |
| AWS Builder Center | markdown with emoji removed | paste in the browser |
| LinkedIn | a plain-text post, and a long-form article | composer, paste in the browser |
| Bluesky, X | a short post | the site's compose link |
| Slack, Google Chat, Advocu | an announcement, or an activity record | file to paste, or API |

Every check runs from one command, `preflight.py`, and it exits non-zero when any check fails. With `--live` it also fetches every published URL and compares what comes back with the files in the repo.

The kit's rule for numbers is the reason research-kit fits in: `check-facts.py` lists every number the article states and fails any number that appears in no evidence file.

---

#### At This Point You Should Have…

- Claude Code
- Python 3 with Pillow, plus `pandoc` and `git`
- a public GitHub repository for the article, because covers and images are fetched from it by URL

---

#### Step 1 — Install Both Plugins

In Claude Code:

```
/plugin install publishing --marketplace xbill9/publishing-kit
/plugin install research-kit --marketplace xbill9/claude-research-skills
```

Then check what is installed:

```
$ claude plugin list
  ❯ publishing@publishing-kit
    Version: 0.41.0
    Scope: user
    Status: ✔ enabled
  ❯ research-kit@claude-research-skills
    Version: 1.3.1
    Scope: user
    Status: ✔ enabled
```

The publishing kit is the one skill, `publishing`. Research-kit ships these skills:

```
ablation-stat-auditor   citation-doi-verifier   figure-forensics
frontier-gap-radar      graphic-story           interactive-paper-studio
math-sandbox            paper-number-check      trajectory-cinematics
```

---

#### Step 2 — Check an Article Before It Ships

Run the pre-flight on the article. This is the kit's own article, which also has its new Bluesky and X posts beside it:

```
$ python3 skills/publishing/scripts/preflight.py articles/publishing-kit-skill/devto-publishing-kit.md --live
...
==============================================================
SUMMARY
==============================================================
  PASS  facts
  PASS  prose
  PASS  article
  PASS  links
  PASS  linkedin
  PASS  bluesky
  PASS  x

all checks passed
```

`facts` traces every number to an evidence file, `prose` applies the house style, `article` checks the cover, front matter and committed files, and `links` fetches every URL. The last three check the announcement posts.

---

#### Step 3 — Audit the Article With Research Kit

Research-kit's `math-sandbox` and `ablation-stat-auditor` skills read an article, recompute each number it states, and write one JSON record per claim. Each record holds the article's value, the recomputed value and a verdict: `VERIFIED`, `MISMATCH` or `NOT CHECKABLE`.

Research-kit keeps a worked example of both skills run on the publishing kit's own article, in `examples/publishing-kit-article/`. This is one record from its `math-sandbox` run:

```json
{
  "id": "E3_medium_data_uri_0_of_4",
  "statement": "Medium images pasted as data URIs: 0 of 4 survived; from real URLs, 4 of 4",
  "paper_value": {"data_uri_survived": [0, 4], "hosted_survived": [4, 4]},
  "verdict": "NOT CHECKABLE",
  "reason": "No archived artifact: CLAIMS.md lists it as LOG from 2026-08-30. ..."
}
```

```
"verdict_counts": {"VERIFIED": 15, "MISMATCH": 6, "NOT CHECKABLE": 5}
```

---

#### Step 4 — Fail the Build on a Disputed Number

Pass the audit records to `check-facts.py` together with the article's own evidence. A number equal to the article's value in a `MISMATCH` or `NOT CHECKABLE` record fails as `DISPUTED`, whatever other file it also appears in.

Without the audit, the example article passes:

```
$ check-facts.py paper/devto-publishing-kit.md --evidence paper/evidence

4 traced, 3 cited from the log, 0 untraced
exit status: 0
```

With the audit, the same article fails:

```
$ check-facts.py paper/devto-publishing-kit.md --evidence paper/evidence \
    math-sandbox/eq_verified_numbers.json ablation-stat-auditor/stat_audit.json
  DISPUTED count     0 of 4      <- NOT CHECKABLE in eq_verified_numbers.json (E3_medium_data_uri_0_of_4)
  DISPUTED pixels    320px       <- NOT CHECKABLE in eq_verified_numbers.json (D3_card_width_is_devto)
  DISPUTED count     4 of 4      <- NOT CHECKABLE in eq_verified_numbers.json (E3_medium_data_uri_0_of_4)
4 traced, 0 cited from the log, 0 untraced, 3 disputed
exit status: 1
```

`publish-devto.py --create` and `--update` run the same check, so a disputed number stops the dev.to post as well as the pre-flight.

---

#### Step 5 — Keep a Disputed Number With Its Reason

Some numbers stay in the article on purpose. Add a row for each under `## DISPUTED` in the article's ledger, `CLAIMS.md`, with the reason it stays:

```
## DISPUTED — kept on purpose, with the audit's caveat

| Claim | Why it stays |
| --- | --- |
| 0 of 4 | the Medium paste count, carried from the 2026-08-30 log; the audit could not check it |
| 4 of 4 | the same log entry |
| 320px | the feed-card width set in make-cover.py; the audit could not confirm dev.to shows it |
```

The same run then passes, and each number is reported with its caveat:

```
  NOTED count        0 of 4      <- NOT CHECKABLE in eq_verified_numbers.json, caveat in CLAIMS.md
  NOTED pixels       320px       <- NOT CHECKABLE in eq_verified_numbers.json, caveat in CLAIMS.md
  NOTED count        4 of 4      <- NOT CHECKABLE in eq_verified_numbers.json, caveat in CLAIMS.md
4 traced, 0 cited from the log, 0 untraced, 0 disputed, 3 disputed with a caveat
exit status: 0
```

---

#### 🔎 Tip: Declare the Versions an Article Reports

A number can trace to an evidence file and still come from a different release of a library than the rest of the article. List the versions under `## ENV` in the ledger:

```
## ENV
- google-genai 3.8.0
- google-adk 2.16.0, 2.6.3
```

`check-facts.py` then passes a claim only if an evidence file it traces to names every declared package at an allowed version, and fails the article if it states a declared package at any other version. Stamp each run's output with its versions when the run happens.

---

#### Step 6 — Write the Bluesky and X Posts

`make-short.py` builds the post from the same `links.txt` the LinkedIn post uses: the title, the description when it fits, one write-up's link, and the GitHub repo.

```
$ python3 skills/publishing/scripts/make-short.py articles/publishing-kit-skill/devto-publishing-kit.md --site x --no-write

devto-publishing-kit.md -> x-devto-publishing-kit.txt (X)
  ok    links the devto-gde write-up
  ok    2 link(s) resolved
  ok    no draft URLs; every slug is settled
  ok    post counts 106 of 280 (URLs as 23)
  WARN  the description did not fit, so the post goes out without it
  ok    no markdown left; X renders none of it
  ok    no template scaffolding left
  ok    no Unicode pseudo-bold
  ok    checked without writing (x-devto-publishing-kit.txt left alone)

--- x-devto-publishing-kit.txt ---
Streamline Publishing with a Claude Code Skill

https://dev.to/gde/streamline-publishing-with-a-claude-code-skill-1bdn

GitHub: https://github.com/xbill9/publishing-kit

compose link (opens the composer filled in; posts nothing):
https://x.com/intent/post?text=Streamline%20Publishing%20with%20a%20Claude%20Code%20Skill%0A%0A...
```

`--site bluesky` gives the same post, counted 169 of 300. The compose link opens the site's composer with the text in it, and nothing is posted until Post is pressed.

---

#### Step 7 — Count the Way Each Site Counts

The limits come from each site's own source. Bluesky's post schema, `app.bsky.feed.post`, allows 300 graphemes and 3,000 bytes. X's counting library, twitter-text, allows 280 weighted characters and counts every URL as 23.

Both composers were then read with the same post, a 46-character title, two newlines and a 106-character URL:

| | Bluesky | X |
| --- | --- | --- |
| Counter after the paste | 221 left of 300 | 72 of 280, computed from how far the counter circle filled |
| The 106-character URL counted as | 31 | 23 |
| `make-short.py` counts | 154 | 72 |

X's 72 is 46 for the title, 2 for the newlines, 23 for the URL, and 1 for a space the composer adds after a trailing URL. `make-short.py` counts that space too.

Bluesky shortens a link to its host and the start of its path. That rule was seen on one URL, so `make-short.py` counts every URL at its full length, and a post that fits there fits on Bluesky.

When the description does not fit, it is dropped, and the run warns. The run fails only when the title and links alone are over the limit.

---

#### 🔎 Tip: A Post Link Can Answer 200 and Still Be Missing

Once a post is live, its URL goes in `links.txt` as `bluesky =` or `x =`, and `check-links.py` checks it with everything else. Both sites answer 200 for any post address, a made-up one included, so the check asks each site's public API:

```
https://bsky.app/profile/did:plc:hoj627nc4fjm2bnpxnpj5uj6/post/3n5rc5uq4yc2o
  page answered 200; public API answered 200; verdict: ok
https://bsky.app/profile/did:plc:hoj627nc4fjm2bnpxnpj5uj6/post/3zzzzzzzzzzzz
  page answered 200; public API answered 400; verdict: HTTP 400 from the site's public API (...): no such post
https://x.com/jack/status/20
  page answered 200; public API answered 200; verdict: ok
https://x.com/jack/status/1
  page answered 200; public API answered 404; verdict: HTTP 404 from the site's public API (...): no such post
```

Bluesky's API is `getPostThread`, and a handle in the URL is turned into the account's DID first. X's is its oEmbed endpoint at `publish.x.com`.

---

#### Compare and Contrast

| | LinkedIn post | Bluesky | X |
| --- | --- | --- | --- |
| Limit | 3,000 characters | 300 graphemes | 280 weighted |
| A link counts as | its length | 31 for a 106-character URL in the composer | 23 |
| Image | the cover, uploaded | a link card built from the page | no card in the composer |
| Draft | the composer | the compose link | the compose link |
| Script | `make-linkedin.py` | `make-short.py --site bluesky` | `make-short.py --site x` |

All three posts share one set of link and plain-text checks, which live in `make-linkedin.py` and are called by `make-short.py`.

---

#### So, Which One?

Run the research-kit audit before the article is published, and pass its records to the pre-flight. The build then fails on any number the audit disputes until it is fixed or explained under `## DISPUTED`.

Post to all three short-post sites from the same `links.txt`. LinkedIn takes the full announcement with the cover. Bluesky and X take the title, the link and the repo, with a link card on Bluesky carrying the cover.

---

#### Summary

The goal of this article was to show what the publishing kit does, how it uses a research-kit audit, and how it writes posts for Bluesky and X. The key to the solution was keeping every check in scripts that exit non-zero, and taking each site's limits from its own source and its own composer. The results were:

- 🟢 One markdown article becomes a checked file for each site, from one pre-flight command.
- 🟢 With research-kit's audit records as evidence, the worked example failed on 3 disputed numbers, and passed once each one had a reason in the ledger.
- 🟢 `make-short.py` matched both composers: 72 on X, and 154 at full length on Bluesky, whose composer counted the post at 79 with its shortened link.
- 🟢 A made-up post on either site now fails the link check, through each site's public API.
- ⚠️ No post has been made through the new route yet, on either site.
- ⚠️ X showed no link card in the composer, and what a posted tweet shows has not been checked.
- ❌ Bluesky's link shortening was seen on one URL only, so the script counts links at full length.

Scope: one Linux machine on 2026-12-29, the publishing kit at 0.41.0 and research-kit at 1.3.1, with 98 unit tests passing. The audit records are the 2026-11-16 research-kit runs on the kit's own article, checked here with the current `check-facts.py`. The composer readings are one post on each site in a signed-in browser, read and closed without posting. The limits are from Bluesky's lexicons at atproto `6470e09` and twitter-text's `config/v3.json`, a repository last pushed on 2024-04-26.

The strategy for publishing one checked article to every site, with the numbers audited first, was validated with an incremental step by step approach.

---

#### References

- [publishing-kit on GitHub](https://github.com/xbill9/publishing-kit)
- [research-kit on GitHub](https://github.com/xbill9/claude-research-skills)
- [Streamline Publishing with a Claude Code Skill](https://dev.to/gde/streamline-publishing-with-a-claude-code-skill-1bdn)
- [Auditing a Technical Article with Claude Code Research Skills](https://dev.to/xbill/auditing-a-technical-article-with-claude-code-research-skills-476h)
- [Bluesky post record lexicon](https://github.com/bluesky-social/atproto/blob/main/packages/api/lexicons/app/bsky/feed/post.json)
- [twitter-text counting configuration](https://github.com/twitter/twitter-text/blob/master/config/v3.json)

Hope you enjoyed it!
