"""
Topaz driver over websocketd — the ONLY transport where Topaz streams search
output (confirmed: it needs `teinewgame <size>`, which was the missing piece;
bare `teinewgame` crashes it).

Start the server on Windows first:
    cd C:\\websocketd
    .\\websocketd --port=7731 --address=0.0.0.0 C:\\topaz-tak-main\\target\\release\\topaz.exe

Protocol (mirrors what PTN Ninja does):
    tei
    setoption name MaxNodes value -1
    setoption name Threads value N
    setoption name Hash value 256
    setoption name MultiPV value K
    setoption name HalfKomi value 4        (komi 2)
    isready            -> readyok
    teinewgame 6       <-- REQUIRED, with the board size
    position tps <TPS>
    go infinite        -> streams `info depth D multipv R score cp X ... pv MOVE ...`
    stop               -> bestmove

We run `go infinite`, collect multipv lines for a time budget, then `stop`, and
return the DEEPEST COMPLETE multipv block (all ranks at the same max depth).
This gives Topaz's own ranked moves with its own scores -- the direct analogue of
TakZero's MultiPV, so each engine can independently judge "one clearly best move".
"""

import time, re, threading, queue
from websocket import create_connection, WebSocketConnectionClosedException

INFO_MULTIPV_RE = re.compile(
    r'info\s+depth\s+(\d+)\s+multipv\s+(\d+)\s+score\s+cp\s+(-?\d+).*?\bpv\s+(.+)'
)

# Topaz reports a forced win/loss with a very large |cp| (~9993).
FORCED_CP = 5000


class TopazWS:
    def __init__(self, url="ws://localhost:7731", multipv=5, threads=5,
                 hash_mb=256, halfkomi=4, size=6):
        self.url = url
        self.multipv = multipv
        self.threads = threads
        self.hash_mb = hash_mb
        self.halfkomi = halfkomi
        self.size = size
        self.ws = None
        self.q = None
        self._stop = None
        self.connect()

    # -- connection -------------------------------------------------------
    def connect(self):
        self.close()
        self.ws = create_connection(self.url, timeout=20)
        self.ws.settimeout(None)  # blocking reads in the reader thread
        self.q = queue.Queue()
        self._stop = threading.Event()

        def reader():
            while not self._stop.is_set():
                try:
                    msg = self.ws.recv()
                    if msg:
                        for line in msg.splitlines():
                            self.q.put(line.strip())
                except Exception:
                    break
        threading.Thread(target=reader, daemon=True).start()

        self._send("tei")
        self._wait_for("teiok", 5.0)
        self._send(f"setoption name MaxNodes value -1")
        self._send(f"setoption name Threads value {self.threads}")
        self._send(f"setoption name Hash value {self.hash_mb}")
        self._send(f"setoption name MultiPV value {self.multipv}")
        self._send(f"setoption name HalfKomi value {self.halfkomi}")
        self._send("isready")
        self._wait_for("readyok", 5.0)
        self._send(f"teinewgame {self.size}")   # REQUIRED (size arg!)
        time.sleep(0.1)

    def close(self):
        if self._stop:
            self._stop.set()
        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass
        self.ws = None

    def restart(self):
        self.connect()

    # -- low-level --------------------------------------------------------
    def _send(self, cmd):
        try:
            self.ws.send(cmd)
        except (WebSocketConnectionClosedException, AttributeError, OSError):
            raise BrokenPipeError("Topaz websocket closed")

    def _drain(self):
        while not self.q.empty():
            self.q.get()

    def _wait_for(self, token, timeout):
        end = time.time() + timeout
        while time.time() < end:
            try:
                line = self.q.get(timeout=0.1)
                if token in line:
                    return True
            except queue.Empty:
                pass
        return False

    # -- analysis ---------------------------------------------------------
    def analyze(self, tps, seconds=2.0, min_depth=4):
        """Search `tps` for `seconds`, then stop. Returns a list of ranked moves
        from the DEEPEST complete multipv block:
            [{rank, cp, move, pv, depth}, ...]  (rank 1 = best)
        or [] on failure."""
        self._drain()
        self._send(f"position tps {tps}")
        self._send("go infinite")

        # blocks[depth][rank] = entry
        blocks = {}
        end = time.time() + seconds
        while time.time() < end:
            try:
                line = self.q.get(timeout=0.05)
            except queue.Empty:
                continue
            m = INFO_MULTIPV_RE.search(line)
            if m:
                depth, rank, cp, pv = m.groups()
                depth, rank = int(depth), int(rank)
                moves = pv.strip().split()
                if not moves:
                    continue
                blocks.setdefault(depth, {})[rank] = {
                    "rank": rank,
                    "cp": int(cp),
                    "move": moves[0],
                    "pv": moves,
                    "depth": depth,
                }
        self._send("stop")
        # Wait for `bestmove` -- that is the ONLY signal the search has really
        # ended. Without this, the engine is still emitting when the next
        # analyze() sends position+go, and stale lines corrupt the next result.
        t_end = time.time() + 5.0
        while time.time() < t_end:
            try:
                line = self.q.get(timeout=0.05)
            except queue.Empty:
                continue
            if line.startswith("bestmove"):
                break
            m = INFO_MULTIPV_RE.search(line)
            if m:
                depth, rank, cp, pv = m.groups()
                depth, rank = int(depth), int(rank)
                moves = pv.strip().split()
                if moves:
                    blocks.setdefault(depth, {})[rank] = {
                        "rank": rank, "cp": int(cp), "move": moves[0],
                        "pv": moves, "depth": depth,
                    }
        self._drain()   # clear anything trailing before the next search

        if not blocks:
            return []

        # A depth's multipv block is only COMPLETE once the search has moved on to
        # a deeper depth (while a depth is in progress, some ranks are refreshed
        # and others are stale from the previous iteration -- which produces
        # nonsense like rank2 scoring better than rank1).
        # So: only trust depth D if we have also seen some depth > D.
        max_depth = max(blocks)
        finished_depths = [d for d in blocks if d < max_depth]

        def usable(d):
            b = blocks[d]
            ranks = sorted(b)
            if len(ranks) < 2:
                return False                      # need a second-best for a gap
            if ranks != list(range(1, len(ranks) + 1)):
                return False                      # a rank is missing
            cps = [b[r]["cp"] for r in ranks]
            return all(cps[i] >= cps[i + 1] for i in range(len(cps) - 1))

        for d in sorted(finished_depths, reverse=True):
            if d >= min_depth and usable(d):
                return [blocks[d][r] for r in sorted(blocks[d])]

        # Also accept the DEEPEST depth itself if it's complete and deep enough --
        # on forcing positions Topaz may finish one deep iteration and stop without
        # ever starting a deeper one (so it never becomes a "finished" depth).
        if max_depth >= min_depth and usable(max_depth):
            return [blocks[max_depth][r] for r in sorted(blocks[max_depth])]

        # Otherwise Topaz could not reach a trustworthy depth in the time budget
        # (e.g. it stalls at depth 1 on tactically explosive positions). Return
        # NOTHING -- a shallow ranking is not a real opinion, and judging on it
        # produces false gaps. The caller treats [] as "Topaz has no opinion".
        return []


