#!/bin/bash
# One-command miner for only-move puzzles.
# Handles env setup, resuming, and incremental growth.
#
# Usage:
#   ./mine.sh           # mine up to LIMIT more newest games (resumes automatically)
#   ./mine.sh 1000      # mine up to 1000 more games this session
#
# Shut down / close terminal anytime; re-run to continue where you left off.

cd ~/onemove || exit 1
source ~/torchenv/bin/activate
export LD_PRELOAD=/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib/libtorch_cuda.so
export LD_LIBRARY_PATH=/usr/lib/wsl/lib:/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib:$LD_LIBRARY_PATH

# How many more games to process this session (default 5000)
LIMIT=${1:-5000}

echo "Starting/resuming miner: up to $LIMIT newest games this session."
echo "Logs -> mine.log   |   stop watching with Ctrl+C (mining continues in background)"
echo ""

nohup python3 -u mine_onemove.py \
  --db games_anon.db \
  --tei /home/riddle/takzero/target/release/tei \
  --model /home/riddle/undirected_2850000.ot \
  --out onemove.db \
  --source playtak-all \
  --komi 4 --result road \
  --gap 25 --best-max 95 --skip-opening 6 \
  --nodes 20000 \
  --limit "$LIMIT" \
  > mine.log 2>&1 &

echo "Started (PID $!). Watching log now:"
sleep 2
tail -f mine.log
