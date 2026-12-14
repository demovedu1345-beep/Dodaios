# Unified Web AI verification

Checked December 14, 2026. Source is in the isolated development worktree.
This report does not claim that the main desktop app contains the feature.

## Feature matrix

| Feature | Classification | Test and observed result | Remaining work |
|---|---|---|---|
| Persistent task contract and history | IMPLEMENTED AND VERIFIED | SQLite create, restart, parent scope, cancellation and duplicate tests pass. | Desktop acceptance. |
| Approved source snapshots and revision tracking | IMPLEMENTED AND VERIFIED | Traversal, secret redaction, size, UTF-8, hash and stale-revision checks pass. | Broader decision/architecture knowledge model and incremental outbound deltas remain partial. |
| Supervised website bridge | IMPLEMENTED — REAL ACCOUNT TEST PENDING | Fixture HTTP chain prepares and imports two provider tasks with parent linkage. No website responses were obtained. | Submit and import selected real responses through both websites. |
| Workspace UI | IMPLEMENTED - REAL ACCOUNT TEST PENDING | Seven panel tests and four browser-opener tests pass. Production build succeeds and its complete bundle contains the panel. | Visible desktop and real-account workflow still need verification. |
| Shared typed/spoken Workspace task hook | IMPLEMENTED AND VERIFIED | Preparation/list/read actions and delegation use the existing shared gateway. Focused and existing contract tests pass. | Live spoken command and visible panel acceptance. Voice engine was not changed. |
| Scoped local MCP transport | IMPLEMENTED AND VERIFIED | Installed SDK handshake, tools/schema, task grants, revocation, rate/body limits and proposal quarantine tests pass. | Remote OAuth/HTTPS deployment and provider acceptance are not implemented. |
| Official connected apps | BLOCKED BY ACCOUNT ELIGIBILITY | Published requirements reviewed; real account eligibility not inspected. | Meet published account/region/plan requirements and complete authentication implementation. No public endpoint activated. |
| Autonomous website operation | BLOCKED BY PROVIDER PERMISSION | Capability contracts explicitly disable submission and extraction. | Supported mechanism, permission, eligibility, security review and acceptance. |
| Routing and browser-session ownership | IMPLEMENTED AND VERIFIED | Deterministic capability selection, budget/cooldown rejection and atomic reservation tests pass. | Local runner scheduling is advisory; bridge does not launch five agents. |
| Credit conservation | PARTIALLY IMPLEMENTED | Input fingerprints, duplicate reuse, context hashes, import limits and cancellation tested. | Actual provider usage stays unknown; provider quota/cooldown observations are not connected. |
| Local implementation, project tests and independent review | PARTIALLY IMPLEMENTED | Imported content remains quarantined; scoped review prompt is available. Integrity checks explicitly report no code tests. | Select and authorize an existing runner, implement in its isolated worktree, run actual target-project tests and associate real execution receipts. Copying a review prompt is not automatic execution. |
| Main-app delivery and full acceptance | PARTIALLY IMPLEMENTED | Production route assembly is tested; main checkout preserved. | Complete build/gates, commit and land, preview in Dev, verify the desktop bundle, then perform actual-account acceptance. |

## Executed verification

Results below overlap; they must not be added together as a unique test total.

