---
name: okf
description: >-
  Build and maintain an Open Knowledge Format (OKF v0.2) knowledge bundle for a
  codebase under ./docs/knowledge — architecture, subsystems, domain rules,
  interfaces, data, workflows and decisions as linked markdown concepts with
  provenance anchored to real source lines, plus a graph.json for agents and a
  viz.html for humans. Use when asked to "okf create", "okf update",
  "okf verify", "okf viz", to document a codebase for agents, to build a
  knowledge graph or knowledge base of a repo, to refresh repo knowledge after
  changes, or to check whether existing docs still match the code.
argument-hint: "[create|update|verify|viz] [--quick|--deep]"
compatibility: Requires python3 (3.9+) and git on PATH. No third-party packages and no network access.
license: MIT
---

# okf

Turn a working directory into an OKF v0.2 knowledge bundle at `./docs/knowledge`.

**Operating principle: deterministic first.** Everything a parser, ripgrep or
git can answer is answered by `scripts/okf.py` for free. Model tokens are spent
only on judgment — what a subsystem is *for*, what rule the code encodes, what
would break if it changed. Never spend a token rediscovering an import edge, a
route table, a file owner or a churn count.

### Locate the toolkit first

Run this once at the start of any okf task. It prints an absolute path — **use
that literal path wherever this document writes `$OKF`.** Each Bash call is a
fresh shell, so the variable itself does not survive to the next command.

```bash
for c in "${CLAUDE_SKILL_DIR}/scripts/okf.py" \
         "$PWD/.claude/skills/okf/scripts/okf.py" \
         "$PWD/.agents/skills/okf/scripts/okf.py" \
         "$PWD/.cursor/skills/okf/scripts/okf.py" \
         "$HOME/.claude/skills/okf/scripts/okf.py" \
         "$HOME/.agents/skills/okf/scripts/okf.py" \
         "$HOME/.cursor/skills/okf/scripts/okf.py"; do
  [ -f "$c" ] && echo "$c" && break
done
```

Nothing printed means the toolkit is not installed alongside this skill —
stop and say so rather than reimplementing `okf.py` by hand. Requires
`python3` (3.9+) and `git`; no third-party packages, no network.

Read [`reference/okf-v0.2.md`](reference/okf-v0.2.md) once per session before
authoring. [`reference/concept-types.md`](reference/concept-types.md) has the
type taxonomy and frontmatter templates;
[`reference/authoring.md`](reference/authoring.md) is the brief to hand each
authoring subagent.

---

## Modes

| Argument | Does |
|---|---|
| `create` | Full pipeline: scan → cluster → author → verify → emit |
| `update` | Re-author only concepts whose sources changed |
| `verify` | Re-check anchors against code; stamp or flag. No authoring |
| `viz` | Rebuild `graph.json` + `viz.html` + indexes only |

Invoked as `/okf create` when installed as a skill, `/okf:okf create` when
installed as a plugin, or by plain request — "build an okf bundle for this
repo". With no argument, treat it as `create` on a repo with no bundle and
`update` on one that already has `docs/knowledge`.

Depth flags for `create`: `--quick` (deterministic only, no authoring),
default **standard** (~20–50 concepts), `--deep` (per-module concepts, business
rules, ADR inference; 60–150+).

---

## Workflow A — `/okf create`

### A1. Scan (deterministic, seconds)

```bash
python3 $OKF init --bundle docs/knowledge --repo . --ignore-state
python3 $OKF scan --repo . --out docs/knowledge/.okf/scan.json
```

Read the printed summary. It gives you the census, entrypoints, import graph
size, routes, data models, **git co-change coupling**, harvested docs, and the
proposed clusters. This is your map — do not go exploring the repo by hand
before reading it.

If `--quick`, skip to A5.

### A2. Decide the concept set

From the scan, decide what to write. Do **not** write one concept per file —
that is the failure mode that makes these bundles unusable. Granularity is
subsystem and capability.

- One `Subsystem` per cluster, merging clusters that the coupling table shows
  are really one thing, splitting any cluster whose files serve two purposes.
- `Domain Entity` / `Business Rule` for each data model and each rule you can
  point at in code.
- `Interface` grouped by area, from the non-test routes.
- `Workflow` for 2–5 flows that cross subsystem boundaries. Use the co-change
  table to find them: files that always change together usually participate in
  one flow, even when nothing imports anything.
- `Decision` from harvested ADRs, plus decisions visible in history.
- `Convention` for house patterns, and for anti-knowledge (see `not:` below).

Announce the planned concept list before authoring.

### A3. Author (the only expensive pass)

Fan out **one subagent per concept, at most 8 concurrent**. Give each the brief
in [`reference/authoring.md`](reference/authoring.md) plus:

```bash
python3 $OKF skeleton --repo . --cluster <cluster-id> --doc-lines 2 --no-tests
```

