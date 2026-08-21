import sqlite3, sys
db = sys.argv[1] if len(sys.argv) > 1 else "games_anon.db"
c = sqlite3.connect(db)

def count(where):
    return c.execute(f"SELECT COUNT(*) FROM games WHERE {where}").fetchone()[0]

print("Total games in DB:        ", count("1=1"))
print("size=6:                   ", count("size=6"))
print("size=6, has notation:     ", count("size=6 AND notation!=''"))
print()
print("--- komi distribution for 6x6 games with notation ---")
for row in c.execute("SELECT komi, COUNT(*) AS cnt FROM games WHERE size=6 AND notation!='' GROUP BY komi ORDER BY cnt DESC LIMIT 12"):
    print(f"  komi {row[0]}: {row[1]}")
print()
print("--- result distribution for 6x6 games with notation ---")
for row in c.execute("SELECT result, COUNT(*) AS cnt FROM games WHERE size=6 AND notation!='' GROUP BY result ORDER BY cnt DESC LIMIT 12"):
    print(f"  '{row[0]}': {row[1]}")
print()
print("--- road wins at any komi (6x6) ---")
print("  road result, any komi:  ", count("size=6 AND notation!='' AND (result='R-0' OR result='0-R')"))
print("  road result, komi 0:    ", count("size=6 AND notation!='' AND komi=0 AND (result='R-0' OR result='0-R')"))
