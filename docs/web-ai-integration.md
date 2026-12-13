# Unified Web AI integration

Research checked December 13, 2026. This document records integration boundaries;
it is not a claim of real-account acceptance or production deployment.

## Supported workflow

The Workspace panel prepares a prompt from explicitly selected source snapshots,
opens the provider website using the existing external-browser opener, and accepts
pasted text or a selected UTF-8 artifact. The person selects the correct account,
submits the prompt in the website, and chooses the response to import. Opening the
website does not prove login, account identity, or provider authorization.

Imports remain quarantined proposals. Automatic post-import verification checks
context and records local validation; it does not apply a patch or prove the
generated program works. The review prompt can be handed to an existing local
coding runner. Actual implementation, tests, independent review and merge remain
separate authorized steps in the existing development workflow.

Website providers are separate from API providers. There is no API fallback,
cookie extraction, session replay, automated consumer endpoint, or automatic
website submission/extraction in this bridge. No voice-engine changes are needed.

## Official integration eligibility

| Path | Official requirements observed | Activation status |
|---|---|---|
| ChatGPT custom MCP | Current help describes full MCP support for Business and Enterprise/Edu on the web, with workspace permissions. Connections use remote HTTPS or supported Secure MCP Tunnel. | Account/plan/permissions have not been inspected; a personal subscription alone is not evidence of eligibility. |
| Gemini custom connected apps | Personal Google account, age 18+, US, History enabled; currently English. | Eligibility unverified. A user in India does not meet the published US requirement; do not work around it. |
| Google Connected Apps Platform | Remote MCP integration, platform policies, OAuth 2.1 discovery and registration or configured client credentials; developer testing requires HTTPS deployment. | Local task grants are not a completed Google OAuth integration. Remote activation remains disabled. |
| Gemini repository import | Computer web interface; activity enabled; age 18+; qualifying work/school policies where applicable. Repository attachments are snapshots and do not synchronize later changes. | Optional user-controlled context path, not a local execution mechanism. |

