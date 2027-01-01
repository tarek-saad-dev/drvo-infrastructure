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
- **Kept out of this public repo:** `proposals/` is git-ignored. To ship a proposal, build it locally, then
  `./seal_proposals.sh <server_pubkey_b64_file>` encrypts `site/data/proposals` to the server's key
  (printed as `INTEL_PROPOSALS_PUBKEY=` in the publish log) into `proposals.enc`, which is safe to commit.
  Only the server can decrypt it, at publish time.
- https://erp.drvotech.com/intel/ is behind a team login (user `drvo`). A new password is created on first publish,
  or with the `new_login` input, and is printed only encrypted to the one-time `pubkey` given at dispatch.
- **Big map** (preview): existing Odoo modules the proposal touches carry a stake with red bands (one band per proposed add-on that depends on it or links to its models); proposed add-ons glow in a separate district; yellow lines = depends on, red dashes = model links. **▶ اشرح للتيم** runs a 7-step walkthrough (today → what we build on → layers 1–3 → links → status and next steps); arrow keys move between steps, Esc closes.
