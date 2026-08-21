"""
Serve a random forced-win puzzle from the mined puzzle database.
The !puzzle equivalent.

Usage:
  python get_puzzle.py --db puzzles.db
  python get_puzzle.py --db puzzles.db --min-ply 5 --max-ply 9
  python get_puzzle.py --db puzzles.db --source my-games
  python get_puzzle.py --db puzzles.db --id 42        # specific puzzle by id
  python get_puzzle.py --db puzzles.db --stats        # show database stats
"""

import sqlite3
import argparse
import random
import sys
import urllib.parse


def ptn_ninja_link(tps, size=6, to_move=None, ply=None):
    """Build a ptn.ninja link that opens the given TPS position.
    PTN Ninja loads a game from URL-encoded PTN text containing a TPS header."""
    ptn = f'[Size "{size}"]\n[TPS "{tps}"]\n'
    encoded = urllib.parse.quote(ptn, safe='')
    return f"https://ptn.ninja/{encoded}&disableBoard=false&name=Tinue+Puzzle"


def show_stats(con):
    total = con.execute("SELECT COUNT(*) FROM puzzles").fetchone()[0]
    print(f"Total puzzles: {total}\n")
    print("By source:")
    for src, n in con.execute(
        "SELECT source, COUNT(*) AS c FROM puzzles GROUP BY source ORDER BY c DESC"
    ):
        print(f"  {src}: {n}")
    print("\nBy solution depth (ply):")
    for ply, n in con.execute(
        "SELECT solution_ply, COUNT(*) FROM puzzles GROUP BY solution_ply ORDER BY solution_ply"
    ):
        print(f"  {ply} ply: {n}")


def get_puzzle(con, args):
    clauses = []
    params = []
    if args.min_ply:
        clauses.append("solution_ply >= ?")
        params.append(args.min_ply)
    if args.max_ply:
        clauses.append("solution_ply <= ?")
        params.append(args.max_ply)
    if args.source:
        clauses.append("source = ?")
        params.append(args.source)
    if args.id:
        clauses.append("id = ?")
        params.append(args.id)

    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = list(con.execute(
        f"SELECT id, tps, to_move, solution_ply, source, game_id, "
        f"player_white, player_black, game_result, move_number "
        f"FROM puzzles{where}", params
    ))
    if not rows:
        print("No puzzles match those filters.")
        return

    row = rows[0] if args.id else random.choice(rows)
    (pid, tps, to_move, sol_ply, source, game_id,
     pw, pb, result, move_number) = row

    side = "White" if to_move == 'w' else "Black"
    print(f"=== Puzzle #{pid} ===")
    print(f"{side} to move and force a win.")
    print(f"Forced win in {sol_ply} ply.")
    print()
    print(f"TPS: {tps}")
    print()
    print(f"Open in PTN Ninja:")
    print(f"  {ptn_ninja_link(tps)}")
    print()
    print(f"From game #{game_id}: {pw} vs {pb} ({result}), move {move_number}")
    print(f"Source batch: {source}")


def main():
    p = argparse.ArgumentParser(description="Serve a random tinue puzzle")
    p.add_argument("--db", default="puzzles.db", help="Puzzle database path")
    p.add_argument("--min-ply", type=int, help="Minimum solution depth")
    p.add_argument("--max-ply", type=int, help="Maximum solution depth")
    p.add_argument("--source", help="Filter by source batch")
    p.add_argument("--id", type=int, help="Get a specific puzzle by id")
    p.add_argument("--stats", action="store_true", help="Show database statistics")
    args = p.parse_args()

    con = sqlite3.connect(args.db)
    if args.stats:
        show_stats(con)
    else:
        get_puzzle(con, args)


if __name__ == "__main__":
    main()
