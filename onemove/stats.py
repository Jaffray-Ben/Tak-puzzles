import sqlite3, sys
db = sys.argv[1] if len(sys.argv)>1 else "onemove.db"
c = sqlite3.connect(db)
total = c.execute("SELECT COUNT(*) FROM puzzles").fetchone()[0]
print(f"Total only-move puzzles: {total}\n")
print("By source:")
for s,n in c.execute("SELECT source, COUNT(*) AS n FROM puzzles GROUP BY source ORDER BY n DESC"):
    print(f"  {s}: {n}")
print("\nBy sharpness (win% gap best->2nd, mover's perspective):")
for lo,hi,label in [(250,400,'moderate (25-40%)'),(400,600,'sharp (40-60%)'),(600,1001,'very sharp (60%+)')]:
    n = c.execute("SELECT COUNT(*) FROM puzzles WHERE gap>=? AND gap<?", (lo,hi)).fetchone()[0]
    print(f"  {label}: {n}")
try:
    done = c.execute("SELECT source, COUNT(*) AS n FROM processed_games GROUP BY source").fetchall()
    print("\nGames processed:")
    for s,n in done: print(f"  {s}: {n}")
except Exception: pass
