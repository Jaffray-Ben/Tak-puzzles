"""Robust websocketd test: blocking reader thread, prints EVERY line as it
arrives, longer window. Distinguishes 'no output' from 'reader dropped it'."""
import sys, time, threading, queue
from websocket import create_connection

url = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:7731"
tps = ("1,x2,1,x,2212/1,112S,1,1,2,x/2,x,12,12221C,22C,x/"
       "x,111,1,21S,221,x/x4,2,x/x,1,x2,2,2 1 30")

print(f"Connecting to {url} ...")
ws = create_connection(url, timeout=20)
ws.settimeout(None)          # BLOCKING reads
print("Connected.\n")

q = queue.Queue()
stop_flag = threading.Event()
def reader():
    while not stop_flag.is_set():
        try:
            msg = ws.recv()
            if msg:
                q.put(msg.strip())
        except Exception as e:
            q.put(f"[reader ended: {e}]")
            break
threading.Thread(target=reader, daemon=True).start()

def send(c):
    ws.send(c); print(f">>> {c}", flush=True)

def pump(sec):
    end = time.time() + sec
    n = 0
    while time.time() < end:
        try:
            line = q.get(timeout=0.1)
            print("   ", line, flush=True)
            n += 1
        except queue.Empty:
            pass
    return n

send("tei");                          pump(1.0)
send("setoption name HalfKomi value 4")
send("setoption name MultiPV value 3")
send("isready");                      pump(1.5)
send("teinewgame")                    # <-- many engines REQUIRE this
pump(0.5)
send(f"position tps {tps}");          pump(0.5)
send("isready");                      pump(1.0)   # confirm position accepted
send("go infinite")
print("--- streaming 8s (go infinite) ---", flush=True)
got = pump(8.0)
send("stop")
got += pump(2.0)

if got == 0:
    print("\n--- go infinite gave nothing; trying 'go depth 6' ---", flush=True)
    send("go depth 6")
    got += pump(8.0)
print(f"\n*** lines after go: {got} ***")
stop_flag.set()
try: ws.close()
except Exception: pass
