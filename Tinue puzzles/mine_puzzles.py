"""
Mine forced-win (tinue) puzzles from the PlayTak games database using Topaz.

Workflow:
  1. Reads games from the PlayTak SQLite DB (games_anon.db).
  2. Filters by size/komi/result/players/date as requested.
  3. Replays each game, and at each position where it's the to-move
     player's turn, calls `topaz tinue` to check for a forced win.
  4. Records hits (>= min ply solution) into a puzzle database, tagged by source.

Dedup: skips a tinue if the IDENTICAL tinue persisted from the previous
position in the same game (same solution depth and side) to avoid the
"missed tinue repeated for many moves" problem.

Usage examples:
  # Validate the TPS converter against Topaz on a few games (do this FIRST):
  python mine_puzzles.py --db games_anon.db --topaz "C:\\topaz-tak-main\\target\\release\\topaz.exe" --validate

  # Mine all 6x6 komi-2 road-win games:
  python mine_puzzles.py --db games_anon.db --topaz "C:\\...\\topaz.exe" \
      --out puzzles.db --source playtak-all --komi 2 --result road

  # Mine only your games:
  python mine_puzzles.py --db games_anon.db --topaz "C:\\...\\topaz.exe" \
      --out puzzles.db --source my-games --player YourName

  # Mine only rated human games (exclude bots by name list):
  python mine_puzzles.py --db games_anon.db --topaz "C:\\...\\topaz.exe" \
      --out puzzles.db --source humans --rated-only --exclude-bots
"""

import sqlite3
import subprocess
import argparse
import sys
import os
import re
import time

from takboard import replay_positions

# Known bot account names on PlayTak (verified + historical). Bot names on
# PlayTak conventionally end in "Bot", which we also catch heuristically below.
KNOWN_BOTS = {
    # Taktician family
    "TakticianBot", "TakticianBot_5x5", "FriendlyBot", "FPABot",
    # Tiltak family (Morten Lohne) — strongest bots
    "Tiltak", "TiltakBot", "TiltakBot_6s", "AaaarghBot",
    # Takkerus / cutak
    "Takkerus", "TakkerusAI", "cutak_bot", "CutakBot",
    # Community bots
    "CrumBot", "kriTakBot", "ShlktBot", "BeginnerBot", "IntuitionBot",
    "FlatImproved", "Takky", "AlphaTakBot_5x5", "AlphaBot",
    "TakkenBot", "TakkenBot_6s", "Slate", "Topaz_Bot", "TakZero_Bot",
    "robocrab", "verekai",
}


def is_bot(name):
    """Heuristic: known bot, or name ends in 'Bot' / 'bot' / contains '_bot'."""
    if not name:
        return False
    if name in KNOWN_BOTS:
        return True
    low = name.lower()
    return low.endswith("bot") or "_bot" in low

TINUE_RE = re.compile(r'Tinue Found!')
NO_TINUE_RE = re.compile(r'No Tinue Found\.')


