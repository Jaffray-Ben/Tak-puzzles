"""
Cross-check agreement puzzles against the existing TINUE puzzle set, so a position
that is already a tinue puzzle doesn't also show up here (Boris's point #36:
"you're also running topaz tinue, so cross check between lists").

The tinue DB (C:\\tak-puzzles\\puzzles.db) stores positions in a `tps` column.
We match on a NORMALIZED board key so trivial TPS formatting differences don't
cause misses.

Two ways to use it:
  * As a live filter DURING mining/resolving (pass the tinue db path) -- a match
    is dropped before it's ever stored.
  * As a post-hoc cleaner on an existing agree2.db (prune_existing).

Matching key: the board layout + side to move. We deliberately IGNORE the move
number (a tinue and an agreement puzzle at the same board state are the same
position regardless of the move counter), but you can include it with strict=True.
"""

import sqlite3


def board_key(tps, strict=False):
    """Normalize a TPS to a comparison key: 'board side' (+ movenum if strict)."""
    if not tps:
        return None
    parts = tps.strip().split()
    if len(parts) < 2:
        return None
    board, side = parts[0], parts[1]
    # normalize empty-run spellings: 'x1'  -> 'x'  (both mean one empty square)
    board = board.replace("x1,", "x,")
    if board.endswith("x1"):
        board = board[:-2] + "x"
    if strict and len(parts) >= 3:
        return f"{board} {side} {parts[2]}"
    return f"{board} {side}"


def load_tinue_keys(tinue_db, strict=False):
    """Return a set of normalized keys for every position in the tinue DB."""
    keys = set()
    con = sqlite3.connect(tinue_db)
    try:
        rows = con.execute("SELECT tps FROM puzzles").fetchall()
    except sqlite3.OperationalError:
        # some builds name the table differently; try a generic scan
        rows = []
        for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            try:
                rows += con.execute(f"SELECT tps FROM {name}").fetchall()
            except sqlite3.OperationalError:
                pass
    con.close()
    for (tps,) in rows:
        k = board_key(tps, strict=strict)
        if k:
            keys.add(k)
    return keys


def is_tinue(tps, tinue_keys, strict=False):
    """True if this position is already in the tinue set."""
    return board_key(tps, strict=strict) in tinue_keys


def prune_existing(agree_db, tinue_db, strict=False):
    """Remove agreement puzzles whose position is already a tinue puzzle.
    Returns (removed, remaining)."""
    keys = load_tinue_keys(tinue_db, strict=strict)
    con = sqlite3.connect(agree_db)
    rows = con.execute("SELECT id, tps FROM puzzles").fetchall()
    to_del = [pid for pid, tps in rows if is_tinue(tps, keys, strict=strict)]
    for pid in to_del:
        con.execute("DELETE FROM puzzles WHERE id=?", (pid,))
    con.commit()
    remaining = con.execute("SELECT COUNT(*) FROM puzzles").fetchone()[0]
    con.close()
    return len(to_del), remaining


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Cross-check agreement puzzles vs tinue set")
    p.add_argument("--agree-db", default="agree2.db")
    p.add_argument("--tinue-db", required=True,
                   help="Path to the tinue puzzles.db (e.g. /mnt/c/tak-puzzles/puzzles.db)")
    p.add_argument("--strict", action="store_true",
                   help="Also require the move number to match (default: ignore it)")
    p.add_argument("--dry-run", action="store_true",
                   help="Report how many WOULD be removed, without deleting")
    a = p.parse_args()

    keys = load_tinue_keys(a.tinue_db, strict=a.strict)
    print(f"Tinue set: {len(keys)} unique positions")

    if a.dry_run:
        con = sqlite3.connect(a.agree_db)
        rows = con.execute("SELECT id, tps, category FROM puzzles").fetchall()
        hits = [(pid, cat) for pid, tps, cat in rows if is_tinue(tps, keys, strict=a.strict)]
        print(f"Would remove {len(hits)} of {len(rows)} agreement puzzles:")
        from collections import Counter
        for cat, n in Counter(c for _, c in hits).items():
            print(f"  {cat}: {n}")
    else:
        removed, remaining = prune_existing(a.agree_db, a.tinue_db, strict=a.strict)
        print(f"Removed {removed} puzzles already in the tinue set. {remaining} remain.")
