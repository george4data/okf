# Upgrading a bundle to a newer OKF version

Use this to migrate an existing bundle to a newer OKF specification version
(e.g. `0.1` → `0.2` → `0.3`, and future versions registered in `okfkit/upgrade.py`).

## 1. Preview the upgrade plan (read-only)

```bash
python3 "$OKF" upgrade --bundle docs/knowledge --dry-run
```

Inspect the detected version, migration path, planned automatic rewrites
(such as prefixing bare bundle-root path fields with `/` per v0.3 §6.2,
normalizing timestamps, fencing inline computations, and updating root
`index.md`), and any **review items** requiring judgment.

## 2. Apply deterministic migrations

```bash
python3 "$OKF" upgrade --bundle docs/knowledge
```

Optionally pass `--title`, `--description`, and `--license` to populate OKF
v0.3 §8.1 bundle metadata in the root `index.md` (existing root metadata is
always preserved). By default, `upgrade` applies all deterministic steps,
regenerates `index.md` + `graph.json` + `viz.html`, updates `.okf/state.json`,
prepends a `Migration` entry to `log.md`, and runs `validate`.

## 3. Resolve review items with judgment

Deterministic migration never fabricates human sign-offs, timestamps, or
replacement targets. Review every reported item:

- **`trust_tier_dropped`**: under v0.3 §5.3, verifications predating
  `generated.at` stay as history and no longer grant `human-reviewed` or
  `machine-confirmed`. Re-verify against current code (`okf verify --stamp` for
  machine-confirmed) or flag the user for human review. Never forge `human:`.
- **`missing_superseded_by`**: add `superseded_by: <path>` on deprecated
  concepts where a replacement exists.
- **`malformed_timestamp` / `malformed_stale_after`**: fix to valid RFC 3339
  (`YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ`) or omit `stale_after` if unknown.
- **`attested_computation_incomplete` / `non_concept_markdown` / `log_has_frontmatter`**:
  complete or confirm intent.

Then run `okf verify --bundle docs/knowledge --repo .` and `okf finish` if you
edited concepts manually, and report before/after version, changes, trust
distribution, and conformance.
