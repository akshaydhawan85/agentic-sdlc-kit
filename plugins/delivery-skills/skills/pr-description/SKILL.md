---
name: pr-description
description: Write a pull request title and description from the branch diff, covering what changed, why, how it was tested and what reviewers should look at. Use when opening or updating a pull request.
---

# Pull request description

A good description lets a reviewer understand the change before reading the diff and tells a future reader why it exists.

## Procedure

1. Read the full diff against the base branch and the commit messages. Read the linked issue if there is one.
2. Write a title under 72 characters in the imperative mood, prefixed with the type if the project uses one (`feat:`, `fix:`, `chore:`).
3. Summarise what changed and why in two to four sentences. The why matters more than the what.
4. List notable changes as bullets grouped by area. Skip trivial edits.
5. Describe testing with the actual commands run and their result. Say what was not tested.
6. Call out risk: migrations, config changes, new dependencies (with the DEP-02 justification), security-relevant code, and the rollback plan.
7. Point reviewers at the parts that need the most attention.

## Template

```markdown
## Summary
<What and why, 2 to 4 sentences.>

## Changes
- <area>: <change>

## Testing
- `<command>`: <result>
- Not tested: <gaps>

## Risk and rollback
<Migrations, flags, dependencies, how to revert.>

## Review focus
<Files or decisions that need careful eyes.>

Closes #<issue>
```

## Rules

- Describe only what is in the diff. Do not claim tests that were not run.
- Keep secrets, internal hostnames and customer data out of the description.
- Follow any attribution rules the repository or the user has set.
