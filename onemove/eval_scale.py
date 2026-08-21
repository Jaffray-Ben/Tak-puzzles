"""
UNIFIED EVAL SCALE: put both engines on the same axis, and define one
CONTINUOUS gap requirement used by both.

The unified unit "u" is TakZero's cp scale: u = win% - loss%, bounded [-100, +100].
(0 = even, +50 = 75/25, +100 = certain win.)  1 u = 0.5 win-probability points.

Topaz cp -> u uses the EMPIRICAL curve measured by calibrate_cp.py on 156 real
positions (both engines run on the same positions; bucket midpoints below).
Piecewise-linear interpolation between anchors; forced-win sentinels map to +/-100.

Why this matters (measured): Topaz's cp compresses as positions become decided,
so a fixed raw-cp gap means wildly different things in different regions --
  raw gap 50 near even      ~= 41 u
  raw gap 80 around +100 cp ~= 15-30 u   (the "stricter" rule was actually LOOSER)
That inversion is what produced topaz-only puzzles where TakZero saw ~0% gap.
Judging both engines in u makes the comparison genuinely apples-to-apples.

CONTINUOUS REQUIREMENT (replaces the 50/80 step):
  required_u(best_u) = GAP_BASE_U                          for best_u <= 0
                     = GAP_BASE_U + slope * best_u         for best_u > 0
  where slope = (GAP_MAX_U - GAP_BASE_U) / 100, so the requirement ramps
  linearly from GAP_BASE_U at even to exactly GAP_MAX_U at best_u = +100.
  Defaults: GAP_BASE_U = 50 (25 win-pts, matching the long-standing --gap 25),
            GAP_MAX_U  = 80 (40 win-pts).
  Rationale (yours): small margins matter most when even or losing, so the bar
  stays low there; a comfortably winning side must show a bigger swing before
  we call it an only-move. No step, no cliff at an arbitrary boundary.
"""

# (topaz_cp, takzero_cp) anchors from calibrate_cp.py -- bucket midpoints.
CALIB = [
    # Refit from 768 samples (400 games). Every bucket n>=21; correlation r=0.897.
    # Bucket midpoint (topaz cp) -> mean TakZero cp. See refit_curve.py.
    ( -425.0, -94.7),
    ( -300.0, -91.3),
    ( -212.5, -85.4),
    ( -150.0, -72.9),
    ( -107.5, -64.0),
    (  -75.0, -45.4),
    (  -47.5, -26.0),
    (  -25.0, -18.6),
    (    0.0,  -0.9),
    (   25.0,  24.8),
    (   47.5,  31.9),
    (   75.0,  51.3),
    (  107.5,  62.5),
    (  150.0,  74.7),
    (  212.5,  83.7),
    (  300.0,  89.7),
    (  425.0,  91.2),
]

FORCED_CP = 5000     # |topaz cp| at/above this is a proven win/loss sentinel
CERTAIN_WIN_U = 94.0 # best move above this u (~97% win) = already won -> not a puzzle


def topaz_to_u(cp):
    """Topaz raw cp -> unified u (TakZero-cp scale, [-100, 100])."""
    if cp is None:
        return None
    if cp >= FORCED_CP:
        return 100.0
    if cp <= -FORCED_CP:
        return -100.0
    if cp <= CALIB[0][0]:
        return CALIB[0][1]
    if cp >= CALIB[-1][0]:
        return CALIB[-1][1]
    for (x0, y0), (x1, y1) in zip(CALIB, CALIB[1:]):
        if x0 <= cp <= x1:
            return y0 + (y1 - y0) * (cp - x0) / (x1 - x0)
    return None  # unreachable


def takzero_to_u(win_permille):
    """TakZero win permille -> unified u.  u = win% - loss% = 2*win% - 100
    (draws are ~0 in road games, per the observed wdl outputs)."""
    if win_permille is None:
        return None
    return win_permille / 5.0 - 100.0


def required_gap_u(best_u, base_u=50.0, max_u=80.0):
    """Continuous requirement: base when even/behind, linear ramp to max_u at +100."""
    if best_u is None:
        return base_u
    if best_u <= 0:
        return base_u
    return min(max_u, base_u + (max_u - base_u) * (best_u / 100.0))


if __name__ == "__main__":
    print("Topaz cp -> u (empirical curve):")
    for cp in (-9993, -300, -200, -100, -50, 0, 50, 100, 150, 200, 300, 9993):
        print(f"  {cp:>6} -> {topaz_to_u(cp):+7.1f} u")
    print("\nContinuous requirement (base 50u, max 80u):")
    for b in (-80, -40, 0, 25, 50, 75, 100):
        print(f"  best_u {b:+4} -> need gap >= {required_gap_u(b):5.1f} u"
              f"  ({required_gap_u(b)/2:.1f} win-pts)")
    print("\nSanity: the old step, restated in u:")
    print("  old 'even' rule  (raw 50):  ~41 u   -> new: 50 u  (slightly stricter)")
    print("  old 'ahead' rule (raw 80):  ~15-30 u -> new: 60-80 u (MUCH stricter --")
    print("   this is what kills the topaz-only false positives with ~0% TZ gap)")
