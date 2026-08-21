"""
Agreement miner: finds only-move puzzles using BOTH TakZero and Topaz, and
categorizes each by whether the engines agree there's exactly one good move.

Per position (side to move), after the opening skip and terminal skip:
  1. TakZero (~10k nodes): ranked moves w/ win% + node counts.
     "TakZero flags" = top move beats 2nd by --gap AND 2nd move has >= --min-second-nodes
     visits (real gap, not an unexplored-move artifact). Records best + top-3 alts.
  2. Topaz (fixed analyze): best move + cp score for the position.
  3. Topaz gap check: play TakZero's top-3 ALT moves via the PTN applier, run Topaz
     on each resulting position, negate (opponent's perspective). Topaz "sees one
     best move" if its best-move score beats every alt by >= --topaz-margin cp.

Categories:
  agreed       = TakZero flags AND Topaz's best move == TakZero's best move
                 AND Topaz gap is sharp (>= margin over all alts).
                 -> stored with TOPAZ cp as the reference eval.
  takzero-only = TakZero flags, but Topaz disagrees (different best move, or no sharp Topaz gap).
  topaz-only   = Topaz has a clearly-best move (sharp Topaz gap) that TakZero did NOT flag.
  deferred     = genuine conflicts worth a deeper look; stored as [game_id, ply].

Deferred positions are re-checked by --resolve-deferred, which runs BOTH engines
at high depth and promotes to 'agreed' only if they then agree.

Run inside WSL with the TakZero env vars set (LD_PRELOAD etc.).
"""

import sqlite3, argparse, os, time, sys
from concurrent.futures import ThreadPoolExecutor
from takboard import replay_with_played_move
from playtak_to_ptn import playtak_to_ptn
from ptn_apply import apply_ptn
from tei_engine import TeiEngine
from topaz_engine import TopazEngine


