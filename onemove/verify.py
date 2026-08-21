"""VERIFY: play-and-evaluate verification of the disputed + invalid-dropped positions.

Reads tz_pass.db / tp_pass.db STRICTLY READ-ONLY (sqlite mode=ro URIs).
Writes ONLY verified.db + agreement_verified.html. Never touches merged.db /
agreement.html.

What it does
  1. Re-derives the merge classification from the two pass DBs (same rules as
     merge_passes.py, same norm_move / missed-move / tinue filters), keeping:
       * takzero-only / topaz-only / agreed candidates  (the disputed singletons)
       * RECOVERY candidates: positions one engine flagged but the other's row
         was valid=0 (starved second move etc.) - the strict merge dropped
         these; here we recover them via play-and-evaluate.
  2. For each candidate: fresh multipv root analysis from BOTH engines ->
     alternative moves = union of both engines' top-k minus the reference best
     (escapes a single engine's policy blind spot). Each alternative AND the
     reference move is PLAYED on the board (tak_apply, validated against all
     31,896 consecutive-ply pairs in the pass DBs) and the child position is
     searched by both engines.
  3. Only-move criterion re-tested from child evals: the FLAGGING engine
     (reference) must refute every alternative -- its child must beat each
     alternative's child by >= --verify-gap percent. --verify-gap sits BELOW
     the mining --gap on purpose: the children come from a fresh, different
     search, so demanding they reproduce the exact mining margin would fail
     genuine only-moves to search variance. The other engine's margin is
     recorded as advisory (shown in the report) but does not gate the verdict.
  4. verified.db: `puzzles` table is column-compatible with merged.db (so
     make_agree_html.py still works against it) plus verification columns;
     `refutations` holds the per-alternative evidence; `verify_meta` the params.
     Resumable: interrupted runs skip already-verified positions.

Modes
  --dry-run    selection + DB skeleton + HTML only, no engines needed
  --probe      print one raw result object from each engine, then exit
               (confirms result dict key names on your setup)
  --html-only  regenerate the HTML from an existing verified.db

Interface notes (kept in ONE place - see EXTRACTORS + CRITERION sections):
  * TeiEngine / TopazPool are imported from your existing modules and called
    exactly as the miners call them.
  * Result-dict key names are auto-detected from candidate lists; run --probe
    once and adjust MOVE_KEYS / WIN_KEYS / CP_KEYS if detection fails.
  * Topaz cp -> win% uses a logistic approximation by default. To keep the
    criterion identical to mining, point tp_cp_to_halfpct() at your
    eval_scale.py curve (TODO marked below).
"""
import sqlite3, argparse, json, os, sys, time
from tak_apply import apply_move, IllegalMove
from tak_roads import classify_position

# ---------------------------------------------------------------- house modules
try:                                    # exact normalization used by the merge
    from ptn_moves import norm_move
except ImportError:                     # fallback reproduces merge counts 28/1/42
    def norm_move(m): return m.replace("*", "").strip() if m else m

try:
    from topaz_judge import advantage_band
except ImportError:
    def advantage_band(scp): return None   # band shown as '-' until module present

# ------------------------------------------------------------------- EXTRACTORS
# Confirmed against --probe on riddle's setup 2026-07-20:
#   TakZero: {'rank','nodes','win_permille','draw','loss','cp','move','pv'}
#   Topaz:   {'rank','cp','move','pv','depth'}
# win_permille is TakZero's win-prob signal (0..1000); 'cp' exists on BOTH but
# is only meaningful for Topaz's eval axis, so WIN_KEYS must not fall back to it.
MOVE_KEYS = ("move", "bestmove", "ptn", "mv", "pv")
WIN_KEYS = ("win_permille", "win_pm", "win", "winrate", "q", "value")
CP_KEYS = ("cp", "score", "eval", "value")

def _first_key(d, keys, what):
    for k in keys:
        if k in d and d[k] is not None:
            v = d[k]
            if k == "pv" and isinstance(v, str):
                v = v.split()[0]
            return v
    raise KeyError(f"no {what} key in result {list(d)[:8]} - run --probe and "
                   f"extend {what.upper()}_KEYS at top of verify.py")

