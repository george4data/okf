# Guide: codebase bundles (`code` profile)

For documenting a repo: what it is for, how it works, and the rules it enforces.
Commands here assume the bundle is `docs/knowledge` inside the repo. A bundle
elsewhere works the same: `okf init --bundle <dir> --repo <code>` records the
repo in the bundle, and later commands find it.

**Deterministic first.** Everything a parser, ripgrep or git can answer is
answered by `scripts/okf.py` for free. Spend model tokens only on judgment: what
a subsystem is *for*, what rule the code encodes, what would break if it
changed. Never spend a token rediscovering an import edge, a route table, a file
owner or a churn count.

Types and templates: [`concept-types.md`](concept-types.md). Brief for each
author: [`authoring.md`](authoring.md). Diagrams: [`diagrams.md`](diagrams.md).

Depth flags for `create`: `--quick` (deterministic only, no authoring), default
**standard** (~20–50 concepts), `--deep` (per-module concepts, business rules,
explicitly labeled decision hypotheses; 60–150+).

## Create

### 1. Scan (deterministic, seconds)

```bash
python3 "$OKF" init --profile code --bundle docs/knowledge --repo . --ignore-state \
  --title "<project>" --description "<one-sentence bundle scope>"
python3 "$OKF" scan --repo . --out docs/knowledge/.okf/scan.json
```

Read the printed summary. It gives you the census, entrypoints, import graph
size, routes, data models, **git co-change coupling**, harvested docs, and the
proposed clusters. This is your map — do not go exploring the repo by hand
before reading it.

If `--quick`, skip to step 5.

### 2. Decide the concept set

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

### 3. Author (the only expensive pass)

Author locally by default. If delegation is authorized and available, assign
independent concepts within the host concurrency limit. Use the brief
in [`reference/authoring.md`](authoring.md) plus:

```bash
python3 "$OKF" skeleton --repo . --cluster <cluster-id> --doc-lines 2 --no-tests
```

Skeletons keep declarations, full signatures, type bodies and docstrings while
eliding statement bodies — the API surface without the implementation noise.
Pass targeted paths instead of `--cluster` when a concept spans directories;
those positional paths must be **files**, not directories — a directory
produces empty output and exit 0, which is silent, so check you got something.
Only read whole files for the few passages a concept actually quotes.

Each author creates its assigned concepts with `okf add` (see
"Writing concepts" in `SKILL.md`) and checks links against the planned
concept ids. Local authoring uses the same evidence and quality requirements.

**Diagrams in Markdown (via `mermaid-design`):** Keep every concept as plain
Markdown (`.md`) — never shard concepts into `.html`. For spatial or ordered
concepts (`Architecture`, `Workflow`, `Interface`, `Business Rule`, `Data Store`,
complex `Subsystem` boundaries), author native ```` ```mermaid ```` fences using
the [`mermaid-design`](https://github.com/george4data/mermaid-design) skill and
[`reference/diagrams.md`](diagrams.md) (including `accTitle:` and
`accDescr:`, exact code literals, and grounded facts only). Skip diagrams where
a list or table is clearer.

### 4. Verify against the code

```bash
python3 "$OKF" verify --bundle docs/knowledge --repo . --stamp
python3 "$OKF" diagrams --bundle docs/knowledge --repo . --check
```

Verification checks that sources still say what they said, not whether the prose
is entailed by them.
`diagrams --check` audits native Mermaid fences (checking `accTitle:` /
`accDescr:` and running `mermaid-design`'s static checker when installed).
Read the cited implementation to review meaning before stamping.
The verify states, and what to do about each, are in `SKILL.md`.

Under OKF v0.3 §5.3, a verification event is only
current when `verified[].at >= generated.at`, so run `verify --stamp` *after*
updating `generated.at`. Fix anything reported `missing` or `drifted` before
finishing; those are claims pointing at code that does not exist as described.

Never write a `human:` verifier. Only the user can claim human review.

### 5. Emit

```bash
python3 "$OKF" finish --bundle docs/knowledge --repo . --name "<project>"
python3 "$OKF" log --bundle docs/knowledge --kind Creation --message "..."
```

`finish` regenerates every `index.md` (preserving root bundle metadata per
§8.1), builds `graph.json` + `viz.html`, records `.okf/state.json`, and runs
the OKF v0.3 conformance check. Resolve any conformance error before reporting
done.

Report: concept count, edge count by kind, orphan count, trust distribution,
and anything you deliberately left out.

## Update

```bash
python3 "$OKF" state dirty --bundle docs/knowledge --repo .
```

This prints exactly three things that matter:

- **affected concepts** — sources changed. Review these and linked dependents
  whose assumptions may also have changed; re-author where needed (updating
  `generated.at` for meaningful content edits). When updating an existing
  Mermaid fence, follow `mermaid-design`'s targeted-edit rule: preserve existing
  node IDs and untouched lines, and update `accDescr:` if behavior changed.
- **orphaned concepts** — sources gone. Set `status: deprecated`, add
  `superseded_by: <path>` when a replacement concept exists (§5.4), and explain
  what replaced them. Never delete a concept; the bundle keeps its history.
  When moving/renaming a concept, keep a deprecated stub at the old path with
  `superseded_by` pointing to the new path so existing links keep resolving.
- **unclaimed new files** — code no concept covers. Decide whether each needs a
  new concept or belongs in an existing one.

Then repeat steps 3 (for the affected set only), 4 and 5, logging with
`--kind Update`.
