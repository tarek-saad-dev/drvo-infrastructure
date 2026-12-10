# Agent operations quick start

Read this document and AGENTS.md and DATABASE_ACCESS.md before any production operation. Resolve the exact repository in projects/registry.json. Verify its environment, source origin, current working directory and service; use the registered live listener as evidence, not a substitute for a current health check. Do not assume unknown projects or DB mappings are production targets.

## Existing fixed workflows

- production-health.yml: registered service health.
- production-inventory.yml: selected service/release and Opal booking preflight.
- project-discovery.yml: service and DB configuration references.
- project-domain-inventory.yml: source origins, configured domains and listener ownership.
- sql-metadata.yml: fixed metadata checks for the four verified SQL Server databases, using the existing central administrator secret via SSH stdin. Not general SQL execution.
- sql-app-verification.yml: fixed local DB identity checks using existing application configuration under each project Unix user; Casher, AutoResponse and WhatsApp passed using saved configuration. DRVO ERP passed using the active staging API environment. CUT Website direct SQL endpoint is not verified as local; no login attempted. Source delegates booking and club operations to Casher API; effective API origin is not confirmed. No administrator secret used.
- opal-mysql.yml: fixed metadata checks for Opal and Zalina using existing backend configuration and unprivileged users, without exporting credentials.

Use the private central repository exclusively for operations and review workflow changes. Existing workflows may be dispatched from the Actions UI or triggered by their documented main-only path changes. Do not replay stale production write requests. The available GitHub connector may not expose workflow dispatch; use reviewed, specific private operations rather than fake a successful execution.

## Current boundaries

SQL Server administrator and root-equivalent SSH access were authorized by the owner and are technically unrestricted. They are not a substitute for scope, approval or DB grants. Prefer project-specific read-only logins for business queries; these are not provisioned. Never print a secret or pass it in a command argument. No public workflow receives production credentials. Do not add arbitrary command/SQL inputs or untrusted triggers. Preserve project-specific approval requirements; a central mapping is not permission to merge or deploy. For an authorized business query, verify the target and schema, use a narrowly scoped read-only identity, limit rows and execution time, redact personal data, and report actual results only.

Zalina MySQL authentication and table-count metadata were verified using the configured backend root as the non-root Zalina user. Effective PHP-FPM runtime identity and backend repository origin remain unverified. DRVO ERP's documented isolated pilot target is DRVO_ERP_STAGING; its existence and administrative metadata were verified. The live staging API's own login and database identity were verified. Actual migration state, database grants and any production target remain unverified. Never use the CUT or AutoResponse databases for this pilot. Other repositories without an observed source mapping remain unverified. See registry evidence links.

## Requesting a project database diagnostic

1. Resolve the exact repository and environment in the registry; use the recorded database and source evidence. For CUT Website diagnostics involving the shared last132 database, resolve the verified Casher boundary instead of using the unverified website SQL endpoint.
2. Use existing metadata workflows for connectivity and inventory. For a new business question, inspect the schema from the owning project's code and migrations before choosing a query; verify the project/tenant scope. Prefer aggregate results and a separately granted project-scoped read-only identity.
3. If a specific query is authorized and the appropriate account is available, review the fixed SQL in a private, bounded operation, use the existing protected connection source, set a timeout and result limit, and return only the needed result. Do not use free-form SQL from untrusted inputs, export application data, or use the central administrator secret for routine business queries. If required grants or scope are unavailable, report the blocker instead of provisioning privileges silently.
4. Six project AGENTS.md reference PRs remain open because their main-push deploy triggers are confirmed. Integrate with approved project changes rather than forcing production redeployments for documentation only.

## Repository inventory coverage

All 25 visible owner repositories are registered: eight with observed VPS mapping, the central management repository, one documented Windows-only runtime (DRVO Agent Control), and 15 with unverified hosting. Five of those 15 contain Vercel configuration; no active Vercel deployment was verified. Never assume a hosting or database boundary from filenames or dependencies. DRVO Agent Control's own architecture keeps SQL Server Express, Chrome and the local Node runtime on Windows until an explicitly approved VPS migration phase. Its local credentials are not covered by the central VPS SQL secret.

## SQL permission evidence

The fixed application SQL probe now also returns database-level HAS_PERMS_BY_NAME indicators in SELECT, INSERT, UPDATE, DELETE, ALTER, CONTROL, EXECUTE order. [Verified run](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48672313748): Casher and WhatsApp 1111111; AutoResponse 1111000; ERP staging 0000000. CUT Website direct endpoint remains unverified. These are database-level indicators only; a zero does not exclude object-level rights, ownership chains, or server permissions. No existing account is established as a dedicated read-only business query identity. Do not create new logins or grants without explicit owner authorization. No business data was queried.
