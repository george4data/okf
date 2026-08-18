# OKF v0.2 — the rules that bind a producer

Condensed from the Open Knowledge Format v0.2 specification
(<https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md>).
Self-contained: everything needed to produce a conformant bundle is here, so
this skill never needs the network. Section numbers match the spec.

## §3 Bundle structure

A bundle is a directory tree of markdown files. Layout is the producer's
choice; nothing about the domain is fixed by the format.

Two **reserved filenames**, at any level, which MUST NOT be concept documents:

| File | Purpose |
|---|---|
| `index.md` | Directory listing, for progressive disclosure (§8) |
| `log.md` | Chronological update history (§9) |

Every other `.md` file is a concept. A concept's **id** is its path within the
bundle with `.md` removed.

## §4 Concept documents

YAML frontmatter delimited by `---`, then a free-form markdown body.

**`type` is the only always-required key.** A concept carrying just `type` is
fully conformant. Type values are not registered anywhere; consumers must
tolerate unknown ones.

Recommended: `title`, `description` (one sentence — it is reused verbatim in
generated `index.md`), `resource` (canonical URI of the underlying asset, absent
for abstract concepts), `tags`.

Producers MAY add any additional keys. Consumers MUST NOT reject a document for
unrecognized fields, and SHOULD preserve them when round-tripping.

Bodies should favour structural markdown — headings, lists, tables, fenced code
— over prose. Conventional headings: `# Schema`, `# Examples`, `# Computation`.

## §5 Provenance, trust, lifecycle

All optional. Absence carries meaning but is never an error.

### §5.1 `sources`

What a concept derives from. Each entry needs `resource`; `id` is the stable
key used to attribute individual claims.

```yaml
sources:
  - id: session-impl
    resource: src/auth/session.py#L40-L88   # URL, bundle-relative, or repo path
    title: Session creation
    author: human:dana                      # authority signal
    usage_count: 63                         # adoption/liveness over the window
    last_modified: 2026-07-02               # recency of the *source*
usage_window: {from: 2025-08-17, to: 2026-08-17}
```

`resource` may also be a scope descriptor a consumer cannot follow, e.g.
`all pull requests touching billing/`.

**Credibility is recorded as signals, never as a score.** A score is
subjective, unportable and goes stale; the signals let each consumer judge.

**Per-claim attribution** uses a markdown footnote whose label is a
`sources[].id`:

```markdown
Sessions are signed cookies, not server state.[^session-impl]

[^session-impl]: Session creation
```

Labels are keyed, not positional, precisely because agents constantly rewrite
these documents — a positional index misattributes silently the moment the list
is reordered.

### §5.2 `generated` and `verified`

Kept distinct because who *wrote* a concept need not be who *confirmed* it.

```yaml
generated: {by: okf-skill/0.1, at: 2026-08-17T09:00:00Z}
verified:
  - {by: process:okf-verify/0.1, at: 2026-08-17T09:05:00Z}
  - {by: human:dana, at: 2026-08-18T10:00:00Z}
```

A bare `verified` mapping MUST be read as a one-element list.

### §5.3 Trust tiers (derived, never stored)

- no `verified` key → **unverified**
- `verified` by non-`human:` actors only → **machine-confirmed**
- any `human:<id>` verifier → **human-reviewed**

### §5.4–5.5 Lifecycle

`status: draft | stable | deprecated`; absent means `stable`.
`stale_after: YYYY-MM-DD` — an absolute date, so staleness is a plain date
comparison. Stale when `today >= stale_after`.

## §6 Links and paths

Concepts link with ordinary markdown links. Two forms:

- **bundle-absolute** `/tables/orders.md` — the spec calls this recommended
- **relative** `../subsystems/session.md`

A link asserts a relationship; its kind lives in the surrounding prose, not the
link. Consumers MUST tolerate broken links — an unresolved link may simply be
knowledge not yet written.

> **Interop warning.** The format's reference viewer (`generate_visualization`)
> skips any link beginning with `/`, so bundle-absolute links produce **no graph
> edge** there, and the reference agent's own prompt tells the model never to
> use them. Prefer relative links: they render correctly on GitHub and are the
> only form every consumer handles. This skill's builder resolves both.

Path-valued fields — `resource`, `sources[].resource`, `computation`,
`executor.resource`, `attester.resource` — accept an absolute URL, a
bundle-relative path starting with `/`, or a relative path.

A `references/` subdirectory conventionally mirrors external material as
first-class concepts. Convention only, not a requirement.

## §7 Actor convention

- `<producer>/<version>` for tools and agents — `okf-skill/0.1`
- `human:<id>` for people — `human:dana`
- `process:<id>` for automated processes — `process:okf-verify/0.1`

Trust classification keys off the `human:` prefix, so it must be used for
hand-authored or human-confirmed content — and must **not** be used otherwise.

## §8 Index files

No frontmatter, with exactly one exception: the bundle-root `index.md` may
carry `okf_version`. Body is one or more sections of links:

```markdown
# Section heading

* [Title](relative-url) - description from the target's frontmatter
```

## §9 Log files

Flat, date-grouped, newest first. Headings are ISO `YYYY-MM-DD`.

```markdown
# Bundle history

## 2026-08-17
- **Update**: Re-authored [session handling](subsystems/session.md) after the
  cookie-signing change.
```

The leading bold word (`**Update**`, `**Creation**`, `**Deprecation**`) is
convention, not requirement.

## §10 Attested Computation

For a value that must be produced a sanctioned way. `type: Attested
Computation`, and `runtime` is required for this type.

```yaml
type: Attested Computation
runtime: bigquery                    # or python, dbt, postgres, Looker …
parameters:
  - {name: year, type: integer, required: true}
computation: references/computations/revenue.sql   # or an inline body fence
executor:
  resource: references/skills/run-on-bq.md
  receipt: [job_id, executed_sql, result]
attester:
  resource: references/attesters/sql_equality.py
```

The computation goes either inline under a `# Computation` heading as a single
fenced block, or in a file named by `computation` — never both.

An agent may supply **values** for declared `parameters` and nothing else; it
must not author or edit the computation. That is what makes "did the sanctioned
thing run" a mechanical comparison rather than a judgement call.

`verified` confirms the *definition* still matches policy (doc-level, stored).
Attestation confirms one *run* produced the value the sanctioned way
(per-call, runtime, never stored in the bundle). Both exist; neither replaces
the other.

## §11 Conformance

A bundle is conformant when:

1. every non-reserved `.md` has a parseable YAML frontmatter block,
2. every frontmatter has a non-empty `type`,
3. `index.md` / `log.md` follow §8 / §9 when present.

Consumers MUST NOT reject a bundle for missing optional fields, unknown types,
unknown keys, broken cross-links, or missing `index.md` files.

## §12 Versioning

Declare with `okf_version: "0.2"` in the bundle-root `index.md` frontmatter —
the only place frontmatter is permitted in an index.
