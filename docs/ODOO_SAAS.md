# odoo-20 as a multi-tenant service (Odoo-Online style)

Each customer is a separate PostgreSQL database and filestore, served at `https://<slug>.erp.drvotech.com`.
Odoo picks the database from the host (`dbfilter = ^%d$`); the public database manager is disabled (`list_db = False`).
`erp.drvotech.com` serves the main database `erp` (formerly `drvo_erp`).

## Operations (`.github/workflows/odoo-20-saas.yml`, adapter `ops/odoo-20-saas.sh`)

| Action | What it does |
|---|---|
| `prepare` | One-time, idempotent: backup of config + DB + filestore (14-day expiry note), install Ubuntu `wkhtmltopdf` if missing (PDF reports), rename `drvo_erp` → `erp`, set `dbfilter`/`list_db`, add nginx site for `*.erp.drvotech.com` (ACME webroot + per-host certificates via `$ssl_server_name`), restart and accept (local + public login 200, manager disabled). Any failure rolls everything back. |
| `tenant-create` | Validates slug/apps/lang/country/email, checks capacity (≤15 tenants, ≥8 GB disk, ≥1.5 GB RAM free) and DNS, creates the DB (`odoo-bin db init`), installs apps (`odoo-bin module install`), sets a random admin password (never on a command line), issues a Let's Encrypt certificate (HTTP-01) and verifies HTTPS. Cleans up its own database on failure. |
| `tenant-list` | Tenants with module count, DB size and certificate expiry. |

Secrets come back encrypted to a one-time RSA key passed at dispatch (repository logs are public).

## Prerequisite

DNS: `*.erp.drvotech.com  A  187.77.83.120` (Hostinger DNS for drvotech.com). Without it `tenant-create` stops with `SAAS_DNS_NOT_READY`.

## Capacity (inventory 2027-01-01)

Shared VPS: 4 vCPU, 16 GB RAM (~9 GB available, swap in use), disk 90 % used (20 GB free), ~29 nginx sites and SQL Server, MySQL, PM2, Casher and others. Odoo runs 2 workers. A fresh tenant with CRM/Sales/Accounting/Project/Timesheets/Egypt is ~70 MB and ~90 s to create; active tenants grow to GBs.

This host can carry a pilot (hard cap 15 tenants). Hundreds of tenants need dedicated capacity: a separate Odoo application server (start ~8 vCPU / 32 GB / 500 GB NVMe, workers ≈ 2×CPU+1, `max_cron_threads` tuned), PostgreSQL tuned or on its own host, per-tenant backups with offsite copies, monitoring, and a scripted upgrade path that runs `-u` across all tenant databases.

## Not yet done (needs explicit owner decision)

- Per-tenant scheduled backups and retention (changes backup policy).
- Dedicated server purchase / migration.
- Customer self-signup and billing portal on `erp.drvotech.com`.
- Custom modules repository (`drvo_addons`) added to `addons_path`; modify Odoo apps via `_inherit` in custom modules, not by editing core files.
