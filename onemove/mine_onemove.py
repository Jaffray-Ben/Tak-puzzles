"""
Mine "only-move" puzzles from the PlayTak games DB using TakZero (via tei).

An "only-move" puzzle = a position where the best move is strongly winning AND
there is a sharp drop in win% to the second-best move. The size of the required
drop is the difficulty knob (--gap). Uses TakZero's MultiPV win/draw/loss output.

Because this runs the neural net on every position, it's much slower than the
tinue mine. Use --limit and/or --skip-opening to keep runs manageable.

Run inside WSL with the engine env vars set (LD_PRELOAD etc.) — see --help notes.

Example:
  python3 mine_onemove.py --db games_anon.db \
    --tei /home/riddle/takzero/target/release/tei \
    --model /home/riddle/undirected_2850000.ot \
    --out onemove.db --source playtak-all --komi 4 --result road \
    --gap 25 --best-min 70 --limit 500
"""

import sqlite3
import argparse
import sys
import os
import time

from takboard import replay_with_played_move
from playtak_to_ptn import playtak_to_ptn
from tei_engine import TeiEngine


def init_puzzle_db(path):
    con = sqlite3.connect(path)
    con.execute("""
        CREATE TABLE IF NOT EXISTS puzzles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tps TEXT NOT NULL,
            to_move TEXT NOT NULL,
            best_move TEXT,
            played_move TEXT,
            best_win INTEGER,        -- win permille of best move
            second_win INTEGER,      -- win permille of 2nd best
            gap INTEGER,             -- best_win - second_win
            source TEXT NOT NULL,
            game_id INTEGER,
            player_white TEXT,
            player_black TEXT,
            game_date INTEGER,
            game_result TEXT,
            move_number INTEGER
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS idx_source ON puzzles(source)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_gap ON puzzles(gap)")
    con.execute("""
        CREATE TABLE IF NOT EXISTS processed_games (
            source TEXT NOT NULL,
            game_id INTEGER NOT NULL,
            PRIMARY KEY (source, game_id)
        )
    """)
    con.commit()
    return con


def result_filter_clause(result_mode):
    if result_mode == 'road':
        return "AND (result='R-0' OR result='0-R')"
    elif result_mode == 'flat':
        return "AND (result='F-0' OR result='0-F')"
    elif result_mode == 'any-win':
        return "AND result != '1/2-1/2' AND result != ''"
    return ""


def select_games(con, args):
    clauses = ["size = 6", "notation != ''", "length(notation) > 10"]
    params = []
    if args.komi is not None:
        clauses.append("komi = ?"); params.append(args.komi)
    # Standard 6x6 has 1 capstone per player. Exclude irregular 2-cap variants.
    # capstones = -1 means "default" (which is 1 for 6x6), so allow -1 or 1.
    if not args.allow_multicap:
        clauses.append("(capstones = 1 OR capstones = -1)")
    if args.rated_only:
        clauses.append("unrated = 0")
    if args.player:
        clauses.append("(player_white = ? OR player_black = ?)")
        params.extend([args.player, args.player])
    where = " AND ".join(clauses)
    rfilter = result_filter_clause(args.result)
    order = "DESC" if not args.oldest_first else "ASC"
    q = f"""SELECT id, komi, result, player_white, player_black, date, notation
            FROM games WHERE {where} {rfilter} ORDER BY id {order}"""
    # NOTE: no SQL LIMIT here; the caller applies --limit to the REMAINING
    # (not-yet-done) games so re-running adds more rather than repeating.
    return con.execute(q, params)


def mine(args):
    # Build engine env (inherit current, which should have LD_PRELOAD etc.)
    engine = TeiEngine(args.tei, args.model, multipv=args.multipv, env=os.environ.copy())

    src_con = sqlite3.connect(args.db)
    out_con = init_puzzle_db(args.out)

    games = list(select_games(src_con, args))
    done = set(r[0] for r in out_con.execute(
        "SELECT game_id FROM processed_games WHERE source=?", (args.source,)))
    if done:
        before = len(games)
        games = [g for g in games if g[0] not in done]
        print(f"Resuming: {len(done)} games already done.")
    # Apply the per-session limit to the REMAINING games (newest first).
    if args.limit:
        games = games[:args.limit]
    print(f"Selected {len(games)} games to mine this session.")
    if not games:
        print("Nothing left to mine (all matching games already processed).")
        engine.close(); return

    total = 0
    start = time.time()
    for gi, (gid, komi, result, pw, pb, gdate, notation) in enumerate(games):
        try:
            positions = list(replay_with_played_move(notation, size=6, komi=komi or 0))
        except Exception as e:
            if args.verbose: print(f"  [game {gid}] replay failed: {e}")
            out_con.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (args.source, gid))
            continue

        n_positions = len(positions)
        for idx, (ply, tomove, tps, played_raw) in enumerate(positions):
            move_number = ply // 2 + 1
            if args.skip_opening and move_number <= args.skip_opening:
                continue
            # Skip terminal / near-terminal positions: the last move ends the
            # game (no legal moves afterward -> engine panics). Skip final ply.
            if idx >= n_positions - 1:
                continue
            try:
                res = engine.analyze(tps, nodes=args.nodes)
            except BrokenPipeError:
                with open("engine_crashes.log", "a") as logf:
                    logf.write(f"game {gid} ply {ply}: {tps}\n")
                if args.verbose:
                    print(f"  engine crashed on game {gid} ply {ply}; restarting")
                engine.restart()
                continue
            if len(res) < 2:
                continue
            best, second = res[0], res[1]
            best_win = best["win_permille"]
            second_win = second["win_permille"]
            gap = best_win - second_win

            # CRITICAL anti-artifact filter: MCTS concentrates search on the best
            # move, so low-ranked moves may have near-zero visits and meaningless
            # win%. Only trust the gap if the 2nd-best move was actually searched
            # enough. Otherwise the "gap" is just an unexplored-move artifact and
            # the position likely has several roughly-equal good moves.
            second_nodes = second.get("nodes", 0)
            if second_nodes < args.min_second_nodes:
                continue

            # MISSED-MOVE filter: only keep if the player did NOT play the
            # engine's best move (i.e. they missed the only good move).
            played_ptn = playtak_to_ptn(played_raw)
            best_move = best["move"]
            if played_ptn is not None and best_move is not None:
                if played_ptn == best_move:
                    continue  # player found the best move -> not a puzzle (too obvious)
            else:
                # If we can't determine the played move, skip to be safe.
                continue
            # Only-move criteria (covers BOTH "find the win" and "find the only
            # move that avoids disaster"):
            #  - one move clearly stands out: large gap to the 2nd-best move
            #  - NOT a trivial near-100% road/won position (best below best-max)
            #  - best move at least best-min (default low, so survival puzzles count)
            if (best_win <= args.best_max * 10
                    and best_win >= args.best_min * 10
                    and second_win <= args.second_max * 10
                    and gap >= args.gap * 10):
                out_con.execute(
                    """INSERT INTO puzzles
                       (tps,to_move,best_move,played_move,best_win,second_win,gap,source,
                        game_id,player_white,player_black,game_date,game_result,move_number)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (tps, tomove, best["move"], played_ptn, best_win, second_win, gap, args.source,
                     gid, pw, pb, gdate, result, move_number)
                )
                total += 1

        out_con.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (args.source, gid))
        if (gi + 1) % 10 == 0:
            out_con.commit()
            elapsed = time.time() - start
            rate = (gi + 1) / elapsed
            remaining = (len(games) - gi - 1) / rate if rate > 0 else 0
            print(f"  [{gi+1}/{len(games)}] {total} puzzles | {rate:.2f} games/s | ~{remaining/60:.0f} min left")

    out_con.commit()
    engine.close()
    print(f"\nDone. {total} puzzles from {len(games)} games in {(time.time()-start)/60:.1f} min.")
    print(f"Saved to {args.out} (source: {args.source})")


