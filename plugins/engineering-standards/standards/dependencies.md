# Dependencies (DEP)

How third-party code enters and stays in the build.

## DEP-01: Install from a committed lock file

- **Statement:** Every project commits its lock file, and CI and production builds install from it (`npm ci`, `pip install -r` with hashes, `cargo build --locked`).
- **Why:** Without a lock, two builds of the same commit can ship different code, including a freshly compromised release.
- **Check:** The lock file changes with the manifest, and CI uses the frozen or locked install command.

## DEP-02: Justify each new dependency

- **Statement:** A PR that adds a dependency says why, what alternatives were considered, and confirms the package's maintenance status, licence and install scripts.
- **Why:** Each dependency is code you run with your credentials. Typosquatted and abandoned packages are a common attack path.
- **Check:** The PR description has a dependency note; the package name is checked against the intended one character by character.

## DEP-03: Pin build tooling and base images

- **Statement:** CI actions, base images and build tools are pinned to a version or digest, and updated deliberately.
- **Why:** A floating tag lets someone else change your build without a commit in your repository.
- **Check:** Look for `latest` tags, unpinned actions and `curl | sh` installers in CI and Dockerfiles.

## DEP-04: Scan for known vulnerabilities and act on them

- **Statement:** Dependency and image scanning runs in CI and on a schedule, with a stated time-to-fix by severity.
- **Why:** New CVEs appear in code you already ship. Scanning only at merge time misses them.
- **Check:** The scanner is configured, its findings are triaged, and critical findings older than the target have an owner.

## DEP-05: Check licences before adding code

- **Statement:** New dependencies have a licence on the approved list for how the code is distributed.
- **Why:** An incompatible licence can force code disclosure or removal late in a release.
- **Check:** A licence check runs in CI, or the PR states the licence of each new package.
