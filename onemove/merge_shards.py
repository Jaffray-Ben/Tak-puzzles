"""Merge shard DBs (and optionally an existing canonical DB) into ONE new db.

Design points that matter for this project:
  * INPUTS ARE OPENED READ-ONLY. The output is always a NEW file; --force only
    permits overwriting the output, never an input. Your tp_deep.db can safely
    be passed as --base and will not be touched.
  * ADDITIVE + IDEMPOTENT. evals key on (source, game_id, ply) and
    processed_games on (source, game_id), so merging the same shard twice, or
    re-merging months later with new shards, converges to the same result.
  * SCHEMA-TOLERANT. Inputs mined by older versions (missing deep / played_cp /
    played_rank / road_threats / found_in_game) merge fine; absent columns
    become NULL.
  * CONFLICT RULE. If two inputs hold the same position, the DEEPER search wins
    (higher depth), else the later input wins. Lets you re-mine a slice at
    higher seconds and merge it over the old rows without losing anything else.

Usage:
  python3 merge_shards.py --out tp_all.db shard_*.db
  python3 merge_shards.py --out tp_all_v2.db --base tp_all.db newshard_*.db
"""
import sqlite3, argparse, os, sys, glob

COLS = ["source", "game_id", "ply", "tps", "to_move", "played_move", "move_number",
        "player_white", "player_black", "game_date", "game_result", "flagged",
        "valid", "best_move", "best_cp", "second_cp", "gap_u", "depth",
        "road_threats", "found_in_game", "deep", "played_cp", "played_rank"]

def init_out(path):
    con = sqlite3.connect(path)
    con.execute(f"""CREATE TABLE IF NOT EXISTS evals (
        {', '.join(c + (' INTEGER' if c not in
                        ('source','tps','to_move','played_move','player_white',
                         'player_black','game_result','best_move') else ' TEXT')
                   for c in COLS)},
        PRIMARY KEY (source, game_id, ply))""")
    con.execute("""CREATE TABLE IF NOT EXISTS processed_games (
        source TEXT, game_id INTEGER, PRIMARY KEY (source, game_id))""")
    con.commit()
    return con

def merge_one(out, path, label):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    have = [r[1] for r in con.execute("PRAGMA table_info(evals)")]
    if not have:
        print(f"  {label}: no evals table, skipped"); con.close(); return 0, 0
    use = [c for c in COLS if c in have]
    sel = ", ".join(use)
    ins_cols = ", ".join(use)
    marks = ",".join("?" * len(use))
    n_new = n_kept = 0
    depth_i = use.index("depth") if "depth" in use else None
    for row in con.execute(f"SELECT {sel} FROM evals"):
        key = (row[use.index("source")], row[use.index("game_id")], row[use.index("ply")])
        cur = out.execute("SELECT depth FROM evals WHERE source=? AND game_id=? AND ply=?",
                          key).fetchone()
        if cur is not None:
            old_d = cur[0] if cur[0] is not None else -1
            new_d = row[depth_i] if depth_i is not None and row[depth_i] is not None else -1
            if new_d < old_d:
                n_kept += 1; continue
        out.execute(f"INSERT OR REPLACE INTO evals ({ins_cols}) VALUES ({marks})", row)
        n_new += 1
    ng = 0
    for r in con.execute("SELECT source, game_id FROM processed_games"):
        out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", r)
        ng += 1
    con.close()
    out.commit()
    print(f"  {label}: {n_new} rows written, {n_kept} kept (deeper already present), "
          f"{ng} processed_games")
    return n_new, ng

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shards", nargs="*", help="shard db paths (globs ok)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", help="existing canonical db to fold in first (read-only)")
    ap.add_argument("--force", action="store_true", help="allow overwriting --out")
    a = ap.parse_args()

    paths = []
    for s in a.shards:
        paths.extend(sorted(glob.glob(s)) if any(ch in s for ch in "*?[") else [s])
    if a.base and os.path.abspath(a.base) == os.path.abspath(a.out):
        sys.exit("--base and --out must differ (inputs are never modified)")
    for p in paths:
        if os.path.abspath(p) == os.path.abspath(a.out):
            sys.exit(f"shard {p} is also --out; refusing")
        if not os.path.exists(p):
            sys.exit(f"shard not found: {p}")
    if os.path.exists(a.out) and not a.force:
        sys.exit(f"{a.out} exists; pass --force to overwrite (inputs stay safe)")
    if os.path.exists(a.out) and a.force:
        os.remove(a.out)

    out = init_out(a.out)
    print(f"merging -> {a.out}")
    if a.base:
        merge_one(out, a.base, f"base {a.base}")
    for p in paths:
        merge_one(out, p, os.path.basename(p))
    n = out.execute("SELECT COUNT(*) FROM evals").fetchone()[0]
    g = out.execute("SELECT COUNT(*) FROM processed_games").fetchone()[0]
    f = out.execute("SELECT COUNT(*) FROM evals WHERE flagged=1").fetchone()[0]
    d = out.execute("SELECT AVG(depth) FROM evals WHERE depth IS NOT NULL").fetchone()[0]
    out.commit(); out.close()
    print(f"done: {n} positions, {g} games, {f} flagged, avg depth {d:.1f}" if d
          else f"done: {n} positions, {g} games, {f} flagged")

if __name__ == "__main__":
    main()
