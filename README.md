# DRVO Infrastructure — agent entry point

**Current operations:** see [Agent Operations](docs/AGENT_OPERATIONS.md), [Global Policy](AGENTS.md), [Project Registry](projects/registry.json) and [Database Access](DATABASE_ACCESS.md). The historical bootstrap below is not the current access configuration; do not reinstall it or change permissions based on it.

# DRVO infrastructure starter — read-only bootstrap

Create a private central repository `drvo-infrastructure` with default branch `main`. Copy `.github`, `requests`, `AGENTS.md`, and this README into it. `drvo-dispatch` must be installed by the server owner as root-owned `/usr/local/sbin/drvo-dispatch`; repository changes do not automatically update server permissions.

Generate a dedicated Ed25519 SSH key on a trusted admin workstation. Put its private key in the central repository Actions secret `VPS_SSH_KEY`, the VPS DNS name or IPv4 address in `VPS_HOST`, and a trusted host-key line (hostname and public host key from the existing trusted VPS session) in `VPS_KNOWN_HOSTS`. Never disable host-key checking. Assumes SSH port 22; adapt workflow only if required. Never upload the key to a repository or chat.

Create `drvo-automation` with root-owned home `/var/lib/drvo-automation` and root-owned `.ssh/authorized_keys`. Add the dedicated public key on a single line prefixed by `restrict,command="/usr/local/sbin/drvo-dispatch" `. No sudo privileges or extra groups. Verify existing SSH restrictions before installation; keep existing administrator session open. Do not weaken the existing SSH firewall or global sshd policy to make this work. If hosted runners cannot reach the VPS, use an isolated management runner with approved network access instead.

Manual workflow: Actions → DRVO production health → Run workflow. A reviewed change to `requests/health.txt` on main also requests a read-only check. The starter registers only the known Opal, Cut website and DRVO AutoResponse service names; verify actual service names and adapt the root-owned dispatcher to register other applications. It neither deploys nor changes any service. Test that arbitrary SSH commands, interactive shells, forwarding and sudo are denied. GitHub-hosted runner access is subject to your existing network policy.

Next phase: register every repository and project adapter (service, path, runtime user, exact SHA validation, CI evidence, health, rollback, retention). Each deployment action must use a fixed root-owned dispatcher and project-scoped unprivileged build/runtime permissions. Add exact narrowly scoped sudo rules only where a reviewed adapter needs a privileged service switch; no generic shell or unrestricted sudo. Integrate protected main CI and review gates before allowing deploy. No destructive DB, credential or payment operations without separate approval. Review the global AGENTS.md and copy/merge it into each repository, preserving stronger local rules.
