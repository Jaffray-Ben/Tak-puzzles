"""Forensics on a verification run - answers "are we throwing out good puzzles"
from the margins already stored in verified_tp.db. No engines, read-only.

For every candidate it reconstructs, per alternative, the reference-engine
margin (u units) and reports:
  * what-if verdicts at several bars (a failed-at-22 that passes at 12 is a
    near-miss victim of search noise; one that fails at 0 had a genuinely
    fine alternative)
  * how many failures hinge on a SINGLE surviving alternative vs many
  * whether the fresh 20s root even agreed with the mined 10s best move
  * failure rates split by road-defense / found-in-game

Run: python3 verify_forensics.py --db verified_tp.db
"""
import sqlite3, argparse
from collections import defaultdict

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="verified_tp.db")
    ap.add_argument("--bars", default="0,6,11,16,22,30",
                    help="u-unit bars to re-score verdicts at (current run used 22)")
    a = ap.parse_args()
    bars = [float(b) for b in a.bars.split(",")]

    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    puzzles = {(p["source"], p["game_id"], p["ply_key"]): p
               for p in con.execute("SELECT * FROM puzzles WHERE verified IS NOT NULL")}
    refs = defaultdict(list)
    for r in con.execute("SELECT * FROM refutations"):
        refs[(r["source"], r["game_id"], r["ply_key"])].append(r)

    n = len(puzzles)
    per_bar = {b: 0 for b in bars}
    near_miss = []          # failed at 22 but all margins >= 11
    single_survivor = 0
    multi_survivor = 0
    root_churn_fail = 0     # fresh 20s best != mined best among failures
    root_churn_pass = 0
    fail_by = defaultdict(lambda: [0, 0])   # tag -> [fail, total]
    worst_survivors = []    # (min margin, key) for failed positions

    for key, p in puzzles.items():
        alts = [r for r in refs.get(key, []) if not r["alt_move"].startswith("[ref]")]
        margins = [r["margin_tp"] for r in alts if r["margin_tp"] is not None]
        if not margins:
            continue
        mn = min(margins)
        for b in bars:
            if all(m >= b for m in margins):
                per_bar[b] += 1
        failed = p["verified"] == 0
        churn = (p["fresh_tp_best"] and p["best_move"]
                 and p["fresh_tp_best"].replace("*", "") != p["best_move"].replace("*", ""))
        if failed:
            surv = sum(1 for m in margins if m < 22)
            if surv == 1: single_survivor += 1
            elif surv > 1: multi_survivor += 1
            if churn: root_churn_fail += 1
            if mn >= 11: near_miss.append((mn, key, p["best_move"]))
            worst_survivors.append((mn, key))
        elif churn:
            root_churn_pass += 1
        for tag, val in (("road-defense", bool(p["road_tag"])),
                         ("found-in-game", bool(p["found_in_game"]))):
            if val:
                fail_by[tag][1] += 1
                if failed: fail_by[tag][0] += 1
            else:
                fail_by["non-" + tag][1] += 1
                if failed: fail_by["non-" + tag][0] += 1

    print(f"{n} verdicts analyzed")
    print("\nwhat-if verdicts by refutation bar (u):")
    for b in bars:
        marker = "  <- current" if abs(b - 22) < 0.5 else ""
        print(f"  bar {b:>4.0f}: {per_bar[b]:>3} verified{marker}")
    print(f"\nfailed positions: single surviving alternative: {single_survivor}, "
          f"multiple survivors: {multi_survivor}")
    print(f"near-misses (failed, but every margin >= 11u): {len(near_miss)}")
    for mn, key, best in sorted(near_miss, reverse=True)[:10]:
        print(f"    g{key[1]} ply{key[2]} best {best}: min margin {mn:.0f}u")
    print(f"\nfresh 20s root disagreed with mined best: "
          f"{root_churn_fail} of failures, {root_churn_pass} of passes")
    print("\nfailure rate by tag:")
    for tag, (f, t) in sorted(fail_by.items()):
        if t: print(f"  {tag:<18} {f}/{t}  ({100*f/t:.0f}%)")
    print("\n10 most-decisive failures (most-negative surviving margin):")
    for mn, key in sorted(worst_survivors)[:10]:
        print(f"    g{key[1]} ply{key[2]}: an alternative was {abs(min(mn,0)):.0f}u BETTER-or-equal")

if __name__ == "__main__":
    main()
