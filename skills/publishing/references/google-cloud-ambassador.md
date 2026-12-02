# Google Cloud Ambassador Articles, measured

**Optional, and Google Cloud Ambassadors only.** Ambassadors publish technical
articles in a moderated category on the Google Developer forums,
[discuss.google.dev](https://discuss.google.dev/), and the posts count toward
the annual Ambassador contributions. Everything below was established on
2026-11-30 and 2026-12-01, filing
`article/ambassador-adk2-a2a-changes.md` from `xbill9/multi-agent-loop`.

This destination is a **separate article**, written for the program; the copy
from dev.to is not reused. The program's own email states that an article
posted anywhere else on the Google forums is turned down as a duplicate. dev.to,
Medium, Substack and LinkedIn are other sites, and the program's rules do not
mention them.

## The program's rules

From the program email (2026-11-25) and its three-page *Step-by-Step Article
Publishing Guide*, paraphrased:

| Rule | What it means for the kit |
| --- | --- |
| Draft in a Google Doc, then have a teammate review it for accuracy and freshness | The Doc is the approved copy. Fix things there first. |
| **Share the Doc with `ambassador@google.com` before posting** (program email 2026-12-02: required for every article, and for drafts already on the platform; nothing is published without it) | Drive `share_file`, role `commenter` so the team can comment and suggest. Check with `get_file_permissions`: it lists `ambassador` as a group. Record the share date in `<article>.links.txt`. |
| Paste the approved text into the forum without changing its core content | The forum body must equal the reviewed Doc. |
| Call it an **article**, never a **blog** (Google marketing guidelines) | `grep -i blog` the draft. |
| No spam, promotion or solicitation | No calls to action, no "follow me". |
| External links only to entirely free resources or official Google documentation; links to paid sites or commercial products are rejected | GitHub, `*.github.io`, `codelabs.developers.google.com`, `cloud.google.com/*/docs`, `google.github.io/adk-docs` and `a2a-protocol.org` are the links in the first submission; its review outcome is not yet known. Leave out links to the author's dev.to, Medium or Substack copies. |
| Follow "official Googler article formatting best practices" for grammar, punctuation, structure and tone | The guide names no style guide. Applied here as the Google developer documentation style guide: sentence-case headings, the serial comma, no emoji. **This is an inference**, and it overrides `house-style.md` for this destination only. |
| At least one tag | Enforced by the category; see below. |
| Moderator review targets 24 hours, business hours Central Time, Monday to Friday; Friday-evening submissions wait for Monday | Five or six automated AI triage agents also scan every post and edit. |
| **An edit after approval sends the post back through the triage scans** | Get the text right before submitting. |

## One-time access

1. Sign in to discuss.google.dev with SSO and click **Join Google Cloud**
   (membership shows as the `google_cloud_member` group).
2. Add a row (name, email, forum username, profile URL) to the program's
   *Ambassador Article users* sheet, linked from the program email.
3. Wait for the team to add the account to the `cloud_ambassadors` group. Before
   that, **the category is invisible**: it is missing from `/site.json`, and
   there is no New Topic button and no error. MEASURED 2026-11-30: the account
   had joined Google Cloud and was in the sheet, and still saw no Ambassador
   category until the group was added a day later.

Check access from a signed-in tab:

```js
const j = u => fetch(u, {headers: {Accept: 'application/json'}}).then(r => r.json());
const me = await j('/session/current.json');
const site = await j('/site.json');
({groups: me.current_user.groups.map(g => g.name).filter(n => /amb/i.test(n)),
  cat: site.categories.filter(c => /ambassador/i.test(c.name))})
```

With access: group `cloud_ambassadors`, and category **253**, *Google Cloud
Ambassador Articles*, slug `cloud-ambassador-articles`, parent 184 (*Community
Articles* under *Google Cloud*), `permission: 1` (can create),
`minimum_required_tags: 1`.

## Tags

The category allows one tag group, **Cloud Ambassadors**, and nothing else.
Opening the composer's tag chooser in category 253 listed exactly eight:

`ai-ml`, `security`, `infrastructure`, `application-modernization`,
`data-and-analytics`, `data-management`, `google-cloud-ambassador`, `workspace`

Product tags that exist elsewhere on the forum (`cloud-run`, `agent-platform`,
`bigquery`) are not offered here. `/tags/filter/search.json?categoryId=253`
returned nothing for any query, and `/tag_groups/...` answered 500 to a
non-admin, so read the list from the chooser.

## The Google Doc review copy

- **Create it from the markdown in one call:** Drive `create_file` with
  `contentMimeType: text/markdown` converts to a Google Doc. Headings, both
  tables, all fenced code blocks (as code blocks) and links came through.
- **Inline code becomes Roboto Mono text, with no code mark.** 214 runs in this
  article. Pasting the Doc into the forum's editor may therefore lose inline code
  (not tested). **Paste the markdown file instead.** The text is identical, so it
  is still the approved content.
- **A Google Doc cannot be replaced by a new upload.** MEASURED 2026-11-30: Drive
  `upload_file_revision` on the Doc answered *"Uploading a revision to a Google
  Native file type is not supported."* Edit it in place through the Docs API:
  `replaceAllText` for text that sits in one font, and `insertText` at computed
  indices for punctuation next to inline code.
- **Inserted text takes the font of the character before it.** A comma inserted
  right after `make_text_part` came out in Roboto Mono. Follow each such insert
  with `updateTextStyle` on the inserted range, `textStyle: {}` and
  `fields: "weightedFontFamily"`, which clears it back to the paragraph font.
  Compute indices in UTF-16 units: emoji count as 2.
- Renaming the Doc with Drive `update_file` keeps the link.

## Filing the topic

The forum is **Discourse**, and the composer is a rich-text ProseMirror editor
(`.ProseMirror.d-editor-input`). Typing or pasting 11 KB into it is the slow,
lossy route. Open the composer through Discourse's own service with the markdown
as the body; the model keeps the raw markdown and the editor renders it:

```js
const md = await (await fetch(RAW_GITHUB_URL_OF_THE_MD, {cache: 'no-store'})).text();
const [first, ...rest] = md.split('\n');
const title = first.replace(/^# /, ''), body = rest.join('\n').replace(/^\n+/, '');
const composer = Discourse.__container__.lookup('service:composer');
await composer.open({action: 'createTopic', draftKey: 'new_topic',
                     categoryId: 253, title, topicBody: body});
composer.model.set('tags', ['ai-ml', 'google-cloud-ambassador']);
// then: composer.model.reply === body, title === title, categoryId === 253
```

The page's CSP allowed `fetch` of `raw.githubusercontent.com` (200), so commit and
push the markdown first and the browser reads the exact committed bytes.

**Check before submitting.** `composer.model.reply === body` was true (11,043
characters), and the rendered editor's element counts matched the markdown's
own counts: 2 tables, 12 `pre`, 137 `code` (125 inline + 12 inside `pre`), 8
`h4`, 8 `hr`, 14 `li`, 10 links. A count that differs points at markup the
editor did not parse.

**Submit** is the composer's *Create Topic* button. It answers with a modal:
*"We've received your new post but it needs to be approved by a moderator before
it will appear."* The topic is not public yet and has no URL to record. Confirm
it from the queue, which returns the stored markdown:

```js
const p = (await (await fetch('/posts/<username>/pending.json',
           {headers: {Accept: 'application/json'}})).json()).pending_posts;
// [{title, category_id: 253, created_at, raw_text, topic_url, ...}]
```

`raw_text` equalled the committed body. Record the submission time and tags in
`<article>.links.txt`, and the topic URL once it is approved.

## The API

Every Discourse page has a JSON form (`.json` suffix or `Accept:
application/json`). With the browser session cookie, these answered:

| Endpoint | Returns |
| --- | --- |
| `/session/current.json` | user, groups, trust level |
| `/site.json` | every visible category with `permission` and tag rules |
| `/c/253/show.json` | the category: `allowed_tag_groups`, `minimum_required_tags` |
| `/u/<username>/activity/topics.json` | the user's topics |
| `/posts/<username>/pending.json` | posts awaiting moderation, with `raw_text` |
| `/g/cloud_ambassadors/activity/posts.json` | the group's posts |

Creating a topic over the API would be `POST /posts.json` (`title`, `raw`,
`category`, `tags[]`); not exercised, the composer was used.

**No key for scripts, at trust level 1.** MEASURED 2026-12-01: the user API is
enabled, but `/user-api-key/new` with a real RSA public key showed *"Sorry, you do
not have the required trust level to access the user API"* for a trust-level-1
account. Loading that page creates nothing; only its Authorize button does. The
required level is a site setting that non-admins cannot read. Admin API keys
(`Api-Key` + `Api-Username`) come only from site admins. Until either changes,
the signed-in browser session is the API.
