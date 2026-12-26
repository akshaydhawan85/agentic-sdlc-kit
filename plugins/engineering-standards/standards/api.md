# APIs (API)

How services expose and evolve their interfaces.

## API-01: The contract is the source of truth

- **Statement:** Every public or cross-team API has a machine-readable contract (OpenAPI, protobuf, GraphQL schema) that lives in the repository and changes in the same PR as the code.
- **Why:** A reviewed contract lets consumers, mocks, clients and tests agree without reading the implementation.
- **Check:** The diff that changes a handler also changes the contract, and CI validates the implementation against it.

## API-02: Change a published version only in compatible ways

- **Statement:** Within a version, changes are additive: new optional fields, new endpoints. Removing or renaming fields, tightening validation or changing meaning needs a new version and a deprecation window.
- **Why:** Consumers deploy on their own schedule. A breaking change in place breaks them in production.
- **Check:** Run a contract diff tool in CI and fail on breaking changes to an existing version.

## API-03: Return one consistent error shape

- **Statement:** Errors use a single documented structure with a stable machine-readable code, a human message and a correlation ID. Status codes follow the protocol's meaning.
- **Why:** Clients can only handle errors they can recognise. Ad-hoc error bodies push parsing guesswork onto every consumer.
- **Check:** New error paths return the shared error type; look for bare strings, stack traces or 200 responses that carry an error.

## API-04: Make retried writes idempotent

- **Statement:** Operations that create or move something of value accept an idempotency key, or are naturally idempotent, so a retry cannot apply the effect twice.
- **Why:** Networks time out after the server has acted. Without idempotency, safe retries become duplicate orders or payments.
- **Check:** For each new POST or message handler that writes, identify the idempotency key and the test that sends the same request twice.

## API-05: Bound every list and every call

- **Statement:** List endpoints paginate with a maximum page size. Outbound calls set connect and read timeouts.
- **Why:** Unbounded responses and calls without timeouts are how one slow dependency or one large tenant takes a service down.
- **Check:** Look for list queries without a limit and HTTP or RPC clients created without explicit timeouts.
