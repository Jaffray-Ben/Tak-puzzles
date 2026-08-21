"""
Build an empirical frame of reference for Topaz's cp scale.

Samples real positions from the game DB, runs BOTH engines on each, and records:
    Topaz cp  (its own positional eval, mover's perspective)
    TakZero win%  (from wdl, mover's perspective)  -- an actual probability

From this we learn what a given Topaz cp actually MEANS in win-probability terms,
which lets you set an equivalent gap threshold instead of guessing.

It also records, for each position, BOTH engines' GAP between their top two moves:
    TakZero gap in win-probability points  (best_win% - second_win%)
    Topaz gap in cp                        (cp1 - cp2)
so you can see directly which Topaz cp gap corresponds to a "TakZero 25% gap".

Outputs:
  - a printed summary (bucketed mapping + suggested thresholds)
  - calibration.csv with every sample, for your own plotting

Usage (websocketd must be running):
  python3 calibrate_cp.py --db games_anon.db \
    --tei /home/riddle/takzero/target/release/tei \
    --model /home/riddle/undirected_2850000.ot \
    --topaz-url ws://172.27.96.1:7731 \
    --games 40
"""

import sqlite3, argparse, os, csv, random, time
from concurrent.futures import ThreadPoolExecutor
from takboard import replay_with_played_move
from tei_engine import TeiEngine
from topaz_ws import TopazWS, TopazPool

FORCED_CP = 5000