def main():
    p = argparse.ArgumentParser(description="Mine only-move puzzles with TakZero")
    p.add_argument("--db", required=True)
    p.add_argument("--tei", required=True, help="Path to tei binary")
    p.add_argument("--model", required=True, help="Path to .ot model")
    p.add_argument("--out", default="onemove.db")
    p.add_argument("--source", default="batch")
    p.add_argument("--komi", type=int, default=None, help="half-komi (4 = true 2 komi)")
    p.add_argument("--result", choices=["road","flat","any-win","all"], default="road")
    p.add_argument("--player")
    p.add_argument("--rated-only", action="store_true")
    p.add_argument("--gap", type=int, default=25,
                   help="Min win%% drop from best to 2nd move (default 25)")
    p.add_argument("--best-min", type=int, default=0,
                   help="Min win%% of best move. Default 0 so 'only move to avoid "
                        "a bad position' puzzles count, not just winning ones.")
    p.add_argument("--best-max", type=int, default=95,
                   help="Max win%% of best move; excludes trivial near-won/road positions (default 95)")
    p.add_argument("--second-max", type=int, default=100,
                   help="(optional) Max win%% of 2nd-best move. Default 100 = unused; "
                        "the gap already ensures separation.")
    p.add_argument("--nodes", type=int, default=2000, help="MCTS nodes per position")
    p.add_argument("--min-second-nodes", type=int, default=500,
                   help="2nd-best move must have >= this many MCTS visits for its "
                        "eval to be trusted (filters unexplored-move artifacts). "
                        "Scale with --nodes; ~2-3%% of total is reasonable.")
    p.add_argument("--multipv", type=int, default=10)
    p.add_argument("--skip-opening", type=int, default=6,
                   help="Skip first N move-numbers (openings are noisy). Default 6")
    p.add_argument("--limit", type=int)
    p.add_argument("--oldest-first", action="store_true",
                   help="Process oldest games first (default: newest first)")
    p.add_argument("--allow-multicap", action="store_true",
                   help="Include irregular games with >1 capstone per player "
                        "(default: exclude them)")
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args()
    mine(args)


if __name__ == "__main__":
    main()