def entry_move(d): return str(_first_key(d, MOVE_KEYS, "move"))
def entry_win(d):  return float(_first_key(d, WIN_KEYS, "win"))    # per-mille, side to move
def entry_cp(d):   return float(_first_key(d, CP_KEYS, "cp"))      # centipawns, side to move

# -------------------------------------------------------------------- CRITERION
def tz_child_us(win_pm):
    """TakZero child eval (side to move = opponent, per-mille) -> our win per-mille."""
    return 1000.0 - win_pm

def tp_child_us(cp):
    """Topaz child eval (side to move = opponent) -> our centipawns."""
    return -cp

try:                       # exact unified +/-100 "u" scale used by the judges
    from eval_scale import topaz_to_u as _tp_u
except ImportError:
    _tp_u = None               # container/dev fallback below

def tp_cp_to_halfpct(cp, cap=300):
    """Fallback only: logistic approximation of eval_scale.topaz_to_u (+100).
    Differences on this curve approximate u-gaps; on your machine the real
    curve imports and this is never used."""
    cp = max(-cap, min(cap, cp))
    return 100.0 / (1.0 + 10.0 ** (-cp / 150.0)) * 2.0

def tp_margin_u(ref_cp, alt_cp, cap=300):
    """Topaz margin in unified u units (same scale as tz per-mille/5)."""
    if ref_cp is None or alt_cp is None:
        return None
    if _tp_u is not None:
        return _tp_u(ref_cp) - _tp_u(alt_cp)
    return tp_cp_to_halfpct(ref_cp, cap) - tp_cp_to_halfpct(alt_cp, cap)

def tz_halfpct(win_pm):
    return win_pm / 5.0                       # per-mille -> half-percent

# ------------------------------------------------------------------------- misc
RO = lambda p: sqlite3.connect(f"file:{p}?mode=ro", uri=True)

def log(*a): print(*a, flush=True)

# ------------------------------------------------------------ candidate selection
def select_candidates(a):
    """Mirror merge_passes.py classification; return list of candidate dicts."""
    tz, tp = RO(a.tz_db), RO(a.tp_db)
    tzg = {r[0] for r in tz.execute("SELECT game_id FROM processed_games")}
    tpg = {r[0] for r in tp.execute("SELECT game_id FROM processed_games")}
    both = tzg & tpg
    tinue = set()
    if a.tinue_db:
        from tinue_filter import load_tinue_keys
        tinue = load_tinue_keys(a.tinue_db)
    tpz = {(r[0], r[1], r[2]): r for r in tp.execute("SELECT * FROM evals")}
    cands, counts = [], {"agreed": 0, "takzero-only": 0, "topaz-only": 0,
                         "recover": 0, "dropped_missed": 0,
                         "dropped_missed_recovery": 0, "dropped_tinue": 0}
    for z in tz.execute("SELECT * FROM evals"):
        (src, gid, ply, tps, tomove, played, mn, pw, pb, gdate, gres,
         zflag, zvalid, zbest, zbw, zsw, zgap, zsn) = z
        if gid not in both: continue
        t = tpz.get((src, gid, ply))
        if t is None: continue
        (_, _, _, _, _, _, _, _, _, _, _, tflag, tvalid, tbest, tbcp, tscp, tgap, tdep) = t
        if not zflag and not tflag: continue
        recovered = 0
        if not (zvalid and tvalid):
            recovered = 1
            cat = "takzero-only" if zflag else "topaz-only"
            ref = zbest if zflag else tbest
        else:
            same = zbest and tbest and norm_move(zbest) == norm_move(tbest)
            if zflag and tflag and same: cat, ref = "agreed", zbest
            elif zflag:                  cat, ref = "takzero-only", zbest
            else:                        cat, ref = "topaz-only", tbest
        if played and ref and norm_move(played) == norm_move(ref):
            counts["dropped_missed_recovery" if recovered else "dropped_missed"] += 1
            continue
        if tinue:
            from tinue_filter import is_tinue
            if is_tinue(tps, tinue):
                counts["dropped_tinue"] += 1; continue
        counts["recover" if recovered else cat] += 1
        cands.append(dict(source=src, game_id=gid, ply=ply, tps=tps, to_move=tomove,
                          played=played, move_number=mn, player_white=pw,
                          player_black=pb, game_date=gdate, game_result=gres,
                          category=cat, recovered=recovered, ref=ref,
                          tz=dict(flag=zflag, valid=zvalid, best=zbest, bw=zbw,
                                  sw=zsw, gap=zgap, sn=zsn),
                          tp=dict(flag=tflag, valid=tvalid, best=tbest, bcp=tbcp,
                                  scp=tscp, gap=tgap, depth=tdep)))
    tz.close(); tp.close()
    return cands, counts

