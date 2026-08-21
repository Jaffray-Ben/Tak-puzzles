"""Prove tak_apply.py against the pass DBs themselves:
  1. serialize(parse(tps)) must reproduce every stored TPS byte-for-byte
  2. apply_move(tps[ply], played[ply]) must equal tps[ply+1] for every
     consecutive-ply pair in the same game (both DBs)
Run: python3 validate_tak_apply.py [--tz tz_pass.db] [--tp tp_pass.db]"""
import sqlite3, argparse, sys
from tak_apply import parse_tps, serialize_tps, apply_move

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tz", default="tz_pass.db")
    ap.add_argument("--tp", default="tp_pass.db")
    a = ap.parse_args()

    rt_bad = ap_bad = rt_n = ap_n = 0
    for db in (a.tz, a.tp):
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for (tps,) in con.execute("SELECT tps FROM evals"):
            rt_n += 1
            try:
                if serialize_tps(*parse_tps(tps)) != tps:
                    rt_bad += 1
                    if rt_bad <= 3: print(f"ROUNDTRIP MISMATCH [{db}]: {tps}")
            except Exception as e:
                rt_bad += 1
                if rt_bad <= 3: print(f"ROUNDTRIP ERROR [{db}]: {e}: {tps}")
        q = """SELECT a.tps, a.played_move, b.tps FROM evals a
               JOIN evals b ON a.source=b.source AND a.game_id=b.game_id
                            AND b.ply=a.ply+1"""
        for tps0, played, tps1 in con.execute(q):
            ap_n += 1
            try:
                got = apply_move(tps0, played)
                if got != tps1:
                    ap_bad += 1
                    if ap_bad <= 5:
                        print(f"APPLY MISMATCH [{db}] move={played}\n  from: {tps0}\n  want: {tps1}\n  got:  {got}")
            except Exception as e:
                ap_bad += 1
                if ap_bad <= 5:
                    print(f"APPLY ERROR [{db}] move={played}: {e}\n  from: {tps0}")
        con.close()
    print(f"roundtrip: {rt_n - rt_bad}/{rt_n} ok | apply: {ap_n - ap_bad}/{ap_n} ok")
    sys.exit(1 if (rt_bad or ap_bad) else 0)

if __name__ == "__main__":
    main()
