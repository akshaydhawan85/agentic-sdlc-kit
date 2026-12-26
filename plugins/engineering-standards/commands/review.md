---
description: Review the current changes against the engineering standards and cite rule IDs
argument-hint: "[base-ref, default origin/main]"
allowed-tools: Read, Grep, Glob, Bash(git diff:*), Bash(git log:*), Bash(git status:*), Bash(git merge-base:*)
---

Use the `standards-review` skill to review the changes on this branch.

Base ref: `$ARGUMENTS` (if empty, use `origin/main`; if that does not exist, use `main`).

1. Run `git status --short` and `git diff --stat <base>...HEAD`, then `git diff <base>...HEAD` plus `git diff` for uncommitted work.
2. Follow the skill's procedure and output format exactly.
3. Do not modify any files.