def select_candidates_tp_only(a):
    """Topaz-only selection from a single pass DB (tp_pass.db or tp_deep.db).
    Keeps found-in-game positions (tagged, toggleable in the report) instead of
    dropping them; tags road-defense positions; collapses same-game same-best
    near-duplicate chains (keeps the largest-gap instance)."""
    tp = RO(a.tp_db)
    cols = {r[1] for r in tp.execute("PRAGMA table_info(evals)")}
    has_road, has_found = "road_threats" in cols, "found_in_game" in cols
    tinue = set()
    if a.tinue_db:
        from tinue_filter import load_tinue_keys
        tinue = load_tinue_keys(a.tinue_db)
    counts = {"topaz-only": 0, "found_in_game": 0, "road_defense": 0,
              "dropped_tinue": 0, "dup_collapsed": 0}
    cands = []
    sel = ("SELECT source, game_id, ply, tps, to_move, played_move, move_number, "
           "player_white, player_black, game_date, game_result, best_move, "
           "best_cp, second_cp, gap_u, depth"
           + (", road_threats" if has_road else "")
           + (", found_in_game" if has_found else "")
           + " FROM evals WHERE flagged=1 AND valid=1 ORDER BY game_id, ply")
    for r in tp.execute(sel):
        (src, gid, ply, tps, tomove, played, mn, pw, pb, gdate, gres,
         tbest, tbcp, tscp, tgap, tdep) = r[:16]
        i = 16
        threats = r[i] if has_road else None
        if has_road: i += 1
        found = r[i] if has_found else None
        if threats is None:
            threats = classify_position(tps)["opp_threats"]
        if found is None:
            found = int(bool(played and tbest and
                             norm_move(played) == norm_move(tbest)))
        if tinue:
            from tinue_filter import is_tinue
            if is_tinue(tps, tinue):
                counts["dropped_tinue"] += 1; continue
        counts["topaz-only"] += 1
        if found: counts["found_in_game"] += 1
        if threats: counts["road_defense"] += 1
        cands.append(dict(source=src, game_id=gid, ply=ply, tps=tps, to_move=tomove,
                          played=played, move_number=mn, player_white=pw,
                          player_black=pb, game_date=gdate, game_result=gres,
                          category="topaz-only", recovered=0, ref=tbest,
                          road_threats=threats, found=int(found), dup_of=None,
                          tz=dict(flag=0, valid=0, best=None, bw=None, sw=None,
                                  gap=None, sn=None),
                          tp=dict(flag=1, valid=1, best=tbest, bcp=tbcp,
                                  scp=tscp, gap=tgap, depth=tdep)))
    tp.close()
    # dedup: chain same-game same-best candidates within 10 plies; keep max gap
    groups, cur = [], []
    for c in cands:  # already ordered by game, ply
        if (cur and c["game_id"] == cur[-1]["game_id"]
                and norm_move(c["ref"]) == norm_move(cur[-1]["ref"])
                and c["ply"] - cur[-1]["ply"] <= 10):
            cur.append(c)
        else:
            if cur: groups.append(cur)
            cur = [c]
    if cur: groups.append(cur)
    for g in groups:
        if len(g) == 1: continue
        keep = max(g, key=lambda c: c["tp"]["gap"] or 0)
        for c in g:
            if c is not keep:
                c["dup_of"] = keep["ply"]
                counts["dup_collapsed"] += 1
    return cands, counts

