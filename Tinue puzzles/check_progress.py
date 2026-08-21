import sqlite3, sys
db = sys.argv[1] if len(sys.argv) > 1 else "puzzles.db"
source = sys.argv[2] if len(sys.argv) > 2 else "playtak-all"
c = sqlite3.connect(db)

done = c.execute("SELECT COUNT(*) FROM processed_games WHERE source = ?", (source,)).fetchone()[0]
puzzles = c.execute("SELECT COUNT(*) FROM puzzles WHERE source = ?", (source,)).fetchone()[0]

print(f"Source: {source}")
print(f"  Games processed: {done}")
print(f"  Puzzles found:   {puzzles}")
if done:
    print(f"  Avg puzzles/game: {puzzles/done:.2f}")
