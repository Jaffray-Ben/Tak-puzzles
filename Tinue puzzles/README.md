# Tak Tinue Puzzle Generator

Mines forced-win (tinue) puzzles from the PlayTak games database using Topaz's
proof-number solver, then serves random puzzles like the Topaz bot's `!puzzle`.

## Files
- `takboard.py` — replays PlayTak server notation and converts to TPS (the engine)
- `mine_puzzles.py` — walks games, calls Topaz to find tinues, builds a puzzle DB
- `get_puzzle.py` — serves a random puzzle from the DB
- `dump_schema.py` / `peek_games.py` — helpers for inspecting the games DB

## Setup
1. Extract `games_anon.db.gz` → `games_anon.db`
2. Make sure Topaz is built at e.g. `C:\topaz-tak-main\target\release\topaz.exe`
3. Put all these scripts in one folder.

## Step 1 — Validate first (important!)
Confirm the TPS conversion is accepted by Topaz before a long run:
```
python mine_puzzles.py --db games_anon.db --topaz "C:\topaz-tak-main\target\release\topaz.exe" --validate
```
You want to see "✓ Topaz accepted the position" for each test.

## Step 2 — Mine puzzles
Start small to gauge speed (e.g. 50 games):
```
python mine_puzzles.py --db games_anon.db --topaz "C:\topaz-tak-main\target\release\topaz.exe" --out puzzles.db --source playtak-all --komi 2 --result road --limit 50
```
Then run the full batch by removing `--limit`.

### Useful batch variations
All 6x6 komi-2 road wins (the main set):
```
... --source playtak-all --komi 2 --result road
```
Only your games:
```
... --source my-games --player YourPlaytakName
```
Rated human games only (skip bots):
```
... --source humans --rated-only --exclude-bots --komi 2 --result road
```

All batches can write to the SAME `--out puzzles.db`; they're kept separate by
their `--source` tag.

## Step 3 — Get a puzzle
```
python get_puzzle.py --db puzzles.db                  # random
python get_puzzle.py --db puzzles.db --min-ply 5       # harder puzzles
python get_puzzle.py --db puzzles.db --source my-games # from a batch
python get_puzzle.py --db puzzles.db --stats           # see counts by source/depth
```
Each puzzle prints the TPS, a ptn.ninja link, and which game it came from.

## Tuning
- `--min-ply N` (mining): minimum forced-win depth to keep. Default 3 (skips
  trivial 1-ply road completions).
- `--nodes N` (mining): Topaz search budget per position. Higher = finds deeper
  tinues but slower. Default 100000.

## Notes
- Only the side that was to move in the actual game is checked (each puzzle is a
  real decision a player faced).
- Consecutive identical tinues (a tinue missed for several moves) are deduplicated
  to the first occurrence.
- The same position appearing in different games is kept (tagged per source).