# ------------------------------------------------------------------- output db
def init_out(path):
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE IF NOT EXISTS puzzles (
        id INTEGER PRIMARY KEY AUTOINCREMENT, tps TEXT, to_move TEXT, category TEXT,
        best_move TEXT, played_move TEXT, tz_best_win INTEGER, tz_second_win INTEGER,
        tz_gap INTEGER, tz_best_move TEXT, topaz_cp INTEGER, topaz_second_cp INTEGER,
        topaz_gap INTEGER, topaz_best_move TEXT, topaz_depth INTEGER, band TEXT,
        source TEXT, game_id INTEGER, player_white TEXT, player_black TEXT,
        game_date INTEGER, game_result TEXT, move_number INTEGER,
        verified INTEGER, recovered INTEGER, verify_note TEXT,
        fresh_tz_best TEXT, fresh_tp_best TEXT, n_alts INTEGER,
        min_margin_tz REAL, min_margin_tp REAL, ply_key INTEGER,
        road_tag TEXT, found_in_game INTEGER, dup_of INTEGER,
        UNIQUE (source, game_id, ply_key))""")
    for col, typ in (("road_tag", "TEXT"), ("found_in_game", "INTEGER"),
                     ("dup_of", "INTEGER")):
        try: con.execute(f"ALTER TABLE puzzles ADD COLUMN {col} {typ}")
        except sqlite3.OperationalError: pass   # already there
    con.execute("""CREATE TABLE IF NOT EXISTS refutations (
        source TEXT, game_id INTEGER, ply_key INTEGER, alt_move TEXT,
        child_tps TEXT, tz_child_us REAL, tp_child_us REAL,
        margin_tz REAL, margin_tp REAL, refuted_tz INTEGER, refuted_tp INTEGER,
        refuted INTEGER, note TEXT,
        PRIMARY KEY (source, game_id, ply_key, alt_move))""")
    con.execute("""CREATE TABLE IF NOT EXISTS verify_meta (
        key TEXT PRIMARY KEY, value TEXT)""")
    con.commit()
    return con

def upsert_puzzle(out, c, verified, note, fresh_tz, fresh_tp, n_alts, mm_tz, mm_tp):
    threats = c.get("road_threats")
    road_tag = f"road-defense({threats})" if threats else None
    out.execute("""INSERT OR REPLACE INTO puzzles (tps,to_move,category,best_move,
        played_move,tz_best_win,tz_second_win,tz_gap,tz_best_move,topaz_cp,
        topaz_second_cp,topaz_gap,topaz_best_move,topaz_depth,band,source,game_id,
        player_white,player_black,game_date,game_result,move_number,verified,
        recovered,verify_note,fresh_tz_best,fresh_tp_best,n_alts,min_margin_tz,
        min_margin_tp,ply_key,road_tag,found_in_game,dup_of)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (c["tps"], c["to_move"], c["category"], c["ref"], c["played"],
         c["tz"]["bw"], c["tz"]["sw"], c["tz"]["gap"], c["tz"]["best"],
         c["tp"]["bcp"], c["tp"]["scp"], c["tp"]["gap"], c["tp"]["best"],
         c["tp"]["depth"], advantage_band(c["tp"]["scp"]), c["source"],
         c["game_id"], c["player_white"], c["player_black"], c["game_date"],
         c["game_result"], c["move_number"], verified, c["recovered"], note,
         fresh_tz, fresh_tp, n_alts, mm_tz, mm_tp, c["ply"],
         road_tag, c.get("found", 0), c.get("dup_of")))

