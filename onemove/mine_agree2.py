"""
Two-engine agreement miner (v2) -- both engines use their OWN MultiPV ranking.

Symmetric design -- each engine judges the position with its OWN method:
  TakZero (GPU, MCTS):  gap = best_win% - (best alternative's TRUE win%)
                        The alternatives are found by PLAY-AND-EVALUATE: MCTS
                        starves the root alternatives (0-1 nodes) and reports a
                        meaningless default for them, and raising the node budget
                        does not help. So each alternative is played (validated PTN
                        applier) and the resulting position is searched separately.
                        + certain-win cutoff (best move above ~97% win = already won)
  Topaz  (CPU, alpha-beta, via websocketd MultiPV):
                        gap = cp(multipv 1) - cp(multipv 2)
                        + hard cap at +/- cp_cap (excludes decided games AND the
                          forced-win/tinue sentinels ~9993)
                        + position-dependent gap (larger requirement when ahead)
  (Alpha-beta searches every multipv line to full depth, so Topaz has no
   under-search artifact and needs no play-and-evaluate.)

Both engines judge INDEPENDENTLY. Then:
  agreed   = both flag an only-move AND it is the SAME move
  DROPPED  = either engine FAILED to evaluate (Topaz below usable depth, or
             TakZero second move starved below --trust-nodes: STRICT rule,
             no play-and-evaluate) -> discarded outright, never stored/deferred.
  deferred = both engines evaluated but disagree -> re-analyzed deep by
             resolve_agree2.py, which is
             the ONLY place takzero-only / topaz-only get assigned.

Missed-move filter: only keep positions where the player did NOT play the move.

Requires websocketd running on Windows:
  cd C:\\websocketd
  .\\websocketd --port=7731 --address=0.0.0.0 C:\\topaz-tak-main\\target\\release\\topaz.exe
"""

import sqlite3, argparse, os, time
from concurrent.futures import ThreadPoolExecutor
from takboard import replay_with_played_move
from playtak_to_ptn import playtak_to_ptn
from tei_engine import TeiEngine
from topaz_ws import TopazWS, TopazPool
from topaz_judge import topaz_judge, advantage_band
from takzero_judge import takzero_judge
from ptn_moves import norm_move
from tinue_filter import load_tinue_keys, is_tinue


