"""
Tak board replay engine for PlayTak server notation -> TPS conversion.

PlayTak server notation:
  P <square> [W|C]     place flat (default), wall (W), or capstone (C)
  M <from> <to> <d1> [d2 ...]   move stack: pick up sum(drops) pieces from <from>,
                                 slide toward <to>, dropping d1 on first square,
                                 d2 on next, etc.

Stones in our model:
  Each square is a list (bottom -> top) of stones.
  A stone is a tuple (color, kind) where color is 'w' or 'b',
  kind is 'flat', 'wall', or 'cap'.

TPS output follows the standard:
  https://ustak.org/portable-tak-notation/
  Stacks listed bottom->top, '1'=white flat, '2'=black flat,
  'S' suffix = wall (standing), 'C' suffix = capstone.
  Empty squares collapse into 'xN'. Rows top (rank size) -> bottom (rank 1),
  separated by '/'. Then side-to-move (1 or 2) and move number.
"""

COLS = "abcdef"  # up to 6; we only handle size 6 here but general enough


def sq_to_rc(square, size):
    """Convert 'a1' (col letter + row number) to (row_index, col_index).
    row_index 0 = bottom rank (rank 1). col_index 0 = file a."""
    col = ord(square[0].lower()) - ord('a')
    row = int(square[1:]) - 1
    return row, col


def parse_square(square):
    col = ord(square[0].lower()) - ord('a')
    row = int(square[1:]) - 1
    return row, col


class TakBoard:
    def __init__(self, size=6, komi=0):
        self.size = size
        self.komi = komi
        # board[row][col] = list of (color, kind), bottom->top
        self.board = [[[] for _ in range(size)] for _ in range(size)]
        self.ply = 0  # number of half-moves played

    def to_move(self):
        # White moves on even plies (0-indexed): ply 0 = white's 1st.
        return 'w' if self.ply % 2 == 0 else 'b'

    def _placing_color(self):
        """On the first two plies of Tak, players place the OPPONENT's stone."""
        mover = self.to_move()
        if self.ply < 2:
            return 'b' if mover == 'w' else 'w'
        return mover

    def apply_move(self, move):
        """Apply one PlayTak server move token like 'P A6' or 'M E1 F1 1'."""
        parts = move.strip().split()
        if not parts:
            return
        kind = parts[0]
        if kind == 'P':
            square = parts[1]
            stone_kind = 'flat'
            if len(parts) >= 3:
                if parts[2] == 'W':
                    stone_kind = 'wall'
                elif parts[2] == 'C':
                    stone_kind = 'cap'
            color = self._placing_color()
            r, c = parse_square(square)
            self.board[r][c].append((color, stone_kind))
        elif kind == 'M':
            from_sq = parts[1]
            to_sq = parts[2]
            drops = [int(x) for x in parts[3:]]
            self._apply_spread(from_sq, to_sq, drops)
        else:
            raise ValueError(f"Unknown move token: {move}")
        self.ply += 1

    def _apply_spread(self, from_sq, to_sq, drops):
        fr, fc = parse_square(from_sq)
        tr, tc = parse_square(to_sq)
        total = sum(drops)
        stack = self.board[fr][fc]
        if total > len(stack):
            raise ValueError(f"Spread picks up {total} but stack has {len(stack)}")
        # Pick up the top `total` stones
        carried = stack[len(stack) - total:]
        del stack[len(stack) - total:]

        # Determine direction
        dr = (1 if tr > fr else -1 if tr < fr else 0)
        dc = (1 if tc > fc else -1 if tc < fc else 0)

        # Drop along the path
        cr, cc = fr, fc
        carry_idx = 0
        for d in drops:
            cr += dr
            cc += dc
            dest = self.board[cr][cc]
            # Flatten a wall if a capstone lands on it (only possible with d==1, top stone is cap)
            if dest and dest[-1][1] == 'wall':
                # Only a capstone can flatten, and only when dropping exactly 1
                top_carried = carried[carry_idx:carry_idx + d]
                if d == 1 and top_carried and top_carried[0][1] == 'cap':
                    color, _ = dest[-1]
                    dest[-1] = (color, 'flat')
                else:
                    raise ValueError("Illegal: dropping onto a wall without flattening")
            for i in range(d):
                dest.append(carried[carry_idx])
                carry_idx += 1

    def to_tps(self):
        """Render the board as a TPS string."""
        rows_out = []
        # TPS lists from top rank (size) down to rank 1
        for r in range(self.size - 1, -1, -1):
            cells = []
            for c in range(self.size):
                stack = self.board[r][c]
                if not stack:
                    cells.append('x')
                else:
                    s = ''
                    for (color, kind) in stack:
                        s += '1' if color == 'w' else '2'
                    # suffix for top stone
                    top_kind = stack[-1][1]
                    if top_kind == 'wall':
                        s += 'S'
                    elif top_kind == 'cap':
                        s += 'C'
                    cells.append(s)
            # collapse consecutive x's
            collapsed = []
            x_run = 0
            for cell in cells:
                if cell == 'x':
                    x_run += 1
                else:
                    if x_run > 0:
                        collapsed.append('x' + (str(x_run) if x_run > 1 else ''))
                        x_run = 0
                    collapsed.append(cell)
            if x_run > 0:
                collapsed.append('x' + (str(x_run) if x_run > 1 else ''))
            rows_out.append(','.join(collapsed))
        board_str = '/'.join(rows_out)
        side = '1' if self.to_move() == 'w' else '2'
        move_num = self.ply // 2 + 1
        return f"{board_str} {side} {move_num}"


def parse_notation(notation):
    """Split PlayTak server notation into individual move tokens."""
    # Moves are comma-separated; tokens may have trailing spaces
    raw = [m.strip() for m in notation.split(',')]
    return [m for m in raw if m]


def replay_positions(notation, size=6, komi=0):
    """Yield (ply_index, to_move, tps) for each position AFTER each move,
    plus the starting position. ply_index is number of moves played so far."""
    board = TakBoard(size=size, komi=komi)
    moves = parse_notation(notation)
    # Position before any move (empty board) is not useful; start after move 1
    for i, mv in enumerate(moves):
        board.apply_move(mv)
        yield (board.ply, board.to_move(), board.to_tps())


def replay_with_played_move(notation, size=6, komi=0):
    """Yield (ply_before, to_move, tps_before, played_move) for each position
    BEFORE a move is played, along with the move actually played next (in
    PlayTak server format). Lets us check whether the player matched the
    engine's best move. Skips the very first plies handled by caller."""
    board = TakBoard(size=size, komi=komi)
    moves = parse_notation(notation)
    for i, mv in enumerate(moves):
        # Position as it stands BEFORE this move
        ply_before = board.ply
        to_move = board.to_move()
        tps_before = board.to_tps()
        yield (ply_before, to_move, tps_before, mv)
        board.apply_move(mv)