# ---------------------------------------------------------------- verification
def verify_candidate(c, eng, pool, a, out):
    tps, ref = c["tps"], c["ref"]
    # fresh roots -> alternative pool (TakZero skipped entirely under --no-tz)
    tz_root = []
    if eng is not None:
        try:
            tz_root = eng.analyze(tps, nodes=a.nodes) or []
        except BrokenPipeError:
            eng.restart()
            tz_root = eng.analyze(tps, nodes=a.nodes) or []
    tp_root = (pool.analyze_many([tps], seconds=a.topaz_seconds) or [[]])[0]
    tz_moves = [entry_move(e) for e in tz_root[:a.alt_k]]
    tp_moves = [entry_move(e) for e in tp_root[:a.alt_k]]
    fresh_tz = tz_moves[0] if tz_moves else None
    fresh_tp = tp_moves[0] if tp_moves else None
    seen, alts = {norm_move(ref)}, []
    for mv in [m for pair in zip(tz_moves, tp_moves) for m in pair] + tz_moves + tp_moves:
        if mv and norm_move(mv) not in seen:
            seen.add(norm_move(mv)); alts.append(mv)
        if len(alts) >= a.max_alts: break

    def child_evals(moves):
        """play each move, search each child with both engines -> our-perspective values"""
        rows = {}
        kids = {}
        for mv in moves:
            try:
                kids[mv] = apply_move(tps, mv)
            except IllegalMove as e:
                rows[mv] = (None, None, f"illegal: {e}")
        order = [m for m in moves if m in kids]
        tp_res = pool.analyze_many([kids[m] for m in order], seconds=a.child_seconds) \
                 if order else []
        for i, mv in enumerate(order):
            tzv = tpv = None
            if eng is not None:
                try:
                    r = eng.analyze(kids[mv], nodes=a.child_nodes)
                    if r: tzv = tz_child_us(entry_win(r[0]))
                except BrokenPipeError:
                    eng.restart()
            rr = tp_res[i] if i < len(tp_res) else []
            if rr: tpv = tp_child_us(entry_cp(rr[0]))
            rows[mv] = (tzv, tpv, None)
        return rows, kids

    ev, kids = child_evals([ref] + alts)
    ref_tz, ref_tp, ref_err = ev[ref]
    thr = a.verify_gap * 2.0            # half-percent units: the REFUTATION bar,
    mining_thr = a.gap * 2.0           # deliberately below the mining gap (variance)
    ref_engine = "tp" if (a.no_tz or c["category"] == "topaz-only") else "tz"
    n_ok, mm_tz, mm_tp = 0, None, None
    all_refuted = bool(alts) and ref_err is None
    for mv in alts:
        tzv, tpv, err = ev[mv]
        m_tz = tz_halfpct(ref_tz) - tz_halfpct(tzv) if None not in (ref_tz, tzv) else None
        m_tp = tp_margin_u(ref_tp, tpv, a.topaz_cp_cap)
        r_tz = m_tz is not None and m_tz >= thr          # advisory unless tz is ref
        r_tp = m_tp is not None and m_tp >= thr          # advisory unless tp is ref
        m_ref = m_tz if ref_engine == "tz" else m_tp     # reference engine's margin
        refuted = m_ref is not None and m_ref >= thr     # reference ENGINE decides
        if err is None and refuted: n_ok += 1
        else: all_refuted = False
        if m_ref is not None and (mm_tz is None or m_ref < mm_tz): mm_tz = m_ref  # min ref margin
        mm_tp = m_tp if m_tp is not None and (mm_tp is None or m_tp < mm_tp) else mm_tp
        out.execute("INSERT OR REPLACE INTO refutations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (c["source"], c["game_id"], c["ply"], mv, kids.get(mv), tzv, tpv,
             m_tz, m_tp, int(r_tz), int(r_tp), int(refuted), err))
    out.execute("INSERT OR REPLACE INTO refutations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (c["source"], c["game_id"], c["ply"], f"[ref] {ref}", kids.get(ref),
         ref_tz, ref_tp, None, None, None, None, None, ref_err))
    verified = int(all_refuted)
    eng_name = "Topaz" if ref_engine == "tp" else "TakZero"
    note = ref_err or (f"{n_ok}/{len(alts)} alternatives refuted by {eng_name} "
                       f"(bar {a.verify_gap:.0f}%; mining gap was {a.gap:.0f}%)")
    upsert_puzzle(out, c, verified, note, fresh_tz, fresh_tp, len(alts), mm_tz, mm_tp)
    return verified

