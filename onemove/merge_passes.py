"""MERGE: join the two independent passes into the final puzzles DB.
Rules (all in ONE inspectable place now):
  * only games processed by BOTH passes are merged
  * a position needs BOTH rows valid, else dropped (strict either-engine rule)
  * both flag same move -> agreed; both flag diff move -> takzero-only (TZ ref);
    one flags -> that engine's category
  * missed-move filter (norm_move: smash '*' ignored), tinue cross-check, band
Output schema matches make_agree_html.py, so the HTML works unchanged."""
import sqlite3, argparse
from ptn_moves import norm_move
from topaz_judge import advantage_band
from tinue_filter import load_tinue_keys, is_tinue

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tz-db", default="tz_pass.db"); p.add_argument("--tp-db", default="tp_pass.db")
    p.add_argument("--out", default="merged.db"); p.add_argument("--tinue-db")
    a = p.parse_args()

    tz = sqlite3.connect(a.tz_db); tp = sqlite3.connect(a.tp_db)
    out = sqlite3.connect(a.out)
    out.execute("DROP TABLE IF EXISTS puzzles")
    out.execute("""CREATE TABLE puzzles (
        id INTEGER PRIMARY KEY AUTOINCREMENT, tps TEXT, to_move TEXT, category TEXT,
        best_move TEXT, played_move TEXT, tz_best_win INTEGER, tz_second_win INTEGER,
        tz_gap INTEGER, tz_best_move TEXT, topaz_cp INTEGER, topaz_second_cp INTEGER,
        topaz_gap INTEGER, topaz_best_move TEXT, topaz_depth INTEGER, band TEXT,
        source TEXT, game_id INTEGER, player_white TEXT, player_black TEXT,
        game_date INTEGER, game_result TEXT, move_number INTEGER)""")

    tzg = {r[0] for r in tz.execute("SELECT game_id FROM processed_games")}
    tpg = {r[0] for r in tp.execute("SELECT game_id FROM processed_games")}
    both = tzg & tpg
    print(f"games: tz={len(tzg)} tp={len(tpg)} merged={len(both)}")

    tinue = load_tinue_keys(a.tinue_db) if a.tinue_db else set()
    if tinue: print(f"tinue cross-check: {len(tinue)} positions")

    tpz = {(r[0], r[1], r[2]): r for r in tp.execute("SELECT * FROM evals")}
    counts = {"agreed":0,"takzero-only":0,"topaz-only":0,
              "dropped_invalid":0,"dropped_missed":0,"dropped_tinue":0,"no_counterpart":0}

    for z in tz.execute("SELECT * FROM evals"):
        (src, gid, ply, tps, tomove, played, mn, pw, pb, gdate, gres,
         zflag, zvalid, zbest, zbw, zsw, zgap, zsn) = z
        if gid not in both: continue
        t = tpz.get((src, gid, ply))
        if t is None:
            counts["no_counterpart"] += 1; continue
        (_,_,_,_,_,_,_,_,_,_,_, tflag, tvalid, tbest, tbcp, tscp, tgap, tdep) = t
        if not zflag and not tflag: continue
        if not (zvalid and tvalid):
            counts["dropped_invalid"] += 1; continue
        same = zbest and tbest and norm_move(zbest) == norm_move(tbest)
        if zflag and tflag and same: cat, ref = "agreed", zbest
        elif zflag and tflag:        cat, ref = "takzero-only", zbest
        elif zflag:                  cat, ref = "takzero-only", zbest
        else:                        cat, ref = "topaz-only", tbest
        if played and ref and norm_move(played) == norm_move(ref):
            counts["dropped_missed"] += 1; continue
        if tinue and is_tinue(tps, tinue):
            counts["dropped_tinue"] += 1; continue
        out.execute("""INSERT INTO puzzles (tps,to_move,category,best_move,played_move,
            tz_best_win,tz_second_win,tz_gap,tz_best_move,topaz_cp,topaz_second_cp,
            topaz_gap,topaz_best_move,topaz_depth,band,source,game_id,player_white,
            player_black,game_date,game_result,move_number)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (tps, tomove, cat, ref, played, zbw, zsw, zgap, zbest, tbcp, tscp, tgap,
             tbest, tdep, advantage_band(tscp), src, gid, pw, pb, gdate, gres, mn))
        counts[cat] += 1
    out.commit()
    print("merge result:", counts)
    print(f"-> {a.out}  (build HTML: python3 make_agree_html.py --db {a.out})")

if __name__ == "__main__": main()
