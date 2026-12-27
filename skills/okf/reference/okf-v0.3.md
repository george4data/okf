# OKF v0.3 — the rules that bind a producer and consumer

Condensed from the Open Knowledge Format v0.3 specification
(<https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md>).
Self-contained: everything needed to produce, consume, and upgrade a conformant
bundle is here, so this skill never needs the network. Section numbers match
the spec.

## §3 Bundle structure

A bundle is a directory tree of markdown files under a **bundle root**. Layout
is the producer's choice; nothing about the domain is fixed by the format.

### §3.1 Reserved filenames

Two **reserved filenames**, at any level, MUST NOT be used for concepts and
consumers MUST NOT treat them as concepts regardless of frontmatter:

| File | Purpose |
|---|---|
| `index.md` | Directory listing and bundle metadata (§8) |
| `log.md` | Chronological update history (§9) |

### §3.2 Concepts, assets, and other files

1. A non-reserved `.md` file with YAML frontmatter and a non-empty `type` is a
   **concept**. Its **id** is its path within the bundle with `.md` removed.
2. A `.md` file without frontmatter or without `type` (such as `README.md`,
   `AGENTS.md`, `CONTRIBUTING.md`, `SKILL.md`) is **not a concept**. Consumers
   skip it; it does not break bundle conformance. Validators SHOULD warn.
3. Non-`.md` files (images, scripts, attesters) are **assets** — valid targets
   for links or path fields, not concepts.
4. Files and directories starting with `.` (such as `.okf/`) are not part of
   the bundle.
5. Consumers read only under the bundle root and MUST NOT follow symbolic links
   escaping the bundle root.

## §4 Concept documents

UTF-8 markdown file: a YAML 1.2 (core schema) frontmatter block delimited by
lines that are **exactly** `---`, followed by a CommonMark body with GFM
tables and `[^label]` footnotes (do not rely on other dialects).

- No duplicate keys in frontmatter; no custom YAML tags.
- Quote values that look like numbers or booleans (e.g. `okf_version: "0.3"`),
  and quote RFC 3339 timestamps.
- Do not re-serialize unchanged values unnecessarily (keeps diffs small).

**`type` is the only always-required key.** Type values are not registered
anywhere; consumers MUST accept unknown types.

Optional standard keys: `title`, `description` (one sentence — reused in
generated `index.md`), `resource` (canonical URI of the underlying asset;
absent for abstract concepts), `tags` (YAML list of short strings).

**Extensions (§4.1):** Producers MAY add keys at **any** level (top-level or
inside `sources[]`, `generated`, `verified[]`, `executor`, `attester`, or root
`index.md`). Consumers MUST NOT reject unknown keys, and producers modifying a
file MUST preserve them. Future OKF versions will never define keys starting
with `x-`; prefer `x-<producer>-<name>` for new extensions.

Conventional headings: `# Schema`, `# Examples`, `# Computation`.

## §5 Provenance, trust, lifecycle

All optional. Absence carries meaning but is never an error.

**Timestamps (§5):** `generated.at`, `verified[].at`, `stale_after`,
`sources[].last_modified`, `usage_window.from`, and `usage_window.to` MUST use
RFC 3339:

| Form | Example | Meaning |
|---|---|---|
| `date-time` | `"2026-06-30T14:00:00Z"` | That instant (explicit UTC offset required) |
| `full-date` | `"2026-06-30"` | Start of that day in UTC (`2026-06-30T00:00:00Z`) |

Date-times **without** an explicit offset are invalid. Producers SHOULD use
`date-time` for `generated.at` and `verified[].at`.

### §5.1 `sources`

What a concept derives from. Each entry requires `resource`; `id` is the stable
key used to attribute individual claims.

```yaml
sources:
  - id: session-impl
    resource: repo:src/auth/session.py#L40-L88   # URI, bundle path, or scope
    title: Session creation
    author: "human:dana"                    # authority signal (§7)
    usage_count: 63                         # adoption/liveness over the window
    last_modified: "2026-07-02"             # recency of the *source*
usage_window: { from: "2025-08-17", to: "2026-08-17" }
```

`resource` may also be an unfollowable scope descriptor (e.g. `all pull
requests touching billing/`).

`repo:` is this skill's URI scheme for a file in the described repo. The spec has
no repo-path form: a bare `src/...` resolves from the concept's own directory
(§6), so other consumers would look for it inside the bundle.

**Credibility is recorded as signals, never as a score.**

**Per-claim attribution** uses a markdown footnote whose label is a
`sources[].id`:

```markdown
Sessions are signed cookies, not server state.[^session-impl]

[^session-impl]: Session creation
```

### §5.2 `generated` and `verified`

```yaml
generated: { by: okf-skill/0.3, at: "2026-08-17T09:00:00Z" }
verified:
  - { by: "process:okf-verify/0.3", at: "2026-08-17T09:05:00Z" }
  - { by: "human:dana", at: "2026-08-18T10:00:00Z" }
```

- `generated.by` is REQUIRED in `generated`. `generated.at` marks the last
  **meaningful** content change (trivial formatting or link repairs do not bump
  it).
- Each `verified` event REQUIRES both `by` and `at`; consumers ignore events
  missing either. A bare mapping `{ by, at }` MUST be read as a 1-element list.

### §5.3 Trust tiers (derived from current events only)

