# DRVO Software Intelligence — v0.1 (Odoo 20 first adapter)

Read-only static analysis → shared knowledge model → interactive explorer.

    analyzers/odoo_analyzer.py   Odoo adapter, stage 1: AST + XML + ir.access.csv facts (file:line on every fact)
    analyzers/odoo_normalize.py  Odoo adapter, stage 2: domains, typed module↔module edges with evidence
    core/knowledge_model.py      project-agnostic model + graph metrics (NetworkX) + output files
    core/layout.py               precomputed clustered layout
    site/                        explorer (Cytoscape.js, vendored) reading site/data/*.json
    run_odoo.sh <checkout>       full rebuild (~20 s for 674 modules)

Edge types: depends, extends, mixin, delegates, relates, calls (env['x']), view_inherit, ui_ref, frontend (JS imports), security.
Not yet covered: installed modules / live DB metadata (needs a read-only PG role), runtime traces, workflow animations.
