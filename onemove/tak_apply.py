"""Standalone TPS parser/serializer + PTN move application for 6x6 Tak.

Written for the verification stage: verify.py must PLAY candidate alternatives
onto a TPS position to get child positions for play-and-evaluate. The existing
takboard.py replays whole games; this module applies a single PTN move to a
single TPS string, with strict validation so extractor bugs surface loudly.

Validated against every consecutive-ply pair in tz_pass.db / tp_pass.db
(see validate_tak_apply.py): apply(tps[n], played[n]) == tps[n+1].

Board representation: squares[rank_idx][file_idx], rank_idx 0 = rank 1 (a1 row),
file_idx 0 = file a. Each square is a list of (color:int 1|2, kind:'F'|'S'|'C')
bottom-to-top. Only the top stone of a stack may be 'S' or 'C'.
TPS text lists rank N first (FEN-like), so parsing reverses row order.
"""
import re

SIZE = 6
_MOVE_RE = re.compile(r"^(\d)?([a-h])(\d)([<>+\-])(\d*)(\*)?$")
_PLACE_RE = re.compile(r"^([FSC])?([a-h])(\d)$")
_DIRS = {"+": (0, 1), "-": (0, -1), ">": (1, 0), "<": (-1, 0)}


class IllegalMove(Exception):
    pass


def parse_tps(tps):
    """-> (squares, side_to_move int 1|2, fullmove int)"""
    parts = tps.strip().split()
    if len(parts) != 3:
        raise ValueError(f"bad TPS field count: {tps!r}")
    board_s, side_s, move_s = parts
    rows = board_s.split("/")
    if len(rows) != SIZE:
        raise ValueError(f"bad TPS rank count: {tps!r}")
    squares = []
    for row in rows:  # first row = rank SIZE
        cells = []
        for cell in row.split(","):
            if cell.startswith("x"):
                n = int(cell[1:]) if len(cell) > 1 else 1
                cells.extend([[] for _ in range(n)])
            else:
                stack = []
                for i, ch in enumerate(cell):
                    if ch in "12":
                        stack.append((int(ch), "F"))
                    elif ch in "SC":
                        if i != len(cell) - 1 or not stack:
                            raise ValueError(f"bad stack {cell!r} in {tps!r}")
                        c, _ = stack[-1]
                        stack[-1] = (c, ch)
                    else:
                        raise ValueError(f"bad char {ch!r} in {tps!r}")
                cells.append(stack)
        if len(cells) != SIZE:
            raise ValueError(f"bad TPS row width {row!r} in {tps!r}")
        squares.append(cells)
    squares.reverse()  # index 0 = rank 1
    return squares, int(side_s), int(move_s)


def serialize_tps(squares, side, fullmove):
    rows = []
    for rank_idx in range(SIZE - 1, -1, -1):  # rank SIZE first
        cells, empty_run = [], 0
        for sq in squares[rank_idx]:
            if not sq:
                empty_run += 1
                continue
            if empty_run:
                cells.append("x" if empty_run == 1 else f"x{empty_run}")
                empty_run = 0
            s = "".join(str(c) for c, _ in sq)
            kind = sq[-1][1]
            if kind != "F":
                s += kind
            cells.append(s)
        if empty_run:
            cells.append("x" if empty_run == 1 else f"x{empty_run}")
        rows.append(",".join(cells))
    return f"{'/'.join(rows)} {side} {fullmove}"


def _sq(squares, f, r):
    if not (0 <= f < SIZE and 0 <= r < SIZE):
        raise IllegalMove(f"off board: file {f} rank {r}")
    return squares[r][f]


def apply_move(tps, move):
    """Apply one PTN move to a TPS string; returns the new TPS string.
    Raises IllegalMove on rule violations (loud failure > silent corruption)."""
    squares, side, fullmove = parse_tps(tps)
    mv = move.strip().rstrip("'\"!?")  # tolerate annotation suffixes
    m = _PLACE_RE.match(mv)
    if m:
        kind, file_c, rank_c = m.group(1) or "F", m.group(2), m.group(3)
        f, r = ord(file_c) - ord("a"), int(rank_c) - 1
        sq = _sq(squares, f, r)
        if sq:
            raise IllegalMove(f"{move}: square occupied")
        sq.append((side, kind))
    else:
        m = _MOVE_RE.match(mv)
        if not m:
            raise IllegalMove(f"unparseable move {move!r}")
        count = int(m.group(1)) if m.group(1) else 1
        f, r = ord(m.group(2)) - ord("a"), int(m.group(3)) - 1
        df, dr = _DIRS[m.group(4)]
        drops = [int(d) for d in m.group(5)] if m.group(5) else [count]
        if count > SIZE or count < 1:
            raise IllegalMove(f"{move}: carry {count} out of range")
        if sum(drops) != count or any(d < 1 for d in drops):
            raise IllegalMove(f"{move}: drops {drops} don't sum to carry {count}")
        origin = _sq(squares, f, r)
        if len(origin) < count:
            raise IllegalMove(f"{move}: stack has {len(origin)} < {count}")
        if origin[-1][0] != side:
            raise IllegalMove(f"{move}: stack not controlled by side {side}")
        carry = origin[count * -1:]
        del origin[count * -1:]
        cf, cr = f, r
        for i, d in enumerate(drops):
            cf, cr = cf + df, cr + dr
            dest = _sq(squares, cf, cr)
            if dest:
                top_kind = dest[-1][1]
                if top_kind == "C":
                    raise IllegalMove(f"{move}: drop onto capstone at {chr(97+cf)}{cr+1}")
                if top_kind == "S":
                    last_square = i == len(drops) - 1
                    if not (last_square and d == 1 and carry[-1][1] == "C"):
                        raise IllegalMove(f"{move}: illegal wall crush at {chr(97+cf)}{cr+1}")
                    c, _ = dest[-1]
                    dest[-1] = (c, "F")  # smash: wall flattens
            dest.extend(carry[:d])
            del carry[:d]
        assert not carry
    new_side = 2 if side == 1 else 1
    new_fullmove = fullmove + 1 if side == 2 else fullmove
    return serialize_tps(squares, new_side, new_fullmove)


def flats_count(tps):
    """(white_flats, black_flats) of controlled top flat stones - for HTML display."""
    squares, _, _ = parse_tps(tps)
    w = b = 0
    for row in squares:
        for sq in row:
            if sq and sq[-1][1] == "F":
                if sq[-1][0] == 1:
                    w += 1
                else:
                    b += 1
    return w, b
