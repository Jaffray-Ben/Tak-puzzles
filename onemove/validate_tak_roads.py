"""Validate tak_roads.py against the pass DBs + handcrafted positives.
  1. handcrafted road positions must be detected (positive control)
  2. NO stored mid-game position may have a completed road (games continued)
  3. every played_move in the DBs must be in gen_moves() for its position
  4. board-level apply_board must equal tak_apply.apply_move on full move
     lists for a sample of positions (cross-validate fast path vs proven path)
Run: python3 validate_tak_roads.py [--sample 150]"""
import sqlite3, argparse, random, sys, re
from tak_apply import parse_tps, serialize_tps, apply_move
from tak_roads import gen_moves, apply_board, has_road, ptn_of

PLACE_RE = re.compile(r"^([FSC])?([a-h])(\d)$")
MOVE_RE = re.compile(r"^(\d)?([a-h])(\d)([<>+\-])(\d*)(\*)?$")

def canon(mv_str):
    m = mv_str.replace("*", "").strip()
    pm = PLACE_RE.match(m)
    if pm:
        return ("place", pm.group(1) or "F", ord(pm.group(2))-97, int(pm.group(3))-1)
    sm = MOVE_RE.match(m)
    if not sm: raise ValueError(mv_str)
    count = int(sm.group(1)) if sm.group(1) else 1
    f, r = ord(sm.group(2))-97, int(sm.group(3))-1
    df, dr = {">":(1,0),"<":(-1,0),"+":(0,1),"-":(0,-1)}[sm.group(4)]
    drops = tuple(int(d) for d in sm.group(5)) if sm.group(5) else (count,)
    return ("spread", count, f, r, df, dr, drops)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tz", default="tz_pass.db"); ap.add_argument("--tp", default="tp_pass.db")
    ap.add_argument("--sample", type=int, default=150)
    a = ap.parse_args()
    bad = 0

    # 1. positive controls
    pos = [
        ("1,1,1,1,1,1/x6/x6/x6/x6/x6 2 9", 1, True),        # rank road (white)
        ("2,x5/2,x5/2,x5/2,x5/2,x5/2,x5 1 9", 2, True),      # file road (black)
        ("1,1,1,x3/x2,1,x3/x2,1,1,1,1/x6/x6/x6 2 9", 1, True),  # bent road
        ("1,1,1,1,1,2S/x6/x6/x6/x6/x6 2 9", 1, False),       # wall breaks it
        ("1,1,1,1,1,2C/x6/x6/x6/x6/x6 2 9", 1, False),       # opp cap breaks it
        ("1,1,1,1,1,1C/x6/x6/x6/x6/x6 2 9", 1, True),        # own cap counts
        ("1,1,1,1,1,1S/x6/x6/x6/x6/x6 2 9", 1, False),       # own wall doesn't
    ]
    for tps, side, want in pos:
        sq, _, _ = parse_tps(tps)
        got = has_road(sq, side)
        if got != want:
            print(f"ROAD POSITIVE FAIL: {tps} side{side} want {want} got {got}"); bad += 1
    print(f"handcrafted road checks: {len(pos)-bad}/{len(pos)} ok")

    rows = []
    for db in (a.tz, a.tp):
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows += [(tps, mv) for tps, mv in con.execute("SELECT tps, played_move FROM evals")]
        con.close()
    print(f"{len(rows)} stored positions loaded")

    # 2. no mid-game roads
    nb = 0
    for tps, _ in rows:
        sq, _, _ = parse_tps(tps)
        if has_road(sq, 1) or has_road(sq, 2):
            nb += 1
            if nb <= 3: print(f"MIDGAME ROAD?! {tps}")
    print(f"road-free assertion: {len(rows)-nb}/{len(rows)} ok"); bad += nb

    # 3. played move in generated legal set
    nb = 0
    for tps, played in rows:
        sq, side, _ = parse_tps(tps)
        want = canon(played)
        if want not in set(gen_moves(sq, side)):
            nb += 1
            if nb <= 5: print(f"MOVEGEN MISS: {played} not generated for {tps}")
    print(f"movegen completeness: {len(rows)-nb}/{len(rows)} ok"); bad += nb

    # 4. cross-validate apply_board vs apply_move on full move lists
    random.seed(7)
    sample = random.sample(rows, min(a.sample, len(rows)))
    nchk = nb = 0
    for tps, _ in sample:
        sq, side, fullmove = parse_tps(tps)
        for mv in gen_moves(sq, side):
            nchk += 1
            fast = serialize_tps(apply_board(sq, mv, side),
                                 2 if side == 1 else 1,
                                 fullmove + 1 if side == 2 else fullmove)
            try:
                slow = apply_move(tps, ptn_of(mv))
            except Exception as e:
                nb += 1
                if nb <= 5: print(f"XCHK gen'd illegal? {ptn_of(mv)} on {tps}: {e}")
                continue
            if fast != slow:
                nb += 1
                if nb <= 5: print(f"XCHK MISMATCH {ptn_of(mv)}\n  {fast}\n  {slow}")
    print(f"cross-apply: {nchk-nb}/{nchk} moves ok over {len(sample)} positions")
    bad += nb
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
