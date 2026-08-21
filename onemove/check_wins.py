"""For every proof_sweep 'win' verdict, show what the MINED eval said versus what
the proof search found - answers "how badly did mining undersell these?"

    python3 check_wins.py --db tp_final.db --sweep-db proof_sweep.db
"""
import sqlite3, argparse

try:
    from eval_scale import topaz_to_u, CERTAIN_WIN_U
except ImportError:
    def topaz_to_u(cp): return max(-100.0, min(100.0, 200/(1+10**(-cp/130))-100))
    CERTAIN_WIN_U = 94.0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tp_final.db")
    ap.add_argument("--sweep-db", default="proof_sweep.db")
    a = ap.parse_args()

    ev = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    sw = sqlite3.connect(f"file:{a.sweep_db}?mode=ro", uri=True)
    has_road_col = "road_threats" in {r[1] for r in
                                      ev.execute("PRAGMA table_info(evals)")}

    wins = list(sw.execute(
        "SELECT source, game_id, ply, cp, secs FROM proof_sweep WHERE verdict='win'"))
    print(f"{len(wins)} proof-confirmed wins\n")

    already_caught = 0   # mined eval was already above the certain-win bar
    undersold = []       # mined eval was NOT certain-win, but proof found forced
    road_overlap = 0     # win ALSO tagged road-defense (opponent threatened a road)

    for src, gid, ply, sweep_cp, secs in wins:
        cols = "best_cp, gap_u, depth" + (", road_threats" if has_road_col else "")
        row = ev.execute(
            f"SELECT {cols} FROM evals WHERE source=? AND game_id=? AND ply=?",
            (src, gid, ply)).fetchone()
        if not row:
            continue
        bcp, gap, depth = row[0], row[1], row[2]
        road = row[3] if has_road_col and len(row) > 3 else None
        if road:
            road_overlap += 1
        mined_u = topaz_to_u(bcp) if bcp is not None else None
        if mined_u is not None and mined_u > CERTAIN_WIN_U:
            already_caught += 1
        else:
            undersold.append((gid, ply, bcp, mined_u, depth, secs, road))

    print(f"already excluded by certain-win filter: {already_caught}")
    print(f"genuinely missed (mined eval looked ordinary, proof found forced): "
          f"{len(undersold)}")
    if has_road_col:
        print(f"of ALL wins, also tagged road-defense (opponent threatened a road): "
              f"{road_overlap}/{len(wins)} ({100*road_overlap/max(len(wins),1):.0f}%)")
        print("-> if this is high, 'win' isn't a separate 'find the attack' class;\n"
              "   it's the subset of road-defense puzzles that also happen to be\n"
              "   provably won once defended correctly - real content, not filler.")
    print()

    if undersold:
        print(f"{'game.ply':<14}{'mined cp':>10}{'mined u':>10}{'depth':>8}{'proved in':>10}{'road?':>7}")
        for gid, ply, bcp, mu, depth, secs, road in sorted(undersold, key=lambda r: -(r[3] or -999))[:20]:
            print(f"{f'{gid}.{ply}':<14}{bcp!s:>10}{f'{mu:.0f}u' if mu is not None else '-':>10}"
                  f"{depth!s:>8}{f'{secs}s':>10}{('yes' if road else 'no'):>7}")
        if len(undersold) > 20:
            print(f"  ... and {len(undersold)-20} more")

if __name__ == "__main__":
    main()
