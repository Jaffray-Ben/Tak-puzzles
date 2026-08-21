"""
Refit the Topaz-cp -> TakZero-cp conversion curve from calibration.csv, with a
VARIANCE report so we can see how trustworthy each part of the curve is.

Outputs:
  * per-bucket: n, mean TakZero cp, std dev, and the win% spread -- so you can
    SEE where the curve is well-constrained (big n, small std) vs shaky.
  * a ready-to-paste CALIB list for eval_scale.py (bucket midpoint -> mean tz cp).

Usage: python3 refit_curve.py [calibration.csv]
"""
import csv, sys, statistics

path = sys.argv[1] if len(sys.argv) > 1 else "calibration.csv"
rows = list(csv.DictReader(open(path)))
print(f"Loaded {len(rows)} samples from {path}\n")

# Bucket by Topaz cp. Edges chosen to match eval_scale.py's regions, with finer
# resolution near the middle where decisions actually happen.
edges = [-500,-350,-250,-175,-125,-90,-60,-35,-15,15,35,60,90,125,175,250,350,500]

def bucket(cp):
    for lo, hi in zip(edges, edges[1:]):
        if lo <= cp < hi:
            return (lo, hi)
    return None

groups = {}
for r in rows:
    try:
        tp = float(r["topaz_cp"]); tzcp = float(r["tz_cp"]); w = float(r["tz_win_pct"])
    except (KeyError, ValueError):
        continue
    b = bucket(tp)
    if b:
        groups.setdefault(b, []).append((tzcp, w))

print(f"{'Topaz cp bucket':>18} {'n':>4} {'mean tzCP':>10} {'std':>6} "
      f"{'mean win%':>10} {'win% std':>9}   trust")
print("-" * 76)
anchors = []
for (lo, hi) in zip(edges, edges[1:]):
    g = groups.get((lo, hi))
    if not g:
        continue
    tzcps = [x[0] for x in g]; wins = [x[1] for x in g]
    n = len(g)
    mean_tz = statistics.mean(tzcps)
    std_tz = statistics.pstdev(tzcps) if n > 1 else 0.0
    mean_w = statistics.mean(wins)
    std_w = statistics.pstdev(wins) if n > 1 else 0.0
    mid = (lo + hi) / 2.0
    # "trust": big n and small win% spread = reliable
    trust = "solid" if (n >= 15 and std_w < 12) else ("ok" if n >= 6 else "THIN")
    print(f"{f'[{lo},{hi})':>18} {n:>4} {mean_tz:>10.1f} {std_tz:>6.1f} "
          f"{mean_w:>10.1f} {std_w:>9.1f}   {trust}")
    anchors.append((mid, round(mean_tz, 1)))

print("\n# Ready-to-paste CALIB for eval_scale.py:")
print("CALIB = [")
for mid, tz in anchors:
    print(f"    ({mid:>7.1f}, {tz:>6.1f}),")
print("]")

# Overall correlation sanity
xs = [float(r["topaz_cp"]) for r in rows if r.get("topaz_cp")]
ys = [float(r["tz_cp"]) for r in rows if r.get("tz_cp")]
if len(xs) > 2:
    mx, my = statistics.mean(xs), statistics.mean(ys)
    cov = sum((x-mx)*(y-my) for x, y in zip(xs, ys)) / len(xs)
    sx, sy = statistics.pstdev(xs), statistics.pstdev(ys)
    if sx and sy:
        print(f"\nOverall Topaz-cp vs TakZero-cp correlation r = {cov/(sx*sy):.3f}")
        print("(closer to 1.0 = the single-curve assumption holds well)")
