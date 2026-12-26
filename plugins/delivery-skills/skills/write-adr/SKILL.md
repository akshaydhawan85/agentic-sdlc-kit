---
name: write-adr
description: Write an architecture decision record that captures a technical decision, the options considered and the consequences. Use when a design choice is made or needs to be proposed for review.
---

# Write an ADR

An ADR records one decision so that someone joining later understands what was chosen, why, and what it costs.

## Procedure

1. Find the ADR directory (`docs/adr/`, `docs/decisions/` or similar) and the highest existing number. If none exists, use `docs/adr/` and start at 0001.
2. Confirm the decision is a single decision. Split it if the title needs "and".
3. Gather context from the code, tickets and the conversation. Note the forces: requirements, constraints, deadlines, team skills.
4. List at least two real options, including "do nothing" when it is viable. For each, give the main benefit and the main cost.
5. State the decision and the reason in one or two sentences a reviewer can disagree with.
6. Write consequences honestly: what gets easier, what gets harder, and what follow-up work it creates.
7. Set status to `Proposed` unless the user says it is accepted.

## Template

```markdown
# NNNN. <Decision title in imperative form>

- Status: Proposed | Accepted | Superseded by NNNN
- Date: YYYY-MM-DD
- Deciders: <names or roles>

## Context
<The problem and the forces at play. No solution yet.>

## Options considered
1. **<Option A>**: <benefit>; <cost>
2. **<Option B>**: <benefit>; <cost>

## Decision
<What we will do, and the main reason.>

## Consequences
- Positive: ...
- Negative: ...
- Follow-up: ...
```

## Quality bar

- A reader can tell why the rejected options lost.
- No option is a straw man.
- The ADR is short: one to two pages.
