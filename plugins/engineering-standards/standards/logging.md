# Logging (LOG)

What gets written to logs and how it is structured.

## LOG-01: Log structured events

- **Statement:** Logs are structured (JSON or key-value) with a stable event name and typed fields, not interpolated prose.
- **Why:** Structured fields can be queried, aggregated and alerted on. Free text has to be re-parsed with fragile regexes.
- **Check:** New log calls pass fields as arguments rather than formatting them into the message string.

## LOG-02: Keep secrets and personal data out of logs

- **Statement:** Never log credentials, tokens, session IDs, full request or response bodies, or personal data. Redact at the logger so a careless call cannot leak.
- **Why:** Logs are copied to many systems with broad access and long retention. A secret in a log is a secret shared with everyone who can read logs.
- **Check:** Look for logged headers, bodies, user objects and exception messages that embed payloads; confirm a redaction filter is configured.

## LOG-03: Carry a correlation ID on every line

- **Statement:** Every log line produced while handling a request or job includes its correlation or trace ID, propagated from the caller when present.
- **Why:** Without it, one request's story is scattered across services and impossible to reassemble during an incident.
- **Check:** The logger context is populated by middleware, not by individual call sites, and outbound calls forward the ID.

## LOG-04: Make levels mean something

- **Statement:** ERROR means someone must act; WARN means degraded but handled; INFO records business-relevant events; DEBUG is off in production. Log an error once, where it is handled.
- **Why:** If every layer logs and re-raises, one failure produces five ERROR lines and on-call stops trusting the signal.
- **Check:** Look for log-then-raise patterns and for ERROR used on expected conditions such as validation failures.

## LOG-05: Emit audit events for sensitive actions

- **Statement:** Actions that change permissions, money, data retention or production state emit an audit event recording who, what, when, from where and the outcome, separate from debug logs.
- **Why:** Audit trails answer "who did this" after the fact, and must survive log-level changes and sampling.
- **Check:** New admin or privileged operations call the audit API, and a test asserts the event is emitted.
