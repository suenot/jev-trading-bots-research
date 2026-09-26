#!/usr/bin/env bash
set -euo pipefail

root=/mnt/third/jev-bots
for hour in 02 04 06 08 10 12 14 16 18; do
  next=$(printf '%02d' "$((10#$hour + 2))")
  name="waxmell_panel_20260630_${hour}15_${next}15"
  csv="$root/results/$name.csv"
  meta="$root/results/$name.meta.json"
  error="$root/results/$name.error.log"
  if nice -n 10 ionice -c2 -n7 timeout 300 python3 "$root/research/export_l2_feed.py" \
    --symbol BTCUSDT --exchange bybit \
    --start "2026-06-30T${hour}:15:00Z" --end "2026-06-30T${next}:15:00Z" \
    --output "$csv" > "$meta" 2> "$error"; then
    echo "$name OK"
  else
    rm -f "$csv" "$meta"
    echo "$name REJECTED: $(tail -1 "$error")"
  fi
done