def init_puzzle_db(path):
    con = sqlite3.connect(path)
    con.execute("""
        CREATE TABLE IF NOT EXISTS puzzles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tps TEXT NOT NULL,
            to_move TEXT NOT NULL,
            solution_ply INTEGER NOT NULL,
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
    con.execute("CREATE INDEX IF NOT EXISTS idx_ply ON puzzles(solution_ply)")
    # Track which (source, game_id) pairs have been fully processed, for resume.
    con.execute("""
        CREATE TABLE IF NOT EXISTS processed_games (
            source TEXT NOT NULL,
            game_id INTEGER NOT NULL,
            PRIMARY KEY (source, game_id)
        )
    """)
    con.commit()
    return con


def run_topaz_tinue(topaz_path, tps, defender_to_move, node_limit):
    """Call topaz tinue on a TPS. Returns (is_tinue, solution_ply) or (False, 0)."""
    board_part, side, movenum = tps.rsplit(' ', 2)
    args = [topaz_path, "tinue", "-i", "-n", str(node_limit), board_part, side, movenum]
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=60,
            input="-q\n"
        )
        out = proc.stdout
        if TINUE_RE.search(out):
            # Solution PV is strictly the lines between "Tinue Found!" and "Done in".
            sol_lines = []
            capture = False
            found_done = False
            for line in out.splitlines():
                if 'Tinue Found!' in line:
                    capture = True
                    continue
                if capture:
                    if line.startswith('Done in'):
                        found_done = True
                        break
                    token = line.strip()
                    # A valid PTN move token: optional lead digit (carry),
                    # square, optional direction/spread/stone markers.
                    if re.fullmatch(r'[1-8]?[a-f][1-8][+\-<>]?[1-8]*[CSW]?', token) \
                       or re.fullmatch(r'[CS]?[a-f][1-8]', token):
                        sol_lines.append(token)
                    elif token == '':
                        continue
                    else:
                        # Unexpected line inside the solution block — bail out
                        # rather than miscount (prevents bogus huge ply counts).
                        return False, 0
            # Require we actually saw the closing "Done in" marker and a sane PV.
            if not found_done or not sol_lines or len(sol_lines) > 40:
                return False, 0
            return True, len(sol_lines)
        return False, 0
    except subprocess.TimeoutExpired:
        return False, 0
    except Exception as e:
        print(f"  topaz error: {e}", file=sys.stderr)
        return False, 0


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
        clauses.append("komi = ?")
        params.append(args.komi)
    if args.rated_only:
        clauses.append("unrated = 0")
    if args.player:
        clauses.append("(player_white = ? OR player_black = ?)")
        params.extend([args.player, args.player])
    if args.min_date:
        clauses.append("date >= ?")
        params.append(args.min_date)

    where = " AND ".join(clauses)
    rfilter = result_filter_clause(args.result)
    q = f"""
        SELECT id, komi, result, player_white, player_black, date, notation
        FROM games
        WHERE {where} {rfilter}
        ORDER BY id
    """
    if args.limit:
        q += f" LIMIT {args.limit}"
    return con.execute(q, params)


def mine(args):
    src_con = sqlite3.connect(args.db)
    out_con = init_puzzle_db(args.out)

    games = list(select_games(src_con, args))
    # Resume: skip games already processed for this source tag.
    done = set(
        row[0] for row in out_con.execute(
            "SELECT game_id FROM processed_games WHERE source = ?", (args.source,)
        )
    )
    if done:
        before = len(games)
        games = [g for g in games if g[0] not in done]
        print(f"Resuming: {len(done)} games already done, {len(games)} of {before} remaining.")
    print(f"Selected {len(games)} games to mine.")
    if not games:
        print("Nothing left to mine for this source.")
        return

    total_puzzles = 0
    start = time.time()

    for gi, (gid, komi, result, pw, pb, gdate, notation) in enumerate(games):
        if args.exclude_bots and (is_bot(pw) or is_bot(pb)):
            continue

        prev_tinue_sig = None
        try:
            positions = list(replay_positions(notation, size=6, komi=komi or 0))
        except Exception as e:
            # Skip games that fail to replay (corrupt/unusual notation)
            if args.verbose:
                print(f"  [game {gid}] replay failed: {e}")
            continue

        for (ply, tomove, tps) in positions:
            # Only check the side that was to move in the actual game.
            # (That's exactly the side `tomove` — the player about to act.)
            is_tinue, sol_ply = run_topaz_tinue(
                args.topaz, tps, defender_to_move=False, node_limit=args.nodes
            )
            if is_tinue and sol_ply >= args.min_ply:
                sig = (tomove, sol_ply)
                # Dedup: same tinue persisting from previous position
                if sig == prev_tinue_sig:
                    continue
                prev_tinue_sig = sig
                move_number = ply // 2 + 1
                out_con.execute(
                    """INSERT INTO puzzles
                       (tps, to_move, solution_ply, source, game_id,
                        player_white, player_black, game_date, game_result, move_number)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (tps, tomove, sol_ply, args.source, gid, pw, pb, gdate, result, move_number)
                )
                total_puzzles += 1
            else:
                prev_tinue_sig = None

        # Mark this game as fully processed (for resume).
        out_con.execute(
            "INSERT OR IGNORE INTO processed_games (source, game_id) VALUES (?, ?)",
            (args.source, gid)
        )

        if (gi + 1) % 25 == 0:
            out_con.commit()
            elapsed = time.time() - start
            rate = (gi + 1) / elapsed
            remaining = (len(games) - gi - 1) / rate if rate > 0 else 0
            print(f"  [{gi+1}/{len(games)}] {total_puzzles} puzzles found "
                  f"| {rate:.1f} games/s | ~{remaining/60:.0f} min left")

    out_con.commit()
    elapsed = time.time() - start
    print(f"\nDone. {total_puzzles} puzzles from {len(games)} games in {elapsed/60:.1f} min.")
    print(f"Saved to {args.out} (source tag: {args.source})")


