import os, time, sys
from tei_engine import TeiEngine

tei = sys.argv[1]
model = sys.argv[2]
tps = "2,x,2,x3/x2,2,2,x2/x2,1,2,2,x/1,12,x4/x2,1,1,1,1/x5,1 1 9"

print("Starting engine...")
t0 = time.time()
eng = TeiEngine(tei, model, multipv=10, env=os.environ.copy())
print(f"Engine startup: {time.time()-t0:.1f}s")

for i in range(3):
    t0 = time.time()
    res = eng.analyze(tps, nodes=10000)
    dt = time.time() - t0
    print(f"analyze #{i+1} at 10k nodes: {dt:.2f}s  ({len(res)} moves)")

eng.close()
