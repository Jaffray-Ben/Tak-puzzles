#!/usr/bin/env bash
# Run the verification stage with the SAME environment the miners used.
# Mirrors the `tz` branch of passes.sh: torchenv + CUDA preload/lib path, which
# TakZero's TEI binary needs to load libtorch_cuda when evaluating child
# positions. Without these the child searches fail and every position would
# wrongly read as unverifiable.
#
# Usage:
#   ./verify.sh probe        # print one raw result from each engine, then exit
#   ./verify.sh              # full live run
#   ./verify.sh dry          # selection + HTML only, no engines
#   ./verify.sh <anything>   # passed straight through to verify.py as flags
# Extra flags after the mode are forwarded, e.g.:
#   ./verify.sh probe --limit 1
#   ./verify.sh --verify-gap 12
set -euo pipefail
cd "$(dirname "$0")"

# --- environment (edit these three paths if your layout differs) -------------
source /home/riddle/torchenv/bin/activate
export LD_PRELOAD=/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib/libtorch_cuda.so
export LD_LIBRARY_PATH=/usr/lib/wsl/lib:/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib:${LD_LIBRARY_PATH:-}

# --- engine locations / knobs (match the miners) -----------------------------
TEI=/home/riddle/takzero/target/release/tei
MODEL=/home/riddle/undirected_2850000.ot
TOPAZ_URL=ws://172.27.96.1:7731
COMMON=(--tei "$TEI" --model "$MODEL" --topaz-url "$TOPAZ_URL"
        --nodes 30000 --child-nodes 30000
        --topaz-seconds 6.0 --child-seconds 6.0
        --topaz-threads 4 --topaz-hash 256 --topaz-cp-cap 300)

mode="${1:-run}"; shift || true
case "$mode" in
  tp)    exec python3 verify.py --tp-only --tp-db tp_deep.db \
           --out verified_tp.db --html one_move_puzzles.html \
           --topaz-url "$TOPAZ_URL" --topaz-seconds 20 --child-seconds 20 \
           --topaz-threads 4 --topaz-hash 256 --topaz-cp-cap 300 --topaz-pool 2 \
           "$@" ;;   # e.g.: ./verify.sh tp --tp-db tp_pass.db --topaz-seconds 6 --child-seconds 6
  probe) exec python3 verify.py --probe "${COMMON[@]}" "$@" ;;
  dry)   exec python3 verify.py --dry-run "$@" ;;
  run)   exec python3 verify.py "${COMMON[@]}" "$@" ;;
  *)     exec python3 verify.py "$mode" "${COMMON[@]}" "$@" ;;  # treat as a flag
esac
