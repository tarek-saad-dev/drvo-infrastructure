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

SQL Server administrator and root-equivalent SSH access were authorized by the owner and are technically unrestricted. They are not a substitute for scope, approval or DB grants. Prefer project-specific read-only logins for business queries; one narrowly scoped DRVOWA plan-count pilot is provisioned, and other scopes are not provisioned. Never print a secret or pass it in a command argument. No public workflow receives production credentials. Do not add arbitrary command/SQL inputs or untrusted triggers. Preserve project-specific approval requirements; a central mapping is not permission to merge or deploy. For an authorized business query, verify the target and schema, use a narrowly scoped read-only identity, limit rows and execution time, redact personal data, and report actual results only.

Zalina MySQL authentication and table-count metadata were verified using the configured backend root as the non-root Zalina user. Effective PHP-FPM runtime identity and backend repository origin remain unverified. DRVO ERP's documented isolated pilot target is DRVO_ERP_STAGING; its existence and administrative metadata were verified. The live staging API's own login and database identity were verified. Actual migration state, database grants and any production target remain unverified. Never use the CUT or AutoResponse databases for this pilot. Other repositories without an observed source mapping remain unverified. See registry evidence links.

## Requesting a project database diagnostic

1. Resolve the exact repository and environment in the registry; use the recorded database and source evidence. For CUT Website diagnostics involving the shared last132 database, resolve the verified Casher boundary instead of using the unverified website SQL endpoint.
2. Use existing metadata workflows for connectivity and inventory. For a new business question, inspect the schema from the owning project's code and migrations before choosing a query; verify the project/tenant scope. Prefer aggregate results and a separately granted project-scoped read-only identity.
3. If a specific query is authorized and the appropriate account is available, review the fixed SQL in a private, bounded operation, use the existing protected connection source, set a timeout and result limit, and return only the needed result. Do not use free-form SQL from untrusted inputs, export application data, or use the central administrator secret for routine business queries. If required grants or scope are unavailable, report the blocker instead of provisioning privileges silently.
4. Six project AGENTS.md reference PRs remain open because their main-push deploy triggers are confirmed. Integrate with approved project changes rather than forcing production redeployments for documentation only.

## DRVO Agent Control — verified hybrid boundary

The hosted central control plane is now verified at /opt/drvo, drvo-central.service, and agents.drvotech.com. Signed v0.4.0 was deployed through the existing project adapter in [activation run 48817280744](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48817280744). [Acceptance run 48818325983](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48818325983) verified Windows heartbeat, SQL-ready status, authenticated pages, and isolated prior-source tests. The one-time activation trigger is retired; a future deployment needs a new reviewed fixed-release operation. The central service has no VPS database. SQL, Chrome, and execution remain on Windows; central SQL credentials must not be reused. No remote task writes are enabled. Live GitHub metadata is not configured. No live rollback has been performed.

## Repository inventory coverage

All 25 visible owner repositories are registered: nine with observed VPS mapping (including the DRVO hosted control plane), the central management repository, and 15 with unverified hosting. Five of those 15 contain Vercel configuration; no active Vercel deployment was verified. Never assume a hosting or database boundary from filenames or dependencies. DRVO Agent Control's own architecture keeps SQL Server Express, Chrome and the local Node runtime on Windows until an explicitly approved VPS migration phase. Its local credentials are not covered by the central VPS SQL secret.

## SQL permission evidence

The fixed application SQL probe now also returns database-level HAS_PERMS_BY_NAME indicators in SELECT, INSERT, UPDATE, DELETE, ALTER, CONTROL, EXECUTE order. [Verified run](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48672313748): Casher and WhatsApp 1111111; AutoResponse 1111000; ERP staging 0000000. CUT Website direct endpoint remains unverified. These are database-level indicators only; a zero does not exclude object-level rights, ownership chains, or server permissions. No existing application account was established as a dedicated read-only business query identity by that inspection; the separate scoped DRVOWA reader was subsequently verified. Do not create new logins or grants without explicit owner authorization. No business data was queried.

## Active scoped reader pilot

The owner-approved DRVOWA reader is provisioned and verified. Its credential is stored only on the VPS in `/etc/drvo-query-reader/drvowa-plan-reader.password` (root-owned 0600). It may SELECT only `dbo.TblPlan.Code`; the fixed `plan-count` operation returned 5 in [run 48674302997](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48674302997), with exact direct grant checks in [run 48674036497](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48674036497). This is a point-in-time result, not a current plan count guarantee. Routine operation does not receive the SQL administrator secret. Use the manual scoped-plan-reader.yml workflow (main only), operation plan-count, no approval text required for that fixed query. Reconcile is a manual recovery operation for a protected pending credential only; provision requires the exact explicit approval and refuses existing principals/files. Do not reuse this login for another database, customer data, or broader grants. Other projects still need separate approved query scopes.

## Lightweight project lookup (offline)

From a trusted local checkout of this private repository, run:

```bash
python3 -B tools/project_lookup.py opal-hotel --environment production --component backend
python3 -B tools/project_lookup.py casher --environment production
python3 -B tools/project_lookup.py drvo-erp --environment staging
python3 -B tools/project_lookup.py drvowa-autoresponse --environment production
```

The resolver reads the central registry, not the VPS or credential files. It returns a documented mapping and references only, with no execution or authorization. It blocks unknown repositories, Windows-only targets and unregistered environments; separates hotel frontend from backend, and never recommends the unverified CUT website SQL credential. For the verified AutoResponse reader, it reports the fixed plan-count operation only. All references are private and require current verification before operational use. Run tests with `python3 -B -m unittest discover -s tools -p test_project_lookup.py -v`. CI validates registry changes without accessing production.
