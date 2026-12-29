---
title: "One Claude Code Setup on Every Machine: Sync Your Own Skills, Pin Everyone Else's"
published: false
description: "claudesync keeps CLAUDE.md, settings, memories and your own skills in one private git repo, and pins third-party skills to a commit with pollen. A step by step guide with two machines."
tags: claude, ai, git, productivity
cover_image: https://raw.githubusercontent.com/xbill9/publishing-kit/main/articles/claudesync-pollen/devto-cover.25cc15e6.jpg
---

Claude Code keeps its setup in `~/.claude`: your global instructions, your settings, your skills, and the memories Claude writes as it works. Each machine has its own copy, and each copy drifts.

This article provides a step by step guide to claudesync, a template repo with one shell script that keeps that setup the same on every machine. Your own files live in a private git repo. Skills published by other people are pinned to a commit with [pollen](https://github.com/groupbees/pollen), a command line tool that installs Agent Skills from a list in `pollen.yaml`.

https://github.com/xbill9/claudesync

---

#### What Is Kept, and How?

Three kinds of files need three kinds of handling:

| part | in the repo | in `~/.claude` |
| --- | --- | --- |
| `CLAUDE.md`, `settings.json`, `statusline-command.sh` | the files | copied |
| memories | `memory/<project>/` | linked to the repo |
| your own skills | `skills/<name>/` | linked to the repo |
| third-party skills | a pin in `pollen.yaml` | installed by pollen |
| key files | names only, in `keys.list` | you put them there |

A link means an edit in `~/.claude` is already an edit in the repo. The three top-level files are copied because Claude's Edit tool refuses to write through a link:

```plaintext
Refusing to write .../link.md: it is a symbolic link. Write to the link's target path instead: .../real.md.
```

For the copied files, sync stores a hash of what it last wrote. A file that no longer matches its hash was edited on this machine, so it goes into the repo.

`settings.local.json` stays on its own machine, and key values never enter the repo.

---

#### At This Point You Should Have…

- Claude Code, with a `~/.claude` directory
- `git`, `python3`, and the GitHub CLI `gh`, logged in
- Linux, or GNU `coreutils` on macOS
- `pollen`, for third-party skills: `pip install pollen-skills`

The examples use pollen 0.9.0 and two home directories, called the desktop and the laptop here.

---

#### Step 1 — Make a Private Copy

```bash
gh repo create my-claude --private --template xbill9/claudesync --clone
cd my-claude
```

Keep `--private`. Sync commits your instructions and memories, and those describe your machines and projects.

---

#### Step 2 — Sync the First Machine

The desktop starts with a `CLAUDE.md`, a `settings.json`, one memory folder, and one skill called `release-notes`:

```plaintext
$ ./claudesync sync
== adopt local memories and skills
  backed up ~/.claude/projects/-home-me-shop/memory -> ~/.claude/backups/claudesync-20261229-175324
  adopted ~/.claude/projects/-home-me-shop/memory
  backed up ~/.claude/skills/release-notes -> ~/.claude/backups/claudesync-20261229-175324
  adopted ~/.claude/skills/release-notes
== local edits
  saved CLAUDE.md (new to the repo)
  saved settings.json (new to the repo)
== git
  at 9afa49f sync from pika 20261229-175324
== update ~/.claude
  linked skills/claudesync
== pollen
  + pollen  https://github.com/groupbees/pollen@54c956e9325043cf78b5021e5e629a3442b56704 skills/pollen
  1 skill in ~/.claude/skills: 1 added
== keys
  all key files present
```

"Adopted" means the folder moved into the repo and a link took its place. The template also brings two skills: `claudesync`, which teaches Claude Code this workflow, and pollen's own skill, which teaches it to edit `pollen.yaml`.

---

#### Step 3 — Sync the Second Machine

The laptop already has a different `CLAUDE.md`, different settings, and its own memory for the same project:

```bash
gh repo clone <you>/my-claude
cd my-claude
./claudesync sync
```

The lines that differ from the first machine:

```plaintext
  merged 1 index line(s) from ~/.claude/projects/-home-me-shop/memory/./MEMORY.md
  adopted ~/.claude/projects/-home-me-shop/memory
== local edits
  backed up ~/.claude/CLAUDE.md -> ~/.claude/backups/claudesync-20261229-175328
  backed up ~/.claude/settings.json -> ~/.claude/backups/claudesync-20261229-175328
  settings: kept repo value of model
  merged settings.json
```

On a machine's first sync, the repo's `CLAUDE.md` wins and the old one goes to the backup folder. Settings are merged. The desktop allowed `git status`, the laptop allowed `npm test`, and the result allows both:

```json
{
  "model": "opus",
  "permissions": {
    "allow": [
      "Bash(git status:*)",
      "Bash(npm test:*)"
    ]
  }
}
```

The laptop had `"model": "sonnet"`. When both sides set the same single value, the repo's value stays, and sync prints a line saying so.

`MEMORY.md`, the index Claude reads at the start of a session, keeps the lines from both machines:

```plaintext
- [Deploy day](deploy-day.md) — Tuesdays
- [Test database](test-db.md) — start it first
```

One more sync on the desktop, and it has the laptop's memory and permission too.

---

#### Step 4 — Change Something

Add a line to `~/.claude/CLAUDE.md` on the desktop, and `status` reports it:

```plaintext
$ ./claudesync status
== files
  CLAUDE.md DIFFERS (run sync)
  settings.json same
  statusline-command.sh none
```

Sync on the desktop prints `saved CLAUDE.md`. Sync on the laptop prints `wrote CLAUDE.md`, and the new line is there.

Deleting works the same way. Remove `skills/release-notes` from the repo on the laptop and sync both machines, and each one drops its link:

```plaintext
  unlinked ~/.claude/skills/release-notes (gone from the repo)
```

---

#### Why Pin Third-Party Skills?

A skill copied into your repo goes stale. If a tool updates it in place, it changes your working tree on every machine and blocks the next `git pull`.

With pollen the repo holds one entry per source: the address, the commit, and the paths to take. Every machine installs the same skills from the same commit.

My own setup has 28 skills from pollen, 1,095 files in all. In the repo they are two sources in `pollen.yaml`.

---

#### Step 5 — Add a Third-Party Skill

`pollen show` lists what a source provides, with the commit to pin:

```bash
pollen show https://github.com/aws/agent-toolkit-for-aws
```

AWS's toolkit lists 230 skills. The second entry in this `pollen.yaml` takes one of them:

```yaml
targets:
  - ~/.claude/skills
repos:
  - repo: https://github.com/groupbees/pollen
    revision: 54c956e9325043cf78b5021e5e629a3442b56704  # v0.9.0
    paths:
      - path: skills
  - repo: https://github.com/aws/agent-toolkit-for-aws
    revision: 1a17cf723718e6c649c75e6fdac36d1195350fcd  # main, 2026-12-29
    paths:
      - path: skills/specialized-skills/ocr-document-processing-skill
```

Check the file, then sync:

```plaintext
$ make lint
sh -n claudesync
shellcheck claudesync
pollen validate --pinned --config-only -c pollen.yaml
pollen.yaml: ok, 2 source(s)
lint OK
$ ./claudesync sync
...
== pollen
  + ocr-document-processing-skill  https://github.com/aws/agent-toolkit-for-aws@1a17cf723718e6c649c75e6fdac36d1195350fcd skills/specialized-skills/ocr-document-processing-skill
  = pollen                         https://github.com/groupbees/pollen@54c956e9325043cf78b5021e5e629a3442b56704 skills/pollen
  2 skills in ~/.claude/skills: 1 added, 1 unchanged
```

The skill is installed, and the repo's `skills/` folder still holds only your own. The next sync on the laptop installs the same commit there.

---

#### 🔎 Tip: Keep the `targets` Line

Without `targets`, pollen installs into `.claude/skills` and `.agents/skills` under the directory it runs in, which here is the repo itself. With `~/.claude/skills` as the target, the skills go where Claude Code reads them on every machine.

---

#### How Do They Share One Folder?

Your linked skills and pollen's installed skills sit side by side in `~/.claude/skills`. Pollen records what it installed in `.pollen.json`. claudesync reads that list and leaves those skills out of the repo.

If the format of that file is unknown, sync stops before it changes anything. If one of your skills has the same name as one from pollen, sync reports the clash.

---

#### 🔎 Tip: Leave Pollen's Copies Alone

A line added by hand to an installed `SKILL.md` is gone after the next sync. Pollen marks the skill with `~` and restores the pinned version:

```plaintext
  2 skills in ~/.claude/skills: 1 updated, 1 unchanged
```

To change a third-party skill, write your own under a different name.

---

#### Step 6 — Move a Pin Forward

`pollen outdated` compares each pin with the source's releases, and `autoupdate --freeze` rewrites the file. Here is a pin on pollen v0.8.0:

```plaintext
$ pollen outdated -c pollen.yaml
https://github.com/groupbees/pollen  b4c59948 (v0.8.0)  -> v0.9.0
$ pollen autoupdate --freeze -c pollen.yaml
https://github.com/groupbees/pollen  b4c59948e06dfb51cb908ffbb894bd754a324c98 -> 54c956e9325043cf78b5021e5e629a3442b56704  # v0.9.0
pollen.yaml: 1 source(s) updated
```

The change is one line in `git diff`. Sync, and the other machines follow.

A branch name in place of a commit fails `make lint`:

```plaintext
Error: branch.yaml: 1 source(s) not pinned: https://github.com/groupbees/pollen@main. Pin each git `revision` to a full commit SHA, keeping the tag in a comment (`revision: <sha>  # v1.2.3`), and list each skill of a `well-known` source with its `digest`; `pollen autoupdate --freeze` writes both
```

---

#### Compare and Contrast

| | your own skill | third-party skill |
| --- | --- | --- |
| lives in | `skills/<name>/` in the repo | the publisher's repo |
| repo holds | every file | one pinned entry |
| in `~/.claude/skills` | a link | pollen's copy |
| edit it | in place, then sync | in the publisher's repo |
| update it | sync | move the pin, then sync |
| remove it | delete the folder, then sync | delete the entry, then sync |

---

#### So, Which One?

If you wrote it, put it in `skills/`. If someone else maintains it, pin it in `pollen.yaml`.

---

#### Summary

The goal of this article was to keep one Claude Code setup on every machine. The key to the solution was to store your own files in git and pin everyone else's with pollen. The results were:

- 🟢 One command saves local changes, pulls the other machines' changes, and updates `~/.claude`
- 🟢 Memories and permissions from two machines are merged, and replaced files are backed up
- 🟢 Every machine installs third-party skills from the same commit
- ⚠️ The repo has to be private, because it holds your memories and instructions
- ⚠️ Sync commits and pushes everything in the repo folder, so keep other files out of it
- ❌ Key values are never synced; `status` lists the key files a machine is missing

Scope: the examples ran on one Linux computer, with two separate home directories as the two machines and a private GitHub repo made from the template. Home directory paths are shortened to `~`. macOS was not tested.

The strategy for using claudesync and pollen for a shared Claude Code setup was validated with an incremental step by step approach.

---

#### References

- [claudesync](https://github.com/xbill9/claudesync)
- [pollen](https://github.com/groupbees/pollen)
- [Agent Toolkit for AWS](https://github.com/aws/agent-toolkit-for-aws)