Skeletons keep declarations, full signatures, type bodies and docstrings while
eliding statement bodies — the API surface without the implementation noise.
Pass targeted paths instead of `--cluster` when a concept spans directories;
those positional paths must be **files**, not directories — a directory
produces empty output and exit 0, which is silent, so check you got something.
Only read whole files for the few passages a concept actually quotes.

Each subagent writes its own `.md` and returns a one-line summary. Give every
subagent the list of concept ids already planned so cross-links resolve.

### A4. Verify against the code

```bash
python3 $OKF verify --bundle docs/knowledge --repo . --stamp
```

First run records an `anchor_sha` per source and stamps
`verified: {by: process:okf-verify/0.1}` — the machine-confirmed tier. Fix
anything reported `missing` or `drifted` before finishing; those are claims
pointing at code that does not exist as described.

Never write a `human:` verifier. Only the user can claim human review.

### A5. Emit

```bash
python3 $OKF finish --bundle docs/knowledge --repo . --name "<project>"
python3 $OKF log --bundle docs/knowledge --kind Creation --message "..."
```

`finish` regenerates every `index.md`, builds `graph.json` + `viz.html`,
records `.okf/state.json`, and runs the conformance check. Resolve any
conformance error before reporting done.

Report: concept count, edge count by kind, orphan count, trust distribution,
and anything you deliberately left out.

---

## Workflow B — `/okf update`

```bash
python3 $OKF state dirty --bundle docs/knowledge --repo .
```

This prints exactly three things that matter:

- **affected concepts** — sources changed. Re-author these, and only these.
- **orphaned concepts** — sources gone. Set `status: deprecated` and explain
  what replaced them. Never delete a concept; the bundle keeps its history.
- **unclaimed new files** — code no concept covers. Decide whether each needs a
  new concept or belongs in an existing one.

Then re-run A3 (for the affected set only), A4 and A5, logging with
`--kind Update`.

---

## The frontmatter contract

`type` is the only required key. These are the ones that earn their place for a
codebase; full templates in
[`reference/concept-types.md`](reference/concept-types.md).

```yaml
---
type: Subsystem
title: Session handling
description: One sentence. Used verbatim in index.md, so make it load-bearing.
tags: [auth, security]
status: stable                                  # draft | stable | deprecated
generated: {by: okf-skill/0.1, at: 2026-08-17T09:00:00Z}
stale_after: 2027-02-17                         # absolute date, not a TTL
sources:
  - id: session-impl                            # footnote label, keep stable
    resource: src/auth/session.py#L40-L88
    title: Session creation
    anchor: "def create_session"                # relocates when lines move
    author: human:dana                          # from git, a credibility signal
    usage_count: 63                             # commits touching it in-window
    last_modified: 2026-07-02
usage_window: {from: 2025-08-17, to: 2026-08-17}
not:                                            # anti-knowledge; see below
  - term: "sessions are stored in Redis"
    why: "Redis holds the rate-limit counters only"
    instead: "sessions are signed cookies, server-side state is the DB"
---
```

**Rules that matter:**

1. **Anchor every non-obvious claim.** End the sentence with `[^source-id]`
   matching a `sources[].id`, and add a `[^source-id]: Title` definition. That
   footnote is what makes the claim checkable.
2. **Anchors are `path#Lx-Ly` plus an `anchor` string.** Line numbers rot; the
   `anchor` text is what lets `okf verify` relocate a span that merely moved.
3. **Cross-link with relative paths** — `[session handling](../subsystems/session.md)`.
   Relative renders correctly on GitHub. (This builder also resolves
   bundle-absolute `/…` links, but the format's own reference viewer silently
   drops them, so relative stays the portable choice.)
4. **`not:` is the highest-value field in a codebase bundle.** Record what a
   reader would reasonably but wrongly assume, why it is wrong, and what is
   actually true. A wrong assumption corrected is worth more than a right one
   restated.
5. **Never invent.** No fabricated file paths, line ranges, owners or dates. If
   you cannot point at it, do not claim it. Prefer omission to a plausible guess.
6. `index.md` and `log.md` are reserved and generated — never hand-author them
   as concepts.

---

## Reading an existing bundle

`graph.json` is the entry point, not `viz.html`. It carries an `adjacency` map
of `"<kind>:<concept id>"` edges, so one small read gives the whole topology;
then open only the concepts you need. `viz.html` is the same data wrapped in
presentation for a human browser, and costs far more to read.

Edge kinds: `links_to` (body links), `derives_from` (`sources`),
`computes_with` (executor/attester/computation), `depends_on` (real import
edges lifted from the scan).

**Orphans** reported by `finish` are concepts nothing links to and that link
nowhere. Almost always a missing cross-link rather than a genuine island —
treat a non-zero orphan count as a defect to fix, not a statistic to report.
