"""Diagnose why 'agreed' is empty: show Topaz margins, move-match rates, and
where the agreement condition is failing."""
import sqlite3, sys
db = sys.argv[1] if len(sys.argv) > 1 else "agreement.db"
con = sqlite3.connect(db)

print("=== Puzzles by category ===")
for cat, n in con.execute("SELECT category, COUNT(*) FROM puzzles GROUP BY category"):
    print(f"  {cat}: {n}")

print("\n=== Topaz margin distribution (for stored puzzles) ===")
rows = list(con.execute("SELECT topaz_margin FROM puzzles WHERE topaz_margin IS NOT NULL"))
if rows:
    m = sorted(r[0] for r in rows)
    print(f"  count={len(m)} min={m[0]} median={m[len(m)//2]} max={m[-1]}")
    for thresh in (0, 50, 75, 100, 150, 200):
        c = sum(1 for x in m if x >= thresh)
        print(f"  margin >= {thresh:4d} cp: {c} ({100*c/len(m):.0f}%)")
else:
    print("  (no topaz_margin values stored)")

print("\n=== Deferred reasons (why they didn't agree in pass 1) ===")
for reason, n in con.execute(
        "SELECT reason, COUNT(*) FROM deferred GROUP BY reason ORDER BY COUNT(*) DESC"):
    print(f"  {reason}: {n}")
print("  legend: tz=TakZero flagged only-move, tp=Topaz saw clear best, same=same move")

print("\n=== Unresolved deferred remaining ===")
print(" ", con.execute("SELECT COUNT(*) FROM deferred WHERE resolved=0").fetchone()[0])
