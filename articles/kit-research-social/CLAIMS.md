# Claim ledger

Evidence for every number in `devto-kit-research-social.md` is in `evidence/`, each file headed with
when and how it was captured. All runs are from 2026-12-29 on one Linux machine.

| Claim | Evidence |
| --- | --- |
| publishing kit 0.41.0, research-kit 1.3.1, the skill list | `install.txt` |
| pre-flight on the kit's own article: seven checks pass, LinkedIn's 3000 | `preflight-live.txt` |
| 98 unit tests | `tests.txt` |
| worked example: 4 traced, 3 cited from the log, then 3 disputed, exit 1 | `research-kit-check-facts.txt` |
| the same example with `## DISPUTED` rows: 3 disputed with a caveat, exit 0 | `research-kit-noted.txt` |
| verdict counts 15 / 6 / 5, record E3, audit runs dated 2026-11-16 | `research-kit-example.txt` |
| 300 graphemes, 3,000 bytes, 280 weighted, URLs 23, atproto 6470e09, 2024-04-26 | `limits-sources.txt` |
| 221 left, 154 graphemes, 106-character URL counted 31, 79 counted | `composer-readings.txt` |
| X counter 72 of 280 (computed from the circle), 46 + 2 + 23 + 1 | `composer-readings.txt` |
| X post 106 of 280, Bluesky post 169 of 300 | `make-short.txt` |
| real and made-up posts: 200 / 400 on Bluesky, 200 / 404 on X | `post-api-check.txt` |

The research-kit audit records are the 2026-11-16 runs in claude-research-skills
`examples/publishing-kit-article/`, read with the current `check-facts.py`. They are quoted as
plain text in `research-kit-example.txt` and are not part of this article's evidence set.
