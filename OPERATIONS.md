# Agent operations quick start

Read this document and AGENTS.md and DATABASE_ACCESS.md before any production operation. Resolve the exact repository in projects/registry.json. Verify its environment, source origin, current working directory and service; use the registered live listener as evidence, not a substitute for a current health check. Do not assume unknown projects or DB mappings are production targets.

## Existing fixed workflows

- production-health.yml: registered service health.
- production-inventory.yml: selected service/release and Opal booking preflight.
- project-discovery.yml: service and DB configuration references.
- project-domain-inventory.yml: source origins, configured domains and listener ownership.
- sql-metadata.yml: fixed metadata checks for the four verified SQL Server databases, using the existing central administrator secret via SSH stdin. Not general SQL execution.
- sql-app-verification.yml: fixed local DB identity checks using existing application configuration under each project Unix user; Casher, AutoResponse and WhatsApp passed using saved configuration. DRVO ERP passed using the active staging API environment. CUT Website endpoint requires review; no login attempted. No administrator secret used.
- opal-mysql.yml: fixed metadata checks for Opal and Zalina using existing backend configuration and unprivileged users, without exporting credentials.

Use the private central repository exclusively for operations and review workflow changes. Existing workflows may be dispatched from the Actions UI or triggered by their documented main-only path changes. Do not replay stale production write requests. The available GitHub connector may not expose workflow dispatch; use reviewed, specific private operations rather than fake a successful execution.

## Current boundaries

SQL Server administrator and root-equivalent SSH access were authorized by the owner and are technically unrestricted. They are not a substitute for scope, approval or DB grants. Prefer project-specific read-only logins for business queries; these are not provisioned. Never print a secret or pass it in a command argument. No public workflow receives production credentials. Do not add arbitrary command/SQL inputs or untrusted triggers. Preserve project-specific approval requirements; a central mapping is not permission to merge or deploy. For an authorized business query, verify the target and schema, use a narrowly scoped read-only identity, limit rows and execution time, redact personal data, and report actual results only.

Zalina MySQL authentication and table-count metadata were verified using the configured backend root as the non-root Zalina user. Effective PHP-FPM runtime identity and backend repository origin remain unverified. DRVO ERP's documented isolated pilot target is DRVO_ERP_STAGING; its existence and administrative metadata were verified. The live staging API's own login and database identity were verified. Actual migration state, database grants and any production target remain unverified. Never use the CUT or AutoResponse databases for this pilot. Other repositories without an observed source mapping remain unverified. See registry evidence links.
