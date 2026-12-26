# agentic-sdlc-kit

A Claude Code plugin marketplace for rolling coding agents out to an engineering team without handing them the keys. It bundles a guard hook that denies or asks before risky tool calls, engineering standards with stable rule IDs, role subagents with deliberate model tiers, reusable delivery skills, and an exporter that turns the same guidance into Cursor rules and a Codex `AGENTS.md`.

## Why

- Agents run with a developer's credentials. One `git push --force`, `curl | bash` or `cat .env` is enough to cause real damage, and prompt injection can make the model try it.
- Prefix-based permission rules miss compound commands, wrappers and `bash -c`. A hook that actually parses the shell catches far more.
- Standards that live in people's heads are not reviewable. Rules with IDs (SEC-03, LLM-01) can be cited in reviews, exported to other tools and tested.

## Install

In Claude Code:

```text
/plugin marketplace add akshaydhawan85/agentic-sdlc-kit
/plugin install sdlc-guardrails@agentic-sdlc-kit
/plugin install engineering-standards@agentic-sdlc-kit
/plugin install role-agents@agentic-sdlc-kit
/plugin install delivery-skills@agentic-sdlc-kit
```

For a team, commit this to the project's `.claude/settings.json` so everyone gets the same plugins, and add the permission rules from [`examples/settings.json`](examples/settings.json):

```json
{
  "extraKnownMarketplaces": {
    "agentic-sdlc-kit": { "source": { "source": "github", "repo": "akshaydhawan85/agentic-sdlc-kit" } }
  },
  "enabledPlugins": {
    "sdlc-guardrails@agentic-sdlc-kit": true,
    "engineering-standards@agentic-sdlc-kit": true,
    "role-agents@agentic-sdlc-kit": true,
    "delivery-skills@agentic-sdlc-kit": true
  }
}
```

The guard needs `python3` (3.11 or newer) on `PATH`. It uses only the standard library.

## Plugins

| Plugin | What you get |
|--------|--------------|
| [`sdlc-guardrails`](plugins/sdlc-guardrails) | `PreToolUse` hook on Bash, Read, Edit, MultiEdit, Write, NotebookEdit and Grep. 9 deny rules and 9 ask rules in [`rules.json`](plugins/sdlc-guardrails/hooks/rules.json). Never returns `allow`. |
| [`engineering-standards`](plugins/engineering-standards) | 44 rules in 8 categories (SEC, API, ERR, LOG, OBS, TST, DEP, LLM), each with statement, why and how to check. `standards-review` skill and `/engineering-standards:review` command. |
| [`role-agents`](plugins/role-agents) | planner and security-auditor (opus), code-reviewer, test-engineer and bug-tracer (sonnet), release-checker and docs-writer (haiku). Reviewers get read-only tools. See [model tiering](docs/model-tiering.md). |
| [`delivery-skills`](plugins/delivery-skills) | `write-adr`, `pr-description`, `incident-postmortem`, `test-plan`. |

## Guard rules

| Deny | Ask |
|------|-----|
| D01 force push (`-f`, `--force`, `--force-with-lease`, `+ref`) | A01 kubectl mutations (not get/describe/logs) |
| D02 push to main, master, release/* (incl. `HEAD:main`, bare `git push` on main) | A02 terraform apply/destroy/import/state rm |
| D03 `rm -r` on /, ~, `..`, system dirs; `--no-preserve-root` | A03 helm install/upgrade/uninstall/rollback |
| D04 DROP, TRUNCATE, DELETE/UPDATE without WHERE | A04 any other git push |
| D05 reading `.env*` (not `.env.example`), keys, cloud and registry credentials | A05 `gh pr merge`, releases, repo delete, secrets |
| D06 piping a download into a shell or interpreter | A06 `reset --hard`, `clean -f`, `branch -D`, rebase, filter-* |
| D07 npm/pnpm/yarn/cargo/twine/gem publishing | A07 aws/gcloud/az create, delete, deploy, terminate... |
| D08 changing git identity, credential helpers, URL rewrites | A08 docker push, prune |
| D09 `--no-verify`, `core.hooksPath`, editing the guard or `.claude/settings*.json` | A09 adding a dependency (not `npm ci` or `pip install -r`) |

Commands are parsed, not pattern-matched as text: `bash -c 'git push --force'`, `sudo rm -rf /`, `FOO=1 terraform apply`, `/usr/bin/git push origin HEAD:main`, `echo x && git push -f`, `$(cat .env)` and `cat ./config/../.env` are all caught. Deny beats ask. Malformed input, unparseable shell or broken rules deny (fail closed). Set `SDLC_GUARD_LOG` to append rule ID, decision, tool and timestamp for each decision; command text is never logged.

## Safety model

```mermaid
flowchart LR
    I[Instructions<br/>CLAUDE.md, standards] --> P[Permission rules<br/>settings.json] --> G[Guard hook] --> C[Scoped credentials] --> B[Branch protection<br/>CODEOWNERS]
```

Weakest on the left, strongest on the right. The local layers make mistakes and attacks rare and noisy; the remote layers make them small. [docs/safety-model.md](docs/safety-model.md) explains each layer, what the hook cannot stop, and walks through a prompt-injection example.

## Cursor and Codex

`tools/export.py` generates [`exports/cursor/.cursor/rules/*.mdc`](exports/cursor/.cursor/rules) and [`exports/codex/AGENTS.md`](exports/codex/AGENTS.md) from the same standards, skills and guard rules. Copy them into a project. Outside Claude Code the guard rules become instructions, the weakest layer, so pair them with credentials and branch protection.

## Adding or changing a guard rule

1. Edit [`rules.json`](plugins/sdlc-guardrails/hooks/rules.json). IDs are stable: `GUARD-Dnn` for deny, `GUARD-Ann` for ask. Never reuse a retired ID.
2. Each rule has `patterns`, a list of matchers; any matcher can trigger the rule, and every field in a matcher must hold. Useful fields: `command` (globs on the command name after unwrapping), `subcommand` (leading words, each a regex), `any_flag`, `any_positional`, `any_arg`, `none_arg`, `value_options`, `option_value`, `stdin`, `piped_from`, `subst_from`, `path` / `path_exclude` / `path_regex` with `path_sources`, `push_targets`, and `tools` for Read/Edit/Write/Grep rules.
3. Add cases to the tables in [`tests/test_guard.py`](tests/test_guard.py): at least one hit, one near miss that must stay silent, and one bypass attempt.
4. Run the checks below, then `python tools/export.py` and commit the regenerated exports.

## Development

```bash
python -m pip install pytest ruff
ruff check .
pytest -q
python tools/validate.py
python tools/export.py --check
claude plugin validate .          # and each plugins/<name>
```

## Limits

- The hook sees command text, not effects. Variables (`F=.env; cat $F`), scripts written then run, `python -c`, Makefile and npm scripts, git aliases and symlinks get past it. Credentials and branch protection are the controls that hold regardless.
- Rules are deliberately conservative and will sometimes ask or deny when a human would not. For example `*.pem` also matches public certificates, so `openssl x509 -in cert.pem` is denied. Fix false positives in `rules.json` with a test.
- The settings-layer example uses prefix rules and is coarser than the hook: it asks for every `npm install`, for example.
- Only the tools listed in `hooks.json` are inspected. MCP tools are not.
- Tested on Linux with bash semantics. macOS should behave the same but is untested; Windows needs `python3` on `PATH` and is untested.

## License

[MIT](LICENSE)
