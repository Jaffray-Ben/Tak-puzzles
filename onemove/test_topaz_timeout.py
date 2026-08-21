import time, sys
from topaz_engine import TopazEngine

topaz_path = sys.argv[1]
topaz = TopazEngine(topaz_path)

simple = "2,x,2,x3/x2,2,2,x2/x2,1,2,2,x/1,12,x4/x2,1,1,1,1/x5,1 1 9"
complex_tps = "2,2,2222221C,x3/2,2,2S,12121S,x,2/2,2,1,1,1,1/x,1S,111112C,1,1,x/1,12112S,x4/x,2,x3,1 1 31"

for label, tps in [("simple", simple), ("complex", complex_tps)]:
    t0 = time.time()
    r = topaz.analyze(tps, timeout=2.0)
    dt = time.time() - t0
    if r:
        print(f"{label}: {dt:.2f}s -> best={r['best_move']} cp={r['cp']} depth={r['depth']}")
    else:
        print(f"{label}: {dt:.2f}s -> None (FAILED to parse)")
