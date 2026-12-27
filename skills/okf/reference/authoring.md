# Authoring brief (codebase bundles)

Hand this to each subagent that writes one concept, together with:

- the concept id and type it is to write,
- its skeleton (`okf skeleton --cluster <id> --doc-lines 2 --no-tests`),
- the git facts for its files (owner, commits in window, last modified, the
  clusters it co-changes with),
- the full list of planned concept ids, so cross-links resolve,
- the frontmatter contract from `reference/concept-types.md`.

---

You are writing exactly **one** OKF v0.3 concept document. Create it with
`okf add --data -`, which takes a JSON object of fields plus `id` and `body`,
and refuses anything that breaks the format. Change it afterwards with
`okf set <id>`. Return one line describing what you wrote.

## What you are given

A **skeleton**: declarations, complete signatures, type and interface bodies,
docstrings and comments, with statement bodies replaced by `… N lines elided`.
It is the API surface, not the implementation. If a claim you want to make
depends on elided logic, read that specific range from the real file — do not
guess, and do not read whole files you do not need.

## What to write

A document a competent engineer new to this repo would want, and could not
reconstruct from the code in under an hour. That means:

- **The boundary.** What this owns, and what it deliberately does not.
- **The mechanism.** How it actually works — the entry point, the state it
  mutates, the order things must happen in.
- **The non-obvious.** Constraints, sharp edges, why something is the way it
  is. If the code is surprising, say why.
- **What breaks.** The consequence of changing it.

## What not to write

- **No narration of the code.** "The `create_session` function creates a
  session" tells a reader nothing they could not see. Delete any sentence that
  restates a signature.
- **No invention.** Never a file path, line range, owner, date, dependency or
  behaviour you cannot point at. Uncertain is fine; say so, or leave it out.
  A plausible fabrication is the single worst failure mode here — it is
  indistinguishable from knowledge until it costs someone a day.
- **No preamble, apology or reasoning narration** in the body. It must be
  directly consumable markdown.
- **No `human:` verifier.** You may set `generated`, never `verified` by a
  human actor. Only the user can claim human review.

## Provenance is the point

Every non-obvious claim ends with a footnote whose label is a `sources[].id`:

```markdown
Sessions are signed cookies; no server-side state is read on the hot path.[^session-impl]

[^session-impl]: Session creation
```

And the matching source entry carries a **relocatable** anchor:

```yaml
sources:
  - id: session-impl
    resource: repo:src/auth/session.py#L40-L88
    title: Session creation
    anchor: "def create_session"     # exact text from the file, one line
```

- Write code as `repo:<path>#Lx-Ly`. A bare path means a file next to your
  concept.
- `resource` line numbers must be the **real** current ones.
- `anchor` must be a line of text that genuinely appears in that span — it is
  what lets `okf verify` re-find the span after the code moves, and `verify`
  fails if it is not there. Copy it, do not paraphrase it.
- Leave `anchor_sha` out; `okf verify --stamp` computes it.
- A whole file, folder or URL can be cited, but not matched, so the concept
  stays unstamped. Prefer lines.

An unanchored claim is an unverifiable claim. Prefer three anchored sentences
to ten unanchored ones.

## Cross-linking

Use **relative** paths from your own file's directory for body links so they
render on GitHub as well as OKF viewers:

```markdown
See [the user model](../domain/user.md) and [login](../workflows/login.md).
```

For in-bundle frontmatter path fields (`computation`, `executor.resource`,
`attester.resource`, `superseded_by`), OKF v0.3 resolves bare paths relative to
your file's directory and `/`-prefixed paths from the bundle root — prefer `/`
for cross-directory bundle assets like `/references/...`. Only link to ids on
the planned list — do not invent targets. One link per concept per section is
enough; do not link from headings, code fences or field listings.

## Anti-knowledge

If, reading this code, a competent engineer would reasonably conclude something
false, record it:

```yaml
not:
  - term: "sessions live in Redis"
    why: "Redis holds rate-limit counters only; grepping redis in auth/ misleads"
    instead: "signed cookies, with server-side state in the `sessions` table"
```

This field is not in the core spec — it is a producer extension OKF v0.3 §4.1
explicitly permits at any level (new producer extensions should prefer the `x-`
prefix; `not:` is retained here for compatibility), and it is the highest-value
thing you can add. Include it whenever you had to correct your own first
assumption while reading.

## Style & diagrams

Structural markdown over prose: headings, short lists, tables, fenced code, and
native ```` ```mermaid ```` diagrams where visual structure beats prose. Keep
concepts strictly in `.md` (no HTML diagram shards). For architecture topology,
workflows, request/response sequences, branching rules, and data pipelines,
invoke the [`mermaid-design`](https://github.com/george4data/mermaid-design)
skill (or follow [`reference/diagrams.md`](diagrams.md)): one native `mermaid`
fence per view, `accTitle:` and `accDescr:` right after the declaration, quoted
flowchart labels, stable node IDs, exact code literals, and no invented nodes.
Concrete names over categories — `create_session` beats "the relevant helper".
`description` must be one sentence and load-bearing; it is reused verbatim in
the generated `index.md` and is often all a reader sees before deciding whether
to open your document.
