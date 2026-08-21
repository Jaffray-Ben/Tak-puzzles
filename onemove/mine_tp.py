"""PASS 2: Topaz-ONLY miner (CPU only; no TakZero, no GPU env needed).
Same shape as mine_tz.py: an eval row for EVERY analyzed position, valid=0 when
Topaz failed to reach a trustworthy depth. Uses the connection pool for speed."""
import sqlite3, argparse, time
from takboard import replay_with_played_move
from playtak_to_ptn import playtak_to_ptn
from topaz_ws import TopazPool
from topaz_judge import topaz_judge

def init_db(path):
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE IF NOT EXISTS evals (
        source TEXT, game_id INTEGER, ply INTEGER,
        tps TEXT, to_move TEXT, played_move TEXT, move_number INTEGER,
        player_white TEXT, player_black TEXT, game_date INTEGER, game_result TEXT,
        flagged INTEGER, valid INTEGER, best_move TEXT,
        best_cp INTEGER, second_cp INTEGER, gap_u INTEGER, depth INTEGER,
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
    p.add_argument("--db", required=True); p.add_argument("--topaz-url", required=True)
    p.add_argument("--out", default="tp_pass.db"); p.add_argument("--source", default="playtak-all")
    p.add_argument("--komi", type=int, default=4)
    p.add_argument("--topaz-seconds", type=float, default=4.0)
    p.add_argument("--topaz-cp-cap", type=int, default=300)
    p.add_argument("--gap", type=int, default=25); p.add_argument("--gap-max", type=int, default=40)
    p.add_argument("--batch", type=int, default=2); p.add_argument("--topaz-threads", type=int, default=4)
    p.add_argument("--topaz-hash", type=int, default=256); p.add_argument("--multipv", type=int, default=5)
    p.add_argument("--skip-opening", type=int, default=6); p.add_argument("--limit", type=int)
    a = p.parse_args()

    pool = TopazPool(a.topaz_url, size=a.batch, multipv=a.multipv,
                     threads=a.topaz_threads, hash_mb=a.topaz_hash, halfkomi=a.komi)
    src = sqlite3.connect(a.db); out = init_db(a.out)
    games = list(select_games(src, a))
    done = {r[0] for r in out.execute("SELECT game_id FROM processed_games WHERE source=?", (a.source,))}
    games = [g for g in games if g[0] not in done]
    if a.limit: games = games[:a.limit]
    print(f"Topaz pass: {len(games)} games ({len(done)} already done).", flush=True)

    n_flag = 0; start = time.time()
    for gi, (gid, komi, result, pw, pb, gdate, notation) in enumerate(games):
        try: positions = list(replay_with_played_move(notation, size=6, komi=komi or 0))
        except Exception:
            out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (a.source, gid)); continue
        n = len(positions)
        todo = [(ply, tm, tps, pr, ply//2+1) for idx, (ply, tm, tps, pr) in enumerate(positions)
                if not (a.skip_opening and ply//2+1 <= a.skip_opening) and idx < n - 1]
        for bs in range(0, len(todo), a.batch):
            batch = todo[bs:bs+a.batch]
            results = pool.analyze_many([b[2] for b in batch], seconds=a.topaz_seconds)
            for k, (ply, tomove, tps, played_raw, mn) in enumerate(batch):
                ranked = results[k] if k < len(results) else []
                if not ranked:
                    out.execute("INSERT OR REPLACE INTO evals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (a.source, gid, ply, tps, tomove, playtak_to_ptn(played_raw), mn,
                         pw, pb, gdate, result, 0, 0, None, None, None, None, None))
                    continue
                flagged, best, bcp, scp, gap_u, _ = topaz_judge(
                    ranked, base_u=a.gap*2, max_u=a.gap_max*2, cp_cap=a.topaz_cp_cap)
                out.execute("INSERT OR REPLACE INTO evals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (a.source, gid, ply, tps, tomove, playtak_to_ptn(played_raw), mn,
                     pw, pb, gdate, result, int(flagged), 1, best, bcp, scp, gap_u,
                     ranked[0]["depth"]))
                if flagged: n_flag += 1
        out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (a.source, gid))
        if (gi + 1) % 5 == 0:
            out.commit(); el = time.time() - start; rate = (gi + 1) / el
            print(f"  [{gi+1}/{len(games)}] flagged={n_flag} | {rate*60:.1f} g/min | "
                  f"~{(len(games)-gi-1)/rate/60:.0f} min left", flush=True)
    out.commit(); pool.close()
    print(f"Done. {n_flag} flagged. -> {a.out}")

if __name__ == "__main__": main()
