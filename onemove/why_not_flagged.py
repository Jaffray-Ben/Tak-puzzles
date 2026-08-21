"""
Diagnose why TakZero did NOT flag a position that looks like a clear only-move.

Runs TakZero at the MINER's exact settings (default 10k nodes) and prints every
ranked move with its win%, cp, and NODE COUNT -- then shows exactly which filter
rejected it (node floor, gap threshold, or the best-max ceiling).

Usage:
  python3 why_not_flagged.py --db agree2.db --id 5 \
    --tei /home/riddle/takzero/target/release/tei \
    --model /home/riddle/undirected_2850000.ot

  (or pass --tps "..." directly instead of --db/--id)
"""
import argparse, os, sqlite3
from tei_engine import TeiEngine

p = argparse.ArgumentParser()
p.add_argument("--db")
p.add_argument("--id", type=int, help="puzzle id (from the card)")
p.add_argument("--tps", help="analyze this TPS directly")
p.add_argument("--tei", required=True)
p.add_argument("--model", required=True)
p.add_argument("--nodes", type=int, default=10000, help="miner's setting")
p.add_argument("--deep-nodes", type=int, default=50000, help="resolver's setting")
p.add_argument("--multipv", type=int, default=5)
p.add_argument("--gap", type=int, default=25, help="win%% gap threshold")
p.add_argument("--best-max", type=int, default=95)
p.add_argument("--min-second-nodes", type=int, default=250)
args = p.parse_args()

tps = args.tps
if not tps:
    con = sqlite3.connect(args.db)
    row = con.execute("SELECT tps FROM puzzles WHERE id=?", (args.id,)).fetchone()
    if not row:
        row = con.execute("SELECT tps FROM deferred WHERE id=?", (args.id,)).fetchone()
    if not row:
        print(f"No puzzle/deferred with id {args.id}"); raise SystemExit(1)
    tps = row[0]

print(f"TPS: {tps}\n")
eng = TeiEngine(args.tei, args.model, multipv=args.multipv, env=os.environ.copy())

for label, n in (("MINER", args.nodes), ("RESOLVER", args.deep_nodes)):
    res = eng.analyze(tps, nodes=n)
    print(f"=== TakZero @ {n} nodes ({label}) ===")
    if len(res) < 2:
        print("  <2 moves returned\n"); continue
    for r in res:
        print(f"  {r['rank']}. {r['move']:10} win={r['win_permille']/10:5.1f}%  "
              f"cp={r.get('cp')}  nodes={r.get('nodes')}")
    best, second = res[0], res[1]
    bw, sw = best["win_permille"], second["win_permille"]
    gap = (bw - sw) / 10.0
    sn = second.get("nodes", 0)
    print(f"\n  gap = {gap:.1f}%   second_nodes = {sn}")
    reasons = []
    if sn < args.min_second_nodes:
        reasons.append(f"REJECTED: second move only searched {sn} nodes "
                       f"(< --min-second-nodes {args.min_second_nodes}) -> gap not trusted")
    if bw > args.best_max * 10:
        reasons.append(f"REJECTED: best win% {bw/10:.1f} > --best-max {args.best_max}")
    if gap < args.gap:
        reasons.append(f"REJECTED: gap {gap:.1f}% < --gap {args.gap}")
    if reasons:
        for r in reasons: print(f"  {r}")
    else:
        print("  FLAGGED (passes all TakZero filters)")
    print()

eng.close()
