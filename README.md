# okf

[![ci](https://github.com/george4data/okf/actions/workflows/ci.yml/badge.svg)](https://github.com/george4data/okf/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Capture what a codebase, a project or a pile of messages taught you, in a form
your agents can read — and keep it honest as things change.**

`okf` is an [Agent Skill](https://agentskills.io) that builds, maintains, and
upgrades an
[Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md)
v0.3 bundles: linked markdown concepts where **every non-obvious claim says
where it came from**, plus a `graph.json` for agents and a `viz.html` for
humans. It is a folder of text files, so git gives you history and review.

| Profile | Captures |
|---|---|
| `code` | What a codebase is for, how it works, the rules it enforces |
| `project` | Plans, status over time, meetings, decisions, risks |
| `worklog` | Tasks and follow-ups from email, chat and meetings |
| `research` | Questions, sources read, findings |
| your own | [One YAML file](skills/okf/reference/custom-profiles.md), no code |

The point is not more documentation. It is documentation that can be
*re-checked*. Run `/okf verify` and the toolkit walks every anchor back to the
lines it claims to describe, and tells you which claims have drifted.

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

## Use

| Command | Does |
|---|---|
| `/okf create` | Start a bundle and fill it. For code: scan → cluster → author → verify → emit |
| `/okf update` | Bring it up to date. For code, only the concepts whose sources changed |
| `/okf capture` | Record what messages, notes or documents say, without duplicates |
| `/okf due` | What is late, due soon, waiting, or due for a second look |
| `/okf since` | What was added, changed or closed since a date |
| `/okf upgrade` | Migrate an existing bundle to a newer OKF version (e.g. v0.1/v0.2 → v0.3) |
| `/okf context` | Retrieve task-focused concepts as budgeted JSON |
| `/okf diagrams` | Audit Mermaid fences, suggest `mermaid-design` blueprints, and run static checks |
| `/okf verify` | Re-check every source. No authoring |
| `/okf viz` | Rebuild `graph.json`, `viz.html` and the indexes only |

Or just ask: "start a work log in ~/notes/work and add the follow-ups from this
thread", or "record this meeting in the launch project".

Depth flags for `create` on code: `--quick` for the deterministic passes only (no model
authoring, seconds), the default **standard** for ~20–50 concepts, and `--deep`
for per-module concepts, business rules and labeled decision hypotheses (60–150+).

A typical lifecycle for a codebase:

```
/okf create           # once, on a repo you want documented
...                   # weeks of normal work
/okf update           # re-authors only what the diff actually touched
/okf verify           # cheap; run it in CI or before you trust the bundle
/okf upgrade          # when a newer OKF spec version ships (e.g. v0.2 → v0.3)
```

And for a work log:

```
/okf capture          # paste messages, or point it at an export; safe to repeat
/okf due              # what to chase today
/okf since 2026-12-01 # what moved, for a status update
```

The skill does not connect to email or chat itself. It works from text you give
it or a connector your agent already has. It stores summaries and message ids,
and refuses text that looks like a password or key. That check knows common
shapes only, so keep a work log in a private place.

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
  indented `# Computation` blocks to fenced blocks; updates `okf_version` while preserving root `index.md`
  metadata; updates `.okf/state.json` and logs the migration in `log.md`.
- **Flagged as review items (never fabricated):** concepts whose trust tier
  dropped under §5.3 (`verified.at < generated.at`), deprecated concepts
  missing `superseded_by`, malformed timestamps or `stale_after`, unknown
  `status` values, incomplete `Attested Computation` contracts, and
  non-concept `.md` files or `log.md` frontmatter.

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

## How it works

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

### Two ideas worth stealing even if you never install this

**Anchors, not prose.** A claim ends with a footnote pointing at
`repo:src/auth/session.py#L40-L88` plus an `anchor:` string and a hash of those
lines. Line numbers rot; `verify` follows a span that merely moved and reports
one whose content changed. A concept is stamped `machine-confirmed` only when
every source was opened and matched and the body cites them. That does not
establish that the prose interprets the code correctly; a person or agent still
has to read it, and records having done so with `verify --accept`.

**Anti-knowledge.** Each concept can carry a `not:` block — what a reader would
reasonably but *wrongly* assume, why it is wrong, and what is actually true:

```yaml
not:
  - term: "sessions are stored in Redis"
    why: "Redis holds the rate-limit counters only"
    instead: "sessions are signed cookies; server-side state lives in the DB"
```

A wrong assumption corrected is worth more than a right one restated. This is
the field that most often stops an agent from confidently doing the wrong thing.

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

## License

MIT — see [LICENSE](LICENSE).

The Open Knowledge Format specification is a separate project at
[open-knowledge-format/open-knowledge-format](https://github.com/open-knowledge-format/open-knowledge-format).
This repository is an independent producer of OKF v0.3 bundles and is not
affiliated with or endorsed by it.


## Context for LLM workflows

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

Validate changes to the toolkit with:

```bash
python3 -m unittest discover -s tests -v
```
