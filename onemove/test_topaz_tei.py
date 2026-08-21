"""Test driving Topaz in TEI mode with MultiPV + node-limited go, reading output
as it streams (not waiting for process end). Determines if we get ranked moves."""
import subprocess, sys, time, threading, queue

topaz_path = sys.argv[1]
tps = sys.argv[2] if len(sys.argv) > 2 else "2,x,2,x3/x2,2,2,x2/x2,1,2,2,x/1,12,x4/x2,1,1,1,1/x5,1 1 9"

proc = subprocess.Popen(
    [topaz_path],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    text=True, bufsize=1
)

q = queue.Queue()
def reader():
    for line in proc.stdout:
        q.put(line.rstrip("\n"))
threading.Thread(target=reader, daemon=True).start()

def send(cmd):
    proc.stdin.write(cmd + "\n")
    proc.stdin.flush()

def drain(wait=0.5):
    time.sleep(wait)
    lines = []
    while not q.empty():
        lines.append(q.get())
    return lines

send("tei")
time.sleep(0.3)
print("--- after tei ---")
for l in drain(): print(l)

send("setoption name HalfKomi value 4")
send("setoption name MultiPV value 5")
send("isready")
print("--- after isready ---")
for l in drain(1.0): print(l)

send(f"position tps {tps}")
send("go nodes 100000")
print("--- after go nodes 100000 (waiting up to 8s) ---")
end = time.time() + 8
got_bestmove = False
while time.time() < end:
    try:
        line = q.get(timeout=0.3)
        print(line)
        if line.startswith("bestmove"):
            got_bestmove = True
            break
    except queue.Empty:
        pass
print(f"--- got_bestmove={got_bestmove} ---")
send("quit")
proc.terminate()
