"""
Driver for the Topaz engine's `analyze` mode (Windows binary, called from WSL
via the /mnt/c path or directly on Windows). Runs a fixed-depth alpha-beta
search on a TPS and returns Topaz's best move + score.

Topaz analyze output (one PV per depth), e.g.:
  info depth 12 score cp 230 time 42 nodes 71581 nps ... pv Cb2 Sa2 b4 ...
We take the DEEPEST completed line as the result: its first pv move is Topaz's
best move, and its cp is the score.

NOTE: Topaz's analyze runs to a fixed internal depth (12 in the current build)
and prints debug lines to stderr. We invoke per-position (Topaz analyze is a
one-shot CLI call, not a persistent protocol like TEI).
"""

import subprocess
import re

# Matches: info depth N score cp X ... pv MOVE ...
ANALYZE_LINE_RE = re.compile(
    r'info\s+depth\s+(\d+)\s+score\s+cp\s+(-?\d+).*?\bpv\s+(.+)'
)

# Topaz reports a decisive/forced win with a very large cp magnitude.
DECISIVE_CP = 5000


class TopazEngine:
    def __init__(self, topaz_path):
        self.topaz_path = topaz_path

    def analyze(self, tps, timeout=2.0):
        """Analyze a TPS with a hard time cap, returning Topaz's best line so far.
        Topaz's `analyze` prints one `info depth N ... pv MOVE` line per depth as
        it searches (uncapped depth -> can take 60s+ on complex positions). We cap
        it at `timeout` seconds and parse the DEEPEST line it printed before the
        cap. best_move is in PTN form.

        Returns {best_move, cp, depth, decisive} or None."""
        board_part, side, movenum = tps.rsplit(' ', 2)
        args = [self.topaz_path, "analyze", board_part, side, movenum]
        try:
            proc = subprocess.Popen(
                args, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
            )
        except Exception:
            return None
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Kill the search but keep whatever it printed so far.
            proc.kill()
            try:
                out, _ = proc.communicate(timeout=5)
            except Exception:
                out = ""
        except Exception:
            try: proc.kill()
            except Exception: pass
            return None
        best = None
        for line in out.splitlines():
            m = ANALYZE_LINE_RE.search(line)
            if m:
                depth, cp, pv = m.groups()
                pv_moves = pv.strip().split()
                if pv_moves:
                    best = {
                        "depth": int(depth),
                        "cp": int(cp),
                        "best_move": pv_moves[0],
                        "pv": pv_moves,
                        "decisive": abs(int(cp)) >= DECISIVE_CP,
                    }
        # `best` now holds the DEEPEST line seen (last match wins)
        return best


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("usage: python3 topaz_engine.py <topaz_path> <tps...>")
        sys.exit(1)
    eng = TopazEngine(sys.argv[1])
    tps = " ".join(sys.argv[2:])
    print(eng.analyze(tps))
