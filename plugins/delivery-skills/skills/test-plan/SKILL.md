---
name: test-plan
description: Produce a risk-based test plan for a feature or change, covering scope, test levels, cases, data, environments and exit criteria. Use before implementing or releasing a significant change.
---

# Test plan

A test plan decides what to test, at which level and to what depth, based on risk. It is a working document, not a ceremony.

## Procedure

1. Read the requirement, design or diff. List the behaviours the change introduces or alters.
2. Rate each behaviour by risk: likelihood of failure times impact if it fails. Security, money, data integrity and public contracts are high impact by default.
3. Choose the test level for each behaviour: unit for logic, integration for boundaries with databases or services, contract for APIs (API-01, API-02), end-to-end only for critical user journeys.
4. Write cases as a table: input or state, action, expected result. Include boundaries, error paths and the deny path of every security check (TST-05).
5. Define test data and environments. Use synthetic data; never copy production personal data.
6. State non-functional checks if relevant: performance budget, load, accessibility, failure injection.
7. Define exit criteria: what must pass before release, and what is accepted as known risk.

## Template

```markdown
# Test plan: <feature>

## Scope
In scope: ...
Out of scope: ...

## Risk analysis
| Behaviour | Likelihood | Impact | Risk | Test level |
|-----------|------------|--------|------|------------|

## Test cases
| ID | Level | Given | When | Then |
|----|-------|-------|------|------|

## Test data and environments
...

## Non-functional checks
...

## Exit criteria
- ...
```

## Rules

- Every high-risk behaviour has at least one automated test.
- Prefer table-driven tests for rule-like logic (TST-04) and deterministic tests (TST-02).
- Mark manual-only checks explicitly and say why they cannot be automated.
