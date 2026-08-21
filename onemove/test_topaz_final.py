"""Final TEI attempt. Addresses all remaining hypotheses:
 - keep stdin OPEN the whole time (never EOF, quit only at the very end)
 - use setoption MaxNodes (the code path init.max_nodes definitely exists)
 - use 'go infinite' and read for a generous window
 - print output the instant it arrives (line-buffered reader thread)
"""
import subprocess, sys, time, threading, queue

topaz_path = sys.argv[1]
tps = sys.argv[2] if len(sys.argv) > 2 else "2,x,2,x3/x2,2,2,x2/x2,1,2,2,x/1,12,x4/x2,1,1,1,1/x5,1 1 9"

proc = subprocess.Popen(
    [topaz_path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT, text=True, bufsize=1
)
q = queue.Queue()
def reader():
    try:
        for line in iter(proc.stdout.readline, ''):
            q.put(line.rstrip("\n"))
    except Exception as e:
        q.put(f"[reader error: {e}]")
threading.Thread(target=reader, daemon=True).start()

def send(cmd):
    proc.stdin.write(cmd + "\n"); proc.stdin.flush()
    print(f">>> {cmd}")

def show(window):
    end = time.time() + window
    while time.time() < end:
        try:
            print("   ", q.get(timeout=0.1))
        except queue.Empty:
            pass

send("tei"); show(0.5)
# Use MaxNodes via setoption (definitely a real code path) AND MultiPV
send("setoption name HalfKomi value 4")
send("setoption name MaxNodes value 200000")
send("setoption name MultiPV value 5")
send("isready"); show(1.0)

send(f"position tps {tps}")
send("go infinite")
print("--- reading for 10s (stdin stays OPEN) ---")
show(10.0)
send("stop"); show(1.0)
send("quit")
proc.terminate()
