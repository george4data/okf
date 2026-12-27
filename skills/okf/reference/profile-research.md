# Guide: research bundles (`research` profile)

For finding something out over time: questions, what was read, what it shows.

```bash
python3 "$OKF" init --profile research --bundle <dir> --title "<topic>"
python3 "$OKF" profile research       # every type, its headings and its fields
```

## How the types fit together

`Question` ← `Finding` ← `Source Note` or `Experiment`

- Start with the Questions. They decide what is worth reading.
- **Source Note**: one per paper, page or interview. Keep what *it says* apart
  from what *we think*, under separate headings.
- **Finding**: one claim, citing every note that supports it. Cite the ones that
  disagree too, and say how. `x-okf-confidence` is your judgment, so give the
  reason under Limits.
- **Question**: keep "Answer so far" current as findings arrive.

## Rules

- Cite only what you opened. If you saw only an abstract or a search result, say
  so in the note.
- Save a copy of a page or paper under `references/` when its license allows,
  and cite its lines: `/references/smith-2025.md#L40-L52` with an `anchor`. Then
  `okf verify` can check it, and `okf state dirty` reports when the copy changes.
- Set `stale_after` on findings about anything that moves, such as prices,
  versions or benchmarks.
- When a finding is overturned, write the new one and mark the old one
  `status: deprecated` with `superseded_by`. Knowing it was wrong is useful.
