"""Compare two pass DBs on the positions they share - "what did more seconds buy?"

Read-only on both. Matches rows by (source, game_id, ply) and reports depth
gain, eval movement, and whether the engine's best move actually changed.

  python3 compare_depth.py --a tp_deep.db --b tp_all.db
    --a = baseline (e.g. your 10s local run), --b = the deeper run.
"""
import sqlite3, argparse, statistics as st

try:
    from ptn_moves import norm_move
except ImportError:
    def norm_move(m): return m.replace("*", "").strip() if m else m

def load(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    rows = {(r[0], r[1], r[2]): r[3:] for r in con.execute(
        "SELECT source, game_id, ply, depth, best_cp, second_cp, gap_u, best_move, "
        "flagged FROM evals WHERE valid=1")}
    con.close()
    return rows

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True, help="baseline db")
    ap.add_argument("--b", required=True, help="deeper db")
    a = ap.parse_args()
    A, B = load(a.a), load(a.b)
    shared = set(A) & set(B)
    print(f"{a.a}: {len(A)} positions | {a.b}: {len(B)} | shared: {len(shared)}")
    if not shared:
        print("no overlap - nothing to compare"); return

    dA, dB, gaps, moved, flip_on, flip_off = [], [], [], 0, 0, 0
    for k in shared:
        da, ca, sa, ga, ma, fa = A[k]
        db_, cb, sb, gb, mb, fb = B[k]
        if da is not None and db_ is not None:
            dA.append(da); dB.append(db_)
        if ga is not None and gb is not None:
            gaps.append(gb - ga)
        if ma and mb and norm_move(ma) != norm_move(mb):
            moved += 1
        if not fa and fb: flip_on += 1
        if fa and not fb: flip_off += 1

    if dA:
        print(f"\ndepth: {a.a} avg {st.mean(dA):.2f} -> {a.b} avg {st.mean(dB):.2f} "
              f"(+{st.mean(dB)-st.mean(dA):.2f} ply)")
        deeper = sum(1 for x, y in zip(dA, dB) if y > x)
        same = sum(1 for x, y in zip(dA, dB) if y == x)
        print(f"  deeper: {deeper} | same: {same} | shallower: {len(dA)-deeper-same}")
        print(f"  max gain: +{max(y-x for x, y in zip(dA, dB))} ply")
    if gaps:
        print(f"\ngap_u movement: mean {st.mean(gaps):+.1f}u, median {st.median(gaps):+.1f}u")
        print(f"  |change| > 10u on {sum(1 for g in gaps if abs(g) > 10)} of {len(gaps)} positions")
    print(f"\nbest move CHANGED on {moved} of {len(shared)} shared positions "
          f"({100*moved/len(shared):.1f}%)")
    print(f"flag flips: {flip_on} newly flagged, {flip_off} no longer flagged")
    print("\nread: a large 'best move changed' % means the shallower run was "
          "unreliable; near-zero means the extra seconds mostly confirmed it.")

if __name__ == "__main__":
    main()
