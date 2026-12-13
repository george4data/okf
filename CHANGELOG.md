# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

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
