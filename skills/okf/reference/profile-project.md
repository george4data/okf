# Guide: project bundles (`project` profile)

For one or more projects: plans, status over time, decisions, risks and people.

```bash
python3 "$OKF" init --profile project --bundle <dir> --title "<name>"
python3 "$OKF" profile project        # every type, its headings and its fields
```

Add `--repo <code>` if concepts will cite code, or `--profile code` as well to
document the code in the same bundle.

## Two kinds of page

| Kind | Types | Rule |
|---|---|---|
| **Current** | Project, Milestone, Task, Risk, Person | One page each. Update it with `okf set` so it always describes today |
| **Dated** | Meeting, Status Update | One page per event, never edited later. File names start with the date |

Plans and decisions sit in between. Fix a typo in place, but when one is
*replaced*, write a new page, then mark the old one:

```bash
python3 "$OKF" set plans/launch-v1 --bundle <dir> --status deprecated \
  --set superseded_by=/plans/launch-v2.md
```

Retrieval then follows the replacement, and the old reasoning is still there.

## Recording a status update or meeting

1. Read the Project page and the previous update, so that you record changes.
2. Add the dated page, citing where the information came from.
3. Update every current page it changes: project state and health, tasks,
   risks. A meeting note alone changes nothing that a later reader will find.
4. Link both ways: the meeting to its tasks and decisions, and those to it.
5. Run `okf finish`, then log it for that project:
   `okf log --in projects/<name> --kind Update --message "..."`. This keeps one
   `log.md` per project, next to the bundle's own.

For a batch, or notes that touch existing pages, `okf capture` does steps 2 to 4
in one call and stops duplicates: see [`profile-worklog.md`](profile-worklog.md).

```bash
python3 "$OKF" add --bundle <dir> --data - <<'JSON'
{"type": "Meeting", "title": "Launch review", "x-okf-date": "2026-12-01",
 "description": "Moved launch to 20 January because the audit is late.",
 "x-okf-attendees": ["human:dana", "human:lee"],
 "sources": [{"id": "notes", "resource": "Dana's meeting notes, 2026-12-01"}],
 "body": "# Decisions\n\nLaunch moves to 20 January.[^notes]\n"}
JSON
```

## Answering "where are we?"

```bash
python3 "$OKF" since 2026-12-01 --bundle <dir> --about projects/launch
python3 "$OKF" due --bundle <dir> --about projects/launch
```

`since` shows what was added, what changed (`state: waiting → done`), and log
entries. It compares with git, so commit the bundle regularly. `due` shows what
is late, due soon, waiting, or past its recheck date. `--about` limits both to a
concept and those linked with it, so link tasks and meetings to their project.

## Rules

- **`status` is about the page, `x-okf-state` is about the work.** A finished
  task is still `status: stable`. Setting `status: done` would hide it.
- **`x-okf-due` is the deadline; `stale_after` is when to look again.**
- Record only the owners, dates and health that somebody stated. If nobody named
  an owner, leave the field out and list it under open questions.
- People are written `human:<name>` (§7). Use one spelling per person, and give
  people who come up often a Person page.
