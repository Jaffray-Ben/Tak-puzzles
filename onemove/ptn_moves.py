"""
Apply a PTN move to a Tak position given as TPS, and return the resulting TPS.

Needed for play-and-evaluate: TakZero's MCTS starves the root alternatives
(they get 0 nodes and report a meaningless default), and TakZero's TEI supports
neither a min-visits option nor `position tps ... moves ...`. So to learn what an
alternative move is actually worth, we must PLAY it ourselves and evaluate the
resulting position.

PTN move grammar handled here:
  Placement:   e3      flat
               Se3     wall (standing)
               Ce3     capstone
  Spread:      <count><square><dir><drops>
               3c3>111   pick up 3 from c3, move right, drop 1,1,1
               4d4<112   pick up 4 from d4, move left,  drop 1,1,2
               d3-       pick up 1 from d3, move down, drop 1   (count/drops optional)
               2e4-11
               5c4+15*   trailing '*' marks a crush (wall flattened) - informational
  Directions:  +  up (increasing rank)     -  down
               >  right (increasing file)  <  left

This module is VALIDATED against takboard.replay_positions by replaying real
games in both formats and comparing the TPS at every ply -- see validate_ptn.py.
"""

import re

DIRS = {'+': (1, 0), '-': (-1, 0), '>': (0, 1), '<': (0, -1)}

MOVE_RE = re.compile(
    r'^(?P<count>\d*)'
    r'(?P<stone>[SC]?)'
    r'(?P<sq>[a-h]\d+)'
    r'(?P<dir>[+\-<>]?)'
    r'(?P<drops>\d*)'
    r'(?P<crush>\*?)$'
)


def parse_tps(tps):
    """TPS -> (board, size, ply). board[row][col] = list of (color, kind) bottom->top.
    row 0 = rank 1 (bottom)."""
    parts = tps.strip().split()
    board_str, side, move_no = parts[0], parts[1], parts[2]
    rows = board_str.split('/')
    size = len(rows)
    board = [[[] for _ in range(size)] for _ in range(size)]

    # TPS lists rank `size` first, down to rank 1 -> reverse into row index
    for i, row_str in enumerate(rows):
        r = size - 1 - i
        c = 0
        for cell in row_str.split(','):
            if cell.startswith('x'):
                n = int(cell[1:]) if len(cell) > 1 else 1
                c += n
                continue
            kind = 'flat'
            body = cell
            if cell.endswith('S'):
                kind, body = 'wall', cell[:-1]
            elif cell.endswith('C'):
                kind, body = 'cap', cell[:-1]
            stack = []
            for j, ch in enumerate(body):
                color = 'w' if ch == '1' else 'b'
                k = kind if j == len(body) - 1 else 'flat'
                stack.append((color, k))
            board[r][c] = stack
            c += 1

    move_no = int(move_no)
    ply = (move_no - 1) * 2 + (0 if side == '1' else 1)
    return board, size, ply


def to_tps(board, size, ply):
    """Board -> TPS (mirrors takboard.TakBoard.to_tps exactly)."""
    rows_out = []
    for r in range(size - 1, -1, -1):
        cells = []
        for c in range(size):
            stack = board[r][c]
            if not stack:
                cells.append('x')
            else:
                s = ''.join('1' if col == 'w' else '2' for col, _ in stack)
                top = stack[-1][1]
                if top == 'wall':
                    s += 'S'
                elif top == 'cap':
                    s += 'C'
                cells.append(s)
        collapsed, run = [], 0
        for cell in cells:
            if cell == 'x':
                run += 1
            else:
                if run:
                    collapsed.append('x' + (str(run) if run > 1 else ''))
                    run = 0
                collapsed.append(cell)
        if run:
            collapsed.append('x' + (str(run) if run > 1 else ''))
        rows_out.append(','.join(collapsed))
    side = '1' if ply % 2 == 0 else '2'
    return f"{'/'.join(rows_out)} {side} {ply // 2 + 1}"


