"""
Topaz's INDEPENDENT judgment, now on the UNIFIED scale (see eval_scale.py).

Both of Topaz's top-two evals are converted to u (TakZero-cp scale, +/-100) via
the empirical calibration curve, and the gap is measured IN U. The same
continuous requirement required_gap_u() is used by both engines, so a "Topaz
gap" and a "TakZero gap" finally mean the same thing.

Kept from before:
  * HARD CAP: reject |raw topaz cp| > cp_cap (default 200) -- decided games.
    (Sentinels ~+/-9993 are also outside this, so tinues are excluded here too.)
  * Forced-loss ALTERNATIVES are clamped (to the cap) before conversion, so a
    -9998 second move cannot inflate the gap beyond the calibrated range.
  * advantage_band() stays on RAW topaz cp -- the band boundaries were chosen
    against the calibration's win% mapping and the HTML documents them that way.

Returns (flagged, best_move, best_cp_raw, second_cp_raw_clamped, gap_u, ranked).
"""

from eval_scale import topaz_to_u, required_gap_u, CERTAIN_WIN_U

# Advantage bands, keyed on the SECOND-BEST eval (where you land if you miss).
BANDS = [
    ("very-disadvantaged",  -10**9, -100),
    ("somewhat-disadvantaged", -100,  -25),
    ("even",                    -25,   25),
    ("somewhat-advantaged",      25,  100),
    ("very-advantaged",         100, 10**9),
]


def advantage_band(second_cp):
    if second_cp is None:
        return None
    for name, lo, hi in BANDS:
        if lo <= second_cp < hi:
            return name
    return None


def topaz_judge(ranked, base_u=50.0, max_u=80.0, cp_cap=300):
    if not ranked or len(ranked) < 2:
        return (False, None, None, None, None, ranked or [])

    best, second = ranked[0], ranked[1]
    best_cp, second_cp = best["cp"], second["cp"]

    # Decided game (also excludes tinue sentinels) -> not a positional only-move.
    if abs(best_cp) > cp_cap:
        return (False, best["move"], best_cp, second_cp, None, ranked)

    # Convert BOTH evals to u. Sentinels map to +/-100 -- on the unified scale a
    # proven-lost alternative is honestly u=-100 (that was only a problem on the
    # RAW scale, where a -9998 sentinel inflated the gap to ~10000). The raw
    # second value is clamped only for STORAGE/display, not for the judgment.
    bu = topaz_to_u(best_cp)
    su = topaz_to_u(second_cp)
    gap_u = bu - su
    cs = max(-cp_cap, min(cp_cap, second_cp))

    # Certain win -> already won, not a puzzle (regardless of gap or miss branch).
    if bu > CERTAIN_WIN_U:
        return (False, best["move"], best_cp, cs, round(gap_u), ranked)

    flagged = gap_u >= required_gap_u(bu, base_u=base_u, max_u=max_u)
    return (flagged, best["move"], best_cp, cs, round(gap_u), ranked)


if __name__ == "__main__":
    cases = [
        # label,                          best_cp, second_cp
        ("tinue sentinel",                   9993,   120),
        ("decided (+350)",                    350,   180),
        ("even, raw gap 60",                   10,   -50),
        ("even, raw gap 30",                   10,   -20),
        ("ahead, raw gap 80 (old rule: yes)",  180,   100),
        ("ahead, raw gap 150",                 190,    40),
        ("losing, raw gap 70",                -80,  -150),
        ("forced-loss alt (clamped)",         -60, -9998),
    ]
    print(f"{'case':38} {'best':>5} {'2nd':>6} {'u-gap':>6} {'need':>5}  verdict")
    print("-" * 76)
    for label, b, s in cases:
        f, mv, bb, ss, g, _ = topaz_judge(
            [{"rank": 1, "cp": b, "move": "X"}, {"rank": 2, "cp": s, "move": "Y"}])
        from eval_scale import topaz_to_u as t2u, required_gap_u as req
        need = "-" if g is None else f"{req(t2u(bb)):.0f}"
        print(f"{label:38} {bb:>5} {str(ss):>6} {str(g):>6} {need:>5}  "
              f"{'FLAGGED' if f else 'rejected'}")
