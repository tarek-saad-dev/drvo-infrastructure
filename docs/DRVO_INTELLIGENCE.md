# DRVO Software Intelligence (Odoo 20 first)

`tools/drvo_intel` turns a source tree into a shared knowledge model and an interactive explorer.

- Static and read-only: Python AST, XML and `ir.access.csv` parsing; every fact carries file and line.
- `core/` is project-agnostic (knowledge model, metrics, layout, architecture diff). `analyzers/odoo_*` is the Odoo adapter; Casher, Jadwalak and other projects get their own adapters.
- Workflows are **modeled** (override chains resolved by module dependency order for a chosen install set, calls, DB writes, raises), not runtime traces.

## Where to see it

https://erp.drvotech.com/intel/ — rebuilt and published automatically after every new odoo-20 commit (hourly check). Static files only; server facts (`installed.json`) are never published there.

## Automation

- `.github/workflows/drvo-intel-odoo.yml`: tests on PR; hourly check of odoo-20 `main` — when it moves, re-analyse, diff against the previous baseline (job summary) and publish the explorer bundle as an artifact. Manual runs can analyse an unmerged branch as `proposed` without replacing the baseline. No secrets, no production access.
- `.github/workflows/odoo-20-module-inventory.yml` + `ops/odoo-20-module-inventory.sh`: fixed read-only metadata query (installed modules, table and model counts) on the odoo-20 VPS through the existing gateway. Read-only transactions with a statement timeout; no roles, grants or writes. Output is encrypted to a caller-supplied one-time RSA key because this repository's logs are public.

Requirements: Python 3.12+, lxml, networkx, numpy.

Run locally: `tools/drvo_intel/run_odoo.sh /path/to/odoo-20` then serve `tools/drvo_intel/site/`.
