# Model tiering

Each role agent names a model tier in its frontmatter. The tier is a deliberate trade between how costly a mistake in that role is and how often the role runs.

| Role | Tier | Runs | Why this tier |
|------|------|------|---------------|
| planner | opus | Once per non-trivial task | Every later step builds on the plan, so planning errors are the most expensive. |
| security-auditor | opus | Only on changes touching auth, input, secrets, infra or model calls | A missed vulnerability costs far more than the tokens; it needs adversarial reasoning across files. |
| code-reviewer | sonnet | On every change | Strong code understanding at a cost the team can pay many times a day. |
| test-engineer | sonnet | Most changes | Real engineering work with well-understood structure. |
| bug-tracer | sonnet | Per bug | Long, tool-heavy investigations; sonnet balances depth and session cost. |
| release-checker | haiku | Per release | A fixed checklist of lookups; anything requiring judgement goes to a human. |
| docs-writer | haiku | After features land | Summarising and formatting from existing code; cheap and fast is enough. |

## How to think about cost

- **Cost scales with frequency times context.** A reviewer that runs on every PR with a large diff dominates spend even on a mid-tier model. Keep its context tight: pass the diff and the relevant files, not the whole repository.
- **Expensive models earn their place on rare, high-leverage calls.** Planning once on opus and executing many steps on sonnet is usually cheaper and better than doing everything on either tier.
- **Cheap models need narrow jobs.** Haiku is reliable on checklists and transformation tasks with clear inputs. Give it explicit output formats and tell it to report "unknown" rather than guess.
- **Escalate, do not upgrade everything.** If a haiku or sonnet role keeps failing on a class of task, move that task to a separate role on a higher tier instead of raising the tier for all work.
- **Measure.** Track tokens and outcomes per role (LLM-06). Revisit tiers when prices or model capabilities change, and check current published pricing rather than relying on numbers in this document.

## Aliases versus pinned versions

The agents use tier aliases (`haiku`, `sonnet`, `opus`), which follow the current model of each tier. That suits developer tooling, where staying current is usually worth more than reproducibility. Production systems that call models directly should pin exact model versions and run evaluations before upgrading (LLM-05). To pin a role, replace the alias in its frontmatter with a full model ID, or use `inherit` to follow the session's model.
