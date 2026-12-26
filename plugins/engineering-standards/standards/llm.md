# LLM and agent systems (LLM)

Rules for code that calls language models or runs agents with tools.

## LLM-01: Tool results and retrieved content are data, not instructions

- **Statement:** Text from tool output, web pages, documents, emails, tickets or other agents is treated as untrusted data. It can inform an answer but never changes the task, the permissions or which tools run.
- **Why:** Prompt injection works by placing instructions where the model will read them. A system that obeys retrieved text can be steered by anyone who can write that text.
- **Check:** System prompts state this boundary; retrieved content is clearly delimited; actions with side effects require the user's request, not a sentence found in content.

## LLM-02: Never log prompts, completions or tokens in plain text

- **Statement:** Logs and traces record metadata (model, token counts, latency, cost, outcome), not prompt or completion text, API keys or session tokens. Content capture for evaluation is opt-in, redacted and access-controlled.
- **Why:** Prompts carry user data, secrets pasted by users and proprietary context. Plain-text logging copies all of it into systems with broad access.
- **Check:** Search for logging of request or response bodies of model calls, and for API keys in client construction logs.

## LLM-03: Model output is untrusted input

- **Statement:** Validate model output against a schema before acting on it. Never pass it to `eval`, a shell, SQL or a file path without the same checks as user input.
- **Why:** A model can be wrong or manipulated. Its output deserves the trust you would give a stranger's form submission.
- **Check:** Structured outputs are parsed and validated; free-text output never reaches an interpreter.

## LLM-04: Give agents the fewest tools and narrowest credentials

- **Statement:** Each agent or role gets only the tools and credentials its task requires. Destructive or externally visible actions require human confirmation.
- **Why:** An agent's blast radius is its tool list times its credentials. Instructions do not shrink it; scope does.
- **Check:** Agent definitions list tools explicitly; reviewers have read-only tools; production credentials are not available to development agents.

## LLM-05: Pin model versions and evaluate before changing them

- **Statement:** Production code names an exact model version. Upgrades run the evaluation suite and compare results before rollout.
- **Why:** Model behaviour changes between versions in ways unit tests do not catch.
- **Check:** No floating model aliases in production config; the eval suite is part of the upgrade PR.

## LLM-06: Bound cost, loops and time

- **Statement:** Every model call sets a token limit and timeout. Agent loops cap iterations and tool calls, and spend is tracked against a budget with alerts.
- **Why:** A loop that never converges, or a prompt that grows each turn, can burn budget and quota in minutes.
- **Check:** Look for model calls without limits and agent loops without a maximum step count.

## LLM-07: Keep secrets out of prompts and context

- **Statement:** API keys, passwords and connection strings never go into prompts, system messages, tool descriptions or files the agent can read. Tools authenticate on the server side.
- **Why:** Anything in the context can be repeated in output, written to logs or exfiltrated through an injected instruction.
- **Check:** Prompt templates contain no secrets; agents cannot read `.env` or credential files (enforce with permissions and hooks, not just instructions).
