"""DEEP PASS: Topaz-ONLY miner at high depth. Replaces the two-engine design.

Differences from mine_tp.py:
  * meant to run at much higher time/position (default 20s vs 6s) - depth is
    the detector now, there is no second engine to cross-check
  * 2 Topaz instances by default (--batch 2 = pool size 2, positions analyzed
    in parallel pairs); raise --batch if the Windows side can take it
  * road awareness at mining time (tak_roads, engine-free):
      - win-in-1 positions are SKIPPED before spending engine time (the "only
        move" is completing a road; pointless as a puzzle). --keep-win1 keeps.
      - road_threats stored per position (opponent immediate road count);
        0 = positional, >=1 = road-defense. Filterable in the report.
  * found-in-game positions are KEPT and tagged (found_in_game=1), not dropped:
    a position where the player found the only move is still a puzzle for
    everyone else. The report has a toggle.
  * --results lets you broaden beyond road-decided games (e.g.
    --results "R-0,0-R,F-0,0-F") once you confirm the games exist.

Throughput math you should see before launching: 2 instances at 20s/position
= ~6 positions/min = ~0.2 games/min = ~55h for 655 games. Use --limit for a
first batch, or lower --topaz-seconds; the pass is resumable either way.
"""
import sqlite3, argparse, time
from takboard import replay_with_played_move
from playtak_to_ptn import playtak_to_ptn
from topaz_ws import TopazPool
from topaz_judge import topaz_judge
from tak_roads import classify_position

try:
    from ptn_moves import norm_move
except ImportError:
    def norm_move(m): return m.replace("*", "").strip() if m else m

