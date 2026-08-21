"""
Show what play-and-evaluate reveals about TakZero's starved alternatives.

Runs on the position where MCTS gave the best move 59,317 nodes and every
alternative 0-1 nodes (all reporting the same phantom 70.3% default).
"""
import os, sys
from tei_engine import TeiEngine
from ptn_moves import apply_ptn_to_tps
from takzero_judge import takzero_judge

tei = "/home/riddle/takzero/target/release/tei"
model = "/home/riddle/undirected_2850000.ot"
tps = sys.argv[1] if len(sys.argv) > 1 else \
    "x5,2/2,2,2,x2,2/x,1,1,1,1,22221C/x2,1,1,2C,2/x2,1,x,2,x/1,x5 2 13"
nodes = int(sys.argv[2]) if len(sys.argv) > 2 else 20000

eng = TeiEngine(tei, model, multipv=5, env=os.environ.copy())
res = eng.analyze(tps, nodes=nodes)

print(f"TPS: {tps}\n")
print(f"=== What MCTS REPORTS at {nodes} nodes (starved alternatives) ===")
for r in res:
    print(f"  {r['rank']}. {r['move']:10} win={r['win_permille']/10:5.1f}%  nodes={r.get('nodes')}")

print(f"\n=== What the alternatives are ACTUALLY worth (play-and-evaluate) ===")
best = res[0]
print(f"  best: {best['move']:10} win={best['win_permille']/10:5.1f}%  (searched, {best.get('nodes')} nodes)")
for r in res[1:5]:
    mv = r["move"]
    try:
        child = apply_ptn_to_tps(tps, mv)
    except Exception as e:
        print(f"  {mv:16} -> could not apply: {e}")
        continue
    ch = eng.analyze(child, nodes=5000)
    if not ch:
        print(f"  {mv:16} -> no result")
        continue
    opp = ch[0]["win_permille"] / 10.0
    ours = 100.0 - opp
    print(f"  {mv:16} -> TRUE win {ours:5.1f}%   "
          f"(MCTS claimed {r['win_permille']/10:.1f}% on {r.get('nodes')} nodes)")

print()
flagged, bm, bw, sw, gap = takzero_judge(eng, tps, res, gap_pct=25)
print("=== VERDICT (play-and-evaluate) ===")
if sw is None:
    print("  no usable alternative")
else:
    print(f"  best {bm} = {bw/10:.1f}%   best alternative = {sw/10:.1f}%   "
          f"gap = {gap/10:.1f}%")
    print(f"  -> {'FLAGGED as only-move' if flagged else 'rejected (gap < 25%)'}")
eng.close()
