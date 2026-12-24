# DRVO Connect — invitation-only SaaS foundation
Local preview, not a public or production release. Existing single-account Instinct bridge is unchanged.

## Run privately
Requires Node 22.13+ with node:sqlite, no new npm packages. Use a private absolute state directory outside the source tree (0700).
```sh
export CONNECT_STATE_DIR="$HOME/.local/state/drvo-connect-preview"
node app.cjs invite   # private interactive terminal only; one-time 24h token
node app.cjs          # loopback listener http://127.0.0.1:18442
node --test *.test.cjs ../instinct-bridge/*.test.cjs
```
The UI uses HTTP on loopback only. Do not expose it or reverse-proxy the CLI preview. The server exposes a secure-cookie option for a future explicitly configured HTTPS deployment. The local database contains account password verifiers and draft phone configuration, not provider credentials or messages. Remove only disposable test state after testing; retained user state needs a defined retention and recovery policy.

## Implemented
- Invitation registration, scrypt password verification, per-user sessions (12h), scoped SQL operations, CSRF and origin validation. Bounded login attempts and concurrent password operations, private SQLite file.
- One workspace/account, a primary WhatsApp sender, distinct bot number, up to 19 additional allowed senders. Configurations are drafts, not verified provider identities.
- Reuse existing bridge routing/deduplication in an internal per-tenant text relay registry, isolated queues and correlation indexes (tenant plus verified account-pair fingerprint), rejects simultaneous reuse of verified account IDs. Max five concurrent runtime connections in this preview. Unknown/ambiguous replies are not forwarded. Close drains in-flight work before releasing identities.
- Mobile-first single-screen onboarding: save both phone numbers, add senders, run an explicitly labeled local simulated round-trip for each configured sender via the existing text routing engine. No network calls, provider login or credentials; each simulation removes only its own temporary state.
- Dashboard itself never collects login codes, passwords for Telegram/WhatsApp, or provider tokens. The optional, separately gated legacy setup wizard is scoped to the logged-in workspace and uses a one-time token plus secure cookies. No subscription/payment or public deployment.

## Private friends pilot (text only)
Self-service flow: invited account → save two numbers → explicitly consent to the owner-only session → open the scoped one-time setup wizard → enter Telegram app credentials and account verification in the private wizard → link WhatsApp by code → return to dashboard and start or stop connection. The optional pairing and runtime managers are wired through the server-side createApp options; the loopback preview intentionally supplies neither manager and cannot start a provider connection.
- `pairing.cjs` reuses the old portal UI via a tenant-scoped path, the existing SDK adapter, and the prior private state format. It checks owner consent, trusted operator authorization, configured phone numbers, and actual provider identities. No shared state, no overwrite or automatic removal of partial sessions; explicit provider revocation is required before operator-reviewed retry.
- `pilot-runtime.cjs` provides bounded per-account start/stop/status, and cancellation on consent withdrawal. The account owner cannot approve provider authorization or select another tenant. The dashboard buttons are usable only via secure mode and a trusted operator-provided manager. Stop/withdraw disconnects the worker, but does not revoke provider-side sessions or erase credentials; the owner must unlink devices and revoke Telegram sessions directly until a separately verified revocation workflow is implemented.

- The internal `paired-workspace.cjs` loader accepts the files produced by the existing one-time setup process in a dedicated private directory `<stateRoot>/<tenant UUID>`. The `bridge.env` must identify that same path and match the workspace's configured bot and owner. No credentials are uploaded through the SaaS dashboard.
- After the actual account owner has consented and provider use is authorized, an operator-controlled worker can call `openPairedWorkspace` with the workspace database, registry, state root, tenant ID, and verified authorization. It reuses the existing SDK versions, verifies the authenticated Telegram account/Instinct peer and actual WhatsApp number, subscribes to live messages, and binds verified identities uniquely across restarts. It does not itself start a public network listener.
- Each pilot worker must run under a dedicated restricted OS identity with private session files and a separately scoped storage/service boundary. The worker lock fails closed when a prior worker is running or a crash leaves a lock. Before removing a stale lock verify that the process is no longer active; never delete session files. Account rebinding requires an explicit unlink/revocation workflow; not implemented.
- This is a code-level adapter tested against simulated SDKs; the live SDK, device pairing, isolated OS-worker deployment, provider-side unlink, and end-to-end live message delivery are not verified. The mock lifecycle and legacy portal isolation have automated tests. No public signups, billing, or media support for the friends pilot yet.

## Release gates
- Obtain written permission or an authorized API from Instinct (its Terms restrict unauthorized third-party automation) and WhatsApp for the precise service and intended markets. Meta's WhatsApp Business Solution Terms restrict general-purpose AI provision, with specific exceptions; their third-party-agent terms describe another platform but do not establish eligibility. Do not scale an unofficial WhatsApp client to public users while authorization is unresolved.
- Finish authorized worker provisioning, encrypted credential storage and rotation, provider-side revocation and account unlink; never use customer-supplied identity as proof. The verified-identity reservation is implemented, but OS-level isolation and a supervised worker lifecycle must be deployed and independently tested before enabling live multi-user operation.
- Add isolated media support, verified sender consent and allowlist admin, rate-limit per account/network, public TLS, account recovery and data retention, monitoring, per-tenant quotas and load testing; contract and live end-to-end tests with consenting test accounts. No shared Telegram sessions or Instinct memories.
- Do not modify the existing personal bridge until migration is explicitly requested and tested. No new production service is created by this preview.


## Hostinger simulation preview
The separate initial-install adapter `ops/connect-preview-deploy.sh` creates a restricted, unprivileged service at loopback port 18442, with a separate SQLite state directory. It installs only the simulation files (no provider SDK, session, or credential handling), disables outbound network access, and adds a dedicated HTTPS prefix under the existing verified agents TLS vhost. Use synthetic phone numbers and a new demo-only password; same-origin paths are not suitable for real provider credential collection. No auto-start on reboot and runtime expires after seven days. An initial one-time invitation uses a high-entropy digest; its plaintext is never stored in the repository or CI logs. Existing tenant state is preserved on rollback. Review the preview within seven days; first-install only, no automatic overwrite or data deletion. The route, service and live provider integration are not considered deployed until verified by exact-SHA health checks.
