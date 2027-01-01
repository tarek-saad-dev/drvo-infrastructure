#!/usr/bin/env bash
# Encrypt built proposals (site/data/proposals) to the server's public key, for committing to this public repo.
# Usage: ./seal_proposals.sh <server_pubkey_b64_file> [site_data_dir]   → writes proposals.enc next to this script.
# The server prints its public key as INTEL_PROPOSALS_PUBKEY=… in the publish log; only the server can decrypt.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
pub=${1:?server public key file (base64 PEM)}; data=${2:-$here/site/data}
[[ -f "$data/proposals/index.json" ]] || { echo "no built proposals in $data/proposals" >&2; exit 1; }
tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT
base64 -d "$pub" > "$tmp/pub.pem"; openssl pkey -pubin -in "$tmp/pub.pem" -noout
tar -C "$data" -czf "$tmp/p.tgz" proposals
K=$(openssl rand -hex 32)
{ printf '%s' "$K" | openssl pkeyutl -encrypt -pubin -inkey "$tmp/pub.pem" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 | base64 -w0; echo
  K="$K" openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:K -in "$tmp/p.tgz" | base64 -w0; echo; } > "$here/proposals.enc"
echo "sealed $(tar -tzf "$tmp/p.tgz" | grep -c '\.json$') file(s) → proposals.enc"