def _sq(square):
    return int(square[1:]) - 1, ord(square[0].lower()) - ord('a')


def apply_ptn(board, size, ply, move):
    """Apply one PTN move IN PLACE-ish (returns a NEW board). Raises on illegal input."""
    m = MOVE_RE.match(move.strip())
    if not m:
        raise ValueError(f"Unparseable PTN move: {move!r}")
    g = m.groupdict()
    r, c = _sq(g['sq'])
    if not (0 <= r < size and 0 <= c < size):
        raise ValueError(f"Square off board: {move!r}")

    # deep copy
    nb = [[list(cell) for cell in row] for row in board]

    mover = 'w' if ply % 2 == 0 else 'b'
    # First two plies: you place the OPPONENT's stone.
    placing_color = ('b' if mover == 'w' else 'w') if ply < 2 else mover

    if not g['dir']:
        # ---- PLACEMENT ----
        if nb[r][c]:
            raise ValueError(f"Placement on occupied square: {move!r}")
        kind = {'S': 'wall', 'C': 'cap', '': 'flat'}[g['stone']]
        nb[r][c].append((placing_color, kind))
        return nb, ply + 1

    # ---- SPREAD ----
    if g['stone']:
        raise ValueError(f"Stone type on a spread: {move!r}")
    stack = nb[r][c]
    if not stack:
        raise ValueError(f"Spread from empty square: {move!r}")
    if stack[-1][0] != mover:
        raise ValueError(f"Spread from a stack not controlled by the mover: {move!r}")

    count = int(g['count']) if g['count'] else 1
    drops = [int(ch) for ch in g['drops']] if g['drops'] else [count]
    if sum(drops) != count:
        raise ValueError(f"Drop counts {drops} != pickup {count}: {move!r}")
    if count > len(stack) or count > size:
        raise ValueError(f"Pick up {count} from a stack of {len(stack)}: {move!r}")

    carried = stack[len(stack) - count:]
    del stack[len(stack) - count:]

    dr, dc = DIRS[g['dir']]
    cr, cc = r, c
    idx = 0
    for i, d in enumerate(drops):
        cr += dr
        cc += dc
        if not (0 <= cr < size and 0 <= cc < size):
            raise ValueError(f"Spread runs off the board: {move!r}")
        dest = nb[cr][cc]
        if dest and dest[-1][1] == 'cap':
            raise ValueError(f"Cannot move onto a capstone: {move!r}")
        if dest and dest[-1][1] == 'wall':
            # A crush: only the capstone, dropping exactly 1, on the LAST drop.
            is_last = (i == len(drops) - 1)
            dropping = carried[idx:idx + d]
            if not (is_last and d == 1 and dropping and dropping[0][1] == 'cap'):
                raise ValueError(f"Illegal: onto a wall without a valid crush: {move!r}")
            col, _ = dest[-1]
            dest[-1] = (col, 'flat')     # flatten
        for _ in range(d):
            dest.append(carried[idx])
            idx += 1

    return nb, ply + 1


def apply_ptn_to_tps(tps, move):
    """TPS + PTN move -> resulting TPS."""
    board, size, ply = parse_tps(tps)
    nb, nply = apply_ptn(board, size, ply, move)
    return to_tps(nb, size, nply)


if __name__ == "__main__":
    # round-trip check
    t = "x5,2/2,2,2,x2,2/x,1,1,1,1,22221C/x2,1,1,2C,2/x2,1,x,2,x/1,x5 2 13"
    b, s, p = parse_tps(t)
    rt = to_tps(b, s, p)
    print("TPS round-trip:", "OK" if rt == t else f"MISMATCH\n  in : {t}\n  out: {rt}")


def norm_move(move):
    """Normalize a PTN move for COMPARISON: the crush marker '*' is decoration
    (engines and converters disagree about emitting it), so 'e2+*' == 'e2+'.
    Without this, a smash the player actually played fails the played==best
    check and gets wrongly kept as a 'missed move' puzzle."""
    return move.rstrip('*') if move else move
