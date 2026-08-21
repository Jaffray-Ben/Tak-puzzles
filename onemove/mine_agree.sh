#!/bin/bash
# One-command launcher for the TWO-ENGINE agreement miner (TakZero + Topaz).
# Handles env setup, resuming, and background running.
#
# Usage:
#   ./mine_agree.sh          # first pass: up to 5000 more newest games (resumes)
#   ./mine_agree.sh 1000     # first pass: up to 1000 more games this session
#   ./mine_agree.sh resolve  # resolve the deferred pile at deep depth
#
# Shut down / close terminal anytime; re-run to continue where you left off.
# Do NOT delete agreement.db unless you want to start completely over.

cd ~/onemove || exit 1
source ~/torchenv/bin/activate
export LD_PRELOAD=/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib/libtorch_cuda.so
export LD_LIBRARY_PATH=/usr/lib/wsl/lib:/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib:$LD_LIBRARY_PATH

TEI=/home/riddle/takzero/target/release/tei
MODEL=/home/riddle/undirected_2850000.ot
TOPAZ=/mnt/c/topaz-tak-main/target/release/topaz.exe
DB=games_anon.db
OUT=agreement.db

if [ "$1" == "resolve" ]; then
  echo "Resolving deferred positions at deep depth. Logs -> resolve.log"
  echo "Stop watching with Ctrl+C (resolving continues in background)."
  nohup python3 -u resolve_deferred.py \
    --out "$OUT" --tei "$TEI" --model "$MODEL" --topaz "$TOPAZ" \
    --deep-nodes 50000 \
    > resolve.log 2>&1 &
  echo "Started (PID $!). Watching log:"
  sleep 2
  tail -f resolve.log
else
  LIMIT=${1:-5000}
  echo "First-pass agreement miner: up to $LIMIT newest games this session."
  echo "Logs -> agree.log   |   Ctrl+C stops watching (mining continues in background)."
  nohup python3 -u mine_agreement.py \
    --db "$DB" --tei "$TEI" --model "$MODEL" --topaz "$TOPAZ" --out "$OUT" \
    --source playtak-all --komi 4 --result road \
    --nodes 10000 --gap 25 --best-max 95 --skip-opening 6 \
    --min-second-nodes 250 --topaz-margin 150 --topaz-timeout 2.0 \
    --limit "$LIMIT" \
    > agree.log 2>&1 &
  echo "Started (PID $!). Watching log:"
  sleep 2
  tail -f agree.log
fi