| Check | Observed result |
|---|---|
| Bridge core, routing, HTTP, SDK transport and production assembly | 84 passed, 2 skipped after refactoring and transport injection. |
| New two-provider fixture chain | Passed within the bridge run; both imports stay quarantined and the source remains unchanged. |
| Production WebServer route assembly | Passed; public OpenAPI paths and MCP mount exist and bridge databases remain unopened at construction. |
| Existing voice/browser/Workspace regression group | 118 passed. |
| Shared handoff/delegation group | 58 passed, including 12 new hook tests. |
| Combined bridge and handoff tests after dependency repair | 96 passed, 2 skipped in both global Python and the app virtual environment. |
| Existing orchestration/dispatch/runtime contracts | 137 passed. |
| Bridge plus existing surface-security suites before final additions | 192 passed, 2 skipped, 1 failed. Existing live peer-owner lookup returns `unknown` in this sandbox instead of `same`; peer-owner implementation was unchanged. |
| Existing WebServer documentation/startup assembly checks | 2 passed. This is app construction, not a running desktop acceptance test. |
| Frontend tests after security updates | 93 passed across panel, browser opener, chat rendering, output rendering and conversation Markdown suites. |
| Frontend production build | Combined installed history and dependency repair: TypeScript/Vite succeeded in 9m3s. Complete bundle includes WebAiBridgePanel-BB0PcmUG.js and was published to the isolated preview. Regular desktop serving remains unverified. |
| Startup isolation and tool contract snapshots | 83 passed together after isolating assembly-test globals and updating the two changed tool contract snapshots. |
| Existing image handoff contracts | 30 passed using a short Windows temporary path. Earlier failures used paths at the Windows length limit; production image code was unchanged. |
| Existing routine hook contracts | 21 passed after making the test helper await delivery completion. The original failure also reproduced against installed source. Production shutdown retains its short grace period. |
| Broader selected regression run | Interrupted after routine-hook failures were reproduced and diagnosed. The selected 358-file run has no complete passing result; rerun before landing. |
| Dependency repair | User completed npm ci and pinned development-tool installation. Targeted overrides/lockfile now select cross-spawn 7.1.1, DOMPurify 3.5.0 and ws 8.23.0; installed versions verified. |
| Git whitespace | Passed. |
| Repository gates | 29 local checks passed with `python -u scripts/ci/run_gates.py --skip shell-bash32`. Bash 3.2 excluded; diff-based privacy and PR gates remain pending. |
| Ruff/mypy | Ruff passes for changed Python files. Scoped mypy passes on six new modules with imports skipped. Full-follow global check hits incompatible NumPy stubs; app-wide dependency traversal has no completed result. |
| Landing/done gate | Staging denied at the worktree `index.lock`; landing refuses uncommitted changes. GitHub API unreachable. Done gate reports it could not verify anything, not DONE. |

Passed local gates: workflow policy, private keys, repository junk, distribution
consistency, brand logos, design references, agent instruction files and sizes,
CLI coverage, dangerous-action metadata, CLI install methods, config wiring,
silent exceptions, asynchronous routes, file/function size, broad exceptions,
type ignores, source-text tests, frontend escapes, duplicates, layers, package
interfaces, WebGL cleanup, plugin authentication, reference docs, documentation
privacy, public docs and the conditional mutation gate.

Skipped bridge cases: Windows cannot create test symlinks with this account, and
POSIX file-mode assertions do not apply to Windows ACLs. Neither skip establishes
cross-platform acceptance.

The first host audit identified five findings from cross-spawn 7.0.6, DOMPurify
3.4.17 and ws 8.21.0. Targeted overrides and a host lockfile/install update select
patched versions 7.1.1, 3.5.0 and 8.23.0. The saved follow-up host audit reports
zero findings. All 93 affected frontend tests pass. The required open-PR check
was supplied by the user; only preservation PR #2 was open. No forced audit fix
or suggested editor downgrade was run. Zero audit findings are not a guarantee
of vulnerability-free software.

## Delivery ancestry prerequisite

The installed checkout at `d2b135b17` contains 31 commits beyond the cached
`origin/main` used to create this worktree. These include existing voice, account
and playback improvements. Preservation PR #2 contains that history plus later
changes. Before previewing or landing, retain the installed history in the feature
branch (or complete its reviewed preservation prerequisite), then resolve and
retest the combined source. The current feature's checks are not evidence that
an older remote baseline preserves those separately installed improvements.

## Security review

- External MCP receives only explicitly approved, redacted task snapshots. Its
  credential cannot authenticate to unrelated application routes.
- Read-only grants are the default. Submission grants enqueue proposals, never
  shell commands or filesystem writes. Credentials are hash-only at rest.
- Browser ownership is reserved transactionally; concurrent handoffs cannot
  silently reuse an occupied session. Website opening still does not prove login.
- Imported text is rendered as text, bounded by size, revision-bound and
  quarantined. Suspicious-instruction detection is advisory, not a guarantee.
- No paid fallback, cookie export, private consumer endpoints, public listener,
  tunnel or remote debugging exposure was introduced.
- Static validation and fixture tests do not replace real-account, desktop,
  OAuth, operating-system or independent penetration testing.

See [web-ai-integration.md](web-ai-integration.md) for official sources, setup and
rollback. See [web-ai-checkpoint.md](web-ai-checkpoint.md) for continuation state.
