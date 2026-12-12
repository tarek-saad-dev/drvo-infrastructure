# Project and database mapping policy

`projects/registry.json` inventories repositories. A partial mapping is not permission to deploy or query. Verify origin, service, user, environment and database boundary before use. Record observation time and evidence link when confirming mappings.

## Credentials

Keep existing application credentials on the VPS; reference their protected file or runtime source, never copy passwords, connection strings, tokens or private keys to the repository, issue, workflow output or chat. Do not collect or duplicate all application passwords. If a dedicated automation account is needed, provision a separate least-privilege database login with read-only permissions and store its credentials in a root-owned 0700 directory with 0600 files, scoped by project. Never reuse a database administrator password for routine queries. Credentials are consumed locally by the database client, not printed or passed as command-line arguments. Do not rotate or replace existing app credentials without approval.

## Query operations

Start with metadata and SELECT-only access enforced by database grants, not keyword filtering alone. Bound execution time and result rows; prefer aggregates and avoid personal or payment data. Do not return credentials or dump raw data. Use parameter binding and a project-specific database target. Require separately scoped authorization for data writes, and explicit owner approval plus verified recovery for destructive changes and schema migrations. Never run arbitrary SQL from untrusted PRs or issue bodies.

## Discovery

The fixed private main-only workflow inventories named services, working directories, runtime users, environment-file references and selected database configuration indicators. It does not execute application code or SQL, print credential values, alter services, or provision logins. Database configuration presence does not prove connectivity, ownership, read-only grants or an operational query adapter.

Existing root-equivalent SSH is owner-authorized but exceeds the least-privilege baseline in AGENTS.md. Keep the key only in the private central repository, review workflow changes, and do not grant public project workflows this credential. No new access is granted by this mapping.

## Verified connection and current limitations

The owner-provided SQL Server administrator credential is already stored in central Actions secrets `SQL_SERVER_HOST`, `SQL_SERVER_PORT`, `SQL_SERVER_USER`, and `SQL_SERVER_PASSWORD`. This is an explicit owner-approved exception to the server-local credential preference; do not copy it elsewhere. The connection is executed via SSH on the VPS against the fixed loopback endpoint. Only fixed metadata queries are allowed in the administrator workflow; this is not a read-only database grant. One separate DRVOWA reader has been provisioned for the fixed plan-count query; other dedicated project-scoped read-only accounts are not provisioned.

The Opal MySQL probe uses its existing application configuration as the existing runtime user, and queries the database name and table count only. It does not confer read-only permissions on that account. No application data may be dumped into workflow logs. For new diagnostic queries, review a fixed, bounded query in the private central repository and verify the project mapping first; use project-specific read-only grants for routine data queries. No free-form SQL or shell input is exposed by these workflows.

Central registry: `projects/registry.json`. Evidence: SQL Server [verified run](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48656169099), [project discovery](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48654398024). Unknown mappings stay unverified.

## Active scoped reader pilot

The owner-approved DRVOWA reader is provisioned and verified. Its credential is stored only on the VPS in `/etc/drvo-query-reader/drvowa-plan-reader.password` (root-owned 0600). It may SELECT only `dbo.TblPlan.Code`; the fixed `plan-count` operation returned 5 in [run 48674302997](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48674302997), with exact direct grant checks in [run 48674036497](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48674036497). This is a point-in-time result, not a current plan count guarantee. Routine operation does not receive the SQL administrator secret. Use the manual scoped-plan-reader.yml workflow (main only), operation plan-count, or post exactly `drvo db drvowa plan-count` as the owner on the dedicated open issue #35. The direct request is restricted to this one existing query and never receives the administrator secret. No approval text is required for the fixed query. Direct-route live verification succeeded on 2026-12-12 (PLAN_COUNT=5, SCOPED_QUERY_VERIFIED) in [run 49000157680](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/49000157680); other issue handlers skipped. Reconcile is a manual recovery operation for a protected pending credential only; provision requires the exact explicit approval and refuses existing principals/files. Do not reuse this login for another database, customer data, or broader grants. Other projects still need separate approved query scopes.

## Database creation PLAN (offline)

`tools/database_create_plan.py` proposes a new database for a currently verified, explicitly selected owning project/environment/component. No SQL or credentials are emitted or used, and a successful plan is **not** creation approval or live preflight. Shared mappings, unknown endpoints, engine mismatches, reserved names and case-insensitive registry collisions are blocked. Proposed naming convention: lowercase `drvo_prod_...` or `drvo_stg_...`; proposed budget: 16–10240 MiB; staging plans expire within 30 days. These are planner validation rules, not an enforced server quota or cleanup policy. The digest binds the plan to the registry contents. Existing application mappings are never modified. New/unmapped targets require separate registration and verification. Live availability, capacity, grants, recovery, and exact approval must precede a future creation adapter. No production APPLY route is added.

## SQL Server instance creation preflight (read only)

The existing SQL Server metadata workflow also inspects engine edition and major version, the current administrator's nominal database creation permission, user database count, and available disk space at the configured default data and log directories. Paths and secrets are not emitted. An exact owner-only comment `drvo db sqlserver create-preflight` on issue #35 requests the fixed checks; unrelated handlers skip. This is instance-level readiness, not candidate-specific approval, a quota, a reservation of disk space, a guarantee of ownership or a verified backup. Data and log paths can share a filesystem; never add their available capacities. The existing administrator-secret exception applies to this metadata-only check; routine application queries still use scoped readers. No CREATE, GRANT, migration, backup or restore is executed. Live instance preflight passed in [run 49001183936](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/49001183936): edition 4, major 17, creation capability 1, four user databases, 79,548 MiB available at both default paths (point-in-time, not additive).

## MySQL instance creation preflight (read only)

The existing hotel MySQL verification workflow can be requested by the exact owner-only comment `drvo db mysql create-preflight` on issue #35. It adds sanitized engine family/version and verifies whether both existing connections report the known local storage layout before checking host disk capacity. Application credentials remain server-local; they are not used to create databases. Administrator creation permission and global name availability remain unverified. If storage layout is not confirmed, capacity is reported as unverified. This instance-level observation is not an approved creation plan, and it makes no database or privilege changes. Live acceptance pending.
