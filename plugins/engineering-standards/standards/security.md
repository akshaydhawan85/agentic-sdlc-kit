# Security (SEC)

How code handles secrets, untrusted input and access decisions.

## SEC-01: Keep secrets out of the repository

- **Statement:** Credentials, tokens, private keys and connection strings never appear in source files, committed config, test fixtures, docs or logs.
- **Why:** Everything committed is copied to every clone, fork and CI cache, and git history keeps it after the line is deleted.
- **Check:** CI runs a secret scanner on every diff. Reviewers reject new files matching `.env`, `*.pem`, `*.key` and any high-entropy literal assigned to a name like `token`, `secret` or `password`.

## SEC-02: Validate input at every trust boundary

- **Statement:** Data arriving from users, other services, files or queues is parsed into typed values with explicit limits before use. Unknown fields are rejected, not ignored.
- **Why:** Most injection and logic bugs start with code that trusted the shape or size of data it did not produce.
- **Check:** Each handler parses its input with a schema or typed model; look for raw dict or string access on request bodies and for missing size, length or range limits.

## SEC-03: Never build queries or commands by string concatenation

- **Statement:** SQL, shell commands, LDAP filters and template expressions use parameterised APIs. User data is passed as a parameter, never spliced into the statement.
- **Why:** Concatenation turns any quote character in the data into code the interpreter will run.
- **Check:** Search the diff for f-strings, `+` or `format()` feeding `execute`, `subprocess(..., shell=True)`, `os.system`, `eval` or raw template rendering.

## SEC-04: Grant the least privilege that works

- **Statement:** Service accounts, CI tokens and agent credentials are scoped to the resources and actions the job needs, are separate per environment, and expire.
- **Why:** A leaked or misused credential can only do what it was allowed to do. Scope is the control that still holds when every other layer fails.
- **Check:** New credentials in the change list their scope and expiry. Reject wildcard IAM actions, org-wide tokens and production credentials used outside production.

## SEC-05: Authorise every request on the server

- **Statement:** Every operation checks that the caller may act on that specific object, on the server side, with deny as the default.
- **Why:** Hidden buttons and client-side checks are not access control. Object-level authorisation gaps are the most common API vulnerability.
- **Check:** For each new endpoint or handler, find the authorisation call and the test that proves a different user gets 403 or 404.

## SEC-06: Use vetted cryptography and keep TLS verification on

- **Statement:** Use the platform's maintained crypto libraries with current algorithms. Never write custom crypto, and never disable certificate verification outside a local test.
- **Why:** Crypto fails silently: code that looks fine can be trivially broken, and disabled verification invites interception.
- **Check:** Search for `verify=False`, `InsecureSkipVerify`, `rejectUnauthorized: false`, MD5 or SHA-1 used for security, and hand-rolled token or password hashing.
