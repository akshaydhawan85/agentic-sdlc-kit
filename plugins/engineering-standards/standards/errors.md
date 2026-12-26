# Error handling (ERR)

How code reports, propagates and recovers from failure.

## ERR-01: Never swallow errors silently

- **Statement:** Catch an error only where you can handle it. A catch block either recovers, translates with context, or re-raises. Empty handlers are not allowed.
- **Why:** A swallowed error turns a loud, diagnosable failure into wrong data discovered weeks later.
- **Check:** Search the diff for empty `catch`/`except` blocks, `except Exception: pass`, ignored error returns and `_ = err`.

## ERR-02: Add context when re-raising

- **Statement:** When an error crosses a layer, wrap it with what was being attempted and the relevant identifiers, and keep the original cause attached.
- **Why:** "connection refused" alone does not say which dependency, which request or which tenant.
- **Check:** Re-raised errors use the language's cause chaining (`raise ... from`, `%w`, `cause:`) and name the operation.

## ERR-03: Separate expected failures from bugs

- **Statement:** Expected outcomes such as not-found, validation failure or conflict are modelled as typed results or domain errors. Exceptions and 5xx responses are reserved for faults.
- **Why:** Mixing them hides real bugs in noise and makes alerting on errors meaningless.
- **Check:** Client mistakes map to 4xx with a specific code; 5xx paths are only reached by unexpected conditions.

## ERR-04: Retry only transient errors, with limits

- **Statement:** Retries apply only to errors known to be transient, use exponential backoff with jitter, have a maximum attempt count and respect the caller's deadline.
- **Why:** Unbounded or synchronised retries turn a brief outage into a self-inflicted overload.
- **Check:** Each retry loop names the errors it retries, its cap and its backoff. Nothing retries a 4xx or a validation error.

## ERR-05: Fail closed on security decisions

- **Statement:** If an authorisation check, signature verification or policy evaluation errors or times out, the request is denied.
- **Why:** An attacker who can make the check fail should not be rewarded with access.
- **Check:** Read the error branch of every security check; it must deny, and a test must cover it.
