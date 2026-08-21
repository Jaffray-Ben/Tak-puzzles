"""Check whether TakZero's TEI accepts  `position tps <TPS> moves <MOVE>`.

If it does, we can do play-and-evaluate WITHOUT writing a PTN move applier:
just ask the engine to evaluate the position after each candidate move, and
negate the score (the opponent is now to move).

That avoids hand-rolling Tak move semantics -- which is exactly the kind of code
that produces silent, plausible-looking corruption.
"""
import os, sys
from tei_engine import TeiEngine

tei = sys.argv[1] if len(sys.argv) > 1 else "/home/riddle/takzero/target/release/tei"
model = sys.argv[2] if len(sys.argv) > 2 else "/home/riddle/undirected_2850000.ot"

# The position from the diagnostic: e3+ is 86%, alternatives unsearched.
tps = "x5,2/2,2,2,x2,2/x,1,1,1,1,22221C/x2,1,1,2C,2/x2,1,x,2,x/1,x5 2 13"

eng = TeiEngine(tei, model, multipv=5, env=os.environ.copy())

print("=== baseline: position tps <TPS> ===")
res = eng.analyze(tps, nodes=20000)
for r in res[:5]:
    print(f"  {r['rank']}. {r['move']:10} win={r['win_permille']/10:5.1f}%  nodes={r.get('nodes')}")
best_move = res[0]["move"]
alts = [r["move"] for r in res[1:4]]
print(f"\nbest={best_move}   alternatives to probe: {alts}\n")

# Now try: evaluate the position AFTER each alternative move.
print("=== probing `position tps <TPS> moves <MOVE>` ===")
print("(if this works, the win% returned is from the OPPONENT's view -> negate)\n")

for mv in [best_move] + alts:
    eng._send("teinewgame")
    eng._send(f"position tps {tps} moves {mv}")
    eng._send("go nodes 20000")
    out = []
    import time, queue
    end = time.time() + 30
    got_bestmove = False
    while time.time() < end and not got_bestmove:
        try:
            line = eng.q.get(timeout=0.2)
        except Exception:
            continue
        out.append(line)
        if line.startswith("bestmove"):
            got_bestmove = True
    # parse the last multipv-1 info line
    import re
    RE = re.compile(r'info\b.*?\bnodes\s+(\d+).*?\bwdl\s+(\d+)\s+(\d+)\s+(\d+).*?\bmultipv\s+1\s+pv')
    last = None
    for l in out:
        m = RE.search(l)
        if m:
            last = m
    if last:
        nodes, w, d, lo = last.groups()
        opp_win = int(w) / 10.0
        our_win = 100.0 - opp_win     # negate: opponent to move after our move
        print(f"  after {mv:10} -> opponent win {opp_win:5.1f}%  =>  OUR win {our_win:5.1f}%  "
              f"(nodes {nodes})")
    else:
        print(f"  after {mv:10} -> NO RESULT (position tps ... moves ... may be unsupported)")

eng.close()
