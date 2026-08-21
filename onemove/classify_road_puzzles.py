"""Tag puzzles in verified.db by road triviality - engine-free, read-only by default.

  win-in-1      : side to move can complete a road immediately (best move is
                  probably just... the road)
  road-defense  : opponent threatens >=1 immediate road; the only-move is
                  (likely) the forced block. N = number of distinct road threats.
  positional    : neither - the interesting kind.

Usage:
  python3 classify_road_puzzles.py --db verified.db            # report only
  python3 classify_road_puzzles.py --db verified.db --write    # add road_tag col
The same classify_position() call is importable by a future miner as a
mining-time filter."""
import sqlite3, argparse
from tak_roads import classify_position

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="verified.db")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    con = sqlite3.connect(a.db if a.write else f"file:{a.db}?mode=ro",
                          uri=not a.write)
    con.row_factory = sqlite3.Row
    rows = list(con.execute(
        "SELECT id, tps, category, recovered, verified, best_move, played_move "
        "FROM puzzles ORDER BY game_id DESC, ply_key"))
    if a.write:
        try: con.execute("ALTER TABLE puzzles ADD COLUMN road_tag TEXT")
        except sqlite3.OperationalError: pass
    tally = {}
    print(f"{'id':>4} {'category':<14} {'ver':<4} {'tag':<16} best / played / threats")
    for p in rows:
        c = classify_position(p["tps"])
        tag = ("win-in-1" if c["win_in_1"] else
               f"road-defense({c['opp_threats']})" if c["opp_threats"] else
               "positional")
        base = tag.split("(")[0]
        key = (p["category"], base)
        tally[key] = tally.get(key, 0) + 1
        ver = {1:"ok", 0:"FAIL", None:"pend"}[p["verified"]]
        thr = ",".join(c["opp_threat_moves"]) if c["opp_threat_moves"] else "-"
        print(f"{p['id']:>4} {p['category']:<14} {ver:<4} {tag:<16} "
              f"{p['best_move']} / {p['played_move']} / {thr}")
        if a.write:
            con.execute("UPDATE puzzles SET road_tag=? WHERE id=?", (tag, p["id"]))
    if a.write: con.commit()
    print("\nsummary (category x tag):")
    for (cat, tag), n in sorted(tally.items()):
        print(f"  {cat:<14} {tag:<13} {n}")

if __name__ == "__main__":
    main()
