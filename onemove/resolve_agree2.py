"""
Resolve deferred positions from mine_agree2.py at HIGH depth with BOTH engines.
This is the ONLY place takzero-only / topaz-only are assigned.

  agreed        = deep: both flag an only-move, SAME move
  takzero-only  = deep: only TakZero flags (or they flag different moves)
  topaz-only    = deep: only Topaz flags
  dropped       = deep: neither flags -> not a puzzle

Requires websocketd running on Windows (same as the miner).
"""

import sqlite3, argparse, os, time
from concurrent.futures import ThreadPoolExecutor
from tei_engine import TeiEngine
from topaz_ws import TopazWS
from topaz_judge import topaz_judge, advantage_band
from takzero_judge import takzero_judge
from ptn_moves import norm_move
from tinue_filter import load_tinue_keys, is_tinue


def resolve(args):
    engine = TeiEngine(args.tei, args.model, multipv=args.multipv, env=os.environ.copy())
    topaz = TopazWS(args.topaz_url, multipv=args.multipv,
                    threads=args.topaz_threads, halfkomi=args.komi)
    con = sqlite3.connect(args.out)

    tinue_keys = set()
    if args.tinue_db:
        try:
            tinue_keys = load_tinue_keys(args.tinue_db)
            print(f"Tinue cross-check: {len(tinue_keys)} positions loaded.")
        except Exception as e:
            print(f"WARNING: could not load tinue db ({e}); cross-check disabled.")

    rows = list(con.execute(
        "SELECT id,source,game_id,ply,tps,to_move,played_move,"
        "player_white,player_black,game_date,game_result,move_number "
        "FROM deferred WHERE resolved=0"
        + (f" LIMIT {args.limit}" if args.limit else "")))
    print(f"Resolving {len(rows)} deferred positions "
          f"(TakZero {args.deep_nodes} nodes, Topaz {args.topaz_seconds}s)...")
    if not rows:
        engine.close(); topaz.close(); return

    counts = {"agreed":0, "takzero-only":0, "topaz-only":0, "dropped":0}
    start = time.time()

    for i, (did, source, gid, ply, tps, tomove, played_move,
            pw, pb, gdate, result, move_number) in enumerate(rows):

        tz_holder = {}
        def run_tz():
            try:
                r = engine.analyze(tps, nodes=args.deep_nodes)
                if r:
                    tz_holder["judged"] = takzero_judge(
                        r, base_u=args.gap * 2, max_u=args.gap_max * 2,
                        trust_nodes=args.trust_nodes)
            except BrokenPipeError:
                tz_holder["broken"] = True

        with ThreadPoolExecutor(max_workers=2) as ex:
            f_tz = ex.submit(run_tz)
            f_tp = ex.submit(topaz.analyze, tps, args.topaz_seconds)
            f_tz.result()
            try:
                tp_ranked = f_tp.result()
            except Exception:
                tp_ranked = []
                try: topaz.restart()
                except Exception: pass

        if tz_holder.get("broken"):
            engine.restart()
            continue
        judged = tz_holder.get("judged")
        if not judged:
            judged = (False, None, None, None, None)
        tz_flag, tz_best, tz_bw, tz_sw, tz_gap = judged

        # DROP COMPLETELY if either engine failed to evaluate (mirrors the miner):
        #  * Topaz never reached a trustworthy depth (empty ranked list)
        #  * TakZero has no valid second-move value (tz_sw None)
        # Failed evaluation means the cross-check premise fails -> not a puzzle.
        if not tp_ranked or tz_sw is None:
            con.execute("UPDATE deferred SET resolved=1 WHERE id=?", (did,))
            counts["dropped"] += 1
            continue

        tp_flag, tp_best, tp_cp, tp_second_cp, tp_gap, _ = topaz_judge(
            tp_ranked, base_u=args.gap * 2, max_u=args.gap_max * 2,
            cp_cap=args.topaz_cp_cap)
        tp_depth = tp_ranked[0]["depth"] if tp_ranked else None

        if tinue_keys and is_tinue(tps, tinue_keys):
            con.execute("UPDATE deferred SET resolved=1 WHERE id=?", (did,))
            counts["dropped"] += 1
            continue

        same_move = (tz_best is not None and
                     norm_move(tz_best) == norm_move(tp_best))

        category, ref_best = None, None
        if tz_flag and tp_flag and same_move:
            category, ref_best = "agreed", tz_best
        elif tz_flag and not tp_flag:
            category, ref_best = "takzero-only", tz_best
        elif tp_flag and not tz_flag:
            category, ref_best = "topaz-only", tp_best
        elif tz_flag and tp_flag and not same_move:
            # Both see an only-move but disagree WHICH -> keep as takzero-only
            # (TakZero is the stronger engine here); its move is the reference.
            category, ref_best = "takzero-only", tz_best

        if category is None:
            counts["dropped"] += 1
        elif (played_move is not None and ref_best is not None
              and norm_move(played_move) == norm_move(ref_best)):
            counts["dropped"] += 1        # player found it -> not a puzzle
        else:
            con.execute(
                """INSERT INTO puzzles
                   (tps,to_move,category,best_move,played_move,
                    tz_best_win,tz_second_win,tz_gap,tz_best_move,
                    topaz_cp,topaz_second_cp,topaz_gap,topaz_best_move,topaz_depth,band,
                    source,game_id,player_white,player_black,game_date,game_result,move_number)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (tps, tomove, category, ref_best, played_move,
                 tz_bw, tz_sw, tz_gap, tz_best,
                 tp_cp, tp_second_cp, tp_gap, tp_best, tp_depth,
                 advantage_band(tp_second_cp),
                 source, gid, pw, pb, gdate, result, move_number))
            counts[category] += 1

        con.execute("UPDATE deferred SET resolved=1 WHERE id=?", (did,))
        if (i + 1) % 10 == 0:
            con.commit()
            el = time.time() - start; rate = (i + 1) / el
            rem = (len(rows) - i - 1) / rate if rate > 0 else 0
            print(f"  [{i+1}/{len(rows)}] {counts} | ~{rem/60:.0f} min left", flush=True)

    con.commit()
    engine.close(); topaz.close()
    print(f"\nResolved. {counts} in {(time.time()-start)/60:.1f} min.")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="agree2.db")
    p.add_argument("--tei", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--topaz-url", default="ws://localhost:7731")
    p.add_argument("--komi", type=int, default=4)
    p.add_argument("--deep-nodes", type=int, default=50000)
    p.add_argument("--multipv", type=int, default=5)
    p.add_argument("--gap", type=int, default=25)
    p.add_argument("--gap-max", type=int, default=40)
    p.add_argument("--trust-nodes", type=int, default=500)
    p.add_argument("--topaz-seconds", type=float, default=6.0,
                   help="Deeper Topaz search for the resolver (default 6s)")
    p.add_argument("--topaz-threads", type=int, default=5)
    p.add_argument("--topaz-cp-cap", type=int, default=300)
    p.add_argument("--tinue-db")
    p.add_argument("--limit", type=int)
    args = p.parse_args()
    resolve(args)


if __name__ == "__main__":
    main()
