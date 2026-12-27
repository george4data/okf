# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

## [0.6.0] — Unreleased

Retrieval: find the right concept, and find out whether it helped.

### Added

- `okf context --linked N` adds concepts linked with the matches.
- `okf context` filters: `--type`, `--tag`, `--owner`, `--state`, `--since` and
  `--until`. With a filter, `--query` is optional.
- `okf context` reports `matched_words` and `unmatched_words`, and says what to do
  when nothing matches.
- `okf pointer`: a short marked note in `AGENTS.md` that a bundle exists.
- `okf eval`: check whether `context` finds the expected concepts, export prompts
  with and without the bundle, and score the answers.

### Changed

- `okf context` ranks with BM25 instead of counting shared words, so common words
  no longer decide. It joins simple word forms (`sessions`, `session`) and the
  parts of code names (`create_session`). `relevance` is now a decimal.

## [0.5.0] — Unreleased

Capture and follow-up: turn messages and notes into concepts, and see what needs
attention.

### Added

- `okf capture`: write a batch of facts. A message already recorded is skipped,
  a possible duplicate is asked about instead of written, an update adds a dated
  note under `# History`, and `supersedes` retires the page it replaces.
- `okf capture --check`: which of these messages are not recorded yet? Messages
  that gave nothing are remembered as hashes in `.okf/messages.json`.
- `okf due`: overdue, due soon, waiting, and past `stale_after`. Filter with
  `--owner`, `--about` and `--days`.
- `okf since <date|commit>`: what was added, changed, closed or removed, using
  git, or `generated.at` when the bundle is not in git.
- `okf log --in <place>`: a separate log for a folder or one project (§9).
- `closed` in profiles: the states that mean the work is over.

### Security

- `okf add` and `okf set` refuse text in a known key or token format, and warn
  about likely passwords, card numbers and whole messages. `okf capture` refuses
  those too. `--allow-sensitive` overrides, and `okf validate` warns about
  existing ones. Only common shapes are recognized.

## [0.4.0] — Unreleased

General-purpose: the same OKF v0.3 core for codebases, projects, work logs,
research, or a domain of your own. Existing bundles need no change; one that
names no profile is treated as `code`.

### Added

- **Profiles.** `okf init --profile code|project|worklog|research|<file.yaml>`,
  repeatable to combine. A profile is a YAML file naming types, folders and
  `x-okf-*` fields; a custom one is copied into the bundle.
- `okf profile [name]`: list profiles, or show one's types and fields.
- **Bundles outside a repo.** `init` records the repo in `x-okf-repo`, so
  commands work from any directory. A bundle about no repo reads no files
  outside itself.
- `okf add` picks the folder and file name from the type, puts the date first
  for things that happened once, and fills in field defaults.
- `index.md` shows fields such as state, owner and due date.
- `okf state dirty` reports concepts whose files saved in the bundle changed.
- A guide per profile in `reference/`.

### Changed

- `SKILL.md` covers what every bundle needs. The codebase workflow moved to
  `reference/profile-code.md`, and upgrading to `reference/upgrading.md`.
- `okf init` lists the profile's types. `--bundle` defaults to the current
  directory when that is a bundle.
- `okf verify` reports `unreachable`, and leaves stamps alone, when the recorded
  repo is not on this machine. With `--stamp` it stops if none of the cited files
  exist under `--repo`, rather than withdrawing every stamp.

### Fixed

- `okf state` counted the bundle's own files as changes to the codebase.

## [0.3.0] — Unreleased

Makes the core trustworthy: verification that means something, edits that change
only what they should, and commands that write valid OKF v0.3 from the start.

### Upgrade notes

- **Expect fewer `machine-confirmed` concepts, and some new failures.** Earlier
  releases stamped concepts that were never checked. The next
  `okf verify --stamp` withdraws those stamps. Stamps by people are not touched.
- Run `okf upgrade --repo <code root>` once to label code sources with `repo:`.
  Bare paths are still read.
- `okf verify --json`: concept states are now `ok`, `partial`, `uncited`,
  `failed` and `no-sources`; each source has `checked`.

### Fixed

- **`verify` missed changed code.** If a span's content changed but its `anchor`
  text survived, it was reported as moved, re-hashed and stamped. It is now
  `drifted`, and `verify` exits 1.
- **`verify --stamp` could destroy data.** Without PyYAML, block scalars in
  frontmatter were mangled and lines dropped.
- `verify --stamp` confirmed concepts whose sources were URLs, descriptions,
  folders or whole files, or whose body cited nothing.