if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:7731"
    tps = ("1,x2,1,x,2212/1,112S,1,1,2,x/2,x,12,12221C,22C,x/"
           "x,111,1,21S,221,x/x4,2,x/x,1,x2,2,2 1 30")
    t = TopazWS(url, multipv=5)
    # Check DEPTH and BEST-MOVE STABILITY across budgets. If the best move flips
    # between budgets, the search is too shallow to trust.
    for secs in (2.0, 3.0, 4.0, 6.0):
        t0 = time.time()
        res = t.analyze(tps, seconds=secs)
        el = time.time() - t0
        if not res:
            print(f"{secs}s -> NO RESULT"); continue
        gap = res[0]["cp"] - res[1]["cp"] if len(res) >= 2 else None
        ordered = all(res[i]["cp"] >= res[i+1]["cp"] for i in range(len(res)-1))
        print(f"{secs}s -> depth {res[0]['depth']:2}  best={res[0]['move']:10} "
              f"cp={res[0]['cp']:>5}  gap={gap:>5}  ordered={ordered}  ({el:.1f}s)")
        for r in res:
            print(f"      {r['rank']}. {r['move']:10} cp={r['cp']}")
    t.close()


class TopazPool:
    """A pool of independent TopazWS connections.

    websocketd spawns a SEPARATE Topaz process per connection, so these share no
    state -- no locking needed, no cross-contamination. Each connection analyzes
    a different position concurrently.

    analyze_many(tps_list, seconds) -> list of ranked-move lists (same order).
    """

    def __init__(self, url, size=4, multipv=5, threads=2, hash_mb=512,
                 halfkomi=4, board_size=6, recycle_every=200):
        self.url = url
        self.recycle_every = recycle_every   # restart a conn after N analyses
        self.counts = [0] * size             # analyses done per connection
        self.conns = []
        for _ in range(size):
            self.conns.append(TopazWS(url, multipv=multipv, threads=threads,
                                      hash_mb=hash_mb, halfkomi=halfkomi,
                                      size=board_size))

    def analyze_many(self, tps_list, seconds=3.0):
        """Analyze up to len(self.conns) positions CONCURRENTLY."""
        from concurrent.futures import ThreadPoolExecutor
        n = len(tps_list)
        if n == 0:
            return []
        results = [[] for _ in range(n)]

        def run(i):
            ci = i % len(self.conns)
            conn = self.conns[ci]
            # Topaz balloons to several GB during search and does not fully release
            # it between positions. Periodically recycle the connection: websocketd
            # spawns a fresh process, and the old one's memory is reclaimed.
            if self.recycle_every and self.counts[ci] >= self.recycle_every:
                try:
                    conn.restart()
                    self.counts[ci] = 0
                except Exception:
                    pass
            try:
                r = conn.analyze(tps_list[i], seconds=seconds)
                self.counts[ci] += 1
                return i, r
            except Exception:
                try:
                    conn.restart()
                    self.counts[ci] = 0
                except Exception:
                    pass
                return i, []

        with ThreadPoolExecutor(max_workers=min(n, len(self.conns))) as ex:
            for i, res in ex.map(run, range(n)):
                results[i] = res
        return results

    def close(self):
        for c in self.conns:
            try:
                c.close()
            except Exception:
                pass