def init_db(path):
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE IF NOT EXISTS evals (
        source TEXT, game_id INTEGER, ply INTEGER,
        tps TEXT, to_move TEXT, played_move TEXT, move_number INTEGER,
        player_white TEXT, player_black TEXT, game_date INTEGER, game_result TEXT,
        flagged INTEGER, valid INTEGER, best_move TEXT,
        best_cp INTEGER, second_cp INTEGER, gap_u INTEGER, depth INTEGER,
        road_threats INTEGER, found_in_game INTEGER, deep INTEGER,
        played_cp INTEGER, played_rank INTEGER,
        PRIMARY KEY (source, game_id, ply))""")
    for col in ("deep INTEGER", "played_cp INTEGER", "played_rank INTEGER"):
        try: con.execute(f"ALTER TABLE evals ADD COLUMN {col}")
        except sqlite3.OperationalError: pass   # resuming an older DB
    con.execute("""CREATE TABLE IF NOT EXISTS processed_games (
        source TEXT, game_id INTEGER, PRIMARY KEY (source, game_id))""")
    con.commit(); return con

def select_games(src, a):
    results = [r.strip() for r in a.results.split(",") if r.strip()]
    ph = ",".join("?" * len(results))
    q = (f"SELECT id,komi,result,player_white,player_black,date,notation FROM games "
         f"WHERE size=6 AND notation!='' AND length(notation)>10 AND komi=? "
         f"AND (capstones=1 OR capstones=-1) AND result IN ({ph}) "
         + ("AND player_white NOT LIKE 'Guest%' AND player_black NOT LIKE 'Guest%' "
            if a.no_guests else "")
         + f"ORDER BY id DESC")
    return src.execute(q, (a.komi, *results))

def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", required=True); p.add_argument("--topaz-url", required=True)
    p.add_argument("--out", default="tp_deep.db"); p.add_argument("--source", default="playtak-all")
    p.add_argument("--komi", type=int, default=4)
    p.add_argument("--results", default="R-0,0-R",
                   help='comma list of game results to mine (e.g. "R-0,0-R,F-0,0-F")')
    p.add_argument("--topaz-seconds", type=float, default=10.0,
                   help="deep search per position (triage decides who gets it)")
    p.add_argument("--triage-seconds", type=float, default=0.0,
                   help="0 (default) = every position gets the full "
                        "--topaz-seconds (needed for blunder mining); "
                        "set e.g. 3.5 to enable two-stage triage")
    p.add_argument("--triage-frac", type=float, default=0.5,
                   help="fraction of the flag bar the shallow gap must reach "
                        "to earn the deep search")
    p.add_argument("--topaz-cp-cap", type=int, default=300)
    p.add_argument("--gap", type=int, default=25); p.add_argument("--gap-max", type=int, default=40)
    p.add_argument("--batch", type=int, default=2,
                   help="Topaz instances = positions analyzed in parallel")
    p.add_argument("--topaz-threads", type=int, default=4)
    p.add_argument("--topaz-hash", type=int, default=256)
    p.add_argument("--multipv", type=int, default=3)
    p.add_argument("--skip-opening", type=int, default=6); p.add_argument("--limit", type=int)
    p.add_argument("--no-guests", action="store_true",
                   help="skip games where either player is an anonymous Guest### "
                        "(shrinks the 16k pool, raises average game quality)")
    p.add_argument("--keep-win1", action="store_true",
                   help="also analyze positions where the mover can road immediately")
    a = p.parse_args()

    pool = TopazPool(a.topaz_url, size=a.batch, multipv=a.multipv,
                     threads=a.topaz_threads, hash_mb=a.topaz_hash, halfkomi=a.komi)
    src = sqlite3.connect(a.db); out = init_db(a.out)
    games = list(select_games(src, a))
    done = {r[0] for r in out.execute("SELECT game_id FROM processed_games WHERE source=?", (a.source,))}
    games = [g for g in games if g[0] not in done]
    if a.limit: games = games[:a.limit]
    print(f"Topaz deep pass: {len(games)} games ({len(done)} already done) "
          f"@ {a.topaz_seconds}s x {a.batch} instances.", flush=True)

    n_flag = n_road = n_found = n_skip1 = n_deep = 0
    start = time.time()
    for gi, (gid, komi, result, pw, pb, gdate, notation) in enumerate(games):
        try: positions = list(replay_with_played_move(notation, size=6, komi=komi or 0))
        except Exception:
            out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (a.source, gid)); continue
        n = len(positions)
        todo = []
        for idx, (ply, tm, tps, pr) in enumerate(positions):
            mn = ply // 2 + 1
            if (a.skip_opening and mn <= a.skip_opening) or idx >= n - 1: continue
            cls = classify_position(tps)
            if cls["win_in_1"] and not a.keep_win1:
                n_skip1 += 1; continue
            todo.append((ply, tm, tps, pr, mn, cls["opp_threats"]))
        for bs in range(0, len(todo), a.batch):
            batch = todo[bs:bs + a.batch]
            if a.triage_seconds > 0:
                results = list(pool.analyze_many([b[2] for b in batch],
                                                 seconds=a.triage_seconds))
                bar = a.triage_frac * a.gap * 2
                passers = []
                for k in range(len(batch)):
                    rk = results[k] if k < len(results) else []
                    if not rk: continue
                    _, _, _, _, g, _ = topaz_judge(rk, base_u=a.gap*2,
                                                   max_u=a.gap_max*2,
                                                   cp_cap=a.topaz_cp_cap)
                    if g is not None and g >= bar: passers.append(k)
                deep_mark = [0] * len(batch)
                if passers:
                    dres = pool.analyze_many([batch[k][2] for k in passers],
                                             seconds=a.topaz_seconds)
                    for j, k in enumerate(passers):
                        if j < len(dres) and dres[j]:
                            results[k] = dres[j]; deep_mark[k] = 1
                    n_deep += sum(deep_mark)
            else:
                results = list(pool.analyze_many([b[2] for b in batch],
                                                 seconds=a.topaz_seconds))
                deep_mark = [1] * len(batch)
                n_deep += len(batch)   # no triage: every position got full seconds
            for k, (ply, tomove, tps, played_raw, mn, threats) in enumerate(batch):
                played = playtak_to_ptn(played_raw)
                ranked = results[k] if k < len(results) else []
                if not ranked:
                    out.execute("INSERT OR REPLACE INTO evals VALUES "
                                "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (a.source, gid, ply, tps, tomove, played, mn, pw, pb, gdate,
                         result, 0, 0, None, None, None, None, None, threats, 0,
                         deep_mark[k], None, None))
                    continue
                flagged, best, bcp, scp, gap_u, _ = topaz_judge(
                    ranked, base_u=a.gap*2, max_u=a.gap_max*2, cp_cap=a.topaz_cp_cap)
                found = int(bool(played and best and norm_move(played) == norm_move(best)))
                pcp = prank = None
                if played:
                    pn = norm_move(played)
                    for ri, line in enumerate(ranked):
                        if norm_move(line.get("move")) == pn:
                            pcp, prank = line.get("cp"), ri + 1; break
                out.execute("INSERT OR REPLACE INTO evals VALUES "
                            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (a.source, gid, ply, tps, tomove, played, mn, pw, pb, gdate,
                     result, int(flagged), 1, best, bcp, scp, gap_u,
                     ranked[0]["depth"], threats, found, deep_mark[k], pcp, prank))
                if flagged:
                    n_flag += 1
                    if threats: n_road += 1
                    if found: n_found += 1
        out.execute("INSERT OR IGNORE INTO processed_games VALUES (?,?)", (a.source, gid))
        out.commit()
        el = time.time() - start; rate = (gi + 1) / el
        print(f"  [{gi+1}/{len(games)}] flagged={n_flag} (road={n_road} found={n_found}) "
              f"deep={n_deep} win1-skipped={n_skip1} | {rate*60:.2f} g/min | "
              f"~{(len(games)-gi-1)/rate/3600:.1f} h left", flush=True)
    out.commit(); pool.close()
    print(f"Done. {n_flag} flagged ({n_road} road-defense, {n_found} found-in-game). -> {a.out}")

if __name__ == "__main__": main()
