import sqlite3, sys
db = sys.argv[1] if len(sys.argv)>1 else "games_anon.db"
c = sqlite3.connect(db)
print("Capstone distribution for 6x6 komi-2 (komi=4 half) road games:")
for row in c.execute("""
  SELECT capstones, COUNT(*) AS n FROM games
  WHERE size=6 AND komi=4 AND notation!='' AND (result='R-0' OR result='0-R')
  GROUP BY capstones ORDER BY n DESC
"""):
    print(f"  capstones={row[0]}: {row[1]}")
print("\n(Standard 6x6 = 1 cap. capstones=-1 usually means 'default'=1.)")