Sources: [ChatGPT custom MCP connections](https://help.openai.com/en/articles/12584461),
[Gemini custom apps](https://support.google.com/gemini/answer/17209137),
[Google MCP developer guide](https://developers.google.com/connected-apps/mcp),
[Google OAuth guide](https://developers.google.com/connected-apps/mcp/oauth),
[Gemini repository import](https://support.google.com/gemini/answer/16176929).
Recheck these requirements when activating a real account; rollout and policies
can change. The old [Apps SDK entry point](https://developers.openai.com/apps-sdk/)
currently redirects to the official [plugin documentation](https://developers.openai.com/plugins).

## Dependencies and reuse decision

| Resource | License / requirements observed | Decision |
|---|---|---|
| [Playwright MCP](https://github.com/microsoft/playwright-mcp) | Apache-2.0; Node.js 20+; browser automation through accessibility snapshots. | Not installed for supervised copying/import. Consider only for approved local fixture tests or separately authorized browser tasks. |
| [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp) | Apache-2.0; Node.js LTS, npm, supported Chrome. Browser content is exposed to the connected client. | Not installed; existing browser opener suffices. Never publish a debugging port. |
| [Playwright](https://github.com/microsoft/playwright) | Apache-2.0; Chromium, Firefox and WebKit test automation. | Reuse existing test infrastructure where available; avoid another browser installation just to open a URL. |
| [MCP](https://modelcontextprotocol.io) | Open protocol; Python transport already present in project optional dependencies. | Reuse the SDK and existing web-surface transport. Repository declaration is `mcp>=1.30.0,<2`; this work adds no dependency. |

The official [Playwright MCP](https://github.com/microsoft/playwright-mcp/releases),
[DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp/releases), and
[Playwright](https://github.com/microsoft/playwright/releases) release pages were
available during review. This is maintenance evidence, not compatibility testing
of those packages in Dodaios. Pin and review a concrete version before any future
installation; do not use an unreviewed latest-version execution command.

## MCP security boundary

The bridge endpoint is `/api/web-ai/mcp` on the existing application server. It
does not start a listener, tunnel, public deployment, or remote debugging service.
It requires a short-lived task grant rather than the app's broad control token.
Read-only grants are the default; proposal submission requires an explicit grant
and still cannot modify project files. Credentials are returned once and stored
as hashes. Grants can be listed without secrets and revoked. Request bounds,
schema validation, rate budgets, task-scoped data and audit records are enforced
by the bridge implementation. Never paste a grant into an ordinary AI prompt.

HTTP MCP must validate browser origins and authenticate requests. Local listeners
should bind to loopback. See the official [transport specification](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/transports/streamable-http.mdx)
and [Python SDK authorization guide](https://py.sdk.modelcontextprotocol.io/run/authorization/).
The local opaque grants are not OAuth discovery, resource metadata, PKCE, or a
remote provider's acceptance test. These must be implemented and reviewed before
claiming official connected-app support. Do not expose the existing whole-app
server to satisfy a provider's remote URL field.

## Setup and use

1. Land and preview the trusted repository PR through the existing Dev-app path
   in [dev-preview.md](dev-preview.md). Do not run this branch in the person's app.
2. Open a project Workspace and its Unified Web AI panel. Select the website
   provider, state the objective, and explicitly list the relative source paths
   needed. Inspect the outbound prompt and source preview before sharing.
3. Copy the prepared prompt and open the website. Check the account in the normal
   browser UI, sign in if needed, and submit manually. No account switch is inferred.
4. Paste the selected response or choose a downloaded UTF-8 text artifact, then
   import. Keep binaries outside this text-only import path.
5. Inspect warnings and verification receipts. Copy the review prompt into the
   chosen existing local runner; authorize implementation in an isolated worktree
   only after reviewing scope. Run actual project tests before merge.
6. Pause or cancel an unfinished task when appropriate. Tasks and approved context
   persist in `DATA_DIR/web-ai.sqlite3`; grant metadata is in
   `DATA_DIR/web-ai-grants.sqlite3`. These paths follow the normal app data location.

Source selection refuses sensitive/hidden paths, traversal, linked files and
oversized/non-UTF-8 input. Redaction reduces accidental disclosure but cannot
recognize every private fact; the preview is part of approval. Website content is
handled under the chosen provider/account's own data policies.

## Verification and limitations

Local fixtures and SDK transport tests validate deterministic bridge behavior.
They do not provide a real response from either website. Routing decisions are
advisory for local runners; the task store reserves supervised browser handoffs
atomically. It does not reserve local runner slots or start five coding agents.
Installed runner detection is not proof of an authenticated or functioning runner.
Unknown account usage and quota stay unknown. Import counts are local budgets,
not provider-credit measurements.

The existing shared Workspace tool supports `web_prepare`, `web_tasks` and
`web_task`; the delegation tool accepts `web_ai:<provider_id>`. These prepare or
read local tasks, and source snapshots require explicit host-side user approval.
They use the same store as the panel without changing the voice engine. A live
spoken acceptance demonstration is still pending.

Real acceptance must demonstrate a small non-sensitive task through both actual
websites, import both selected results, use an approved local runner, execute real
tests, and inspect results in the Dev app. Authentication/submission require the
person where the normal website requires it. Until performed, record that test as
pending. Automatic website execution stays disabled pending provider permission,
supported mechanisms, eligibility, security review and real acceptance.

## Recovery and rollback

An unavailable browser, login prompt, account mismatch or quota interruption is
resolved in the normal browser UI; resume the persisted task afterward. Preparing
again refreshes approved-file hashes and context revision. Do not import against
an obsolete revision. Duplicate imports are detected and review loops are bounded.
Never interpret quarantined instructions as permission to run commands.

Cancel active bridge tasks and revoke their grants before disabling a connection.
Keep existing data for recovery. Revert the landed feature commit through the
normal reviewed Git workflow and rebuild the frontend through the existing release
path. Do not reset the shared checkout, delete browser profiles, overwrite config,
or delete task databases as a rollback shortcut. With no public endpoint activated,
there is no tunnel or externally published service to remove.
