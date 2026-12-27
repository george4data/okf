# Making your own profile

A profile is one YAML file that names the types in a domain. No code is needed.

```yaml
name: hiring
title: Hiring
description: Roles, candidates and interview notes.
extends: worklog              # optional: start from another profile
omit: [Conversation]          # optional: drop types you inherited
types:
  Role:
    folder: roles
    purpose: One open position and what it needs
    color: "#6366f1"
    body: [Must have, Nice to have]
    fields:
      x-okf-state: { kind: choice, values: [open, filled, closed], closed: [filled, closed], default: open, show: true }
  Interview:
    folder: interviews
    purpose: One conversation with a candidate; never edited later
    dated: x-okf-date         # file name starts with this date
    fields:
      x-okf-date: { kind: date, required: true, show: true }
```

```bash
python3 "$OKF" init --profile hiring.yaml --bundle <dir>
```

The file is copied to `<dir>/.okf/profiles/`, so it travels with the bundle. Edit
that copy from then on. Repeat `--profile` to combine several; if two define the
same type, their fields are merged.

| Key | Meaning |
|---|---|
| `scan` | `true` if the domain is code, so `create` starts from `okf scan` |
| `folder`, `purpose`, `color` | Where the type lives, what it is for, its colour in the viewer |
| `body` | Suggested headings |
| `dated` | The date field to put at the front of file names |
| `fields.<key>.kind` | `choice` (with `values`), `date`, `actor`, `actors` or `text` |
| `closed` | For `x-okf-state`: values that mean the work is over, so `okf due` leaves it out |
| `default`, `required`, `show` | Filled in by `add`; refused if missing; shown in `index.md` |

Field names must start with `x-` (§4.1), and `x-okf-` is the convention here.
`okf add` and `okf set` refuse values that do not fit. `okf validate` only warns,
because another OKF tool may have written the file and it is still valid OKF.
