"""
Live reproduction of Boris #142: a solved position where Topaz supposedly gives
'bad evals for other moves', causing a wrong TakZero-only label.

Prints EVERY raw multipv line Topaz emits (per depth), so we can see:
  * does Topaz reach depth >= min_depth at all, or stop shallow when solved?
  * are the multipv-2/3 evals sane, or does the best move dominate so hard that
    the alternatives look terrible (which is CORRECT for a solved position)?
  * what does our analyze() actually RETURN for it?
"""
import os, sys, time, re
from topaz_ws import TopazWS, INFO_MULTIPV_RE
from topaz_judge import topaz_judge

url = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:7731"
tps = ("x,1,11,12S,1,1/1,1,1112S,x3/x,2,111C,12S,x2/1,1,x4/"
       "x,2,21S,22C,2,2/2,2,x4 1 21")

t = TopazWS(url, multipv=5, threads=4, halfkomi=4)

# --- raw stream: drive it manually to see EVERY depth block ---
print(f"TPS: {tps}\n")
print("=== raw multipv blocks by depth (what Topaz actually emits) ===")
t._drain()
t._send(f"position tps {tps}")
t._send("go infinite")
blocks = {}
end = time.time() + 6.0
while time.time() < end:
    try:
        line = t.q.get(timeout=0.05)
    except Exception:
        continue
    m = INFO_MULTIPV_RE.search(line)
    if m:
        depth, rank, cp, pv = m.groups()
        blocks.setdefault(int(depth), {})[int(rank)] = (int(cp), pv.split()[0])
t._send("stop")
te = time.time() + 2.0
while time.time() < te:
    try:
        line = t.q.get(timeout=0.05)
    except Exception:
        continue
    if line.startswith("bestmove"):
        break
    m = INFO_MULTIPV_RE.search(line)
    if m:
        depth, rank, cp, pv = m.groups()
        blocks.setdefault(int(depth), {})[int(rank)] = (int(cp), pv.split()[0])

for d in sorted(blocks):
    ranks = blocks[d]
    cells = "  ".join(f"{r}:{ranks[r][1]}({ranks[r][0]})" for r in sorted(ranks))
    print(f"  depth {d:>2} [{len(ranks)} ranks]: {cells}")

maxd = max(blocks) if blocks else None
print(f"\n  deepest depth reached: {maxd}")
if maxd is not None:
    print(f"  ranks at deepest depth: {len(blocks[maxd])}")

# --- what our driver RETURNS via the normal path ---
print("\n=== what analyze() returns (min_depth=4) ===")
ranked = t.analyze(tps, seconds=6.0)
if not ranked:
    print("  RETURNS NOTHING  <-- this is the bug: position mislabels as TakZero-only")
else:
    for r in ranked:
        print(f"  {r['rank']}. {r['move']:8} cp={r['cp']}  depth={r['depth']}")
    f, mv, b, s, g, _ = topaz_judge(ranked)
    print(f"\n  topaz_judge -> {'FLAGGED' if f else 'not flagged'} "
          f"(best {b}, second {s}, gap {g}u)")

# --- retry with min_depth=1 to test the hypothesis ---
print("\n=== same position, min_depth=1 (does relaxing the guard help?) ===")
ranked2 = t.analyze(tps, seconds=6.0, min_depth=1)
if not ranked2:
    print("  still nothing")
else:
    for r in ranked2:
        print(f"  {r['rank']}. {r['move']:8} cp={r['cp']}  depth={r['depth']}")

t.close()
