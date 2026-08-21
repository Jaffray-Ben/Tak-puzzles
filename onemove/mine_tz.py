"""PASS 1: TakZero-ONLY miner. No Topaz, no batching, no coupling.
Stores an eval row for EVERY analyzed position (flagged or not) so the merge
can always show TakZero's view. Resumable via processed_games.
valid=0 marks 'TakZero failed to evaluate' (starved second move / certain win /
<2 moves) -- the merge drops those positions entirely (strict rule)."""
import sqlite3, argparse, os, time
from takboard import replay_with_played_move
from playtak_to_ptn import playtak_to_ptn
from tei_engine import TeiEngine
from takzero_judge import takzero_judge

def init_db(path):
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE IF NOT EXISTS evals (
        source TEXT, game_id INTEGER, ply INTEGER,
        tps TEXT, to_move TEXT, played_move TEXT, move_number INTEGER,
        player_white TEXT, player_black TEXT, game_date INTEGER, game_result TEXT,
        flagged INTEGER, valid INTEGER, best_move TEXT,
        best_win INTEGER, second_win INTEGER, gap INTEGER, second_nodes INTEGER,
        PRIMARY KEY (source, game_id, ply))""")
    con.execute("""CREATE TABLE IF NOT EXISTS processed_games (
        source TEXT, game_id INTEGER, PRIMARY KEY (source, game_id))""")
    con.commit(); return con

def select_games(src, a):
    q = ("SELECT id,komi,result,player_white,player_black,date,notation FROM games "
         "WHERE size=6 AND notation!='' AND length(notation)>10 AND komi=? "
         "AND (capstones=1 OR capstones=-1) AND (result='R-0' OR result='0-R') "
         "ORDER BY id DESC")
    return src.execute(q, (a.komi,))

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True); p.add_argument("--tei", required=True)
    p.add_argument("--model", required=True); p.add_argument("--out", default="tz_pass.db")
    p.add_argument("--source", default="playtak-all"); p.add_argument("--komi", type=int, default=4)
    p.add_argument("--nodes", type=int, default=20000); p.add_argument("--multipv", type=int, default=5)
    p.add_argument("--gap", type=int, default=25); p.add_argument("--gap-max", type=int, default=40)
    p.add_argument("--trust-nodes", type=int, default=500)
    p.add_argument("--skip-opening", type=int, default=6); p.add_argument("--limit", type=int)
    a = p.parse_args()

    eng = TeiEngine(a.tei, a.model, multipv=a.multipv, env=os.environ.copy())
    src = sqlite3.connect(a.db); out = init_db(a.out)
    games = list(select_games(src, a))
    done = {r[0] for r in out.execute("SELECT game_id FROM processed_games WHERE source=?", (a.source,))}
    games = [g for g in games if g[0] not in done]
    if a.limit: games = games[:a.limit]
    print(f"TakZero pass: {len(games)} games ({len(done)} already done).", flush=True)

    n_flag = 0; start = time.time()
    for gi, (gid, komi, result, pw, pb, gdate, notation) in enumerate(games):
        try: positions = list(replay_with_played_move(notation, size=6, komi=komi or 0))
        except Exception:
            out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (a.source, gid)); continue
        n = len(positions)
        for idx, (ply, tomove, tps, played_raw) in enumerate(positions):
            mn = ply // 2 + 1
            if (a.skip_opening and mn <= a.skip_opening) or idx >= n - 1: continue
            try: res = eng.analyze(tps, nodes=a.nodes)
            except BrokenPipeError: eng.restart(); continue
            if not res: continue
            flagged, best, bw, sw, gap = takzero_judge(
                res, base_u=a.gap*2, max_u=a.gap_max*2, trust_nodes=a.trust_nodes)
            valid = 1 if sw is not None else 0
            sn = res[1].get("nodes") if len(res) > 1 else None
            out.execute("INSERT OR REPLACE INTO evals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (a.source, gid, ply, tps, tomove, playtak_to_ptn(played_raw), mn,
                 pw, pb, gdate, result, int(flagged), valid, best, bw, sw, gap, sn))
            if flagged: n_flag += 1
        out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (a.source, gid))
        if (gi + 1) % 5 == 0:
            out.commit(); el = time.time() - start; rate = (gi + 1) / el
            print(f"  [{gi+1}/{len(games)}] flagged={n_flag} | {rate*60:.1f} g/min | "
                  f"~{(len(games)-gi-1)/rate/60:.0f} min left", flush=True)
    out.commit(); eng.close()
    print(f"Done. {n_flag} flagged. -> {a.out}")

if __name__ == "__main__": main()
