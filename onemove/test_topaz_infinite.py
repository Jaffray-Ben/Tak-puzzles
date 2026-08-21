"""Test Topaz TEI with the 'go infinite' + 'stop' pattern (how PTN Ninja likely
drives it). Reads streaming multipv info lines, stops after a time budget."""
import subprocess, sys, time, threading, queue

topaz_path = sys.argv[1]
tps = sys.argv[2] if len(sys.argv) > 2 else "2,x,2,x3/x2,2,2,x2/x2,1,2,2,x/1,12,x4/x2,1,1,1,1/x5,1 1 9"
budget = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0

proc = subprocess.Popen(
    [topaz_path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL, text=True, bufsize=1
)
q = queue.Queue()
def reader():
    for line in proc.stdout:
        q.put(line.rstrip("\n"))
threading.Thread(target=reader, daemon=True).start()

def send(cmd):
    proc.stdin.write(cmd + "\n"); proc.stdin.flush()

send("tei"); time.sleep(0.3)
send("setoption name HalfKomi value 4")
send("setoption name MultiPV value 5")
send("isready"); time.sleep(0.8)
# clear startup output
while not q.empty(): q.get()

send(f"position tps {tps}")
send("go infinite")
print(f"--- go infinite, reading for {budget}s then stop ---")
lines = []
end = time.time() + budget
while time.time() < end:
    try:
        line = q.get(timeout=0.2)
        lines.append(line)
    except queue.Empty:
        pass
send("stop")
time.sleep(0.5)
while not q.empty():
    lines.append(q.get())

# Print the last multipv block we saw
print(f"Captured {len(lines)} lines. Last several:")
for l in lines[-12:]:
    print(" ", l)
send("quit"); proc.terminate()
