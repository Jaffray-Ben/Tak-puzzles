"""
Browsable HTML index of only-move puzzles. Filters: sharpness band, source,
player search, humans-only. Random buttons respect active filters.
All puzzles are positions where the player MISSED the engine's best move.

Usage: python3 make_index.py --db onemove.db
"""
import sqlite3, argparse, urllib.parse, html, webbrowser, os, json

KNOWN_BOTS = {
    "TakticianBot","TakticianBot_5x5","FriendlyBot","FPABot","Tiltak","TiltakBot",
    "TiltakBot_6s","AaaarghBot","Takkerus","TakkerusAI","cutak_bot","CutakBot",
    "CrumBot","kriTakBot","ShlktBot","BeginnerBot","IntuitionBot","FlatImproved",
    "Takky","AlphaTakBot_5x5","AlphaBot","TakkenBot","TakkenBot_6s","Slate",
    "Topaz_Bot","TakZero_Bot","robocrab","verekai",
}
def is_bot(name):
    if not name: return False
    if name in KNOWN_BOTS: return True
    low = name.lower()
    return low.endswith("bot") or "_bot" in low

def ptn_ninja_link(tps, size=6, komi=2, puzzle_id=None):
    ptn = f'[Size "{size}"]\n[Komi "{komi}"]\n[TPS "{tps}"]\n'
    name = f"Puzzle+{puzzle_id}" if puzzle_id is not None else "OnlyMove+Puzzle"
    return f"https://ptn.ninja/{urllib.parse.quote(ptn, safe='')}&disableBoard=false&name={name}"

def band_of(gap):
    g = gap/10.0
    if g >= 60: return "very-sharp"
    if g >= 40: return "sharp"
    return "moderate"

def build_index(con, args):
    # detect whether played_move column exists
    cols = [r[1] for r in con.execute("PRAGMA table_info(puzzles)")]
    has_played = "played_move" in cols
    sel = ("SELECT id,tps,to_move,best_win,second_win,gap,source,game_id,"
           "player_white,player_black,game_result,move_number"
           + (",played_move" if has_played else "") + " FROM puzzles")
    clauses, params = [], []
    if args.source: clauses.append("source=?"); params.append(args.source)
    if args.min_gap: clauses.append("gap>=?"); params.append(args.min_gap*10)
    if clauses: sel += " WHERE " + " AND ".join(clauses)
    sel += " ORDER BY gap DESC, id"
    rows = list(con.execute(sel, params))

    # fetch best_move too
    cols_all = [c[1] for c in con.execute("PRAGMA table_info(puzzles)")]
    puzzles = []
    for r in rows:
        d = {
            "id": r[0], "tps": r[1], "to_move": r[2], "best_win": r[3],
            "second_win": r[4], "gap": r[5], "source": r[6], "game_id": r[7],
            "pw": r[8], "pb": r[9], "result": r[10], "move_number": r[11],
            "played": (r[12] if has_played and len(r) > 12 else None),
        }
        # best_move via a targeted lookup (kept separate so column order is robust)
        bm = con.execute("SELECT best_move FROM puzzles WHERE id=?", (r[0],)).fetchone()
        d["best_move_stored"] = bm[0] if bm else None
        d["band"] = band_of(d["gap"])
        d["bot"] = 1 if (is_bot(d["pw"]) or is_bot(d["pb"])) else 0
        d["link"] = ptn_ninja_link(d["tps"], puzzle_id=d["id"])
        puzzles.append(d)

    # Build the data array for JS (all filtering happens client-side on this)
    def white_pct(mover_permille, to_move):
        # Convert mover-perspective permille to white-centric percent (0-100,
        # where 100 = White winning, 50 = even, 0 = Black winning).
        w = mover_permille if to_move == 'w' else (1000 - mover_permille)
        return w / 10.0
    js_data = [{
        "id": p["id"], "tps": p["tps"], "side": ("White" if p["to_move"]=='w' else "Black"),
        "best_win": p["best_win"], "second_win": p["second_win"], "gap": p["gap"],
        # White-centric evals for display matching PTN Ninja's axis
        "best_white": white_pct(p["best_win"], p["to_move"]),
        "second_white": white_pct(p["second_win"], p["to_move"]),
        "band": p["band"], "source": p["source"], "game_id": p["game_id"],
        "pw": p["pw"] or "?", "pb": p["pb"] or "?", "result": p["result"] or "?",
        "move_number": p["move_number"], "bot": p["bot"],
        "played": p["played"], "link": p["link"],
        "best_move": p["best_move_stored"],
        "players": f"{(p['pw'] or '').lower()} {(p['pb'] or '').lower()}",
    } for p in puzzles]

    sources = sorted(set(p["source"] for p in puzzles))
    bands = ["moderate","sharp","very-sharp"]
    band_counts = {b: sum(1 for p in puzzles if p["band"]==b) for b in bands}
    src_counts = {s: sum(1 for p in puzzles if p["source"]==s) for s in sources}

    band_btns = "".join(
        f'<span class="chip"><button class="filt" data-band="{b}">{b} ({band_counts[b]})</button>'
        f'<button class="dice" data-rband="{b}" title="Random {b}">🎲</button></span>'
        for b in bands if band_counts[b] > 0)
    src_btns = "".join(
        f'<span class="chip"><button class="filt" data-src="{html.escape(s)}">{html.escape(s)} ({src_counts[s]})</button>'
        f'<button class="dice" data-rsrc="{html.escape(s)}" title="Random {html.escape(s)}">🎲</button></span>'
        for s in sources)

    data_json = json.dumps(js_data)

    page = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tak Only-Move Puzzles</title>
