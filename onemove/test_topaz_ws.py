"""Test driving Topaz through websocketd (the ONE configuration known to work,
since PTN Ninja uses it and gets full MultiPV output).

Start websocketd first (on Windows):
  cd C:\\websocketd
  .\\websocketd --port=7731 C:\\topaz-tak-main\\target\\release\\topaz.exe

Then run this from WSL:
  python3 test_topaz_ws.py [ws://localhost:7731]
"""
import sys, time, json

try:
    from websocket import create_connection  # websocket-client
except ImportError:
    print("Need: pip install websocket-client")
    sys.exit(1)

url = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:7731"
tps = ("1,x2,1,x,2212/1,112S,1,1,2,x/2,x,12,12221C,22C,x/"
       "x,111,1,21S,221,x/x4,2,x/x,1,x2,2,2 1 30")

print(f"Connecting to {url} ...")
ws = create_connection(url, timeout=15)
print("Connected.")

def send(cmd):
    ws.send(cmd)
    print(f">>> {cmd}")

def read_for(seconds):
    lines = []
    end = time.time() + seconds
    ws.settimeout(0.3)
    while time.time() < end:
        try:
            line = ws.recv()
            if line:
                lines.append(line.strip())
        except Exception:
            pass
    return lines

send("tei")
for l in read_for(1.0): print("   ", l)

send("setoption name HalfKomi value 4")
send("setoption name MultiPV value 3")
send("isready")
for l in read_for(1.0): print("   ", l)

send(f"position tps {tps}")
send("go infinite")
print("--- streaming for 3s, then stop ---")
lines = read_for(3.0)
send("stop")
lines += read_for(1.0)

for l in lines[-15:]:
    print("   ", l)

multipv = [l for l in lines if "multipv" in l]
print(f"\n*** multipv lines seen: {len(multipv)} ***")
if multipv:
    print("SUCCESS: Topaz MultiPV works over websocketd!")
ws.close()
