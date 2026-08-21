"""
Convert a PlayTak server move token to PTN (Tak Positional Notation) move string,
so we can compare the actually-played move against the engine's best (PTN) move.

PlayTak server format:
  P <sq> [W|C]              place flat/wall/cap
  M <from> <to> <d1>...     move/spread

PTN format:
  placement: a1 (flat), Sa1 (wall), Ca1 (cap)
  spread:    [count]<sq><dir>[drops]   e.g. 3b3-12, a2>, 2c4+
             dir: + (up/north, increasing rank), - (down), > (right, +file), < (left)
"""

def sq_lower(sq):
    return sq[0].lower() + sq[1:]

def playtak_to_ptn(move):
    parts = move.strip().split()
    if not parts:
        return None
    if parts[0] == 'P':
        sq = sq_lower(parts[1])
        if len(parts) >= 3:
            if parts[2] == 'W':
                return 'S' + sq
            if parts[2] == 'C':
                return 'C' + sq
        return sq
    if parts[0] == 'M':
        frm, to = parts[1], parts[2]
        drops = [int(x) for x in parts[3:]]
        count = sum(drops)
        fc, fr = ord(frm[0].lower())-ord('a'), int(frm[1:])
        tc, tr = ord(to[0].lower())-ord('a'), int(to[1:])
        if tc > fc: d = '>'
        elif tc < fc: d = '<'
        elif tr > fr: d = '+'
        else: d = '-'
        frm_l = sq_lower(frm)
        # PTN omits count if 1, and omits drop list if it's a single full drop
        count_str = '' if count == 1 else str(count)
        # drop string: omit if single square (all carried dropped on one square)
        if len(drops) == 1:
            drop_str = ''
        else:
            drop_str = ''.join(str(d) for d in drops)
        return f"{count_str}{frm_l}{d}{drop_str}"
    return None

if __name__ == "__main__":
    tests = [
        ("P A6", "a6"), ("P E3 W", "Se3"), ("P C1 C", "Cc1"),
        ("M E1 F1 1", "e1>"), ("M C1 A1 2 2", "?"),  # multi-drop
        ("M B3 B4 1", "b3+"), ("M D2 D1 1", "d2-"), ("M C4 B4 1", "c4<"),
        ("M B1 C1 2", "2b1>"),
    ]
    for inp, exp in tests:
        print(f"{inp:18} -> {playtak_to_ptn(inp):10} (expected {exp})")
