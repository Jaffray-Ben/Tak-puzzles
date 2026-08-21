"""Move generation, road detection, and road-threat classification for 6x6 Tak.

Engine-free board logic built on tak_apply's proven parser. Purpose: classify
puzzle positions as 'trivial road defense' (opponent threatens a road in one
move) or 'win-in-1' (we can road right now) so the mining/verification pipeline
can filter or tag them - these are the positions that make bad puzzles.

Validated in validate_tak_roads.py against the pass DBs:
  * no stored mid-game position has a completed road (games continued)
  * every played move in the DBs is in our generated legal-move set
  * board-level apply == tak_apply.apply_move on sampled full move lists

Move representation: ('place', kind, f, r) or ('spread', count, f, r, df, dr, drops)
"""
from tak_apply import parse_tps, serialize_tps, SIZE

STONES = 30   # flats+walls per player on 6x6
CAPS = 1

# ------------------------------------------------------------------ inventory
def reserves(squares, side):
    stones = caps = 0
    for row in squares:
        for sq in row:
            for c, k in sq:
                if c == side:
                    if k == "C": caps += 1
                    else: stones += 1
    return STONES - stones, CAPS - caps      # stones left, caps left

# ------------------------------------------------------------------- movegen
_DIRS = ((1, 0, ">"), (-1, 0, "<"), (0, 1, "+"), (0, -1, "-"))

def gen_moves(squares, side):
    """Yield all legal moves for side. Board-only; no game-end conditions."""
    stones_left, caps_left = reserves(squares, side)
    for r in range(SIZE):
        for f in range(SIZE):
            sq = squares[r][f]
            if not sq:
                if stones_left > 0:
                    yield ("place", "F", f, r)
                    yield ("place", "S", f, r)
                if caps_left > 0:
                    yield ("place", "C", f, r)
                continue
            if sq[-1][0] != side:
                continue
            hmax = min(len(sq), SIZE)
            for df, dr, _ in _DIRS:
                # max run length until edge
                run = 0
                cf, cr = f, r
                while True:
                    cf, cr = cf + df, cr + dr
                    if not (0 <= cf < SIZE and 0 <= cr < SIZE): break
                    run += 1
                if run == 0: continue
                for count in range(1, hmax + 1):
                    top_is_cap = sq[-1][1] == "C"
                    yield from _spreads(squares, side, f, r, df, dr, count,
                                        run, top_is_cap)

def _spreads(squares, side, f, r, df, dr, count, run, top_is_cap):
    """Enumerate drop sequences for picking `count` at (f,r) toward (df,dr)."""
    def rec(step, rem, drops):
        cf, cr = f + df * step, r + dr * step
        dest = squares[cr][cf]
        blocked = bool(dest) and dest[-1][1] in ("S", "C")
        if blocked:
            # only a lone capstone finishing here may smash a wall
            if dest[-1][1] == "S" and top_is_cap and rem == 1:
                yield ("spread", count, f, r, df, dr, tuple(drops + [1]))
            return
        # drop d here (1..rem); if d == rem the spread ends here
        for d in range(1, rem + 1):
            nd = drops + [d]
            if d == rem:
                yield ("spread", count, f, r, df, dr, tuple(nd))
            elif step < run:
                yield from rec(step + 1, rem - d, nd)
    yield from rec(1, count, [])

def apply_board(squares, mv, side):
    """Apply a gen_moves() move to a board; returns a NEW squares structure."""
    ns = [[list(sq) for sq in row] for row in squares]
    if mv[0] == "place":
        _, kind, f, r = mv
        ns[r][f].append((side, kind))
        return ns
    _, count, f, r, df, dr, drops = mv
    origin = ns[r][f]
    carry = origin[-count:]
    del origin[-count:]
    cf, cr = f, r
    for i, d in enumerate(drops):
        cf, cr = cf + df, cr + dr
        dest = ns[cr][cf]
        if dest and dest[-1][1] == "S":          # validated smash by movegen
            c, _ = dest[-1]
            dest[-1] = (c, "F")
        dest.extend(carry[:d])
        del carry[:d]
    return ns

def ptn_of(mv):
    if mv[0] == "place":
        _, kind, f, r = mv
        p = "" if kind == "F" else kind
        return f"{p}{chr(97+f)}{r+1}"
    _, count, f, r, df, dr, drops = mv
    dc = {(1,0):">",(-1,0):"<",(0,1):"+",(0,-1):"-"}[(df,dr)]
    return f"{count}{chr(97+f)}{r+1}{dc}{''.join(map(str,drops))}"

# ---------------------------------------------------------------- road logic
def has_road(squares, side):
    """True if side has a completed road (flats + caps, orthogonal)."""
    own = [[bool(sq) and sq[-1][0] == side and sq[-1][1] in ("F", "C")
            for sq in row] for row in squares]
    def flood(starts):
        seen = set(starts); stack = list(starts)
        while stack:
            f, r = stack.pop()
            for df, dr in ((1,0),(-1,0),(0,1),(0,-1)):
                nf, nr = f + df, r + dr
                if 0 <= nf < SIZE and 0 <= nr < SIZE and own[nr][nf] \
                        and (nf, nr) not in seen:
                    seen.add((nf, nr)); stack.append((nf, nr))
        return seen
    west = flood([(0, r) for r in range(SIZE) if own[r][0]])
    if any(f == SIZE - 1 for f, _ in west): return True
    south = flood([(f, 0) for f in range(SIZE) if own[0][f]])
    return any(r == SIZE - 1 for _, r in south)

def road_moves(squares, side, first_only=True):
    """Moves for side that complete a road immediately."""
    out = []
    for mv in gen_moves(squares, side):
        if has_road(apply_board(squares, mv, side), side):
            out.append(mv)
            if first_only: return out
    return out

def classify_position(tps):
    """-> dict(win_in_1, opp_threats):
    win_in_1: side to move can complete a road right now
    opp_threats: number of DISTINCT opponent road moves if we passed
                 (0 = no immediate road threat; >=1 = 'road defense' position)"""
    squares, side, _ = parse_tps(tps)
    opp = 2 if side == 1 else 1
    win1 = bool(road_moves(squares, side, first_only=True))
    threats = road_moves(squares, opp, first_only=False)
    return {"win_in_1": win1, "opp_threats": len(threats),
            "opp_threat_moves": [ptn_of(m) for m in threats[:6]]}
