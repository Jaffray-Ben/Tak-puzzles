"""
VALIDATE the PTN move applier against the known-good PlayTak replay path.

Method: for real games, replay the game two ways --
  (a) takboard.replay_positions()  : applies PlayTak server moves ('P A6', 'M E1 F1 1')
  (b) ptn_moves.apply_ptn_to_tps() : converts each move to PTN, then applies it
and assert the resulting TPS matches at EVERY ply.

If (b) ever disagrees with (a), the applier is wrong -- and a wrong applier would
silently produce plausible-but-incorrect evaluations, so this must be clean.

Usage:
  python3 validate_ptn.py --db games_anon.db --games 300
"""
import sqlite3, argparse, traceback
from takboard import TakBoard, parse_notation
from playtak_to_ptn import playtak_to_ptn
from ptn_moves import apply_ptn_to_tps

p = argparse.ArgumentParser()
p.add_argument("--db", required=True)
p.add_argument("--games", type=int, default=300)
p.add_argument("--verbose", action="store_true")
args = p.parse_args()

con = sqlite3.connect(args.db)
rows = con.execute(
    "SELECT id, komi, notation FROM games "
    "WHERE size=6 AND notation!='' AND length(notation)>10 "
    "ORDER BY id DESC LIMIT ?", (args.games,)).fetchall()

games = ok_games = 0
plies = ok_plies = 0
mismatches = []
errors = []

for gid, komi, notation in rows:
    games += 1
    try:
        moves = parse_notation(notation)
    except Exception as e:
        errors.append((gid, "parse_notation", str(e)))
        continue

    board = TakBoard(size=6, komi=komi or 0)
    game_ok = True
    for mv in moves:
        tps_before = board.to_tps()
        ptn = playtak_to_ptn(mv)
        if ptn is None:
            errors.append((gid, "playtak_to_ptn", mv))
            game_ok = False
            break

        # (a) ground truth: apply the PlayTak move
        try:
            board.apply_move(mv)
        except Exception as e:
            errors.append((gid, "takboard.apply_move", f"{mv}: {e}"))
            game_ok = False
            break
        truth = board.to_tps()

        # (b) our applier: apply the PTN move to the TPS from before
        try:
            mine = apply_ptn_to_tps(tps_before, ptn)
        except Exception as e:
            errors.append((gid, "apply_ptn", f"{ptn} ({mv}) from {tps_before}: {e}"))
            game_ok = False
            break

        plies += 1
        if mine == truth:
            ok_plies += 1
        else:
            game_ok = False
            mismatches.append({
                "game": gid, "playtak": mv, "ptn": ptn,
                "from": tps_before, "expected": truth, "got": mine,
            })
            if len(mismatches) >= 8:
                break
    if game_ok:
        ok_games += 1
    if len(mismatches) >= 8:
        break

print(f"Games replayed : {games}   fully correct: {ok_games}")
print(f"Plies compared : {plies}   matching TPS : {ok_plies}")
print()

if errors:
    print(f"ERRORS ({len(errors)}), first 8:")
    for gid, where, what in errors[:8]:
        print(f"  game {gid}  [{where}]  {what}")
    print()

if mismatches:
    print(f"TPS MISMATCHES ({len(mismatches)}), first few:")
    for m in mismatches[:5]:
        print(f"  game {m['game']}  playtak={m['playtak']}  ptn={m['ptn']}")
        print(f"    from     : {m['from']}")
        print(f"    expected : {m['expected']}")
        print(f"    got      : {m['got']}")
        print()
    print("=> The PTN applier is NOT correct. Do not use it for play-and-evaluate.")
elif plies and not errors:
    print("*** ALL PLIES MATCH -- the PTN applier is correct. ***")
elif plies:
    print("All compared plies match, but there were errors above (see list).")
