#!/usr/bin/env bash
# Publish (or update) the public proposal preview at https://erp.drvotech.com/intel/.
# Usage: ./publish_preview.sh proposals/<id>/ [more proposal folders...]
# Needs: gh (authenticated for tarek-saad-dev/drvo-infrastructure) and site/data built from the committed analysis.
# The proposal folders stay local; only the built JSON is sent, in the workflow dispatch payload (never logged or committed).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
(( $# )) || { echo "usage: $0 proposals/<id>/ ..." >&2; exit 2; }
[[ -f "$here/site/data/graph.json" ]] || { echo "build site/data first (run_odoo.sh)" >&2; exit 1; }
tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/out"
python3 -I "$here/propose.py" build "$@" --km "$here/site/data" --out "$tmp/out"
tar -C "$tmp/out" -czf "$tmp/p.tgz" proposals
b64=$(base64 -w0 "$tmp/p.tgz"); (( ${#b64} < 65000 )) || { echo "preview too large for one dispatch (${#b64} chars)" >&2; exit 1; }
jq -n --arg p "$b64" '{ref:"main",inputs:{ref:"main",label:"committed",preview_action:"replace",preview:$p}}' > "$tmp/body.json"
gh api -X POST repos/tarek-saad-dev/drvo-infrastructure/actions/workflows/drvo-intel-odoo.yml/dispatches --input "$tmp/body.json"
echo "dispatched: preview of $(tar -tzf "$tmp/p.tgz" | grep -c '\.json$') file(s); watch the 'DRVO intelligence · odoo-20' run"