<style>
  :root { --bg:#1a1a1a; --card:#262626; --line:#3a3a3a; --txt:#e8e8e8; --mut:#9a9a9a; --acc:#6ab0d4; }
  * { box-sizing:border-box; }
  body { font-family:-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--txt); margin:0; padding:24px; }
  h1 { font-size:22px; margin:0 0 4px; }
  .sub { color:var(--mut); margin-bottom:18px; font-size:14px; }
  .bigdice { background:var(--acc); color:#1a1a1a; border:none; border-radius:8px; padding:10px 18px; font-size:15px; font-weight:700; cursor:pointer; }
  .toprow { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:18px; }
  .search { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:9px 13px; color:var(--txt); font-size:14px; min-width:240px; }
  .search:focus { outline:none; border-color:var(--acc); }
  .toggle { background:var(--card); color:var(--txt); border:1px solid var(--line); border-radius:8px; padding:9px 14px; font-size:14px; cursor:pointer; }
  .toggle.on { background:var(--acc); color:#1a1a1a; font-weight:600; border-color:var(--acc); }
  .section-label { font-size:12px; text-transform:uppercase; letter-spacing:.05em; color:var(--mut); margin:14px 0 6px; }
  .filters { margin-bottom:8px; display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
  .chip { display:inline-flex; border:1px solid var(--line); border-radius:6px; overflow:hidden; }
  .filt { background:var(--card); color:var(--txt); border:none; padding:5px 11px; font-size:13px; cursor:pointer; }
  .filt:hover, .filt.active { background:var(--acc); color:#1a1a1a; }
  .dice { background:#1f1f1f; border:none; border-left:1px solid var(--line); padding:5px 9px; cursor:pointer; font-size:13px; }
  .dice:hover { background:#333; }
  .clear { background:var(--acc); color:#1a1a1a; font-weight:600; border:none; border-radius:6px; padding:6px 12px; font-size:13px; cursor:pointer; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(330px,1fr)); gap:14px; margin-top:14px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px; }
  .card.flash { outline:2px solid var(--acc); }
  .card-head { display:flex; align-items:center; gap:8px; margin-bottom:8px; flex-wrap:wrap; }
  .pid { color:var(--mut); font-size:13px; }
  .badge { font-size:12px; padding:2px 8px; border-radius:20px; background:#333; color:var(--acc); font-weight:600; }
  .gap { font-size:12px; color:#e0a; font-weight:600; }
  .side { margin-left:auto; font-size:13px; }
  .tps { font-family:ui-monospace,Menlo,Consolas,monospace; font-size:12px; color:var(--mut); word-break:break-all; background:#1f1f1f; padding:8px; border-radius:6px; margin-bottom:8px; }
  .meta { font-size:12px; color:var(--mut); margin-bottom:6px; }
  .played { font-size:12px; color:var(--mut); margin-bottom:12px; }
  .src { color:var(--acc); }
  .gamelink { color:var(--acc); text-decoration:none; border-bottom:1px dotted var(--acc); }
  .gamelink:hover { filter:brightness(1.15); }
  .btn { display:inline-block; background:var(--acc); color:#1a1a1a; text-decoration:none; font-weight:600; font-size:13px; padding:8px 14px; border-radius:7px; }
  .count { color:var(--mut); font-size:13px; margin-left:8px; }
  .solution { margin-top:10px; }
  .revealbtn { background:#1f1f1f; color:var(--mut); border:1px solid var(--line); border-radius:6px; padding:5px 10px; font-size:12px; cursor:pointer; }
  .revealbtn:hover { border-color:var(--acc); color:var(--txt); }
  .sol { font-size:13px; color:var(--acc); margin-left:8px; }
  .sol.hidden { display:none; }
</style></head><body>
  <h1>Tak Only-Move Puzzles</h1>
  <div class="sub">__COUNT__ puzzles where the player <b>missed</b> the only strong move · click any to open in PTN Ninja</div>
  <div class="toprow">
    <button class="bigdice" id="bigRandom">🎲 Random puzzle</button>
    <input class="search" id="search" type="text" placeholder="Search player name…" autocomplete="off">
    <button class="toggle" id="humansToggle">Humans only: off</button>
  </div>
  <div class="section-label">Filter / randomize by sharpness</div>
  <div class="filters" id="bandFilters">__BANDS__</div>
  <div class="section-label">Filter / randomize by source</div>
  <div class="filters" id="srcFilters">__SRCS__</div>
  <div class="filters" style="margin-top:10px;">
    <button class="clear" id="clearBtn">Show all</button>
    <span class="count" id="count"></span>
  </div>
  <div class="grid" id="grid"></div>
<script>
  const DATA = __DATA__;
  let humansOnly=false, bandFilter=null, srcFilter=null;
  const grid = document.getElementById('grid');

  function cardHTML(p) {
    const playedLine = p.played
      ? `<div class="played">Played <b>${p.played}</b> instead</div>` : '';
    // White-centric eval (matches PTN Ninja: 100=White, 50=even, 0=Black)
    const bw = p.best_white.toFixed(0), sw = p.second_white.toFixed(0);
    const solLine = p.best_move
      ? `<div class="solution"><button class="revealbtn" data-id="${p.id}">Show solution</button><span class="sol hidden" id="sol-${p.id}">Best: <b>${p.best_move}</b></span></div>` : '';
    return `<div class="card" data-id="${p.id}">
      <div class="card-head">
        <span class="pid">#${p.id}</span>
        <span class="badge">W ${bw}% → ${sw}%</span>
        <span class="gap">−${(p.gap/10).toFixed(0)}%</span>
        <span class="side">${p.side} to move</span>
      </div>
      <div class="tps">${p.tps}</div>
      <div class="meta"><a class="gamelink" href="https://playtak.com/games/${p.game_id}/ninjaviewer" target="_blank" rel="noopener">Game #${p.game_id}</a> · ${escapeHtml(p.pw)} vs ${escapeHtml(p.pb)} · ${p.result} · move ${p.move_number} · <span class="src">${escapeHtml(p.source)}</span></div>
      ${playedLine}
      <a class="btn" href="${p.link}" target="_blank" rel="noopener">Open in PTN&nbsp;Ninja ↗</a>
      ${solLine}
    </div>`;
  }
  function escapeHtml(s){ return (s+'').replace(/[&<>"]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }

  function visible() {
    const q = document.getElementById('search').value.trim().toLowerCase();
    return DATA.filter(p => {
      if (humansOnly && p.bot===1) return false;
      if (bandFilter && p.band!==bandFilter) return false;
      if (srcFilter && p.source!==srcFilter) return false;
      if (q && !p.players.includes(q)) return false;
      return true;
    });
  }
  function render() {
    const vis = visible();
    grid.innerHTML = vis.map(cardHTML).join('');
    document.getElementById('count').textContent = vis.length + ' shown';
  }
  function openRandom(pool) {
    if (!pool.length) { alert('No puzzles match the current filters.'); return; }
    const p = pool[Math.floor(Math.random()*pool.length)];
    window.open(p.link, '_blank', 'noopener');
  }

  // Wire up controls
  document.getElementById('search').addEventListener('input', render);
  document.getElementById('humansToggle').addEventListener('click', e => {
    humansOnly = !humansOnly;
    e.target.classList.toggle('on', humansOnly);
    e.target.textContent = 'Humans only: ' + (humansOnly?'on':'off');
    render();
  });
  document.getElementById('clearBtn').addEventListener('click', () => {
    humansOnly=false; bandFilter=null; srcFilter=null;
    document.getElementById('search').value='';
    const h=document.getElementById('humansToggle'); h.classList.remove('on'); h.textContent='Humans only: off';
    document.querySelectorAll('.filt.active').forEach(b=>b.classList.remove('active'));
    render();
  });
  document.getElementById('bigRandom').addEventListener('click', () => openRandom(visible()));

  // Reveal-solution buttons (event delegation since cards re-render)
  grid.addEventListener('click', (e) => {
    if (e.target.classList.contains('revealbtn')) {
      const id = e.target.dataset.id;
      const sol = document.getElementById('sol-' + id);
      if (sol) {
        sol.classList.toggle('hidden');
        e.target.textContent = sol.classList.contains('hidden') ? 'Show solution' : 'Hide solution';
      }
    }
  });

  document.querySelectorAll('#bandFilters .filt').forEach(btn => {
    btn.addEventListener('click', () => {
      const b = btn.dataset.band;
      bandFilter = (bandFilter===b) ? null : b;  // toggle off if same
      srcFilter = null;
      document.querySelectorAll('.filt.active').forEach(x=>x.classList.remove('active'));
      if (bandFilter) btn.classList.add('active');
      render();
    });
  });
  document.querySelectorAll('#bandFilters .dice').forEach(btn => {
    btn.addEventListener('click', () => {
      const b = btn.dataset.rband;
      openRandom(DATA.filter(p => p.band===b && (!humansOnly||p.bot===0)));
    });
  });
  document.querySelectorAll('#srcFilters .filt').forEach(btn => {
    btn.addEventListener('click', () => {
      const s = btn.dataset.src;
      srcFilter = (srcFilter===s) ? null : s;
      bandFilter = null;
      document.querySelectorAll('.filt.active').forEach(x=>x.classList.remove('active'));
      if (srcFilter) btn.classList.add('active');
      render();
    });
  });
  document.querySelectorAll('#srcFilters .dice').forEach(btn => {
    btn.addEventListener('click', () => {
      const s = btn.dataset.rsrc;
      openRandom(DATA.filter(p => p.source===s && (!humansOnly||p.bot===0)));
    });
  });

  render();
</script></body></html>"""

    page = (page.replace("__COUNT__", str(len(puzzles)))
                .replace("__BANDS__", band_btns)
                .replace("__SRCS__", src_btns)
                .replace("__DATA__", data_json))
    return page

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="onemove.db")
    p.add_argument("--out", default="onemove.html")
    p.add_argument("--source")
    p.add_argument("--min-gap", type=int)
    p.add_argument("--no-open", action="store_true")
    args = p.parse_args()
    con = sqlite3.connect(args.db)
    page = build_index(con, args)
    with open(args.out,"w",encoding="utf-8") as f: f.write(page)
    print(f"Wrote {args.out}")
    if not args.no_open:
        webbrowser.open('file://'+os.path.abspath(args.out))

if __name__=="__main__":
    main()
