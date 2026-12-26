# Testing (TST)

What tests must exist and how they behave.

## TST-01: Every bug fix ships with a failing-first test

- **Statement:** A bug fix includes a test that fails on the old code and passes on the new code.
- **Why:** Without it the same bug returns at the next refactor, and nobody can tell the fix addressed the cause.
- **Check:** The PR names the test; reverting the fix locally makes it fail.

## TST-02: Tests are deterministic

- **Statement:** Tests control time, randomness, network and ordering: inject clocks, seed generators, fake external services and avoid sleeps.
- **Why:** Flaky tests train the team to re-run and ignore failures, which hides real regressions.
- **Check:** Search new tests for real `sleep`, wall-clock time, unseeded random, real hostnames and reliance on test order.

## TST-03: Test behaviour through public interfaces

- **Statement:** Tests exercise the module's public API and assert on observable outcomes, not on private helpers or call sequences.
- **Why:** Tests coupled to internals break on every refactor and still miss behavioural bugs.
- **Check:** Look for tests that patch private functions or assert exact mock call order when an output could be asserted instead.

## TST-04: Use table-driven tests for rule-like logic

- **Statement:** Parsers, validators, policies and permission checks are tested with tables of inputs and expected outcomes, including boundary and hostile cases.
- **Why:** Tables make gaps visible and make adding the next case a one-line change.
- **Check:** New rule-like code has a parametrised test whose table includes at least one case per branch and one adversarial input.

## TST-05: Security-relevant code has negative tests

- **Statement:** Every authorisation, validation or guard path has tests proving the deny or reject outcome, not only the happy path.
- **Why:** The happy path is exercised by users all day. The deny path is only exercised by attackers.
- **Check:** For each new check, find a test that expects it to refuse.

## TST-06: CI runs what developers run

- **Statement:** CI runs the same lint, test and build commands that are documented for local use, and a red default branch blocks merges.
- **Why:** If CI and local differ, "works on my machine" becomes the release process.
- **Check:** The CI config calls the documented commands; branch protection requires the CI check.
