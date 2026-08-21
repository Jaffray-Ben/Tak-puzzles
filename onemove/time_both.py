import subprocess, time, sys, os
from tei_engine import TeiEngine
from topaz_engine import TopazEngine

tei, model, topaz_path = sys.argv[1], sys.argv[2], sys.argv[3]

# A complex midgame position with tall stacks (from earlier in this project)
complex_tps = "2,2,2222221C,x3/2,2,2S,12121S,x,2/2,2,1,1,1,1/x,1S,111112C,1,1,x/1,12112S,x4/x,2,x3,1 1 31"
simple_tps = "2,x,2,x3/x2,2,2,x2/x2,1,2,2,x/1,12,x4/x2,1,1,1,1/x5,1 1 9"

topaz = TopazEngine(topaz_path)
for label, tps in [("simple", simple_tps), ("complex", complex_tps)]:
    t0 = time.time()
    r = topaz.analyze(tps, timeout=120)
    print(f"Topaz {label}: {time.time()-t0:.2f}s -> best={r['best_move'] if r else None}")

print()
eng = TeiEngine(tei, model, multipv=10, env=os.environ.copy())
for label, tps in [("simple", simple_tps), ("complex", complex_tps)]:
    t0 = time.time()
    res = eng.analyze(tps, nodes=10000)
    print(f"TakZero {label}: {time.time()-t0:.2f}s ({len(res)} moves)")
eng.close()
