#!/usr/bin/env bash
set -euo pipefail

root=/mnt/third/jev-bots
key_file="$root/secrets/typesafe.key"
trap 'shred -u "$key_file"; rmdir "$root/secrets"' EXIT
export TYPESAFE_API_KEY="$(cat "$key_file")"

nice -n 10 ionice -c2 -n7 python3 "$root/research/run_jev_stock_crypto.py" \
  --project "$root/projects/sosopop__jev-stock" \
  --commit 81fa919795084ba942632d35c9986a1ece7162f9 \
  --history-start 2023-02-01T00:00:00Z \
  --first-as-of 2023-03-02 \
  --last-as-of 2026-02-27 \
  --allow-gaps \
  --output "$root/results/jev_stock_crypto_3y.json"
