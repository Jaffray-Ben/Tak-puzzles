"""
Resolve deferred positions from the agreement miner by re-analyzing them at HIGH
depth with both engines. Assigns final categories:

  agreed        = at deep depth, both engines confirm ONE good move, SAME move
  takzero-only  = deep: TakZero sees an only-move, Topaz does not (or different move)
  topaz-only    = deep: Topaz sees an only-move, TakZero does not (or different move)
  (dropped)     = deep: neither sees a clean only-move -> not a puzzle

Run inside WSL with the TakZero env vars set.

Usage:
  python3 resolve_deferred.py --out agreement.db \
    --tei /home/riddle/takzero/target/release/tei \
    --model /home/riddle/undirected_2850000.ot \
    --topaz /mnt/c/topaz-tak-main/target/release/topaz.exe \
    --deep-nodes 50000 --limit 500
"""

import sqlite3, argparse, os, time
from playtak_to_ptn import playtak_to_ptn
from ptn_apply import apply_ptn
from tei_engine import TeiEngine
from topaz_engine import TopazEngine
from mine_agreement import takzero_flags, topaz_gap_check


def resolve(args):
    engine = TeiEngine(args.tei, args.model, multipv=args.multipv, env=os.environ.copy())
    topaz = TopazEngine(args.topaz)
    con = sqlite3.connect(args.out)

    rows = list(con.execute(
        "SELECT id,source,game_id,ply,tps,to_move,played_move,"
        "player_white,player_black,game_date,game_result,move_number "
        "FROM deferred WHERE resolved=0"
        + (f" LIMIT {args.limit}" if args.limit else "")))
    print(f"Resolving {len(rows)} deferred positions at deep depth ({args.deep_nodes} nodes)...")
    if not rows:
        engine.close(); return

    # Mirror the mining thresholds but at deep settings
    class A: pass
    a = A()
    a.gap = args.gap; a.best_min = args.best_min; a.best_max = args.best_max
    a.second_max = args.second_max; a.min_second_nodes = args.deep_min_second_nodes
    a.topaz_margin = args.topaz_margin; a.topaz_timeout = args.topaz_timeout
    a.decisive_cp = args.decisive_cp

    counts = {"agreed":0, "takzero-only":0, "topaz-only":0, "dropped":0}
    start = time.time()

    for i, (did, source, gid, ply, tps, tomove, played_move,
            pw, pb, gdate, result, move_number) in enumerate(rows):
        # Deep TakZero
        try:
            res = engine.analyze(tps, nodes=args.deep_nodes)
        except BrokenPipeError:
            engine.restart()
            try:
                res = engine.analyze(tps, nodes=args.deep_nodes)
            except BrokenPipeError:
                continue
        tz_flag, tz_best, tz_bw, tz_sw, tz_gap, tz_alts = takzero_flags(res, a)
        # Deep Topaz gap check
        tp_best, tp_cp, tp_sharp, tp_margin = topaz_gap_check(
            topaz, tps, tz_alts, a)

        tz_only = tz_flag
        tp_only = tp_sharp and (tp_best is not None)
        same_move = (tp_best == tz_best) and (tz_best is not None)

        category, ref_best = None, None
        if tz_only and tp_only and same_move:
            category, ref_best = "agreed", tz_best
        elif tz_only and not (tp_only and same_move):
            category, ref_best = "takzero-only", tz_best
        elif tp_only and not (tz_only and same_move):
            category, ref_best = "topaz-only", tp_best

        if category is None:
            counts["dropped"] += 1
        else:
            # Missed-move filter
            if played_move is not None and ref_best is not None and played_move == ref_best:
                counts["dropped"] += 1
            else:
                con.execute(
                    """INSERT INTO puzzles
                       (tps,to_move,category,best_move,played_move,
                        tz_best_win,tz_second_win,tz_gap,topaz_cp,topaz_margin,
                        source,game_id,player_white,player_black,game_date,game_result,move_number)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (tps, tomove, category, ref_best, played_move,
                     tz_bw, tz_sw, tz_gap, tp_cp, tp_margin,
                     source, gid, pw, pb, gdate, result, move_number))
                counts[category] += 1

        con.execute("UPDATE deferred SET resolved=1 WHERE id=?", (did,))
        if (i + 1) % 10 == 0:
            con.commit()
            el = time.time() - start; rate = (i+1)/el
            rem = (len(rows)-i-1)/rate if rate>0 else 0
            print(f"  [{i+1}/{len(rows)}] {counts} | ~{rem/60:.0f} min left")

    con.commit()
    engine.close()
    print(f"\nResolved. {counts} in {(time.time()-start)/60:.1f} min.")


def main():
    p = argparse.ArgumentParser(description="Resolve deferred positions at deep depth")
    p.add_argument("--out", default="agreement.db")
    p.add_argument("--tei", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--topaz", required=True)
    p.add_argument("--deep-nodes", type=int, default=50000)
    p.add_argument("--multipv", type=int, default=10)
    p.add_argument("--gap", type=int, default=25)
    p.add_argument("--best-min", type=int, default=0)
    p.add_argument("--best-max", type=int, default=95)
    p.add_argument("--second-max", type=int, default=100)
    p.add_argument("--deep-min-second-nodes", type=int, default=1200,
                   help="min 2nd-move visits at deep depth (scale with --deep-nodes)")
    p.add_argument("--topaz-margin", type=int, default=150)
    p.add_argument("--decisive-cp", type=int, default=1000,
                   help="Topaz |cp| at/above this = forced win/loss -> excluded (tinue)")
    p.add_argument("--topaz-timeout", type=float, default=4.0,
                   help="Hard cap (seconds) per Topaz call during deep resolution.")
    p.add_argument("--limit", type=int)
    args = p.parse_args()
    resolve(args)


if __name__ == "__main__":
    main()
