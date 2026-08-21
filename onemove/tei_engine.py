"""
Wrapper for driving the TakZero `tei` engine over stdin/stdout from inside WSL.
Keeps one engine process alive and feeds it positions, parsing MultiPV output.
"""

import subprocess
import threading
import queue
import re
import time


INFO_MULTIPV_RE = re.compile(
    r'info\b.*?\bnodes\s+(\d+).*?\bwdl\s+(\d+)\s+(\d+)\s+(\d+).*?\bscore\s+cp\s+(-?\d+).*?\bmultipv\s+(\d+)\s+pv\s+(.+)'
)


class TeiEngine:
    def __init__(self, tei_path, model_path, multipv=10, env=None):
        self.tei_path = tei_path
        self.model_path = model_path
        self.env = env
        self.proc = subprocess.Popen(
            [tei_path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1, env=env,
        )
        self.out_q = queue.Queue()
        self.reader = threading.Thread(target=self._reader, daemon=True)
        self.reader.start()

        self._send("tei")
        self._wait_for("teiok", timeout=30)
        self._send(f"setoption name model value {model_path}")
        self._send(f"setoption name MultiPV value {multipv}")
        self._send("isready")
        self._wait_for("readyok", timeout=120)
        self.multipv = multipv

    def _reader(self):
        for line in self.proc.stdout:
            self.out_q.put(line.rstrip("\n"))

    def alive(self):
        return self.proc.poll() is None

    def _send(self, cmd):
        if not self.alive():
            raise BrokenPipeError("engine process is not running")
        try:
            self.proc.stdin.write(cmd + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            raise BrokenPipeError(f"engine write failed: {e}")

    def restart(self):
        """Relaunch the engine after a crash and re-init options."""
        try:
            if self.proc.poll() is None:
                self.proc.kill()
        except Exception:
            pass
        self.proc = subprocess.Popen(
            [self.tei_path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1, env=self.env,
        )
        self.out_q = queue.Queue()
        self.reader = threading.Thread(target=self._reader, daemon=True)
        self.reader.start()
        self._send("tei")
        self._wait_for("teiok", timeout=30)
        self._send(f"setoption name model value {self.model_path}")
        self._send(f"setoption name MultiPV value {self.multipv}")
        self._send("isready")
        self._wait_for("readyok", timeout=120)

    def _wait_for(self, token, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            try:
                line = self.out_q.get(timeout=end - time.time())
            except queue.Empty:
                break
            if token in line:
                return True
        raise TimeoutError(f"Did not see '{token}' within {timeout}s")

    def _sync(self, timeout=30):
        """Send `isready` and block until `readyok`, clearing the pipe so the
        next analyze starts from a clean, synchronized state."""
        self._send("isready")
        end = time.time() + timeout
        while time.time() < end:
            try:
                line = self.out_q.get(timeout=end - time.time())
            except queue.Empty:
                break
            if "readyok" in line:
                return True
        raise BrokenPipeError("engine did not respond to isready (likely died)")

    def analyze(self, tps, nodes=2000, timeout=60):
        """Analyze a position (TPS) and return a list of dicts, one per multipv:
           [{rank, win_permille, draw, loss, cp, move, pv}], best first."""
        if tps.strip() == "startpos":
            self._send("position startpos")
        else:
            self._send(f"position tps {tps}")
        self._send(f"go nodes {nodes}")

        results = {}
        got_bestmove = False
        end = time.time() + timeout
        while time.time() < end:
            try:
                line = self.out_q.get(timeout=end - time.time())
            except queue.Empty:
                break
            if line.startswith("bestmove"):
                got_bestmove = True
                break
            m = INFO_MULTIPV_RE.search(line)
            if m:
                node_ct, w, d, l, cp, rank, pv = m.groups()
                pv_moves = pv.strip().split()
                results[int(rank)] = {
                    "rank": int(rank),
                    "nodes": int(node_ct),
                    "win_permille": int(w),
                    "draw": int(d),
                    "loss": int(l),
                    "cp": int(cp),
                    "move": pv_moves[0] if pv_moves else None,
                    "pv": pv_moves,
                }
        if not got_bestmove:
            # engine never finished — check whether it actually died
            if not self.alive():
                raise BrokenPipeError("engine exited during analyze")
            # else it just timed out; resync before next position
            try:
                self._sync(timeout=10)
            except BrokenPipeError:
                raise
        # Re-sync so the next analyze is clean (prevents output bleed/desync)
        self._sync(timeout=15)
        return [results[k] for k in sorted(results)]

    def close(self):
        try:
            self._send("quit")
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