def init_db(path):
    con = sqlite3.connect(path)
    con.execute("""
        CREATE TABLE IF NOT EXISTS puzzles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tps TEXT NOT NULL, to_move TEXT NOT NULL,
            category TEXT NOT NULL,          -- agreed | takzero-only | topaz-only
            best_move TEXT, played_move TEXT,
            tz_best_win INTEGER, tz_second_win INTEGER, tz_gap INTEGER,
            topaz_cp INTEGER, topaz_margin INTEGER,
            source TEXT, game_id INTEGER,
            player_white TEXT, player_black TEXT,
            game_date INTEGER, game_result TEXT, move_number INTEGER
        )""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cat ON puzzles(category)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_src ON puzzles(source)")
    con.execute("""
        CREATE TABLE IF NOT EXISTS processed_games (
            source TEXT NOT NULL, game_id INTEGER NOT NULL,
            PRIMARY KEY (source, game_id))""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS deferred (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT, game_id INTEGER, ply INTEGER,
            tps TEXT, to_move TEXT, played_move TEXT, reason TEXT,
            player_white TEXT, player_black TEXT, game_date INTEGER,
            game_result TEXT, move_number INTEGER, resolved INTEGER DEFAULT 0,
            UNIQUE(source, game_id, ply))""")
    con.commit()
    return con


def result_clause(mode):
    if mode == 'road': return "AND (result='R-0' OR result='0-R')"
    if mode == 'flat': return "AND (result='F-0' OR result='0-F')"
    if mode == 'any-win': return "AND result != '1/2-1/2' AND result != ''"
    return ""


def select_games(con, args):
    clauses = ["size=6", "notation != ''", "length(notation) > 10"]
    params = []
    if args.komi is not None:
        clauses.append("komi=?"); params.append(args.komi)
    if not args.allow_multicap:
        clauses.append("(capstones=1 OR capstones=-1)")
    if args.rated_only:
        clauses.append("unrated=0")
    if args.player:
        clauses.append("(player_white=? OR player_black=?)"); params += [args.player, args.player]
    where = " AND ".join(clauses)
    order = "ASC" if args.oldest_first else "DESC"
    q = f"""SELECT id,komi,result,player_white,player_black,date,notation
            FROM games WHERE {where} {result_clause(args.result)} ORDER BY id {order}"""
    return con.execute(q, params)


def takzero_flags(res, args):
    """Given TakZero multipv results, decide if it flags an only-move.
    Returns (flagged, best_move, best_win, second_win, gap, alt_moves)."""
    if len(res) < 2:
        return (False, None, None, None, None, [])
    best, second = res[0], res[1]
    best_win, second_win = best["win_permille"], second["win_permille"]
    gap = best_win - second_win
    second_nodes = second.get("nodes", 0)
    flagged = (best_win <= args.best_max*10 and best_win >= args.best_min*10
               and second_win <= args.second_max*10
               and gap >= args.gap*10
               and second_nodes >= args.min_second_nodes)
    # top-3 alternatives (ranks 2,3,4) for the Topaz gap check
    alts = [r["move"] for r in res[1:5] if r.get("move")]  # ranks 2-5
    return (flagged, best["move"], best_win, second_win, gap, alts)


def topaz_base(topaz, tps, args):
    """Just Topaz's own best move + score for this position (no candidate checks).
    Safe to run CONCURRENTLY with TakZero since it doesn't need TakZero's output."""
    return topaz.analyze(tps, timeout=args.topaz_timeout)


def topaz_gap_from_base(topaz, tps, base, tz_candidates, args):
    """Given Topaz's already-computed base analysis, do the candidate-move gap
    check using TakZero's candidates. Returns (tb_move, tb_cp, sharp, margin).

    FORCED WINS ARE EXCLUDED: if Topaz already sees a forced win (|cp| >= the
    decisive cutoff), the position is a tinue -- that belongs in the tinue puzzle
    set, not here. We want Topaz to judge real POSITIONAL gaps.
    Alternative scores are also clamped so a forced-LOSS alternative can't inflate
    the margin (otherwise 'my move wins, all else loses' = margin ~20000)."""
    if not base:
        return (None, None, False, None)
    tb_move, tb_cp = base["best_move"], base["cp"]

    # Reject decisive (forced-win/loss) positions -- these are tinues, not
    # positional only-move puzzles.
    if abs(tb_cp) >= args.decisive_cp:
        return (tb_move, tb_cp, False, None)

    candidates = []
    seen = {tb_move}
    for mv in (tz_candidates or []):
        if mv and mv not in seen:
            candidates.append(mv); seen.add(mv)
    if not candidates:
        return (tb_move, tb_cp, False, None)

    jobs = []
    for mv in candidates:
        try:
            after = apply_ptn(tps, mv)
        except Exception:
            continue
        jobs.append((mv, after))
    if not jobs:
        return (tb_move, tb_cp, False, None)

    def run(job):
        mv, jtps = job
        return (mv, topaz.analyze(jtps, timeout=args.topaz_timeout))

    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        results = list(ex.map(run, jobs))

    clamp = args.decisive_cp
    other_scores = []
    for mv, r in results:
        if r:
            # Clamp to +/- decisive_cp so a forced-loss alternative can't inflate
            # the margin into the thousands.
            other_scores.append(max(-clamp, min(clamp, -r["cp"])))
    if not other_scores:
        return (tb_move, tb_cp, False, None)
    worst_alt_cp = max(other_scores)
    margin = tb_cp - worst_alt_cp
    sharp = margin >= args.topaz_margin
    return (tb_move, tb_cp, sharp, margin)


def topaz_gap_check(topaz, tps, tz_candidates, args):
    """Full Topaz judgment (base + candidate check) in one call. Used by the
    resolver. The miner uses topaz_base + topaz_gap_from_base for GPU/CPU overlap.
    Forced wins are excluded (they belong in the tinue set).
    Returns (topaz_best_move, topaz_cp, sharp, margin)."""
    base = topaz.analyze(tps, timeout=args.topaz_timeout)
    return topaz_gap_from_base(topaz, tps, base, tz_candidates, args)


def _unused_topaz_gap_check_body(topaz, tps, tz_candidates, args):
    base = topaz.analyze(tps, timeout=args.topaz_timeout)
    if not base:
        return (None, None, False, None)
    tb_move, tb_cp = base["best_move"], base["cp"]

    # Candidate set: Topaz's best + TakZero's top candidates (dedup, drop tb_move).
    candidates = []
    seen = {tb_move}
    for mv in (tz_candidates or []):
        if mv and mv not in seen:
            candidates.append(mv); seen.add(mv)

    if not candidates:
        # No alternatives to compare against -> can't establish a gap.
        return (tb_move, tb_cp, False, None)

    # Evaluate the position after each candidate move, concurrently.
    jobs = []
    for mv in candidates:
        try:
            after = apply_ptn(tps, mv)
        except Exception:
            continue
        jobs.append((mv, after))
    if not jobs:
        return (tb_move, tb_cp, False, None)

    def run(job):
        mv, jtps = job
        return (mv, topaz.analyze(jtps, timeout=args.topaz_timeout))

    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        results = list(ex.map(run, jobs))

    other_scores = []
    for mv, r in results:
        if r:
            other_scores.append(-r["cp"])  # negate: opponent's perspective after our move
    if not other_scores:
        return (tb_move, tb_cp, False, None)

    worst_alt_cp = max(other_scores)  # the best the mover could do with a DIFFERENT move
    margin = tb_cp - worst_alt_cp
    sharp = margin >= args.topaz_margin
    return (tb_move, tb_cp, sharp, margin)


def mine(args):
    engine = TeiEngine(args.tei, args.model, multipv=args.multipv, env=os.environ.copy())
    topaz = TopazEngine(args.topaz)
    src = sqlite3.connect(args.db)
    out = init_db(args.out)

    games = list(select_games(src, args))
    done = set(r[0] for r in out.execute(
        "SELECT game_id FROM processed_games WHERE source=?", (args.source,)))
    if done:
        games = [g for g in games if g[0] not in done]
        print(f"Resuming: {len(done)} games already done.")
    if args.limit:
        games = games[:args.limit]
    print(f"Selected {len(games)} games to mine this session.")
    if not games:
        engine.close(); return

    counts = {"agreed":0, "takzero-only":0, "topaz-only":0, "deferred":0}
    start = time.time()

    for gi, (gid, komi, result, pw, pb, gdate, notation) in enumerate(games):
        try:
            positions = list(replay_with_played_move(notation, size=6, komi=komi or 0))
        except Exception:
            out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (args.source, gid))
            continue
        n = len(positions)
        for idx, (ply, tomove, tps, played_raw) in enumerate(positions):
            move_number = ply // 2 + 1
            if args.skip_opening and move_number <= args.skip_opening:
                continue
            if idx >= n - 1:
                continue  # terminal

            # --- GPU/CPU OVERLAP: run TakZero (GPU) and Topaz base (CPU) at once ---
            # They don't depend on each other for the initial evaluation, so launch
            # both simultaneously on their separate hardware and wait for both.
            tz_holder = {}
            def run_takzero():
                try:
                    tz_holder["res"] = engine.analyze(tps, nodes=args.nodes)
                except BrokenPipeError:
                    tz_holder["res"] = None
                    tz_holder["broken"] = True

            with ThreadPoolExecutor(max_workers=2) as ex:
                tz_future = ex.submit(run_takzero)
                tp_future = ex.submit(topaz_base, topaz, tps, args)
                tz_future.result()
                tp_base = tp_future.result()

            if tz_holder.get("broken"):
                engine.restart(); continue
            res = tz_holder.get("res")
            if res is None:
                continue
            tz_flag, tz_best, tz_bw, tz_sw, tz_gap, tz_alts = takzero_flags(res, args)

            # --- Topaz candidate-move gap check (needs TakZero's alternatives) ---
            tp_best, tp_cp, tp_sharp, tp_margin = topaz_gap_from_base(
                topaz, tps, tp_base, tz_alts, args)

            played_ptn = playtak_to_ptn(played_raw)

            # FIRST PASS produces only two outcomes:
            #   agreed   = both engines confirm ONE good move AND it's the SAME move
            #   deferred = ANY disagreement (different move, or one flags & other doesn't,
            #              or same move but Topaz not sharp) -> deep re-analysis later
            tz_says_only = tz_flag
            tp_says_only = tp_sharp and (tp_best is not None)
            same_move = (tp_best == tz_best) and (tz_best is not None)

            agreed = tz_says_only and tp_says_only and same_move

            if agreed:
                ref_best = tz_best
                # Missed-move filter: skip if the player actually found it.
                if played_ptn is not None and ref_best is not None and played_ptn == ref_best:
                    continue
                out.execute(
                    """INSERT INTO puzzles
                       (tps,to_move,category,best_move,played_move,
                        tz_best_win,tz_second_win,tz_gap,topaz_cp,topaz_margin,
                        source,game_id,player_white,player_black,game_date,game_result,move_number)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (tps, tomove, "agreed", ref_best, played_ptn,
                     tz_bw, tz_sw, tz_gap, tp_cp, tp_margin,
                     args.source, gid, pw, pb, gdate, result, move_number))
                counts["agreed"] += 1
            elif tz_says_only or tp_says_only:
                # At least one engine sees an only-move, but they don't fully agree.
                # Defer for deep re-analysis. Store compactly as [game_id, ply] plus tps.
                # Record which engine(s) flagged, and the played move, to resolve later.
                reason = f"tz={int(tz_says_only)},tp={int(tp_says_only)},same={int(same_move)}"
                out.execute(
                    """INSERT OR IGNORE INTO deferred
                       (source,game_id,ply,tps,to_move,played_move,reason,
                        player_white,player_black,game_date,game_result,move_number)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (args.source, gid, ply, tps, tomove, played_ptn, reason,
                     pw, pb, gdate, result, move_number))
                counts["deferred"] += 1
            # else: neither engine sees an only-move -> not interesting, skip.

        out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (args.source, gid))
        if (gi + 1) % 5 == 0:
            out.commit()
            el = time.time() - start
            rate = (gi+1)/el
            rem = (len(games)-gi-1)/rate if rate>0 else 0
            print(f"  [{gi+1}/{len(games)}] agreed={counts['agreed']} "
                  f"tz-only={counts['takzero-only']} tp-only={counts['topaz-only']} "
                  f"deferred={counts['deferred']} | {rate:.2f} g/s | ~{rem/60:.0f} min left")

    out.commit()
    engine.close()
    print(f"\nDone. {counts} in {(time.time()-start)/60:.1f} min. Saved to {args.out}")


def main():
    p = argparse.ArgumentParser(description="Agreement miner (TakZero + Topaz)")
    p.add_argument("--db", required=True)
    p.add_argument("--tei", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--topaz", required=True, help="Path to topaz.exe (WSL can run it)")
    p.add_argument("--out", default="agreement.db")
    p.add_argument("--source", default="playtak-all")
    p.add_argument("--komi", type=int, default=4)
    p.add_argument("--result", choices=["road","flat","any-win","all"], default="road")
    p.add_argument("--player")
    p.add_argument("--rated-only", action="store_true")
    p.add_argument("--allow-multicap", action="store_true")
    p.add_argument("--oldest-first", action="store_true")
    # TakZero thresholds
    p.add_argument("--nodes", type=int, default=10000)
    p.add_argument("--multipv", type=int, default=10)
    p.add_argument("--gap", type=int, default=25)
    p.add_argument("--best-min", type=int, default=0)
    p.add_argument("--best-max", type=int, default=95)
    p.add_argument("--second-max", type=int, default=100)
    p.add_argument("--min-second-nodes", type=int, default=250)
    # Topaz thresholds
    p.add_argument("--decisive-cp", type=int, default=1000,
                   help="Topaz |cp| at/above this = a forced win/loss. Such positions "
                        "are EXCLUDED (they are tinues, which belong in the tinue "
                        "puzzle set). Also clamps alternative scores so a forced-loss "
                        "alternative cannot inflate the margin.")
    p.add_argument("--topaz-margin", type=int, default=150,
                   help="cp margin for Topaz to see one clearly-best move (default 150)")
    p.add_argument("--topaz-timeout", type=float, default=2.0,
                   help="Hard cap (seconds) per Topaz analyze call. Topaz's depth "
                        "is uncapped and explodes on complex positions; 2s keeps it "
                        "bounded while still reaching ~depth 10-11.")
    # general
    p.add_argument("--skip-opening", type=int, default=6)
    p.add_argument("--limit", type=int)
    args = p.parse_args()
    mine(args)


if __name__ == "__main__":
    main()
