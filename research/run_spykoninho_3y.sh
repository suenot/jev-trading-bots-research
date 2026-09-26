#!/usr/bin/env bash
set -euo pipefail

root=/mnt/third/jev-bots
commit=8d36bd257eec204fe6749b277a49e903b368b594

run_case() {
  local name="$1" bases="$2" start="$3" end="$4"
  local input="$root/results/${name}_candles.json"
  local output="$root/results/${name}_result.json"
  nice -n 10 ionice -c2 -n7 python3 "$root/research/export_4h_candles.py" \
    --bases "$bases" --start "$start" --end "$end" --output "$input"
  docker run --rm -v "$root:/work" -w /work/research \
    -e QUOTE=USDT -e BASES="$bases" node:24-alpine \
    sh -lc "./node_modules/.bin/tsx run_spykoninho.ts /work/results/${name}_candles.json /work/results/${name}_result.json $commit" \
    > "$root/results/${name}_run.log" 2>&1
  python3 - "$output" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print({"case": sys.argv[1], "evaluation_start": d["evaluation_start"],
       "evaluation_end": d["evaluation_end"], "strategy_return": d["stats"]["strategy"]["return"],
       "hold_return": d["stats"]["hold"]["return"], "closed": d["stats"]["closed"]})
PY
}

# SOL is the only one of these three with an uninterrupted full three-year history.
run_case spykoninho_sol_3y SOL 2023-02-01T00:00:00Z 2026-03-01T00:00:00Z
# Preserve all three assets; reset at each real data gap rather than inventing candles.
run_case spykoninho_all_early BTC,ETH,SOL 2023-02-01T00:00:00Z 2023-07-29T00:00:00Z
run_case spykoninho_all_middle BTC,ETH,SOL 2023-08-01T00:00:00Z 2025-11-27T00:00:00Z
run_case spykoninho_all_late BTC,ETH,SOL 2025-12-01T00:00:00Z 2026-03-01T00:00:00Z

# Reuse the exact same candles with double the fee and higher slippage.
for name in spykoninho_sol_3y spykoninho_all_middle; do
  docker run --rm -v "$root:/work" -w /work/research \
    -e QUOTE=USDT -e FEE=0.001 -e SLIPPAGE_BPS=10 node:24-alpine \
    sh -lc "./node_modules/.bin/tsx run_spykoninho.ts /work/results/${name}_candles.json /work/results/${name}_stress_result.json $commit" \
    > "$root/results/${name}_stress_run.log" 2>&1
  python3 - "$root/results/${name}_stress_result.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print({"case": sys.argv[1], "strategy_return": d["stats"]["strategy"]["return"],
       "hold_return": d["stats"]["hold"]["return"], "fees": d["stats"]["fees"]})
PY
done
