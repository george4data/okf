# Concept types for a codebase bundle

OKF fixes no taxonomy — `type` is a free string and consumers must tolerate
anything. This is the vocabulary this skill uses, chosen so the viewer colours
them consistently and `index.md` groups them in a sensible reading order.

| Type | Directory | One per | Answers |
|---|---|---|---|
| `Codebase` | `/` | repo | What is this, who runs it, what does it do |
| `Architecture` | `architecture/` | 1–3 | Shape, boundaries, entrypoints, topology |
| `Subsystem` | `subsystems/` | cluster | What this area owns and why it exists |
| `Module` | `subsystems/` | file group (deep only) | A single significant module |
| `Domain Entity` | `domain/` | model | What a thing *is* and its invariants |
| `Business Rule` | `domain/` | rule | A policy the code enforces |
| `Constraint` | `domain/` | invariant | Something that must never happen |
| `Interface` | `interfaces/` | surface area | Endpoints, events, CLI, public API |
| `API Endpoint` | `interfaces/` | endpoint (deep only) | One route in detail |
| `Data Store` | `data/` | store | Schema, ownership, retention |
| `Workflow` | `workflows/` | flow | A path through the system end to end |
| `Decision` | `decisions/` | decision | What was chosen, what was rejected, why |
| `Runbook` | `operations/` | procedure | How to build, deploy, recover |
| `Convention` | `conventions/` | pattern | House style and anti-knowledge |
| `Integration` | `references/` | dependency | An external system and its contract |
| `Attested Computation` | `computations/` | formula | A sanctioned computation (§10) |
| `Reference` | `references/` | document | Mirrored external material |

Ordinary `create` runs produce `Codebase`, `Architecture`, `Subsystem`,
`Domain Entity`, `Business Rule`, `Interface`, `Data Store`, `Workflow`,
`Decision`, `Runbook`, `Convention`. `Module`, `API Endpoint` and
`Constraint` are `--deep` additions.

---

## Templates

### Subsystem

The workhorse. One per cluster.

```markdown
---
type: Subsystem
title: Session handling
description: Issues, validates and revokes user sessions as signed cookies.
tags: [auth, security]
status: stable
generated: { by: okf-skill/0.6, at: "2026-08-17T09:00:00Z" }
sources:
  - id: session-impl
    resource: repo:src/auth/session.py#L40-L88
    title: Session creation
    anchor: "def create_session"
    author: "human:dana"
    usage_count: 63
    last_modified: "2026-07-02"
usage_window: { from: "2025-08-17", to: "2026-08-17" }
not:
  - term: "sessions live in Redis"
    why: "Redis holds rate-limit counters only; grepping for redis in auth/ misleads"
    instead: "signed cookies, with server-side state in the `sessions` table"
---

# What it owns

One paragraph: the responsibility, stated as a boundary. What falls inside,
what deliberately does not.

# How it works

The mechanism, not a narration of the code. Name the entry function, the state
it touches, the failure modes.[^session-impl]

# Boundaries

Depends on [the user model](../domain/user.md). Used by
[the login flow](../workflows/login.md).

# Watch out

Non-obvious constraints, ordering requirements, sharp edges. This section is
often the most valuable one in the document.

[^session-impl]: Session creation
```

### Domain Entity / Business Rule

```markdown
---
type: Business Rule
title: Refund eligibility window
description: Orders are refundable for 30 days after delivery, with two exceptions.
tags: [billing, policy]
status: stable
generated: { by: okf-skill/0.6, at: "2026-08-17T09:00:00Z" }
sources:
  - id: refund-check
    resource: repo:src/billing/refunds.py#L112-L140
    title: eligibility check
    anchor: "def is_refundable"
---

# Rule

State the rule in one sentence, then the exceptions as a list.[^refund-check]

# Where it is enforced

The single place that decides, and any place that duplicates the decision —
duplication is worth calling out explicitly.

# What breaks if it changes

[^refund-check]: eligibility check
```

### Workflow

Cross-cutting flows are what nobody documents and everybody needs. Find
candidates in the scan's co-change table. Pair `# Steps` with a native
`mermaid-design` diagram (`process` or `request-response` blueprint; see
[`reference/diagrams.md`](diagrams.md)) when ordering, replies, or failure
branches matter.

````markdown
---
type: Workflow
title: Checkout
description: Cart submission through payment capture to order confirmation.
tags: [checkout, payments]
status: stable
generated: { by: okf-skill/0.6, at: "2026-08-17T09:00:00Z" }
sources:
  - id: checkout-handler
    resource: repo:src/api/checkout.py#L22-L96
    title: checkout handler
    anchor: "def post_checkout"
---

# Flow

```mermaid
sequenceDiagram
    accTitle: Checkout payment flow
    accDescr: Checkout validates cart stock, captures payment with the PSP, and confirms the order; PSP failure leaves a 15-minute cart hold without creating an order.
    participant client as Client
    participant checkout as Checkout API
    participant cart as Cart
    participant psp as Payment PSP
    client->>checkout: POST /checkout
    checkout->>cart: Validate price and stock
    cart-->>checkout: Cart held
    checkout->>psp: Authorize payment
    alt Payment authorized
        psp-->>checkout: Captured
        checkout-->>client: 201 Order confirmed
    else PSP rejected
        psp-->>checkout: Declined
        checkout-->>client: 402 Payment required (hold expires in 15 min)
    end
```

# Steps

1. **Validate cart** — [cart](../subsystems/cart.md) rechecks price and stock.[^checkout-handler]
2. **Authorize payment** — [payments](../subsystems/payments.md) calls the PSP.
3. ...

# Failure modes

| Fails at | Effect | Recovery |
|---|---|---|
| step 2 | cart held, no order | user retries; hold expires in 15 min |

[^checkout-handler]: checkout handler
````

### Decision

```markdown
---
type: Decision
title: Signed cookies over server-side sessions
description: Why session state is a signed cookie rather than a Redis-backed store.
tags: [auth, adr]
status: stable
generated: { by: okf-skill/0.6, at: "2026-08-17T09:00:00Z" }
sources:
  - id: adr-0007
    resource: repo:docs/adr/0007-sessions.md
    title: ADR-0007
---

# Decision
# Context
# Alternatives rejected
# Consequences

[^adr-0007]: ADR-0007
```

A decision inferred from commit history rather than an ADR must say so, and
should carry `status: draft` until a human confirms it.

### Convention (and anti-knowledge)

The one place to be liberal with `not:`. Every wrong assumption you correct
saves a future reader a wrong turn.

```markdown
---
type: Convention
title: Error handling
description: Errors are raised as typed exceptions and mapped to responses at the edge.
tags: [conventions]
status: stable
generated: { by: okf-skill/0.6, at: "2026-08-17T09:00:00Z" }
not:
  - term: "handlers return error tuples"
    why: "three legacy handlers in api/legacy/ still do; the rest do not"
    instead: "raise a DomainError subclass; the edge middleware maps it"
---
```

### Attested Computation

Reach for this when the codebase contains a value whose derivation is
contested or load-bearing — a pricing formula, an SLO query, a billing
calculation. See §10 of the spec digest. `runtime` is required; an inline
computation must be a fenced code block under `# Computation`, and `attester`
is required before consumers may mark runs attested. Use `/references/...` for
bundle-root paths in `computation`, `executor.resource`, and `attester.resource`.
