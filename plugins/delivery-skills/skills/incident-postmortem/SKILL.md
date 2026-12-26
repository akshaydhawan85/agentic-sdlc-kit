---
name: incident-postmortem
description: Draft a blameless incident postmortem with timeline, impact, root cause, contributing factors and owned action items. Use after an outage, data issue or security incident once service is restored.
---

# Incident postmortem

A postmortem explains what happened and makes the next incident less likely or less severe. It is blameless: it examines systems and decisions, not individuals.

## Procedure

1. Collect facts: alerts, dashboards, logs, deploy history, chat timeline, tickets. Ask for what you cannot see.
2. Build a timeline in UTC from first trigger to full recovery. Mark detection, escalation, mitigation and resolution.
3. Quantify impact: duration, users or requests affected, data affected, SLO budget consumed, financial or contractual effect if known.
4. Find the root cause by asking "why" until you reach something the team can change. Separate the trigger from the underlying cause.
5. List contributing factors: missing alerts, unclear runbooks, risky deploy practices, absent tests.
6. Write what went well. It tells the team what to keep.
7. Write action items that are specific, owned and dated. Prefer changes that remove a class of failure over reminders to be careful.

## Template

```markdown
# Postmortem: <short title>

- Date of incident: YYYY-MM-DD
- Severity: <SEV level>
- Status: Draft | Reviewed
- Authors: <names or roles>

## Summary
<Three sentences: what broke, who was affected, how it was fixed.>

## Impact
<Duration, scope, data, SLO budget.>

## Timeline (UTC)
| Time | Event |
|------|-------|

## Root cause
<The underlying cause, and the trigger.>

## Contributing factors
- ...

## What went well
- ...

## Action items
| Action | Type (prevent/detect/mitigate) | Owner | Due |
|--------|--------------------------------|-------|-----|
```

## Rules

- No blame and no names attached to mistakes. Describe actions and the context that made them reasonable at the time.
- Do not paste secrets, tokens or personal data from logs into the document (LOG-02).
- Mark anything uncertain as such rather than presenting a guess as fact.
