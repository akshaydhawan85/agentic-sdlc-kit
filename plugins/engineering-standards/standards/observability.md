# Observability (OBS)

Metrics, traces, health checks and alerts.

## OBS-01: Measure rate, errors and duration for every endpoint

- **Statement:** Every externally reachable endpoint and every queue consumer exposes request rate, error rate and latency histograms.
- **Why:** These three signals answer "is it broken and for whom" before anyone reads a log line.
- **Check:** New handlers are covered by the shared metrics middleware or instrument themselves; dashboards include them.

## OBS-02: Propagate trace context across boundaries

- **Statement:** Trace context (W3C `traceparent`) is forwarded on outbound HTTP and RPC calls and carried in message headers across queues.
- **Why:** A trace that stops at the first async hop cannot explain where the time or the error went.
- **Check:** Clients and producers use the instrumented libraries; message envelopes have a trace header.

## OBS-03: Keep liveness and readiness separate

- **Statement:** Liveness checks only that the process can make progress. Readiness checks that it can serve traffic, including critical dependencies.
- **Why:** A liveness check that calls the database restarts every pod when the database blips, turning a partial outage into a full one.
- **Check:** Read the health handlers: liveness has no remote calls; readiness has timeouts on the calls it makes.

## OBS-04: Alert on symptoms, with a runbook

- **Statement:** Pages fire on user-facing symptoms tied to an SLO (error budget burn, latency), not on causes such as CPU. Every alert links to a runbook.
- **Why:** Cause-based alerts are noisy and miss novel failures. An alert without a runbook wastes the first minutes of every incident.
- **Check:** New alert rules reference an SLO and include a runbook URL that exists.

## OBS-05: Bound metric label cardinality

- **Statement:** Metric labels take values from small, fixed sets. User IDs, request IDs, URLs with IDs and free text never become labels.
- **Why:** Each unique label value creates a new time series. Unbounded labels exhaust the metrics backend and its budget.
- **Check:** Look at label values in new metrics; route templates, not raw paths, are used for HTTP routes.
