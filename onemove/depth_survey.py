"""
How often does Topaz fail to reach a usable depth in its time budget?

If Topaz frequently stalls shallow, it's contributing far less than assumed and
most positions silently become TakZero-only. This surveys real positions and
reports the distribution of the deepest depth Topaz reaches at 3s and 6s.
"""
import os, sys, time, sqlite3, random
from collections import Counter
from topaz_ws import TopazWS, INFO_MULTIPV_RE
from takboard import replay_with_played_move

url = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:7731"
db = sys.argv[2] if len(sys.argv) > 2 else "games_anon.db"
N = int(sys.argv[3]) if len(sys.argv) > 3 else 60

# sample random midgame positions
con = sqlite3.connect(db)
rows = con.execute(
    "SELECT komi, notation FROM games WHERE size=6 AND komi=4 AND notation!='' "
    "AND length(notation)>10 AND (capstones=1 OR capstones=-1) "
    "AND (result='R-0' OR result='0-R') ORDER BY id DESC LIMIT 300").fetchall()
random.seed(1); random.shuffle(rows)

positions = []
for komi, notation in rows:
    try:
        ps = list(replay_with_played_move(notation, size=6, komi=komi or 0))
    except Exception:
        continue
    mid = [ (t) for (ply,tm,t,pr) in ps if 8 <= ply//2+1 <= 30 ]
    if mid:
        positions.append(random.choice(mid))
    if len(positions) >= N:
        break

def deepest_depth(t, tps, seconds):
    t._drain(); t._send(f"position tps {tps}"); t._send("go infinite")
    blocks = {}
    end = time.time() + seconds
    while time.time() < end:
        try: line = t.q.get(timeout=0.05)
        except Exception: continue
        m = INFO_MULTIPV_RE.search(line)
        if m:
            d, r, cp, pv = m.groups()
            blocks.setdefault(int(d), set()).add(int(r))
    t._send("stop")
    te = time.time() + 1.5
    while time.time() < te:
        try: line = t.q.get(timeout=0.05)
        except Exception: continue
        if line.startswith("bestmove"): break
    # deepest depth with all 5 ranks
    full = [d for d, ranks in blocks.items() if len(ranks) >= 2]
    return max(full) if full else 0

t = TopazWS(url, multipv=5, threads=4, halfkomi=4)
d3, d6 = [], []
for i, tps in enumerate(positions):
    d3.append(deepest_depth(t, tps, 3.0))
    d6.append(deepest_depth(t, tps, 6.0))
    if (i+1) % 15 == 0:
        print(f"  {i+1}/{len(positions)}...", flush=True)
t.close()

def report(label, ds, min_depth=4):
    ds = sorted(ds)
    n = len(ds)
    below = sum(1 for x in ds if x < min_depth)
    print(f"\n=== {label} ===")
    print(f"  median depth: {ds[n//2]}   min: {ds[0]}   max: {ds[-1]}")
    print(f"  below min_depth {min_depth}: {below}/{n} ({100*below/n:.0f}%)  "
          f"-> these DEFER (Topaz no opinion)")
    print("  depth histogram:", dict(sorted(Counter(ds).items())))

report("Topaz @ 3s (first pass)", d3)
report("Topaz @ 6s (resolver)", d6)
