# Diagrams in OKF concepts (via `mermaid-design`)

OKF concepts stay plain Markdown (`.md` with YAML frontmatter). Visual views
live inside native ```` ```mermaid ```` fences authored with the companion
**[`mermaid-design`](https://github.com/george4data/mermaid-design)** skill —
keeping bundles 100% OKF v0.3 conformant, low-token for LLMs, git-diffable, and
rendered directly on GitHub and in `viz.html`.

## Use `mermaid-design` when installed

Before authoring or editing a diagram in an OKF concept:

1. Check whether `mermaid-design` is available (your host's skills list or
   `python3 "$OKF" diagrams --bundle docs/knowledge --repo .`).
2. When installed, **follow `mermaid-design`'s workflow**: read its style guide
   and blueprint/template catalog, pick one pattern for the reader's question,
   replace every sample fact with verified facts from the concept's `sources`,
   and keep edits minimal on updates (preserving existing node IDs, notation,
   and untouched lines).
3. If `mermaid-design` is not installed yet, apply the core rules below and
   suggest installing it from <https://github.com/george4data/mermaid-design>.

## When to draw (and when not to)

Draw a Mermaid diagram **only** when a spatial or ordered view clarifies
something prose or a table cannot:

- **Draw:** system topology and trust boundaries, cross-subsystem workflows,
  request/response sequences with error branches, branching business rules,
  data pipelines, state lifecycles, and ER schemas.
- **Skip:** flat lists, simple key/value metadata, conventions, or single-box
  relationships. Never pad concepts with decorative diagrams.

## Concept type → `mermaid-design` blueprint

| OKF concept type | `mermaid-design` blueprint | Grammar | Use when showing |
|---|---|---|---|
| `Architecture` | `service-topology` | Grouped `flowchart LR` | Runtime boundaries, services, stores, and directed dependencies |
| `Workflow` | `process` or `request-response` | `flowchart LR` / `sequenceDiagram` | Ordered stages, handoffs, replies, retries, and failure modes |
| `Subsystem` | `service-topology` / `data-pipeline` | `flowchart LR` | Internal component boundaries or payload transformations |
| `Interface` | `request-response` | `sequenceDiagram` | Caller/handler sequence, status codes, auth checks, and error replies |
| `Business Rule` | `decision` | `flowchart TB` | Guards, conditions, and explicit policy outcomes |
| `Data Store` | `data-pipeline` / `erDiagram` | `erDiagram` / `flowchart LR` | Entity relationships, ingestion/ETL, or replication flow |
| Multi-input convergence | `fan-in` | `flowchart LR` | Independent producers converging on one shared target/queue |

For specialized views (`architecture-delta`, `medallion`, `state`, `gantt`,
`swimlane`, `wardley`, etc.), consult `mermaid-design`'s 54 themed templates.

## Grounding & authoring rules

- **One native `mermaid` fence per view.** Keep diagrams inside ```` ```mermaid ````
  fences in the concept `.md` file — never replace concepts with `.html` shards
  and never embed external renderer links or fallback HTML inside the concept.
- **Ground every node and edge in code.** Every component, route, status code,
  and failure branch in the diagram must come from the concept's cited
  `sources`, with footnotes in the surrounding prose.
- **Always include `accTitle:` and `accDescr:`** right after the grammar
  declaration. State the key consequence or contrast in `accDescr:` — this
  helps both screen readers and LLMs scanning the concept quickly.
- **Stable IDs across sibling concepts.** Reuse consistent node IDs (matching
  concept IDs or real code symbols) across related diagrams so diffs stay small
  and readers recognize the same service across views.
- **Keep density readable.** Quote flowchart labels, preserve exact code
  literals (`POST /orders`, `orderId`, `422`), avoid custom CSS/HTML labels,
  and split a diagram if it exceeds ~9 flow nodes, 12 edges, or 5 sequence
  lifelines.
- **Targeted updates.** On `/okf update`, edit only the changed lines in an
  existing Mermaid fence, preserving existing node IDs and updating `accDescr:`
  if the behavior changed.

## Checking diagrams

Run:

```bash
python3 "$OKF" diagrams --bundle docs/knowledge --repo . --check
```

This inventories all Mermaid blocks, flags missing `accTitle:`/`accDescr:` or
empty fences, suggests high-value concepts missing diagrams, and — when
`mermaid-design` and Node 22.13+ are installed — runs
`node "$MERMAID_DESIGN/scripts/mermaid-design.mjs" check <file.md> --json` on
every concept with Mermaid fences.
