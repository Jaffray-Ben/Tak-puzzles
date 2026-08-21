#!/bin/bash
# Launcher for the v2 two-engine agreement miner (both engines use MultiPV).
#
# MEMORY NOTE: each Topaz process grows to ~5-6 GB during search (the Hash
# option does NOT bound total usage). On 32 GB, use --batch 2. Going higher
# saturates RAM and forces swapping, which is slower, not faster.
#
# PREREQUISITE -- start Topaz under websocketd on WINDOWS first:
#   cd C:\websocketd
#   .\websocketd --port=7731 --address=0.0.0.0 C:\topaz-tak-main\target\release\topaz.exe
# Leave that window OPEN for the whole run.
#
# Usage:
#   ./mine_agree2.sh            # first pass, up to 5000 more newest games (resumes)
#   ./mine_agree2.sh 100        # first pass, up to 100 more games
#   ./mine_agree2.sh resolve    # resolve the deferred pile (deep, Topaz 6s)

cd ~/onemove || exit 1
source ~/torchenv/bin/activate
export LD_PRELOAD=/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib/libtorch_cuda.so
export LD_LIBRARY_PATH=/usr/lib/wsl/lib:/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib:$LD_LIBRARY_PATH

TEI=/home/riddle/takzero/target/release/tei
MODEL=/home/riddle/undirected_2850000.ot
DB=games_anon.db
OUT=agree2.db
TINUE_DB=/mnt/c/tak-puzzles/puzzles.db   # cross-check: skip positions already tinue

# Windows host IP (websocketd runs on Windows; WSL reaches it via the default gw)
HOST_IP=$(ip route show | grep -i default | awk '{print $3}')
TOPAZ_URL="ws://${HOST_IP}:7731"
echo "Topaz websocket: $TOPAZ_URL"

if [ "$1" == "resolve" ]; then
  echo "Resolving deferred (TakZero 50k nodes, Topaz 6s). Logs -> resolve2.log"
  nohup python3 -u resolve_agree2.py \
    --out "$OUT" --tei "$TEI" --model "$MODEL" --topaz-url "$TOPAZ_URL" \
    --deep-nodes 50000 --topaz-seconds 8.0 --tinue-db "$TINUE_DB" \
    > resolve2.log 2>&1 &
  echo "Started (PID $!). Ctrl+C stops watching; resolving continues."
  sleep 2; tail -f resolve2.log
else
  LIMIT=${1:-5000}
  echo "First pass: up to $LIMIT newest games. Logs -> agree2.log"
  nohup python3 -u mine_agree2.py \
    --db "$DB" --tei "$TEI" --model "$MODEL" --topaz-url "$TOPAZ_URL" --out "$OUT" \
    --source playtak-all --komi 4 --result road \
    --nodes 20000 --gap 25 --gap-max 40 --trust-nodes 500 \
    --topaz-seconds 4.0 \
    --topaz-cp-cap 300 \
    --batch 2 --topaz-threads 4 --topaz-hash 256 \
    --tinue-db "$TINUE_DB" --skip-opening 6 --limit "$LIMIT" \
    > agree2.log 2>&1 &
  echo "Started (PID $!). Ctrl+C stops watching; mining continues."
  sleep 2; tail -f agree2.log
fi