- `verify --stamp` deleted its earlier events, which §5.3 keeps as history.
- Regenerating `index.md`, or upgrading, erased bundle metadata that did not parse.
- YAML is read with the 1.2 core schema (§4) with or without PyYAML: `no` is a
  string and `12:30` is not 750.
- `resource` links to other concepts are now edges in the graph (§6.4).

### Added

- `okf add` and `okf set`: create and edit concepts, refusing anything that
  breaks the contract, including a custom `status` that would hide a concept.
- `okf verify --accept <id>`: record that a changed source was re-read.
- `okf validate` warns about missing, unmatched, undefined and duplicate
  citations, and about bare repo paths.
- `repo:<path>` for code sources, because §6 resolves a bare path from the
  concept's own directory. `okf upgrade` rewrites existing ones.

### Changed

- Edits to existing files keep comments, quoting and layout of every value that
  did not change (§4). If that cannot be guaranteed, the file is left alone.
- An `anchor` must be inside the cited lines when they are first recorded.

## [0.2.0] — 2026-12-12

Upgraded to Open Knowledge Format (OKF) v0.3 and added a versioned bundle
upgrade framework.

### Added

- `okf upgrade` CLI command and `okfkit/upgrade.py` versioned migration
  framework supporting automatic chained upgrades (`0.1 -> 0.2 -> 0.3`) with
  `--dry-run`, automatic deterministic rewrites, structured review items, and
  extensible migration registration for future OKF versions.
- `mermaid-design` (`https://github.com/george4data/mermaid-design`) integration
  for native Markdown Mermaid diagrams: `okf diagrams` CLI + `okfkit/diagrams.py`
  (inventory, blueprint recommendations, hygiene checks, and automatic
  delegation to `mermaid-design`'s static checker when installed),
  `skills/okf/reference/diagrams.md`, Mermaid hygiene warnings in `validate`,
  and live offline-safe Mermaid rendering inside `viz.html`.
- `Workflow C — /okf upgrade` in `SKILL.md` for safely upgrading existing
  knowledge bundles.
- OKF v0.3 bundle metadata support (`title`, `description`, `license`) in root
  `index.md` via `okf init` / `okf upgrade`, preserved across `okf index`.
- OKF v0.3 `superseded_by` lifecycle support: graph edge kind, viewer badge,
  and replacement-following in `okf context`.
- Pure-stdlib YAML serializer fallback in `document.py` so frontmatter writing
  works without PyYAML.

### Changed

- Updated vendored spec reference to `skills/okf/reference/okf-v0.3.md`
  targeting `open-knowledge-format/open-knowledge-format`.
- Trust tiers (`trust_tier`) now consider only *current* verification events
  (`verified[].at >= generated.at`, with both `by` and `at` required) per §5.3.
- `stale_after` now parses RFC 3339 date-time / full-date in UTC and never
  treats malformed values as fresh (§5, §5.5, §11.2).
- Bare frontmatter path fields now resolve relative to the containing file on
  OKF v0.3+ bundles, keeping bundle-root fallback only for `<= 0.2` /
  unversioned bundles (§6.2, §12.1).
- Non-concept `.md` files (missing frontmatter or `type`) are now skipped by
  consumers and warned (rather than errored) by `okf validate` (§3.2, §11.1);
  `validate` also checks duplicate frontmatter keys and `log.md` rules (§4, §9).
- `okf context` excludes unknown `status` values from current knowledge and
  follows `superseded_by` on deprecated concepts (§5.4).

## [0.1.0] — 2026-08-18

First public release.

### Added

- `okf` Agent Skill: `create`, `update`, `verify` and `viz` workflows for
  building and maintaining an OKF v0.2 knowledge bundle at `./docs/knowledge`.
- `okfkit` deterministic toolkit (`init`, `scan`, `skeleton`, `index`, `graph`,
  `verify`, `validate`, `state`, `log`, `finish`) — standard library only.
- Vendored OKF v0.2 rules, concept-type taxonomy and authoring brief under
  `skills/okf/reference/`, so the skill needs no network access.
- Claude Code plugin packaging: `.claude-plugin/plugin.json`, plus a
  `marketplace.json` that makes this repo its own single-plugin marketplace.
- `install.sh` for Cursor, Codex and other Agent Skills hosts, with `--link`,
  `--project` and `--force`.
- `bin/okf` CLI wrapper, added to the Bash tool's `PATH` when the plugin is
  enabled and safe to symlink into your own `PATH`.

### Changed

- The skill now locates its toolkit at runtime across every supported install
  location instead of assuming `~/.claude/skills/okf`.
