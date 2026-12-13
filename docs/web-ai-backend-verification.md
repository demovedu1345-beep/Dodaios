# Web AI backend verification

Date: December 13, 2026. These results describe local development tests, not
real provider responses, account eligibility or a production deployment.

## Executed tests

`python -m pytest tests/unit/web_ai -q -rs`

Observed after the transport-factory injection: **84 passed, 2 skipped** in
22.89 seconds.
The suite includes real installed-SDK MCP handshakes, HTTP routes, application
assembly, database restart recovery, scoped credentials, expiry and revocation,
path validation, redaction, import idempotency, context revisions, routing,
atomic handoff reservations, request limits and cancellation.

Exact skip reasons:

- `test_symlink_is_refused_even_inside_project`: "This Windows account cannot
  create symlinks."
- `test_database_context_is_private_on_posix`: "POSIX file modes do not express
  Windows ACLs."

The existing asynchronous-test plugin reports an unset default fixture loop
scope. Application assembly also reports the existing `audioop` deprecation.

An earlier combined run with the three existing surface-security test files
returned **192 passed, 2 skipped, 1 failed**. The failure was
`test_live_lookup_recognises_this_process_as_the_same_user`: this Windows sandbox
reported peer owner `unknown` where the existing test requires `same`. No peer
owner implementation was modified. This failing live-environment check is not
counted as a successful security verification.

## Static checks

Observed passes after refactoring and dependency inversion: `function-size`,
`broad-except`, `silent-exceptions`, `layers`, and `package-interfaces`.
Backend functions were split into
bounded path validation, file reading, schema validation, task reads, routing
budgets and session-ownership helpers. Transaction rollback uses the database
context manager. Refused origins, body timeouts and integrity failures are logged
without logging submitted credentials or proposal contents.

The UI injects a public transport lifecycle factory into the MCP implementation;
the backend no longer imports the UI transport implementation. The full gate
runner and final integration checks remain the primary agent's responsibility.

## Security behavior verified locally

- Task grants store credential hashes, expire, revoke and rate-limit requests.
  A grant cannot authenticate unrelated application endpoints.
- Read grants cannot invoke proposal submission. Submit grants enqueue
  quarantined text and run deterministic integrity checks, never shell commands
  or source modifications.
- Snapshot selection rejects traversal, sensitive names, unsupported files,
  linked paths and observed file swaps. Context and artifacts are bounded and
  known credential patterns are redacted.
- Paused and cancelled tasks refuse MCP context reads; refreshing context cannot
  implicitly resume a paused task.
- Browser handoff reservations and resume checks happen under an immediate
  database transaction. Unknown browser-profile ownership shares one session
  slot, preventing concurrent supervised tasks from claiming the same session.
- Imports are idempotent and bounded by an explicit per-task budget. Review
  prompts identify imported material as untrusted and never start execution.
- HTTP bodies have size and time bounds. Malformed or foreign origins are
  refused. Oversized review context returns an actionable validation error.

## Limits and unverified behavior

This is a focused implementation review, not an independent penetration test.
Redaction is pattern based and cannot prove arbitrary content contains no
secrets; the outbound preview and explicit file selection remain necessary.
Filesystem swap checks reduce race exposure but are not a platform-level
guarantee against a hostile process concurrently replacing ancestor paths.
POSIX modes and real symlink rejection were not exercised on this Windows host.

No public listener, tunnel, remote browser-debugging port, or paid model fallback
was activated. Real account sign-in, normal website submission, independent
provider review, official connected-application eligibility and remote
authentication acceptance remain unverified. Browser automation authorization
is not inferred from an authenticated browser session.

The routing engine makes capability and ownership decisions; it does not itself
launch arbitrary coding tools or apply imported patches. Integrity receipts say
explicitly that generated-code tests were not run. Existing application review,
isolated execution and authorized landing boundaries still apply.
