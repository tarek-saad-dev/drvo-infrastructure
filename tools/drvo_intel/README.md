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

## Preview mode (proposals)

Design work that is not approved lives in `proposals/<id>/`, apart from the committed model:
`source/` (the requirements document), `proposal.json` (status, approvals, notes, add-on grouping) and
`versions/<id>.json` (content-addressed snapshots, git-like: each has a parent).

- `python3 propose.py commit proposals/<id> -m "message"` records a new version if the source changed.
- `python3 propose.py build proposals/<id> --km site/data --out site/data` writes `site/data/proposals/*.json`.
- `python3 propose.py check proposals/<id>` validates status/approval/version-chain rules.
- Status goes draft → in_review → approved → adopted. `approved`/`adopted` are refused without a recorded approval; change `proposal.json` by pull request so git is the audit trail.
- The explorer shows a **Committed | Preview** switch only when `data/proposals/index.json` exists. Committed mode never reads proposal data.
- The requirement → add-on grouping is inferred from section structure and is labelled as such in the UI.
- **Kept out of this public repo:** `proposals/` (requirements documents and their versions) is git-ignored and lives
  only with its author. https://erp.drvotech.com/intel/ is public, so only a reviewed public preview goes there:
  `./publish_preview.sh proposals/<id>/` builds it against the committed analysis and dispatches the
  *DRVO intelligence · odoo-20* workflow with `preview_action=replace`; the content travels in the dispatch payload,
  is read from the event file (never logged, never committed) and stays on the server across later hourly publishes
  (`keep`). `preview_action=remove` takes it down. Check it holds no client names, contacts, prices or credentials first.
- **Big map** (preview): existing Odoo modules the proposal touches carry a stake with red bands (one band per proposed add-on that depends on it or links to its models); proposed add-ons glow in a separate district; yellow lines = depends on, red dashes = model links. **▶ اشرح للتيم** runs a 7-step walkthrough (today → what we build on → layers 1–3 → links → status and next steps); arrow keys move between steps, Esc closes.
