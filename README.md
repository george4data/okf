# okf

[![ci](https://github.com/george4data/okf/actions/workflows/ci.yml/badge.svg)](https://github.com/george4data/okf/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Give your agents a memory they can check.** `okf` records what a codebase, a
project or a pile of messages taught you, says where each fact came from, and
tells you when a source has changed.

It is an [Agent Skill](https://agentskills.io) for Claude Code, Codex, Cursor and
other hosts. It writes
[Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md)
(OKF) v0.3 *bundles*: folders of short, linked markdown pages. There is no
database or server, so git gives you history and review.

```mermaid
---
config:
  theme: base
  look: classic
  layout: grid
  htmlLabels: false
  fontFamily: "Geist, Inter, 'Helvetica Neue', Arial, sans-serif"
  themeVariables:
    background: "#f5f5f5"
    mainBkg: "#ffffff"
    primaryColor: "#ffffff"
    primaryTextColor: "#2d3142"
    primaryBorderColor: "#4f5d75"
    secondaryColor: "#e9ebf1"
    tertiaryColor: "#f0f0f1"
    lineColor: "#4f5d75"
    textColor: "#2d3142"
    edgeLabelBackground: "#f5f5f5"
    clusterBkg: "#f0f0f1"
    clusterBorder: "#bfc0c0"
  themeCSS: |
    .node tspan, .edgeLabel tspan, .cluster-label tspan { font-family: "Geist Mono", ui-monospace, Menlo, Consolas, monospace; font-size: 11px; }
    .node tspan[font-weight="bold"] { font-family: Geist, Inter, "Helvetica Neue", Arial, sans-serif; font-size: 14px; font-weight: 600; }
    .node tspan.text-outer-tspan { font-size: 14px; }
    .edgeLabel .label { transform: translate(0, -7px); }
    .edgeLabel text { text-anchor: middle; paint-order: stroke; stroke: #f5f5f5; stroke-width: 6px; stroke-linejoin: round; }
    .edgeLabel tspan { font-size: 10px; }
    .cluster-label tspan { font-size: 10px; letter-spacing: 0.14em; fill: #5a6580; }
    .legend tspan[font-weight="bold"] { fill: #2e5aa8 !important; font: 11px "Geist Mono", ui-monospace, Menlo, Consolas, monospace; }
    .legend tspan[font-style="italic"] { fill: #bf4520 !important; font-style: normal; }
    .cluster-label text { transform: translate(0, 8px); }
    .node rect, .cluster rect { rx: 6px; ry: 6px; }
    .edge-pattern-dotted { stroke-dasharray: 5 4; }
  flowchart:
    diagramPadding: 0
    padding: 13
    minNodeWidth: 180
    wrappingWidth: 1200
  grid:
    curve: rounded
    edgeCornerRadius: 8
    lineHops: arc
    columnGap: 84
    rowGap: 28
    containerPadding: 0
    titleGap: 8
    placements:
      body: {row: 0, column: 0}
      legend: {row: 1, column: 0}
      sources: {row: 0, column: 0}
      code: {row: 0, column: 0}
      talk: {row: 1, column: 0}
      docs: {row: 2, column: 0}
      mid: {row: 0, column: 1}
      bundle: {row: 0, column: 0}
      uses: {row: 0, column: 2}
      task: {row: 0, column: 0}
      chase: {row: 1, column: 0}
      moved: {row: 2, column: 0}
---
flowchart LR
    accTitle: What goes into an OKF bundle and what you get out
    accDescr: Code, messages and documents are recorded in one bundle of markdown files kept in git, where each claim cites its source. An agent then uses it to do a task, to see what to follow up, or to see what changed.
    subgraph canvas["One bundle, many sources, three questions"]
        subgraph body[" "]
            subgraph sources["WHAT YOU HAVE"]
                code["`**Code**
                a repo and its history`"]:::external
                talk["`**Conversations**
                email · chat · meetings`"]:::external
                docs["`**Documents**
                plans · papers · notes`"]:::external
            end
            subgraph mid[" "]
                bundle[("`**OKF bundle**
                markdown in git
                every claim
                cites its source`")]:::focal
            end
            subgraph uses["WHAT YOU ASK"]
                task["`**What must I know?**
                okf context`"]
                chase["`**What needs chasing?**
                okf due`"]
                moved["`**What changed?**
                okf since`"]
            end
        end
        legend["`▤ Source · *■ The bundle* · □ Question and its command`"]:::legend
    end
    style sources fill:none,stroke:none
    style mid fill:none,stroke:none
    style uses fill:none,stroke:none
    code e1@--> bundle
    talk e2@--> bundle
    docs e3@--> bundle
    bundle e4@--> task
    bundle e5@--> chase
    bundle e6@--> moved

    style canvas fill:#f5f5f5,stroke:#dcdde2
    style body fill:none,stroke:none
    classDef default fill:#ffffff,stroke:#2d3142,color:#2d3142
    classDef external fill:#e4e5ea,stroke:#4f5d75,color:#2d3142
    classDef focal fill:#faeae3,stroke:#bf4520,color:#2d3142,stroke-width:1.5px
    classDef legend fill:none,stroke:none,color:#4f5d75
```

[Use cases](#use-cases) · [Quick start](#quick-start) · [How to use it](#how-to-use-it) ·
[What to trust](#how-it-knows-what-is-still-true) · [Install](#install) · [Commands](#commands)

---

## Use cases

Each kind of knowledge has a *profile*: a set of page types with the fields they
need.

| You want to | Profile | Say to your agent | Then ask |
|---|---|---|---|
| Stop agents guessing how a codebase works | `code` | "Build an okf bundle for this repo" | "What must I know before changing refunds?" |
| Keep track of requests in email and chat | `worklog` | "Start a work log in ~/notes/work and capture this thread" | "What do I need to chase this week?" |
| Know where a project stands, and why | `project` | "Record this meeting in the launch project" | "What changed since 1 December?" |
| Build up research without losing sources | `research` | "Add this paper to my caching research" | "What supports that, and what disagrees?" |
| Record something else | [your own](skills/okf/reference/custom-profiles.md) | "Make a profile for hiring" | |

One bundle can use several profiles, for example a project together with its code.

**When not to use it.** An agent can read what the code plainly says, so record
what it cannot: rules, reasons, and things that look true but are not. For
searching thousands of raw documents, use a search index.

---

## Quick start

**1. Install.** In Claude Code:

```
/plugin marketplace add george4data/okf
/plugin install okf@okf
```

For Codex, Cursor and others, see [Install](#install).

**2. Create a bundle.** In the repo you want to document, ask "build an okf bundle
for this repo", or type the command for your host:

| Claude Code plugin | Claude Code skill, Cursor | Codex |
|---|---|---|
| `/okf:okf create` | `/okf create` | `$okf create` |

The rest of this page writes `/okf`.

**3. Use it.** Ask a question that the bundle should answer, or run
`/okf context how do refunds work`. To have agents look there without being told,
run `/okf pointer`, which adds a short note to `AGENTS.md`.

---

## How to use it

Whatever the profile, the work goes round the same loop:

```mermaid
---
config:
  theme: base
  look: classic
  layout: grid
  htmlLabels: false
  fontFamily: "Geist, Inter, 'Helvetica Neue', Arial, sans-serif"
  themeVariables:
    background: "#f5f5f5"
    mainBkg: "#ffffff"
    primaryColor: "#ffffff"
    primaryTextColor: "#2d3142"
    primaryBorderColor: "#4f5d75"
    secondaryColor: "#e9ebf1"
    tertiaryColor: "#f0f0f1"
    lineColor: "#4f5d75"
    textColor: "#2d3142"
    edgeLabelBackground: "#f5f5f5"
    clusterBkg: "#f0f0f1"
    clusterBorder: "#bfc0c0"
  themeCSS: |
    .node tspan, .edgeLabel tspan, .cluster-label tspan { font-family: "Geist Mono", ui-monospace, Menlo, Consolas, monospace; font-size: 11px; }
    .node tspan[font-weight="bold"] { font-family: Geist, Inter, "Helvetica Neue", Arial, sans-serif; font-size: 14px; font-weight: 600; }
    .node tspan.text-outer-tspan { font-size: 14px; }
    .edgeLabel .label { transform: translate(0, -7px); }
    .edgeLabel text { text-anchor: middle; paint-order: stroke; stroke: #f5f5f5; stroke-width: 6px; stroke-linejoin: round; }
    .edgeLabel tspan { font-size: 10px; }
    .cluster-label tspan { font-size: 10px; letter-spacing: 0.14em; fill: #5a6580; }
    .legend tspan[font-weight="bold"] { fill: #2e5aa8 !important; font: 11px "Geist Mono", ui-monospace, Menlo, Consolas, monospace; }
    .legend tspan[font-style="italic"] { fill: #bf4520 !important; font-style: normal; }
    .cluster-label text { transform: translate(0, 8px); }
    .node rect, .cluster rect { rx: 6px; ry: 6px; }
    .edge-pattern-dotted { stroke-dasharray: 5 4; }
  flowchart:
    diagramPadding: 0
    padding: 13
    minNodeWidth: 190
    wrappingWidth: 1200
  grid:
    curve: rounded
    edgeCornerRadius: 8
    lineHops: arc
    columnGap: 64
    rowGap: 48
    containerPadding: 0
    titleGap: 8
    placements:
      body: {row: 0, column: 0}
      legend: {row: 1, column: 0}
      record: {row: 0, column: 0}
      check: {row: 0, column: 1}
      save: {row: 0, column: 2}
      ask: {row: 1, column: 2}
      work: {row: 1, column: 1}
      notice: {row: 1, column: 0}
---
flowchart LR
    accTitle: The working loop of a bundle
    accDescr: Record knowledge, check it against its sources, save it in git, ask it for what a task needs, do the work, then find out what the work made out of date and record that again.
    subgraph canvas["Keep it true while the work goes on"]
        subgraph body[" "]
            record["`**1 · Record**
            okf add · set · capture`"]:::focal
            check["`**2 · Check**
            okf verify --stamp`"]
            save["`**3 · Save**
            okf finish · git commit`"]
            ask["`**4 · Ask**
            okf context · due · since`"]
            work["`**5 · Work**
            you and your agents`"]:::external
            notice["`**6 · Notice**
            okf state dirty`"]
        end
        legend["`*■ Where judgment goes in* · □ Toolkit step · ▤ Outside the bundle · ⇢ Only what changed`"]:::legend
    end
    record --> check --> save --> ask --> work --> notice
    notice -.-> record

    style canvas fill:#f5f5f5,stroke:#dcdde2
    style body fill:none,stroke:none
    classDef default fill:#ffffff,stroke:#2d3142,color:#2d3142
    classDef external fill:#e4e5ea,stroke:#4f5d75,color:#2d3142
    classDef focal fill:#faeae3,stroke:#bf4520,color:#2d3142,stroke-width:1.5px
    classDef legend fill:none,stroke:none,color:#4f5d75
```

The skill runs these steps for you. The toolkit does what is mechanical, and the
agent spends its effort on step 1: deciding what is worth recording.

### Document a codebase

```
/okf create           # once
/okf context ...      # before a change: what should I know?
/okf update           # after changes: only the pages whose sources changed
/okf verify           # any time, or in CI: is it still true?
```

The bundle goes in `docs/knowledge`, next to the code. `create` first scans the
repo without a model, then writes about 20–50 pages. Use `--quick` for the scan
only, or `--deep` for 60–150 or more pages, down to single modules and rules.
[Guide](skills/okf/reference/profile-code.md)

### Follow up on email, chat and meetings

```
/okf capture          # paste messages, or point it at an export
/okf due              # late, due soon, waiting on somebody
/okf since 2026-12-01 # what moved, for a status update
```

You can capture the same messages again safely. Each fact is checked before it is
written:

```mermaid
---
config:
  theme: base
  look: classic
  layout: grid
  htmlLabels: false
  fontFamily: "Geist, Inter, 'Helvetica Neue', Arial, sans-serif"
  themeVariables:
    background: "#f5f5f5"
    mainBkg: "#ffffff"
    primaryColor: "#ffffff"
    primaryTextColor: "#2d3142"
    primaryBorderColor: "#4f5d75"
    secondaryColor: "#e9ebf1"
    tertiaryColor: "#f0f0f1"
    lineColor: "#4f5d75"
    textColor: "#2d3142"
    edgeLabelBackground: "#f5f5f5"
    clusterBkg: "#f0f0f1"
    clusterBorder: "#bfc0c0"
  themeCSS: |
    .node tspan, .edgeLabel tspan, .cluster-label tspan { font-family: "Geist Mono", ui-monospace, Menlo, Consolas, monospace; font-size: 11px; }
    .node tspan[font-weight="bold"] { font-family: Geist, Inter, "Helvetica Neue", Arial, sans-serif; font-size: 14px; font-weight: 600; }
    .node tspan.text-outer-tspan { font-size: 14px; }
    .edgeLabel .label { transform: translate(0, -7px); }
    .edgeLabel text { text-anchor: middle; paint-order: stroke; stroke: #f5f5f5; stroke-width: 6px; stroke-linejoin: round; }
    .edgeLabel tspan { font-size: 10px; }
    .cluster-label tspan { font-size: 10px; letter-spacing: 0.14em; fill: #5a6580; }
    .legend tspan[font-weight="bold"] { fill: #2e5aa8 !important; font: 11px "Geist Mono", ui-monospace, Menlo, Consolas, monospace; }
    .legend tspan[font-style="italic"] { fill: #bf4520 !important; font-style: normal; }
    .cluster-label text { transform: translate(0, 8px); }
    .node rect, .cluster rect { rx: 6px; ry: 6px; }
    .edge-pattern-dotted { stroke-dasharray: 5 4; }
  flowchart:
    diagramPadding: 0
    padding: 10
    minNodeWidth: 120
    wrappingWidth: 1200
  grid:
    curve: rounded
    edgeCornerRadius: 8
    lineHops: arc
    columnGap: 56
    rowGap: 40
    containerPadding: 0
    titleGap: 8
    placements:
      body: {row: 0, column: 0}
      legend: {row: 1, column: 0}
      known: {row: 0, column: 0}
      similar: {row: 0, column: 1}
      valid: {row: 0, column: 2}
      written: {row: 0, column: 3}
      seen: {row: 1, column: 0}
      unsure: {row: 1, column: 1}
      refused: {row: 1, column: 2}
---
flowchart LR
    accTitle: How okf capture avoids duplicates
    accDescr: A fact already recorded from the same message is skipped. One that may match an existing page is not written until somebody decides. One that is invalid or looks like a secret is refused. Everything else is written.
    subgraph canvas["What happens to each fact you capture"]
        subgraph body[" "]
            known{"`**Already**
            **recorded?**`"}
            similar{"`**Like a page**
            **you have?**`"}
            valid{"`**Valid, and**
            **no secret?**`"}
            written(["`**added**
            or updated`"])
            seen(["`**seen**
            skipped`"]):::subtle
            unsure["`**unsure**
            same page, or new?`"]:::focal
            refused(["`**refused**
            says why`"]):::subtle
        end
        legend["`◇ Check · ⬭ Outcome · *■ You or the agent decide, then send it again*`"]:::legend
    end
    known -->|NO| similar
    similar -->|NO| valid
    valid -->|YES| written
    known -->|YES| seen
    similar -->|MAYBE| unsure
    valid -->|NO| refused

    style canvas fill:#f5f5f5,stroke:#dcdde2
    style body fill:none,stroke:none
    classDef default fill:#ffffff,stroke:#2d3142,color:#2d3142
    classDef subtle fill:#ececec,stroke:#7a8399,color:#2d3142
    classDef focal fill:#faeae3,stroke:#bf4520,color:#2d3142,stroke-width:1.5px
    classDef legend fill:none,stroke:none,color:#4f5d75
```

Later messages about a task are added to its page with their date, so you can see
who said what. In `tasks/index.md`, a task looks like this:

> Get the signed contract from Lee - Lee promised it by 8 January. _(state: waiting, owner: dana, due: 2027-01-08, unverified)_

**Privacy.** The skill does not connect to email or chat. It works from text you
give it, or a connector your agent already has, and keeps summaries and message
ids. It refuses text that looks like a password or key, but only knows common
shapes. Git keeps what you commit, so keep a work log in a private place.
[Guide](skills/okf/reference/profile-worklog.md)

### Track a project

Say "record this meeting in the launch project". The meeting gets its own dated
page that is never edited later, and the pages for the project, its tasks and its
risks are updated to describe today. When a plan or decision is replaced, the old
page stays and points to the new one.

```
/okf since 2026-12-01 # state: waiting → done, new decisions, log entries
/okf due              # what is late, due soon or waiting
```

[Guide](skills/okf/reference/profile-project.md)

### Research a question

Start with the question. Each paper or page you read gets a note that keeps what
*it* says apart from what *you* think, and each finding cites the notes that
support it and those that disagree. [Guide](skills/okf/reference/profile-research.md)

### Something else

A profile is [one YAML file](skills/okf/reference/custom-profiles.md) that names
your page types and their fields. No code is needed.

---

## How it knows what is still true

This is a page. The facts are in the text, and the block at the top says where
they came from:

```markdown
---
type: Business Rule
title: Refund window
description: Customers can get a refund for 30 days after delivery.
sources:
  - id: check
    resource: repo:src/billing/refunds.py#L40-L88
    title: Refund check
    anchor: "def is_refundable"
not:
  - term: "the window starts at purchase"
    why: "the order page shows the purchase date next to the refund button"
    instead: "it starts at delivery"
---

# Rule

Refunds are allowed for 30 days after delivery.[^check]

[^check]: Refund check
```

`/okf verify` goes back to every cited source:

```mermaid
---
config:
  theme: base
  look: classic
  layout: grid
  htmlLabels: false
  fontFamily: "Geist, Inter, 'Helvetica Neue', Arial, sans-serif"
  themeVariables:
    background: "#f5f5f5"
    mainBkg: "#ffffff"
    primaryColor: "#ffffff"
    primaryTextColor: "#2d3142"
    primaryBorderColor: "#4f5d75"
    secondaryColor: "#e9ebf1"
    tertiaryColor: "#f0f0f1"
    lineColor: "#4f5d75"
    textColor: "#2d3142"
    edgeLabelBackground: "#f5f5f5"
    clusterBkg: "#f0f0f1"
    clusterBorder: "#bfc0c0"
  themeCSS: |
    .node tspan, .edgeLabel tspan, .cluster-label tspan { font-family: "Geist Mono", ui-monospace, Menlo, Consolas, monospace; font-size: 11px; }
    .node tspan[font-weight="bold"] { font-family: Geist, Inter, "Helvetica Neue", Arial, sans-serif; font-size: 14px; font-weight: 600; }
    .node tspan.text-outer-tspan { font-size: 14px; }
    .edgeLabel .label { transform: translate(0, -7px); }
    .edgeLabel text { text-anchor: middle; paint-order: stroke; stroke: #f5f5f5; stroke-width: 6px; stroke-linejoin: round; }
    .edgeLabel tspan { font-size: 10px; }
    .cluster-label tspan { font-size: 10px; letter-spacing: 0.14em; fill: #5a6580; }
    .legend tspan[font-weight="bold"] { fill: #2e5aa8 !important; font: 11px "Geist Mono", ui-monospace, Menlo, Consolas, monospace; }
    .legend tspan[font-style="italic"] { fill: #bf4520 !important; font-style: normal; }
    .cluster-label text { transform: translate(0, 8px); }
    .node rect, .cluster rect { rx: 6px; ry: 6px; }
    .edge-pattern-dotted { stroke-dasharray: 5 4; }
  flowchart:
    diagramPadding: 0
    padding: 10
    minNodeWidth: 120
    wrappingWidth: 1200
  grid:
    curve: rounded
    edgeCornerRadius: 8
    lineHops: arc
    columnGap: 56
    rowGap: 40
    containerPadding: 0
    titleGap: 8
    placements:
      body: {row: 0, column: 0}
      legend: {row: 1, column: 0}
      claim: {row: 0, column: 0}
      open: {row: 0, column: 1}
      same: {row: 0, column: 2}
      ok: {row: 0, column: 3}
      partial: {row: 1, column: 1}
      drifted: {row: 1, column: 2}
      fix: {row: 1, column: 3}
---
flowchart LR
    accTitle: How okf verify decides what is still true
    accDescr: A source that cannot be opened, such as a web page or an email, leaves the page unstamped. If the cited lines are unchanged, even at a new place in the file, the source passes. If they changed, the old stamp is withdrawn until somebody reads the source again.
    subgraph canvas["What okf verify --stamp does with a cited source"]
        subgraph body[" "]
            claim(["`**A page**
            cites a source`"]):::subtle
            open{"`**Can it be**
            **opened?**`"}
            same{"`**Same text**
            **in the file?**`"}
            ok(["`**ok**
            stamped if all pass`"])
            partial(["`**partial**
            link or email`"]):::subtle
            drifted["`**drifted**
            stamp withdrawn`"]:::focal
            fix["`**Read it again**
            verify --accept`"]
        end
        legend["`◇ Check · ⬭ Outcome · *■ The page may now be wrong*`"]:::legend
    end
    claim --> open
    open -->|YES| same
    same -->|YES| ok
    open -->|NO| partial
    same -->|NO| drifted
    drifted --> fix

    style canvas fill:#f5f5f5,stroke:#dcdde2
    style body fill:none,stroke:none
    classDef default fill:#ffffff,stroke:#2d3142,color:#2d3142
    classDef subtle fill:#ececec,stroke:#7a8399,color:#2d3142
    classDef focal fill:#faeae3,stroke:#bf4520,color:#2d3142,stroke-width:1.5px
    classDef legend fill:none,stroke:none,color:#4f5d75
```

- **Code that only moved is followed.** The line numbers are updated. Code whose
  content changed is reported, even if its first line is the same.
- **A stamp means the sources have not changed.** It does not mean the text
  explains them correctly. Somebody still has to read them, and records that with
  `verify --accept`.
- **Emails and links are never stamped**, because nothing can compare them
  mechanically. Their pages show as `unverified`, which is expected.
- **`not:` records what is wrong but looks right.** It is often the most useful
  part of a page, because it stops an agent from confidently making the same
  mistake.

---

## Install

For the installer commands below, choose one scope:

- **User-wide (all projects):** omit `--project`; installs under your home directory.
- **Project-only:** add `--project`; installs under the current working directory.
  Run it from the target project's root. If the installer is in another checkout,
  use `/absolute/path/to/okf-skill/install.sh <host> --project`.

### Codex

From this checkout, install the self-contained skill:

```bash
./install.sh codex             # User-wide → ~/.agents/skills/okf
./install.sh codex --project   # Project-only → ./.agents/skills/okf

# Or use a symlink during skill development:
./install.sh codex --link
```

Choose one installation method. Add `--force` only to replace an existing
install (the installer backs it up).
Codex discovers `.agents/skills`; restart if it does not appear. See the
[official skills guide](https://learn.chatgpt.com/docs/build-skills).

Open the repository to document in Codex and ask:

```text
$okf create
$okf context Explain the session lifecycle before changing authentication
$okf update
$okf upgrade
$okf verify
```

The skill resolves its toolkit relative to its own installation. No Claude
plugin, API key, model SDK, or Python packages are required. Existing Claude
and Cursor installation options remain available below.

### Claude Code — as a plugin (recommended)

```
/plugin marketplace add george4data/okf
/plugin install okf@okf
```

Then use it with `/okf:okf create`, or just ask — "build an okf bundle for this
repo".

### Claude Code — as a plain skill

Keeps the shorter `/okf create` invocation.

```bash
git clone https://github.com/george4data/okf.git
cd okf
./install.sh claude             # User-wide → ~/.claude/skills/okf
./install.sh claude --project   # Project-only → ./.claude/skills/okf
```

### Cursor

```bash
git clone https://github.com/george4data/okf.git
cd okf
./install.sh cursor             # User-wide → ~/.cursor/skills/okf
./install.sh cursor --project   # Project-only → ./.cursor/skills/okf
```

### Gemini CLI, opencode, and other Agent Skills hosts

`.agents/skills/` is the cross-agent location, and the default:

```bash
git clone https://github.com/george4data/okf.git
cd okf
./install.sh             # User-wide → ~/.agents/skills/okf
./install.sh --project   # Project-only → ./.agents/skills/okf
```

### Anything else

The skill is a self-contained directory. Copy `skills/okf/` wherever your agent
looks for skills — there is nothing to build and nothing to configure.

Add `--link` to any of the above to symlink instead of copy, and `--force` to
replace an existing install (the old one is kept as `okf.bak`).

---

## Commands

What you ask the skill for:

| Command | Does |
|---|---|
| `/okf create` | Start a bundle and fill it |
| `/okf update` | Bring it up to date. For code, only the pages whose sources changed |
| `/okf capture` | Record what messages, notes or documents say, without duplicates |
| `/okf context` | Find the pages that matter for a task |
| `/okf due` | What is late, due soon, waiting, or due for a second look |
| `/okf since` | What was added, changed or closed since a date |
| `/okf verify` | Re-check every source. Writes no new text |
| `/okf pointer` | Tell agents the bundle exists, in `AGENTS.md` |
| `/okf eval` | Check a set of your own questions, with and without the bundle |
| `/okf diagrams` | Check Mermaid diagrams and suggest missing ones |
| `/okf viz` | Rebuild `graph.json`, `viz.html` and the indexes only |
| `/okf upgrade` | Move an existing bundle to a newer OKF version |

### The toolkit underneath

**Deterministic first.** Everything a parser, ripgrep or git can answer is
answered by `scripts/okf.py`, for free. Model tokens are spent only on
judgment — what a subsystem is *for*, what rule the code encodes, what would
break if it changed. No token is ever spent rediscovering an import edge, a
route table, a file owner or a churn count.

```
okf init       start a bundle, or add a profile to one
okf profile    list the profiles, or show one's types and fields
okf scan       census, structure, git history, docs, proposed clusters
okf add        create a concept that is valid OKF v0.3, or refuse
okf set        change a concept, touching only the values that changed
okf capture    record facts from messages without making duplicates
okf due        what is late, due soon, waiting, or due for a second look
okf since      what was added, changed or closed since a date
okf skeleton   compress source for an authoring agent: signatures, not bodies
okf context    retrieve task-relevant concepts as budgeted JSON
okf pointer    tell agents the bundle exists, in AGENTS.md
okf eval       check a set of questions with and without the bundle
okf index      regenerate index.md at every level
okf graph      build graph.json + viz.html
okf verify     check every source still says what it said (--stamp, --accept <id>)
okf validate   OKF v0.3 conformance
okf diagrams   audit Mermaid fences, suggest blueprints, and run mermaid-design checks
okf upgrade    migrate an existing bundle to a newer OKF spec version (--dry-run supported)
okf state      record a scan, or list the concepts dirtied since it
okf log        add an entry to log.md, for the bundle or one project (--in)
okf finish     index + graph + state + validate, the standard end-of-run step
```

`bin/okf` puts that CLI on your `PATH` when the plugin is enabled, and can be
symlinked into your own `PATH` if you want to drive it by hand.

---

## What you get

For a codebase, by default in the repo:

```
docs/knowledge/
├── index.md              generated — bundle metadata (§8.1) & progressive disclosure
├── log.md                generated — chronological history of the bundle
├── graph.json            the whole topology in one read: nodes + adjacency
├── viz.html              the same graph, for a human browser
├── architecture/         shape, boundaries, entrypoints, deployment topology
├── subsystems/           one concept per cohesive area of the codebase
├── domain/               entities, invariants, business rules
├── interfaces/           HTTP endpoints, events, CLIs, public APIs
├── data/                 stores, schemas, retention
├── workflows/            end-to-end flows that cross subsystem boundaries
├── decisions/            what was chosen, what was rejected, and why
├── operations/           build, deploy, runbooks
├── conventions/          house patterns — and what is *not* true
└── .okf/                 scan cache and state, for incremental updates
```

A bundle can also live outside any repo. It records where its code is, if it has
any, so commands work from anywhere. A work log has `tasks/`, `meetings/`,
`conversations/`, `decisions/` and `people/` instead, and its `tasks/index.md`
shows each task's state, owner and due date.

Every concept is plain markdown with YAML frontmatter, so it renders on GitHub
and diffs like code. Agents read `graph.json` first — one small read gives the
entire topology — and open only the concepts they need.

---

## Using a bundle from your own code

Use the same portable Markdown bundle with Codex, Claude, or another model:
**capture evidence → retrieve relevant concepts → check current sources → do
and test the work → refresh durable knowledge**.

For programmatic use, run the toolkit from this checkout:

```bash
python3 skills/okf/scripts/okf.py context --bundle /path/to/repo/docs/knowledge --query "session authentication" --max-chars 24000
```

The JSON contains complete concept Markdown (including provenance), `status`,
`stale` / `stale_state` (malformed `stale_after` is never treated as fresh),
current trust tiers (`verified.at >= generated.at`), and omitted ids. The
budget counts source characters, excluding JSON overhead; it is not a token
limit. Retrieval is local word matching (BM25), excludes `deprecated` and unknown
statuses by default (following `superseded_by` to current replacements when
present), and does not perform live verification. `--linked N` adds concepts that
the matches link with; `--type`, `--tag`, `--owner`, `--state`, `--since` and
`--until` filter. `unmatched_words` names the words nothing matched. Use
`--include-deprecated` for historical investigation.

`okf pointer --file AGENTS.md` adds a short marked note so that agents know the
bundle exists. `okf eval` checks a set of your own questions: whether the right
concept is found, and whether answers improve
([how](skills/okf/reference/evaluating.md)).

The [workflow guide](skills/okf/reference/llm-workflows.md) explains how to capture
facts, inferences, proposals and unknowns; handle conflicting sources; describe
executable workflows; and keep task handoffs grounded in evidence. These are
producer conventions compatible with the vendored OKF v0.3 contract.

---

## Diagrams in Markdown (with `mermaid-design`)

Concepts stay plain Markdown (`.md`) so bundles remain 100% OKF v0.3
conformant, git-diffable, and token-efficient for LLMs. For architecture
topology, cross-subsystem workflows, request/response sequences, branching
rules, and data models, `okf` leverages the companion
[**`mermaid-design`**](https://github.com/george4data/mermaid-design) skill to
author editorial native ```` ```mermaid ```` fences inside concept documents
(see [`skills/okf/reference/diagrams.md`](skills/okf/reference/diagrams.md)):

- **Native rendering everywhere:** Mermaid fences render directly on GitHub and
  live inside `viz.html` (with clean code fallback when offline).
- **LLM- and screen-reader-friendly:** Diagrams carry `accTitle:` and
  `accDescr:` summaries right inside the fence, reuse stable node IDs, and
  keep every component grounded in cited source lines.
- **Deterministic auditing:** Run `okf diagrams` to inventory diagrams, list
  high-value concepts missing diagrams with recommended `mermaid-design`
  blueprints, and invoke `mermaid-design`'s static checker when installed:

```bash
python3 skills/okf/scripts/okf.py diagrams --bundle docs/knowledge --repo . --check
```

Install `mermaid-design` alongside `okf` (optional, recommended):

```bash
npx skills add george4data/mermaid-design
# or for Antigravity:
git clone https://github.com/george4data/mermaid-design.git ~/.gemini/config/plugins/mermaid-design
```

---

## Upgrading existing bundles

Existing bundles built on earlier OKF versions (`v0.1` or `v0.2`) can be
migrated with `okf upgrade` (or `/okf upgrade` / `$okf upgrade`). The toolkit
includes a versioned migration registry in
[`skills/okf/scripts/okfkit/upgrade.py`](skills/okf/scripts/okfkit/upgrade.py)
that detects the current version, chains steps automatically (`0.1 → 0.2 → 0.3`
and future versions as they are registered), and separates safe deterministic
rewrites from items that require judgment:

```bash
# Preview detected version, planned rewrites, and review items (no files touched)
python3 skills/okf/scripts/okf.py upgrade --bundle docs/knowledge --repo . --dry-run

# Apply deterministic migrations, rebuild indexes/graph, log Migration, and validate
python3 skills/okf/scripts/okf.py upgrade --bundle docs/knowledge \
  --title "My project" --description "Architecture and domain rules for my project." --license MIT
```

- **Applied automatically:** migrates v0.1 `timestamp` → `generated` and
  `# Citations` → `sources`; prefixes bare in-bundle path fields with `/` while
  labelling repo files in `sources[].resource` as `repo:<path>` (pass `--repo`
  if the code is elsewhere); normalizes space-separated UTC timestamps; converts
  indented `# Computation` blocks to fenced blocks; updates `okf_version` while
  preserving root `index.md` metadata; updates `.okf/state.json` and logs the
  migration in `log.md`.
- **Flagged as review items (never fabricated):** concepts whose trust tier
  dropped under §5.3 (`verified.at < generated.at`), deprecated concepts
  missing `superseded_by`, malformed timestamps or `stale_after`, unknown
  `status` values, incomplete `Attested Computation` contracts, and
  non-concept `.md` files or `log.md` frontmatter.

---

## OKF v0.3 support

This skill targets [Open Knowledge Format v0.3](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md)
(vendored offline in [`skills/okf/reference/okf-v0.3.md`](skills/okf/reference/okf-v0.3.md)):

- **Current-only trust tiers (§5.3):** `verified` events require both `by` and
  `at` and count toward `human-reviewed` / `machine-confirmed` only when
  `verified[].at >= generated.at`. Historical reviews stay in the file without
  masking unreviewed edits.
- **Strict RFC 3339 freshness (§5, §5.5):** `stale_after` accepts RFC 3339
  `date-time` (with explicit UTC offset) or `full-date` (`YYYY-MM-DD`, UTC
  start-of-day). Malformed `stale_after` values are surfaced as `malformed` and
  are never treated as fresh.
- **Lifecycle & `superseded_by` (§5.4):** Deprecated concepts can point to
  their replacement with `superseded_by`, which creates a graph edge, renders
  in `viz.html`, and is followed automatically by `okf context`. Unknown
  `status` values are excluded from current-knowledge retrieval.
- **Bundle metadata in root `index.md` (§8.1):** `okf init` and `okf upgrade`
  accept `--title`, `--description`, and `--license`; `okf index` and
  `okf finish` preserve all root `index.md` frontmatter (including extension
  keys).
- **Consistent path resolution (§6, §6.2):** Bare frontmatter path fields
  resolve from the containing file's directory on v0.3+ bundles (use `/` for
  bundle-root paths such as `/references/...`), keeping bundle-root fallback
  only for `<= 0.2` or unversioned bundles.
- **Non-concept Markdown & stricter validation (§3.2, §4, §9, §11):** `.md`
  files without frontmatter or `type` (such as `README.md` or `SKILL.md`) are
  skipped as non-concepts and warned rather than failing conformance; `okf
  validate` also checks duplicate YAML keys and `log.md` rules.

---

## Requirements

- **Python 3.9+** — standard library only, no packages to install
- **git** — optional, but ownership, churn and co-change signals come from it
- **No network access.** The OKF v0.3 rules the skill needs are vendored in
  `skills/okf/reference/`, so it never phones home.

---

## Repo layout

```
.claude-plugin/
├── plugin.json           Claude Code plugin manifest
└── marketplace.json      makes this repo its own single-plugin marketplace
skills/okf/
├── SKILL.md              the skill: what applies to every bundle
├── profiles/             one YAML file per domain: types, folders, fields
├── reference/            a guide per profile, and the OKF v0.3 rules
└── scripts/              okf.py + okfkit/ — the deterministic toolkit
bin/okf                   CLI wrapper
install.sh                installer for Cursor, Codex and other hosts
```

---

## Development

Validate changes to the toolkit with:

```bash
python3 -m unittest discover -s tests -v
```

---

## License

MIT — see [LICENSE](LICENSE).

The Open Knowledge Format specification is a separate project at
[open-knowledge-format/open-knowledge-format](https://github.com/open-knowledge-format/open-knowledge-format).
This repository is an independent producer of OKF v0.3 bundles and is not
affiliated with or endorsed by it.
