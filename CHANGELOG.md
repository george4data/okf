# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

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