# ------------------------------------------------------------------------ main
def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tz-db", default="tz_pass.db"); p.add_argument("--tp-db", default="tp_pass.db")
    p.add_argument("--out", default="verified.db")
    p.add_argument("--html", default="agreement_verified.html")
    p.add_argument("--tei"); p.add_argument("--model"); p.add_argument("--topaz-url")
    p.add_argument("--komi", type=int, default=4)
    p.add_argument("--multipv", type=int, default=5); p.add_argument("--alt-k", type=int, default=5)
    p.add_argument("--max-alts", type=int, default=8)
    p.add_argument("--nodes", type=int, default=20000)
    p.add_argument("--child-nodes", type=int, default=20000)
    p.add_argument("--topaz-seconds", type=float, default=4.0)
    p.add_argument("--child-seconds", type=float, default=4.0)
    p.add_argument("--topaz-threads", type=int, default=4)
    p.add_argument("--topaz-hash", type=int, default=256)
    p.add_argument("--topaz-pool", type=int, default=2,
                   help="concurrent Topaz instances during verification (default 2)")
    p.add_argument("--topaz-cp-cap", type=int, default=300)
    p.add_argument("--gap", type=float, default=25.0,
                   help="mining gap in percent (for display / reference only)")
    p.add_argument("--verify-gap", type=float, default=11.0,
                   help="refutation bar in percent for played-out children; "
                        "set below --gap to absorb child-search variance (default 11)")
    p.add_argument("--include-agreed", action="store_true",
                   help="child-verify 'agreed' positions too (default: pass through)")
    p.add_argument("--tinue-db")
    p.add_argument("--tp-only", action="store_true",
                   help="Topaz-only pipeline: select from --tp-db alone "
                        "(tp_pass.db or tp_deep.db); implies --no-tz")
    p.add_argument("--no-tz", action="store_true",
                   help="never touch TakZero (no TEI, no CUDA env); "
                        "Topaz is the reference engine")
    p.add_argument("--limit", type=int)
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--probe", action="store_true")
    p.add_argument("--html-only", action="store_true")
    p.add_argument("--fresh", action="store_true", help="ignore resume state, redo all")
    a = p.parse_args()
    if a.tp_only: a.no_tz = True

    if a.tp_only:                    # single-engine pipeline: shed the old names
        if a.out == "verified.db": a.out = "verified_tp.db"
        if a.html == "agreement_verified.html": a.html = "one_move_puzzles.html"

    if a.tp_only and not a.html_only and os.path.exists(a.out):
        _old = sqlite3.connect(f"file:{a.out}?mode=ro", uri=True)
        try:
            mixed = [r[0] for r in _old.execute(
                "SELECT DISTINCT category FROM puzzles") if r[0] != "topaz-only"]
        except sqlite3.OperationalError:
            mixed = []
        _old.close()
        if mixed:
            sys.exit(f"{a.out} holds old two-engine results (categories: {mixed}); "
                     f"point --out at a fresh file (verify.sh tp uses verified_tp.db) "
                     f"or move the old file aside - refusing to mix result sets")

    checks = [(a.tp_db, "--tp-db")] if a.tp_only else \
             [(a.tz_db, "--tz-db"), (a.tp_db, "--tp-db")]
    for path, name in checks:
        if not os.path.exists(path): sys.exit(f"{name} {path} not found")

    if a.html_only:
        from make_verified_html import build_html
        build_html(a.out, a.html)
        log(f"-> {a.html}"); return

    out = init_out(a.out)
    cands, counts = (select_candidates_tp_only(a) if a.tp_only
                     else select_candidates(a))
    log(f"selection: {counts}  (candidates={len(cands)})")

    if a.probe:
        if not cands: sys.exit("no candidates to probe with")
        tps = cands[0]["tps"]
        from topaz_ws import TopazPool
        pool = TopazPool(a.topaz_url, size=1, multipv=a.multipv, threads=a.topaz_threads,
                         hash_mb=a.topaz_hash, halfkomi=a.komi)
        if not a.no_tz:
            from tei_engine import TeiEngine
            eng = TeiEngine(a.tei, a.model, multipv=a.multipv, env=os.environ.copy())
            log("TakZero raw:", (eng.analyze(tps, nodes=2000) or ["<empty>"])[0])
            eng.close()
        log("Topaz raw:  ", ((pool.analyze_many([tps], seconds=1.0) or [[]])[0] or ["<empty>"])[0])
        pool.close(); return

    todo = [c for c in cands if (a.include_agreed or c["category"] != "agreed"
            or c["recovered"]) and not c.get("dup_of")]
    passthrough = [c for c in cands if c not in todo]
    if a.limit: todo = todo[:a.limit]

    done = set()
    if not a.fresh:
        done = {tuple(r) for r in out.execute(
            "SELECT source, game_id, ply_key FROM puzzles WHERE verified IS NOT NULL")}

    if a.dry_run:
        for c in cands:
            if (c["source"], c["game_id"], c["ply"]) in done: continue
            note = (f"duplicate of ply {c['dup_of']} (same best move nearby)"
                    if c.get("dup_of") else "pending (dry run)")
            upsert_puzzle(out, c, None, note, None, None, None, None, None)
        out.commit()
        meta = dict(mode="dry-run", params=vars(a), counts=counts,
                    when=time.strftime("%Y-%m-%d %H:%M:%S"))
        out.execute("INSERT OR REPLACE INTO verify_meta VALUES ('last_run', ?)",
                    (json.dumps(meta, default=str),))
        out.commit()
        from make_verified_html import build_html
        build_html(a.out, a.html)
        log(f"dry run: {len(cands)} candidates written as pending -> {a.out}, {a.html}")
        log("next: run --probe with engines up, then the full run")
        return

    if a.no_tz:
        if not a.topaz_url:
            sys.exit("live run needs --topaz-url (or use --dry-run)")
        eng = None
    else:
        if not (a.tei and a.model and a.topaz_url):
            sys.exit("live run needs --tei, --model, --topaz-url (or use --dry-run)")
        from tei_engine import TeiEngine
        eng = TeiEngine(a.tei, a.model, multipv=a.multipv, env=os.environ.copy())
    from topaz_ws import TopazPool
    pool = TopazPool(a.topaz_url, size=a.topaz_pool, multipv=a.multipv,
                     threads=a.topaz_threads, hash_mb=a.topaz_hash, halfkomi=a.komi)

    for c in passthrough:
        note = (f"duplicate of ply {c['dup_of']} (same best move nearby)"
                if c.get("dup_of")
                else "agreed passthrough (root-level agreement)")
        upsert_puzzle(out, c, None, note, None, None, None, None, None)
    n_ver = n_done = 0
    start = time.time()
    for i, c in enumerate(todo):
        key = (c["source"], c["game_id"], c["ply"])
        if key in done: continue
        v = verify_candidate(c, eng, pool, a, out)
        n_done += 1; n_ver += v
        out.commit()
        el = time.time() - start
        log(f"  [{i+1}/{len(todo)}] {c['category']}{' R' if c['recovered'] else ''} "
            f"g{c['game_id']} ply{c['ply']} -> {'VERIFIED' if v else 'failed'} "
            f"| {n_ver}/{n_done} ok | {el/max(n_done,1):.0f}s/pos")
    meta = dict(mode="live", params={k: v for k, v in vars(a).items() if k != "model"},
                counts=counts, verified=n_ver, checked=n_done,
                when=time.strftime("%Y-%m-%d %H:%M:%S"))
    out.execute("INSERT OR REPLACE INTO verify_meta VALUES ('last_run', ?)",
                (json.dumps(meta, default=str),))
    out.commit()
    if eng is not None: eng.close()
    pool.close()
    from make_verified_html import build_html
    build_html(a.out, a.html)
    log(f"done: {n_ver}/{n_done} verified -> {a.out}, {a.html}")

if __name__ == "__main__":
    main()
