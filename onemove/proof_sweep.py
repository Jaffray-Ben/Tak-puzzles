"""Proof sweep - find puzzles whose position is actually DECIDED (proof search
terminates) rather than the open position the mined heuristic eval claimed.

Why: the mined data records depth and cp but not time/nodes, and proof collapse
is a time/nodes signature - a decided position answers in <1s at a few hundred
knodes regardless of budget (it can reach d13 doing so), while an honest search
burns its whole budget. So neither a u-floor nor a depth-floor separates them.
This tool measures the missing variable directly: re-probe each puzzle position
briefly and watch for (a) a rank-1 sentinel score (|cp| >= FORCED_CP) or (b) the
search self-terminating before the budget. Either one means the position is
proven, and a puzzle whose best move is a proven loss is pointless.

Verdicts written to a SEPARATE db (tp_final stays untouched):
    loss  - best move proven losing            -> builder drops (default)
    early - search self-terminated, sign unclear -> builder drops (default)
    win   - a forced win exists for the mover  -> kept (find-the-win is content)
    open  - probe ran its full budget, still heuristic -> kept

Usage:
    python3 proof_sweep.py --db tp_final.db --topaz-url ws://172.27.96.1:7731 \
        --pool 4 --threads 2 --seconds 5
Resumable: already-swept rows are skipped. Re-run anytime.
Then: python3 make_puzzles_html_v2.py --db tp_final.db --sweep-db proof_sweep.db
"""
import sqlite3, argparse, time, threading
import queue
from topaz_ws import TopazWS, INFO_MULTIPV_RE, FORCED_CP

try:
    from eval_scale import topaz_to_u, CERTAIN_WIN_U
    def certain_win(bcp): return bcp is not None and topaz_to_u(bcp) > CERTAIN_WIN_U
except ImportError:
    def certain_win(bcp): return False

def probe(conn, tps, seconds):
    """One position: return (verdict, cp, secs).
    Watches RAW info lines (no completeness rules - a proof line can arrive as a
    lone rank-1 at a new depth) and the bestmove sentinel for early termination."""
    conn._drain()
    conn._send(f"position tps {tps}")
    conn._send("go infinite")
    t0 = time.time()
    end = t0 + seconds
    last_r1 = None
    verdict = None
    early = False
    while time.time() < end:
        try:
            line = conn.q.get(timeout=0.05)
        except queue.Empty:
            continue
        if line.startswith("bestmove"):
            early = True
            break
        m = INFO_MULTIPV_RE.search(line)
        if m:
            depth, rank, cp, pv = m.groups()
            if int(rank) == 1:
                last_r1 = int(cp)
                if abs(last_r1) >= FORCED_CP:
                    verdict = "loss" if last_r1 < 0 else "win"
                    break
    el = time.time() - t0
    if verdict is None and early:
        if last_r1 is not None and abs(last_r1) >= FORCED_CP:
            verdict = "loss" if last_r1 < 0 else "win"
        elif last_r1 is not None:
            verdict = "loss" if last_r1 < 0 else "win"   # self-terminated: decided
        else:
            verdict = "early"
    if verdict is None:
        verdict = "open"
    if not early:
        conn._send("stop")
        t_end = time.time() + 5.0
        while time.time() < t_end:
            try:
                line = conn.q.get(timeout=0.05)
            except queue.Empty:
                continue
            if line.startswith("bestmove"):
                break
    conn._drain()
    return verdict, last_r1, round(el, 2)

def select_rows(db, min_gap):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = [(s, g, p, t, b) for s, g, p, t, b in con.execute(
        "SELECT source, game_id, ply, tps, best_cp FROM evals "
        "WHERE valid=1 AND gap_u IS NOT NULL AND gap_u >= ? "
        "AND best_move IS NOT NULL", (min_gap,))
        if not certain_win(b)]
    con.close()
    return rows

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tp_final.db")
    ap.add_argument("--out", default="proof_sweep.db")
    ap.add_argument("--topaz-url", default="ws://127.0.0.1:7731")
    ap.add_argument("--pool", type=int, default=4)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--hash", type=int, default=64)
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--min-gap", type=int, default=20)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()

    out = sqlite3.connect(a.out)
    out.execute("""CREATE TABLE IF NOT EXISTS proof_sweep (
        source TEXT, game_id INTEGER, ply INTEGER,
        verdict TEXT, cp INTEGER, secs REAL,
        PRIMARY KEY (source, game_id, ply))""")
    out.commit()
    done = {tuple(r) for r in out.execute(
        "SELECT source, game_id, ply FROM proof_sweep")}
    out.close()
    rows = [r for r in select_rows(a.db, a.min_gap)
            if (r[0], r[1], r[2]) not in done]
    if a.limit: rows = rows[:a.limit]
    print(f"{len(rows)} positions to sweep ({len(done)} already done) "
          f"@ {a.seconds}s x {a.pool} connections", flush=True)
    if not rows: return

    # SINGLE-WRITER ARCHITECTURE: SQLite serializes writes at the file level,
    # so N threads each holding their own connection can collide and raise
    # "database is locked" the instant two of them try to write in the same
    # moment - which happens often here, since a proof-collapsed position can
    # resolve in milliseconds and several probers can finish together. Rather
    # than tune timeouts around that, only ONE thread ever touches the db:
    # workers do the slow Topaz work and hand results to a queue; the writer
    # (this thread) is the sole owner of the sqlite connection.
    work_q = queue.Queue()
    for i in range(len(rows)):
        work_q.put(i)
    results_q = queue.Queue()
    stop_workers = threading.Event()

    def worker():
        conn = TopazWS(a.topaz_url, multipv=3, threads=a.threads,
                       hash_mb=a.hash, halfkomi=4, size=6)
        while not stop_workers.is_set():
            try:
                i = work_q.get_nowait()
            except queue.Empty:
                break
            src, gid, ply, tps, bcp = rows[i]
            try:
                verdict, cp, secs = probe(conn, tps, a.seconds)
            except Exception:
                try: conn.restart()
                except Exception: pass
                work_q.put(i)   # retry this position on another/next pass
                continue
            results_q.put((src, gid, ply, verdict, cp, secs))
        try: conn.close()
        except Exception: pass

    threads = [threading.Thread(target=worker) for _ in range(a.pool)]
    for t in threads: t.start()

    my_out = sqlite3.connect(a.out)
    counts = {"loss": 0, "win": 0, "early": 0, "open": 0}
    n = 0
    t_start = time.time()
    try:
        while any(t.is_alive() for t in threads) or not results_q.empty():
            try:
                src, gid, ply, verdict, cp, secs = results_q.get(timeout=0.5)
            except queue.Empty:
                continue
            my_out.execute("INSERT OR REPLACE INTO proof_sweep VALUES (?,?,?,?,?,?)",
                            (src, gid, ply, verdict, cp, secs))
            counts[verdict] += 1
            n += 1
            if n % 10 == 0:
                my_out.commit()
            if n % 25 == 0:
                el = time.time() - t_start
                rate = n / el if el else 0
                left = (len(rows) - n) / rate / 3600 if rate else float("inf")
                print(f"  [{n}/{len(rows)}] {counts} | {rate*60:.1f}/min | "
                      f"~{left:.1f} h left", flush=True)
    except KeyboardInterrupt:
        stop_workers.set()
        raise
    finally:
        my_out.commit()
        my_out.close()
    for t in threads: t.join()
    print(f"done: {counts} -> {a.out}")
    print("build with: python3 make_puzzles_html_v2.py --db", a.db,
          "--sweep-db", a.out)

if __name__ == "__main__":
    main()