def validate(args):
    """Run a few games through replay + topaz to confirm TPS is accepted."""
    src_con = sqlite3.connect(args.db)
    games = list(src_con.execute(
        "SELECT id, notation FROM games WHERE size=6 AND notation!='' "
        "AND length(notation) > 40 LIMIT 3"
    ))
    print("Validating TPS conversion against Topaz...\n")
    for gid, notation in games:
        positions = list(replay_positions(notation, size=6))
        # Test a midgame position
        ply, tomove, tps = positions[len(positions) // 2]
        board_part, side, movenum = tps.rsplit(' ', 2)
        print(f"Game {gid}, midgame TPS:\n  {tps}")
        args_list = [args.topaz, "tinue", "-i", "-n", "1000", board_part, side, movenum]
        try:
            proc = subprocess.run(args_list, capture_output=True, text=True,
                                  timeout=30, input="-q\n")
            if "panic" in proc.stderr.lower() or "invalid" in proc.stderr.lower() or "error" in (proc.stderr or "").lower():
                print(f"  ⚠ Topaz reported a problem:\n{proc.stderr[:300]}")
            elif "Tinue Found!" in proc.stdout or "No Tinue Found" in proc.stdout:
                print(f"  ✓ Topaz accepted the position (returned a tinue verdict).")
            else:
                print(f"  ? Unexpected output:\n  stdout: {proc.stdout[:200]}\n  stderr: {proc.stderr[:200]}")
        except Exception as e:
            print(f"  ✗ Failed: {e}")
        print()
    print("If all positions were accepted, the converter is good. Run without --validate to mine.")


def main():
    p = argparse.ArgumentParser(description="Mine tinue puzzles from PlayTak DB using Topaz")
    p.add_argument("--db", required=True, help="Path to games_anon.db")
    p.add_argument("--topaz", required=True, help="Path to topaz.exe")
    p.add_argument("--out", default="puzzles.db", help="Output puzzle database")
    p.add_argument("--source", default="batch", help="Source tag for this batch")
    p.add_argument("--komi", type=int, default=None, help="Filter by komi (e.g. 2)")
    p.add_argument("--result", choices=["road", "flat", "any-win", "all"],
                   default="road", help="Filter by game result type")
    p.add_argument("--player", help="Only games with this player")
    p.add_argument("--rated-only", action="store_true", help="Exclude unrated games")
    p.add_argument("--exclude-bots", action="store_true", help="Exclude known bot accounts")
    p.add_argument("--min-date", type=int, help="Min date (ms epoch)")
    p.add_argument("--min-ply", type=int, default=3, help="Min solution ply to keep (default 3)")
    p.add_argument("--nodes", type=int, default=100000, help="Topaz node limit per position")
    p.add_argument("--limit", type=int, help="Max games to process (for testing)")
    p.add_argument("--validate", action="store_true", help="Validate TPS against Topaz and exit")
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args()

    if args.validate:
        validate(args)
    else:
        mine(args)


if __name__ == "__main__":
    main()