def sample_positions(db, n_games, skip_opening, komi, seed, per_game):
    con = sqlite3.connect(db)
    rows = list(con.execute(
        "SELECT id, komi, notation FROM games "
        "WHERE size=6 AND komi=? AND notation!='' AND length(notation)>10 "
        "AND (capstones=1 OR capstones=-1) "
        "AND (result='R-0' OR result='0-R') ORDER BY id DESC LIMIT ?",
        (komi, n_games * 3)))
    random.seed(seed)
    random.shuffle(rows)

    out = []
    for gid, gkomi, notation in rows:
        if len({g for g, _, _ in out}) >= n_games:
            break
        try:
            positions = list(replay_with_played_move(notation, size=6, komi=gkomi or 0))
        except Exception:
            continue
        usable = []
        n = len(positions)
        for idx, (ply, tomove, tps, played) in enumerate(positions):
            if (ply // 2 + 1) <= skip_opening:
                continue
            if idx >= n - 1:
                continue
            usable.append((gid, ply, tps))
        if not usable:
            continue
        random.shuffle(usable)
        out.extend(usable[:per_game])
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--tei", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--topaz-url", required=True)
    p.add_argument("--games", type=int, default=40)
    p.add_argument("--per-game", type=int, default=4)
    p.add_argument("--komi", type=int, default=4)
    p.add_argument("--skip-opening", type=int, default=6)
    p.add_argument("--nodes", type=int, default=10000)
    p.add_argument("--topaz-seconds", type=float, default=3.0)
    p.add_argument("--topaz-threads", type=int, default=4)
    p.add_argument("--multipv", type=int, default=5)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--batch", type=int, default=2,
                   help="Positions analyzed concurrently (Topaz processes)")
    p.add_argument("--out", default="calibration.csv")
    args = p.parse_args()

    samples = sample_positions(args.db, args.games, args.skip_opening,
                               args.komi, args.seed, args.per_game)
    print(f"Sampled {len(samples)} positions from up to {args.games} games.\n")

    eng = TeiEngine(args.tei, args.model, multipv=args.multipv, env=os.environ.copy())
    print(f"Opening {args.batch} Topaz connections...")
    pool = TopazPool(args.topaz_url, size=args.batch, multipv=args.multipv,
                     threads=args.topaz_threads, hash_mb=512, halfkomi=args.komi)

    rows = []
    start = time.time()
    # Process in batches: Topaz runs the batch in parallel, TakZero sequentially.
    for bstart in range(0, len(samples), args.batch):
        batch = samples[bstart:bstart + args.batch]
        tps_list = [s[2] for s in batch]
        tz_all = []
        for t in tps_list:
            try:
                tz_all.append(eng.analyze(t, nodes=args.nodes))
            except Exception:
                eng.restart(); tz_all.append([])
        tp_all = pool.analyze_many(tps_list, seconds=args.topaz_seconds)

        for bi, (gid, ply, tps) in enumerate(batch):
            i = bstart + bi
            res = tz_all[bi] if bi < len(tz_all) else []
            ranked = tp_all[bi] if bi < len(tp_all) else []
            if len(res) < 2 or len(ranked) < 2:
                continue

            tz_w1 = res[0]["win_permille"] / 10.0        # win% for best move
        tz_w2 = res[1]["win_permille"] / 10.0
        tz_gap_pct = tz_w1 - tz_w2                    # win-probability points
        tz_cp1 = res[0].get("cp")                     # TakZero cp = win% - loss%
        tz_cp2 = res[1].get("cp")
        tz_gap_cp = (tz_cp1 - tz_cp2) if (tz_cp1 is not None and tz_cp2 is not None) else None
        tz_second_nodes = res[1].get("nodes", 0)

        tp_cp1 = ranked[0]["cp"]
        tp_cp2 = ranked[1]["cp"]
        tp_gap = tp_cp1 - tp_cp2
        tp_depth = ranked[0]["depth"]

        # Skip forced-win sentinels -- they are not on the positional scale.
        if abs(tp_cp1) >= FORCED_CP or abs(tp_cp2) >= FORCED_CP:
            continue

        if tz_gap_cp is None:
            continue
        rows.append({
            "game_id": gid, "ply": ply,
            "tz_cp": tz_cp1,                    # TakZero cp (= win% - loss%)
            "tz_gap_cp": tz_gap_cp,             # TakZero best-vs-second, IN CP
            "tz_win_pct": round(tz_w1, 1),      # kept for reference
            "tz_gap_pct": round(tz_gap_pct, 1), # kept for reference
            "tz_second_nodes": tz_second_nodes,
            "topaz_cp": tp_cp1,                 # Topaz cp
            "topaz_gap_cp": tp_gap,             # Topaz best-vs-second, IN CP
            "topaz_depth": tp_depth,
            "tps": tps,
        })

        if (i + 1) % 40 == 0:
            el = time.time() - start
            done = i + 1
            rate = done / el if el else 0
            rem = (len(samples) - done) / rate if rate else 0
            print(f"  [{done}/{len(samples)}] {len(rows)} usable | "
                  f"{el/60:.1f} min elapsed, ~{rem/60:.0f} left", flush=True)

    eng.close(); pool.close()

    if not rows:
        print("No usable samples."); return

    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    print(f"\nWrote {args.out} ({len(rows)} samples)\n")

    # ---- 1. Frame of reference: what does each engine's cp mean? ----
    print("=== POSITION EVAL: Topaz cp  vs  TakZero cp  (both mover's perspective) ===")
    print("    (TakZero cp = win% - loss%, so it is bounded roughly -100..+100)")
    buckets = [(-10**9,-400),(-400,-200),(-200,-100),(-100,-50),(-50,-15),
               (-15,15),(15,50),(50,100),(100,200),(200,400),(400,10**9)]
    for lo, hi in buckets:
        sel = [r for r in rows if lo <= r["topaz_cp"] < hi]
        if not sel: continue
        avg_tzcp = sum(r["tz_cp"] for r in sel) / len(sel)
        avg_w = sum(r["tz_win_pct"] for r in sel) / len(sel)
        lab = f"[{lo if lo>-10**8 else '-inf'}, {hi if hi<10**8 else '+inf'})"
        print(f"  Topaz cp {lab:>16}: n={len(sel):4}  "
              f"TakZero cp avg = {avg_tzcp:6.1f}   (win% {avg_w:5.1f})")

    # ---- 2. GAP correspondence, cp to cp ----
    print("\n=== GAP correspondence: TakZero cp gap  ->  Topaz cp gap ===")
    print("    (gap = best move minus second-best move, each on its OWN cp scale)")
    tz_gap_buckets = [(0,10),(10,20),(20,30),(30,50),(50,80),(80,120),(120,10**9)]
    for lo, hi in tz_gap_buckets:
        sel = [r for r in rows if lo <= r["tz_gap_cp"] < hi
               and r["tz_second_nodes"] >= 250]   # trust only real TZ gaps
        if not sel: continue
        gaps = sorted(r["topaz_gap_cp"] for r in sel)
        med = gaps[len(gaps)//2]
        avg = sum(gaps) / len(gaps)
        lab = f"{lo}-{hi if hi<10**8 else '+'}"
        print(f"  TakZero cp gap {lab:>8}: n={len(sel):4}  "
              f"Topaz cp gap  median={med:>6}  mean={avg:>7.0f}")

    # ---- 3. Equivalent thresholds ----
    # Your current TakZero threshold is --gap 25 in WIN% points.
    # In TakZero CP terms that is about 50 (since cp = win - loss ~= 2 x win-gap).
    print("\n=== Equivalent thresholds ===")
    for tz_cp_thresh in (30, 40, 50, 60):
        strong = [r for r in rows if r["tz_gap_cp"] >= tz_cp_thresh
                  and r["tz_second_nodes"] >= 250]
        if not strong:
            continue
        gaps = sorted(r["topaz_gap_cp"] for r in strong)
        med = gaps[len(gaps)//2]
        p25 = gaps[len(gaps)//4]
        print(f"  TakZero cp gap >= {tz_cp_thresh:>3}: n={len(strong):4}  "
              f"Topaz cp gap  p25={p25:>5}  median={med:>5}")
    print()
    print("  NOTE: your existing --gap 25 is in WIN% points; on TakZero's cp scale")
    print("        that is roughly a cp gap of 50 (cp = win% - loss%).")
    print("  -> Pick the Topaz margin from the row matching the TakZero cp gap you want.")


if __name__ == "__main__":
    main()
