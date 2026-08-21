"""
TakZero's INDEPENDENT judgment -- STRICT mode (no play-and-evaluate).

MCTS starves root alternatives when its policy net is confident (0-1 visits,
meaningless default values). Per design decision: a starved second move means
TakZero FAILED TO EVALUATE the position -> the position is DROPPED completely
(sw is returned as None; miner/resolver treat that as the drop signal).

TakZero therefore only ever judges positions where its search NATURALLY gave the
second move >= trust_nodes visits, i.e. its MultiPV value is real. Judgment is on
the unified scale with the shared continuous requirement (see eval_scale.py).

Returns (flagged, best_move, best_win_permille, second_win_permille, gap_permille)
  sw=None  <=>  no valid evaluation (starved / <2 moves / certain win) -> DROP.
"""

from eval_scale import takzero_to_u, required_gap_u, CERTAIN_WIN_U


def takzero_judge(res, base_u=50.0, max_u=80.0, trust_nodes=500):
    if not res:
        return (False, None, None, None, None)

    best = res[0]
    best_move = best["move"]
    bw = best["win_permille"]

    # Certain win -> already won, not a puzzle (drop).
    if takzero_to_u(bw) > CERTAIN_WIN_U:
        return (False, best_move, bw, None, None)

    if len(res) < 2:
        return (False, best_move, bw, None, None)

    second = res[1]
    # STRICT: starved alternative = TakZero failed to evaluate -> drop.
    if second.get("nodes", 0) < trust_nodes:
        return (False, best_move, bw, None, None)

    sw = second["win_permille"]
    bu = takzero_to_u(bw)
    gap_u = bu - takzero_to_u(sw)
    flagged = gap_u >= required_gap_u(bu, base_u=base_u, max_u=max_u)
    return (flagged, best_move, bw, sw, bw - sw)
