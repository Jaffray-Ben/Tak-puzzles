"""
Apply a PTN move to a TPS position and return the resulting TPS.
Needed to evaluate 'position after alternative move' with Topaz for gap checking.

PTN move grammar:
  Placement:  [S|C]<sq>      e.g. a1 (flat), Sa1 (wall), Ca1 (cap)
  Spread:     [count]<sq><dir>[drops]
              count  = number of stones picked up (default 1)
              dir    = + (north/+rank), - (south/-rank), > (east/+file), < (west/-file)
              drops  = digits, stones dropped on each successive square (default: all on first)
"""

import re

def parse_tps(tps):
    """Return (board[row][col] list of (color,kind), side_to_move, movenum, size)."""
    board_part, side, movenum = tps.rsplit(' ', 2)
    rows = board_part.split('/')
    size = len(rows)
    # rows are listed top rank (size) down to rank 1
    board = [[[] for _ in range(size)] for _ in range(size)]
    for i, row in enumerate(rows):
        r = size - 1 - i  # rank index (0 = rank 1)
        cells = row.split(',')
        c = 0
        for cell in cells:
            if cell.startswith('x'):
                n = int(cell[1:]) if len(cell) > 1 else 1
                c += n
                continue
            stack = []
            j = 0
            while j < len(cell) and cell[j] in '12':
                color = 'w' if cell[j] == '1' else 'b'
                stack.append([color, 'flat'])
                j += 1
            # suffix S or C applies to the TOP stone
            if j < len(cell):
                if cell[j] == 'S':
                    stack[-1][1] = 'wall'
                elif cell[j] == 'C':
                    stack[-1][1] = 'cap'
            board[r][c] = [(s[0], s[1]) for s in stack]
            c += 1
    return board, side, int(movenum), size

def board_to_tps(board, side, movenum, size):
    rows_out = []
    for r in range(size - 1, -1, -1):
        cells = []
        for c in range(size):
            stack = board[r][c]
            if not stack:
                cells.append('x')
            else:
                s = ''.join('1' if col == 'w' else '2' for (col, _) in stack)
                topk = stack[-1][1]
                if topk == 'wall': s += 'S'
                elif topk == 'cap': s += 'C'
                cells.append(s)
        collapsed, xr = [], 0
        for cell in cells:
            if cell == 'x':
                xr += 1
            else:
                if xr: collapsed.append('x' + (str(xr) if xr > 1 else '')); xr = 0
                collapsed.append(cell)
        if xr: collapsed.append('x' + (str(xr) if xr > 1 else ''))
        rows_out.append(','.join(collapsed))
    return f"{'/'.join(rows_out)} {side} {movenum}"

PTN_RE = re.compile(r'^([1-8]?)([CS]?)([a-h])([1-8])([+\-<>]?)([1-8]*)$')

def apply_ptn(tps, ptn_move):
    """Apply a PTN move to tps, return the new TPS (side flipped, movenum updated)."""
    board, side, movenum, size = parse_tps(tps)
    mover = 'w' if side == '1' else 'b'
    # Swap rule: on the first two plies, a placement is the OPPONENT's stone.
    ply = (movenum - 1) * 2 + (0 if side == '1' else 1)
    place_color = mover
    if ply < 2:
        place_color = 'b' if mover == 'w' else 'w'

    m = PTN_RE.match(ptn_move.strip())
    if not m:
        raise ValueError(f"Unparseable PTN move: {ptn_move}")
    count_s, stone_s, file_c, rank_c, dir_c, drops_s = m.groups()
    col = ord(file_c) - ord('a')
    row = int(rank_c) - 1

    if not dir_c:
        # Placement
        kind = 'flat'
        if stone_s == 'S': kind = 'wall'
        elif stone_s == 'C': kind = 'cap'
        board[row][col].append((place_color, kind))
    else:
        # Spread
        count = int(count_s) if count_s else 1
        drops = [int(d) for d in drops_s] if drops_s else [count]
        dr = {'+': 1, '-': -1}.get(dir_c, 0)
        dc = {'>': 1, '<': -1}.get(dir_c, 0)
        stack = board[row][col]
        carried = stack[len(stack) - count:]
        del stack[len(stack) - count:]
        cr, cc, idx = row, col, 0
        for d in drops:
            cr += dr; cc += dc
            dest = board[cr][cc]
            # capstone flattening a wall
            if dest and dest[-1][1] == 'wall':
                top = carried[idx:idx+d]
                if d == 1 and top and top[0][1] == 'cap':
                    color, _ = dest[-1]
                    dest[-1] = (color, 'flat')
                else:
                    raise ValueError("Illegal spread onto wall without cap flatten")
            for _ in range(d):
                dest.append(carried[idx]); idx += 1

    new_side = '2' if side == '1' else '1'
    new_movenum = movenum + (1 if side == '2' else 0)
    return board_to_tps(board, new_side, new_movenum, size)


if __name__ == "__main__":
    # Round-trip test: parse then re-emit should be identity
    tests = [
        "2,x,2,x3/x2,2,2,x2/x2,1,2,2,x/1,12,x4/x2,1,1,1,1/x5,1 1 9",
        "x6/x6/x6/x6/x6/x6 1 1",
        "1,2C,x4/x6/x6/x6/x6/x6 2 3",
    ]
    for t in tests:
        b, s, m, sz = parse_tps(t)
        rt = board_to_tps(b, s, m, sz)
        print(f"{'OK ' if rt==t else 'XX '}roundtrip: {t}  ->  {rt}")
    # Apply a placement
    t = "x6/x6/x6/x6/x6/x6 1 1"
    print("place a1:", apply_ptn(t, "a1"))
    # Apply a wall placement for black (side 2)
    t2 = "1,x5/x6/x6/x6/x6/x6 2 1"
    print("place Sf6 (black):", apply_ptn(t2, "Sf6"))
