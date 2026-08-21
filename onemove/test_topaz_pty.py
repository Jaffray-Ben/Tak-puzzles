"""Test Topaz TEI under a PTY (pseudo-terminal) instead of a pipe.
Hypothesis: Topaz full-buffers on pipes but line-buffers on a TTY, which is why
it works via websocketd (PTY) but not our pipe. This is the likely fix."""
import os, pty, sys, time, select

topaz_path = sys.argv[1]
tps = sys.argv[2] if len(sys.argv) > 2 else "2,x,2,x3/x2,2,2,x2/x2,1,2,2,x/1,12,x4/x2,1,1,1,1/x5,1 1 9"

# Spawn topaz connected to a PTY
pid, fd = pty.fork()
if pid == 0:
    # child: exec topaz
    os.execv(topaz_path, [topaz_path])
    os._exit(1)

def write(cmd):
    os.write(fd, (cmd + "\n").encode())

def read_available(timeout=0.3):
    out = []
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], max(0, end - time.time()))
        if r:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if data:
                out.append(data.decode(errors="replace"))
    return "".join(out)

time.sleep(0.3)
write("tei")
time.sleep(0.3)
write("setoption name HalfKomi value 4")
write("setoption name MultiPV value 5")
write("isready")
time.sleep(0.8)
_ = read_available(0.5)  # clear startup

write(f"position tps {tps}")
write("go nodes 100000")
print("--- reading after go nodes 100000 (PTY mode) ---")
out = read_available(5.0)
print(out if out.strip() else "(still nothing)")

write("quit")
try: os.close(fd)
except Exception: pass
