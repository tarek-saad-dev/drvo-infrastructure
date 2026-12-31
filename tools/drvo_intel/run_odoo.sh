#!/usr/bin/env bash
# Rebuild the Odoo knowledge model and explorer data from a checkout.
# Usage: ./run_odoo.sh /path/to/odoo-20   (read-only on the checkout)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=${DRVO_INTEL_OUT:-$here/out}
repo=${1:?path to odoo-20 checkout}
sha=$(git -C "$repo" rev-parse HEAD)
url=$(git -C "$repo" config --get remote.origin.url | sed 's/\.git$//')
python3 -I "$here/analyzers/odoo_analyzer.py" "$repo" "$out"
python3 -I "$here/analyzers/odoo_normalize.py" "$out/raw_facts.json" "$out/km" "$sha" "$url"
rm -rf "$here/site/data" && cp -r "$out/km" "$here/site/data"
echo "Explorer data rebuilt for $sha → site/data"
