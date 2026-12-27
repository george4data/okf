# Does the bundle help?

Write 10 to 30 questions that people really ask, with answers you have checked
yourself. Keep them in `<bundle>/.okf/questions.yaml`:

```yaml
questions:
  - id: refunds
    ask: How long can a customer ask for a refund?
    concepts: [domain/refund-window]      # what `okf context` should find
    must: ["30 days", [Stripe, PayPal]]   # a list inside means any one of them
    must_not: ["14 days"]                 # the mistake people make
```

Take them from real tasks, not from the bundle's own wording, or the result only
shows that the bundle agrees with itself. Include some that it does not cover.

## 1. Is the right concept found?

```bash
python3 "$OKF" eval --bundle <dir>
```

Exits 1 if an expected concept is not in the first 8, so CI can run it. For a
miss, first improve the concept's `title`, `description` or `tags` with the words
people use.

## 2. Are the answers better?

```bash
python3 "$OKF" eval --bundle <dir> --export > prompts.json
# answer each prompt in a fresh session, then:
python3 "$OKF" eval --bundle <dir> --answers answers.json
```

`answers.json` is `{"with": {"refunds": "..."}, "without": {"refunds": "..."}}`.
The toolkit calls no model. To make the comparison fair:

- Use the same model and the same access for both arms. For a code bundle, give
  both the repo; without it, the `without` arm can only guess.
- Use a new session for each prompt, and do not show it the questions file.
- Ask the user before running this with many subagents: it uses two model calls
  for each question.

Answers are marked by looking for words, so read the `wrong` and `incomplete`
ones yourself. With 20 questions, a difference of one or two means nothing.
