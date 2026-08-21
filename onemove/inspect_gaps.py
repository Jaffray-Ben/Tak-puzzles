"""Show the ACTUAL engine gaps on deferred positions so thresholds can be set
from data instead of guesswork. Re-analyzes each deferred position with both
engines and prints the two gaps side by side."""
import sqlite3, argparse, os
from concurrent.futures import ThreadPoolExecutor
from tei_engine import TeiEngine
from topaz_ws import TopazWS
from topaz_judge import topaz_judge
from mine_agree2 import takzero_judge

p = argparse.ArgumentParser()
p.add_argument("--db", default="agree2.db")
p.add_argument("--tei", required=True)
p.add_argument("--model", required=True)
p.add_argument("--topaz-url", required=True)
p.add_argument("--nodes", type=int, default=10000)
p.add_argument("--topaz-seconds", type=float, default=3.0)
p.add_argument("--min-second-nodes", type=int, default=250)
p.add_argument("--gap", type=int, default=25)
p.add_argument("--best-max", type=int, default=95)
p.add_argument("--topaz-margin", type=int, default=150)
p.add_argument("--topaz-cp-max", type=int, default=1000)
p.add_argument("--forced-cp", type=int, default=5000)
p.add_argument("--limit", type=int, default=30)
args = p.parse_args()

eng = TeiEngine(args.tei, args.model, multipv=5, env=os.environ.copy())
tp = TopazWS(args.topaz_url, multipv=5, threads=4, hash_mb=512, halfkomi=4)
con = sqlite3.connect(args.db)

rows = list(con.execute(
    f"SELECT tps, reason, played_move FROM deferred LIMIT {args.limit}"))
print(f"{'TZ gap%':>8} {'TZ move':>10} | {'TP gap cp':>10} {'TP cp':>7} {'TP move':>10} | same? reason")
print("-" * 78)
for tps, reason, played in rows:
    with ThreadPoolExecutor(max_workers=2) as ex:
        f1 = ex.submit(eng.analyze, tps, args.nodes)
        f2 = ex.submit(tp.analyze, tps, args.topaz_seconds)
        res = f1.result(); ranked = f2.result()
    tzf, tzb, tzbw, tzsw, tzg = takzero_judge(res, args)
    tpf, tpb, tpcp, tpsc, tpg, _ = topaz_judge(
        ranked, margin=args.topaz_margin, cp_max=args.topaz_cp_max,
        forced_cp=args.forced_cp)
    same = "yes" if (tzb and tzb == tpb) else "no"
    tzg_s = f"{tzg/10:.0f}" if tzg is not None else "-"
    print(f"{tzg_s:>8} {str(tzb):>10} | {str(tpg):>10} {str(tpcp):>7} {str(tpb):>10} | {same:>4}  {reason}")

eng.close(); tp.close()