def init_db(path):
    con = sqlite3.connect(path)
    con.execute("""
        CREATE TABLE IF NOT EXISTS puzzles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tps TEXT NOT NULL, to_move TEXT NOT NULL,
            category TEXT NOT NULL,
            best_move TEXT, played_move TEXT,
            tz_best_win INTEGER, tz_second_win INTEGER, tz_gap INTEGER,
            tz_best_move TEXT,
            topaz_cp INTEGER, topaz_second_cp INTEGER, topaz_gap INTEGER,
            topaz_best_move TEXT, topaz_depth INTEGER, band TEXT,
            source TEXT, game_id INTEGER,
            player_white TEXT, player_black TEXT,
            game_date INTEGER, game_result TEXT, move_number INTEGER
        )""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cat ON puzzles(category)")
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
    if mode == 'road':    return "AND (result='R-0' OR result='0-R')"
    if mode == 'flat':    return "AND (result='F-0' OR result='0-F')"
    if mode == 'any-win': return "AND result != '1/2-1/2' AND result != ''"
    return ""


def select_games(con, args):
    clauses = ["size=6", "notation != ''", "length(notation) > 10"]
    params = []
    if args.komi is not None:
        clauses.append("komi=?"); params.append(args.komi)
    if not args.allow_multicap:
        clauses.append("(capstones=1 OR capstones=-1)")
    where = " AND ".join(clauses)
    order = "ASC" if args.oldest_first else "DESC"
    q = (f"SELECT id,komi,result,player_white,player_black,date,notation "
         f"FROM games WHERE {where} {result_clause(args.result)} ORDER BY id {order}")
    return con.execute(q, params)


def mine(args):
    engine = TeiEngine(args.tei, args.model, multipv=args.multipv, env=os.environ.copy())
    print(f"Opening {args.batch} Topaz connections (each = its own process)...")
    topaz = TopazPool(args.topaz_url, size=args.batch, multipv=args.multipv,
                      threads=args.topaz_threads, hash_mb=args.topaz_hash,
                      halfkomi=args.komi)
    src = sqlite3.connect(args.db)
    out = init_db(args.out)

    tinue_keys = set()
    if args.tinue_db:
        try:
            tinue_keys = load_tinue_keys(args.tinue_db)
            print(f"Tinue cross-check: {len(tinue_keys)} positions loaded "
                  f"(matches will be skipped).")
        except Exception as e:
            print(f"WARNING: could not load tinue db ({e}); cross-check disabled.")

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
        engine.close(); topaz.close(); return

    counts = {"agreed": 0, "deferred": 0}
    start = time.time()

    for gi, (gid, komi, result, pw, pb, gdate, notation) in enumerate(games):
        try:
            positions = list(replay_with_played_move(notation, size=6, komi=komi or 0))
        except Exception:
            out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (args.source, gid))
            continue

        n = len(positions)
        # Build the list of positions worth analyzing in this game.
        todo = []
        for idx, (ply, tomove, tps, played_raw) in enumerate(positions):
            move_number = ply // 2 + 1
            if args.skip_opening and move_number <= args.skip_opening:
                continue
            if idx >= n - 1:
                continue   # terminal position
            if tinue_keys and is_tinue(tps, tinue_keys):
                continue      # already a tinue puzzle -> don't duplicate here
            todo.append((ply, tomove, tps, played_raw, move_number))

        # Process in BATCHES: Topaz runs the whole batch in parallel (independent
        # processes, no shared state), while TakZero runs them sequentially on the
        # GPU. TakZero (~0.5s each) fits inside Topaz's window, so the GPU work is
        # effectively free.
        for bstart in range(0, len(todo), args.batch):
            batch = todo[bstart:bstart + args.batch]
            tps_list = [b[2] for b in batch]

            # TakZero: analyze, then PLAY-AND-EVALUATE the alternatives (MCTS starves
            # them, so their reported values are meaningless defaults).
            tz_judged = [None] * len(batch)
            def run_tz_all():
                for k, t in enumerate(tps_list):
                    try:
                        r = engine.analyze(t, nodes=args.nodes)
                        if r:
                            tz_judged[k] = takzero_judge(
                                r, base_u=args.gap * 2, max_u=args.gap_max * 2,
                                trust_nodes=args.trust_nodes)
                    except BrokenPipeError:
                        engine.restart()
                        tz_judged[k] = None

            with ThreadPoolExecutor(max_workers=2) as ex:
                f_tz = ex.submit(run_tz_all)
                f_tp = ex.submit(topaz.analyze_many, tps_list, args.topaz_seconds)
                f_tz.result()
                try:
                    tp_results = f_tp.result()
                except Exception:
                    tp_results = [[] for _ in batch]

            for k, (ply, tomove, tps, played_raw, move_number) in enumerate(batch):
                judged = tz_judged[k]
                tp_ranked = tp_results[k] if k < len(tp_results) else []
                if not judged:
                    continue

                tz_flag, tz_best, tz_bw, tz_sw, tz_gap = judged

                # DROP COMPLETELY if either engine failed to evaluate:
                #  * Topaz never reached a trustworthy depth (analyze returned [])
                #  * TakZero has no valid second-move value (tz_sw None: starved
                #    alternatives that play-and-evaluate also couldn't value,
                #    <2 legal ranked moves, or the certain-win deletion).
                # Without both judgments the cross-check premise fails, so the
                # position is discarded outright -- not deferred, not one-engine.
                if not tp_ranked:
                    continue
                if tz_sw is None:
                    continue

                tp_flag, tp_best, tp_cp, tp_second_cp, tp_gap, _ = topaz_judge(
                    tp_ranked, base_u=args.gap * 2, max_u=args.gap_max * 2,
                    cp_cap=args.topaz_cp_cap)
                tp_depth = tp_ranked[0]["depth"] if tp_ranked else None

                if not tz_flag and not tp_flag:
                    continue

                played_ptn = playtak_to_ptn(played_raw)
                same_move = (tz_best is not None and
                             norm_move(tz_best) == norm_move(tp_best))

                if tz_flag and tp_flag and same_move:
                    if played_ptn is not None and norm_move(played_ptn) == norm_move(tz_best):
                        continue   # player found it -> not a puzzle
                    out.execute(
                        """INSERT INTO puzzles
                           (tps,to_move,category,best_move,played_move,
                            tz_best_win,tz_second_win,tz_gap,tz_best_move,
                            topaz_cp,topaz_second_cp,topaz_gap,topaz_best_move,topaz_depth,band,
                            source,game_id,player_white,player_black,game_date,game_result,move_number)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (tps, tomove, "agreed", tz_best, played_ptn,
                         tz_bw, tz_sw, tz_gap, tz_best,
                         tp_cp, tp_second_cp, tp_gap, tp_best, tp_depth,
                         advantage_band(tp_second_cp),
                         args.source, gid, pw, pb, gdate, result, move_number))
                    counts["agreed"] += 1
                else:
                    reason = f"tz={int(tz_flag)},tp={int(tp_flag)},same={int(same_move)}"
                    out.execute(
                        """INSERT OR IGNORE INTO deferred
                           (source,game_id,ply,tps,to_move,played_move,reason,
                            player_white,player_black,game_date,game_result,move_number)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (args.source, gid, ply, tps, tomove, played_ptn, reason,
                         pw, pb, gdate, result, move_number))
                    counts["deferred"] += 1

        out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (args.source, gid))
        if (gi + 1) % 5 == 0:
            out.commit()
            el = time.time() - start
            rate = (gi + 1) / el
            rem = (len(games) - gi - 1) / rate if rate > 0 else 0
            print(f"  [{gi+1}/{len(games)}] agreed={counts['agreed']} "
                  f"deferred={counts['deferred']} | {rate:.2f} g/s | ~{rem/60:.0f} min left",
                  flush=True)

    out.commit()
    engine.close(); topaz.close()
    print(f"\nDone. {counts} in {(time.time()-start)/60:.1f} min. Saved to {args.out}")


def main():
    p = argparse.ArgumentParser(description="Agreement miner v2 (both engines MultiPV)")
    p.add_argument("--db", required=True)
    p.add_argument("--tei", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--topaz-url", default="ws://localhost:7731",
                   help="websocketd URL for Topaz (WSL: use the Windows host IP)")
    p.add_argument("--out", default="agree2.db")
    p.add_argument("--source", default="playtak-all")
    p.add_argument("--komi", type=int, default=4, help="HALF-komi (4 = komi 2)")
    p.add_argument("--result", choices=["road","flat","any-win","all"], default="road")
    p.add_argument("--allow-multicap", action="store_true")
    p.add_argument("--oldest-first", action="store_true")
    # TakZero
    p.add_argument("--nodes", type=int, default=20000,
                   help="TakZero nodes for the main position")
    p.add_argument("--multipv", type=int, default=5)
    p.add_argument("--gap", type=int, default=25,
                   help="BASE required gap in win-probability points, shared by "
                        "BOTH engines on the unified scale (even/behind positions)")
    p.add_argument("--gap-max", type=int, default=40,
                   help="Required gap (win-pts) at a certain win; the requirement "
                        "ramps linearly from --gap at even to this at +100")
    p.add_argument("--trust-nodes", type=int, default=500,
                   help="If MCTS gave the second move >= this many nodes, trust its "
                        "value and SKIP play-and-evaluate (the fast path).")
    # Topaz
    p.add_argument("--topaz-seconds", type=float, default=3.0)
    p.add_argument("--topaz-threads", type=int, default=2,
                   help="Threads PER Topaz process. With --batch N you get N "
                        "processes, so keep N*threads <= your core count.")
    p.add_argument("--topaz-hash", type=int, default=512,
                   help="Hash MB per Topaz process")
    p.add_argument("--batch", type=int, default=4,
                   help="Positions analyzed concurrently (= number of Topaz "
                        "processes). 4 x 2 threads = 8 cores on a 12-core box.")
    p.add_argument("--topaz-cp-cap", type=int, default=300,
                   help="Hard cap: reject positions with |Topaz cp| > this "
                        "(decided games; also excludes tinue sentinels)")
    # general
    p.add_argument("--tinue-db",
                   help="Path to the tinue puzzles.db; positions already in the "
                        "tinue set are skipped (Boris cross-check).")
    p.add_argument("--skip-opening", type=int, default=6)
    p.add_argument("--limit", type=int)
    args = p.parse_args()
    mine(args)


if __name__ == "__main__":
    main()