A verification event is **current** when `verified[].at >= generated.at` (or
when `generated` is absent). Earlier events stay in the file as history, but
consumers MUST calculate trust tiers **only from current events**:

- no current event → **unverified**
- current events from non-`human:` actors only → **machine-confirmed**
- any current `human:<id>` event → **human-reviewed**

### §5.4 Lifecycle: `status` and `superseded_by`

- `status: draft | stable | deprecated`; absent/null/empty means `stable`.
- Any unknown `status` value is **not** `stable` — filters to current knowledge
  exclude it while preserving the raw value.
- `superseded_by: <path>` (optional, meaningful only with `status: deprecated`)
  names the replacement concept. Consumers filtering to current knowledge SHOULD
  follow it. When retiring or moving a concept, keep a deprecated stub at the
  old path with `superseded_by` pointing to the new path.

### §5.5 Lifecycle: `stale_after`

`stale_after: "2027-02-17"` or `"2027-02-17T00:00:00Z"` — stale when
`now >= stale_after` (UTC). Stale means "check again", not "false". Omit when no
review date is known; do not invent one. Consumers MUST NOT treat an
unparseable `stale_after` as fresh (show it as malformed).

## §6 Links and paths

Links (§6.1) and path fields (§6.2: `resource`, `sources[].resource`,
`computation`, `executor.resource`, `attester.resource`, `superseded_by`) use
the **same** resolution rules:

1. URI scheme (e.g. `https:`) → absolute URL.
2. Leading `/` → resolves from the **bundle root**.
3. Otherwise → resolves from the **directory of the containing file**.

Both in-bundle forms are valid and consumers MUST resolve both. (For bundles
declaring `okf_version <= 0.2` or no version, consumers MAY fall back to bundle
root on bare path fields per §12.1.) Values resolving outside the bundle root
are external and MUST NOT be read from the local filesystem. Targets are
percent-encoded URI references (RFC 3986) and case-sensitive.

Only standard Markdown `[text](target)` and reference-style links are OKF links
(`[[wikilinks]]` are not). Consumers MUST tolerate broken links. Both links
and resolved path fields form directed edges of the bundle graph (§6.4).

A `references/` subdirectory conventionally holds mirrored material, run
instructions, and code (convention only, not a requirement).

## §7 Actor convention

Applies to `generated.by`, `verified[].by`, and `sources[].author`:

- `<producer>/<version>` for agents and tools — `okf-skill/0.3`
- `<scheme>:<id>` for other actors:
  - `human:<id>` — a person (the **only** scheme granting `human-reviewed`)
  - `team:<id>` — a group (`verified` by `team:` yields `machine-confirmed`)
  - `process:<id>` — an automated process

Other `<scheme>:<id>` values are allowed and treated as non-human.

## §8 Index files & §8.1 Bundle metadata

Subdirectory `index.md` files carry **no** frontmatter. Bundle-root `index.md`
MAY carry bundle metadata frontmatter:

```yaml
---
okf_version: "0.3"
title: Project knowledge bundle
description: One-sentence scope describing when an agent should use this bundle.
license: MIT
---
```

Extension keys are permitted here too. **Producers regenerating `index.md` MUST
preserve existing frontmatter on the bundle-root `index.md`.**

## §9 Log files

Flat, date-grouped, newest first. Headings MUST be ISO `YYYY-MM-DD`. **`log.md`
MUST have no frontmatter.**

```markdown
# Bundle history

## 2026-08-17
- **Update**: Re-authored [session handling](subsystems/session.md) after the
  cookie-signing change.
```

## §10 Attested Computation

For a value that must be produced a sanctioned way. `type: Attested
Computation`, with `runtime` REQUIRED.

```yaml
type: Attested Computation
runtime: bigquery                    # or python, dbt, postgres, Looker …
parameters:
  - { name: year, type: integer, required: true }  # required defaults to false
computation: /references/computations/revenue.sql  # or inline fenced block
executor:
  resource: /references/skills/run-on-bq.md
  receipt: [job_id, executed_sql, result]
attester:
  resource: /references/attesters/sql_equality.py
```

Common parameter types: `string`, `integer`, `number`, `boolean`, `date`,
`timestamp`. Inline computations MUST be the first **fenced code block** under
a `Computation` heading (any ATX level). Consumers MUST NOT display a value as
attested if `runtime`, `attester`, or the computation is missing. Attester
verdicts return at least `{ ok: bool, reason?: str }`.

## §11 Conformance

A bundle is **conformant** with OKF v0.3 when:

1. Every frontmatter block in a `.md` file under the bundle root parses as a
   YAML mapping (no duplicate keys).
2. `index.md` and `log.md` follow §8 and §9 when present.

`.md` files without frontmatter or without `type` are skipped as non-concepts
(not conformance errors). Consumers MUST treat null/empty string/empty list as
absent, treat scalar values in list fields (`tags`, `sources`, `verified`,
`parameters`) as 1-element lists without comma-splitting, ignore entries
missing required keys, and never reject unknown types, unknown keys, missing
optional fields, broken links, or missing `index.md`.

## §12 Versioning & upgrading

Before 1.0, minor versions MAY contain breaking changes listed in §13. Declare
`okf_version: "0.3"` in root `index.md`. Use `okf upgrade` to migrate older
`0.1` / `0.2` bundles safely to `0.3` (and future versions).
