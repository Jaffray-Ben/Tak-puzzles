#!/bin/bash
# Decoupled pipeline: ./passes.sh tz [N] | tp [N] | merge
cd ~/onemove || exit 1
source ~/torchenv/bin/activate
HOST_IP=$(ip route show | grep -i default | awk '{print $3}')
TINUE_DB=/mnt/c/tak-puzzles/puzzles.db
case "$1" in
  tz)
    export LD_PRELOAD=/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib/libtorch_cuda.so
    export LD_LIBRARY_PATH=/usr/lib/wsl/lib:/home/riddle/torchenv/lib/python3.12/site-packages/torch/lib:$LD_LIBRARY_PATH
    nohup python3 -u mine_tz.py --db games_anon.db \
      --tei /home/riddle/takzero/target/release/tei --model /home/riddle/undirected_2850000.ot \
      --nodes 30000 --gap 25 --gap-max 40 --trust-nodes 500 --skip-opening 6 \
      ${2:+--limit $2} > tz_pass.log 2>&1 &
    echo "TakZero pass started (PID $!). tail -f tz_pass.log"; sleep 2; tail -f tz_pass.log ;;
  tp)
    echo "Topaz websocket: ws://${HOST_IP}:7731 (websocketd must be running on Windows)"
    nohup python3 -u mine_tp.py --db games_anon.db --topaz-url "ws://${HOST_IP}:7731" \
      --topaz-seconds 6.0 --topaz-cp-cap 300 --gap 25 --gap-max 40 \
      --batch 2 --topaz-threads 4 --topaz-hash 256 --skip-opening 6 \
      ${2:+--limit $2} > tp_pass.log 2>&1 &
    echo "Topaz pass started (PID $!). tail -f tp_pass.log"; sleep 2; tail -f tp_pass.log ;;
  merge)
    python3 merge_passes.py --tz-db tz_pass.db --tp-db tp_pass.db --out merged.db --tinue-db "$TINUE_DB"
    python3 make_agree_html.py --db merged.db --out agreement.html --no-open
    cp agreement.html /mnt/c/Users/stora/Downloads/ && echo "agreement.html -> Downloads" ;;
  *) echo "usage: ./passes.sh tz [N] | tp [N] | merge" ;;
esac
