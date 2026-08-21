"""
Generate a browsable HTML index of all puzzles in the database.
Each puzzle has a one-click button that opens it in ptn.ninja (interactive).
Includes: random-puzzle buttons (global + per ply/source), a live player
search box, and a humans-only toggle.

Usage:
  python make_index.py --db puzzles.db
  python make_index.py --db puzzles.db --out puzzles.html
  python make_index.py --db puzzles.db --source my-games --min-ply 5
"""

import sqlite3
import argparse
import urllib.parse
import html
import webbrowser
import os
import json

# Bot detection mirrors mine_puzzles.py so the "humans only" toggle is consistent.
KNOWN_BOTS = {
    "TakticianBot", "TakticianBot_5x5", "FriendlyBot", "FPABot",
    "Tiltak", "TiltakBot", "TiltakBot_6s", "AaaarghBot",
    "Takkerus", "TakkerusAI", "cutak_bot", "CutakBot",
    "CrumBot", "kriTakBot", "ShlktBot", "BeginnerBot", "IntuitionBot",
    "FlatImproved", "Takky", "AlphaTakBot_5x5", "AlphaBot",
    "TakkenBot", "TakkenBot_6s", "Slate", "Topaz_Bot", "TakZero_Bot",
    "robocrab", "verekai",
}


def is_bot(name):
    if not name:
        return False
    if name in KNOWN_BOTS:
        return True
    low = name.lower()
    return low.endswith("bot") or "_bot" in low


def ptn_ninja_link(tps, size=6, komi=2, puzzle_id=None):
    ptn = f'[Size "{size}"]\n[Komi "{komi}"]\n[TPS "{tps}"]\n'
    encoded = urllib.parse.quote(ptn, safe='')
    name = f"Puzzle+{puzzle_id}" if puzzle_id is not None else "Tinue+Puzzle"
    return f"https://ptn.ninja/{encoded}&disableBoard=false&name={name}"


def build_index(con, args):
    clauses = []
    params = []
    if args.min_ply:
        clauses.append("solution_ply >= ?"); params.append(args.min_ply)
    if args.max_ply:
        clauses.append("solution_ply <= ?"); params.append(args.max_ply)
    if args.source:
        clauses.append("source = ?"); params.append(args.source)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""

    rows = list(con.execute(
        f"SELECT id, tps, to_move, solution_ply, source, game_id, "
        f"player_white, player_black, game_result, move_number "
        f"FROM puzzles{where} ORDER BY solution_ply, id", params
    ))

    cards = []
    link_map = {}
    for (pid, tps, to_move, sol_ply, source, game_id,
         pw, pb, result, move_number) in rows:
        side = "White" if to_move == 'w' else "Black"
        link = ptn_ninja_link(tps, puzzle_id=pid)
        link_map[pid] = link
        pw_s = html.escape(pw or "?")
        pb_s = html.escape(pb or "?")
        # is this game bot-involved?
        bot_game = is_bot(pw) or is_bot(pb)
        # searchable player string (lowercased, both names)
        players_search = f"{(pw or '').lower()} {(pb or '').lower()}"
        cards.append(f"""
        <div class="card" data-id="{pid}" data-ply="{sol_ply}"
             data-source="{html.escape(source)}" data-bot="{1 if bot_game else 0}"
             data-players="{html.escape(players_search)}">
          <div class="card-head">
            <span class="pid">#{pid}</span>
            <span class="badge">{sol_ply}-ply</span>
            <span class="side">{side} to move</span>
          </div>
          <div class="tps">{html.escape(tps)}</div>
          <div class="meta"><a class="gamelink" href="https://playtak.com/games/{game_id}/ninjaviewer" target="_blank" rel="noopener">Game #{game_id}</a> · {pw_s} vs {pb_s} · {html.escape(result or '?')} · move {move_number} · <span class="src">{html.escape(source)}</span></div>
          <a class="btn" href="{link}" target="_blank" rel="noopener">Open in PTN&nbsp;Ninja ↗</a>
        </div>""")

    plies = sorted(set(r[3] for r in rows))
    sources = sorted(set(r[4] for r in rows))
    ply_counts = {p: sum(1 for r in rows if r[3] == p) for p in plies}
    src_counts = {s: sum(1 for r in rows if r[4] == s) for s in sources}

    ply_filters = "".join(
        f'<span class="chip"><button class="filt" onclick="filterPly({p})">{p}-ply ({ply_counts[p]})</button>'
        f'<button class="dice" title="Random {p}-ply" onclick="randomPly({p})">🎲</button></span>'
        for p in plies
    )
    src_filters = "".join(
        f'<span class="chip"><button class="filt" onclick="filterSrc({json.dumps(s)})">{html.escape(s)} ({src_counts[s]})</button>'
        f'<button class="dice" title="Random from {html.escape(s)}" onclick="randomSrc({json.dumps(s)})">🎲</button></span>'
        for s in sources
    )

    links_json = json.dumps(link_map)

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tak Tinue Puzzles</title>
<style>
  :root {{ --bg:#1a1a1a; --card:#262626; --line:#3a3a3a; --txt:#e8e8e8; --mut:#9a9a9a; --acc:#d4a96a; }}
  * {{ box-sizing:border-box; }}
  body {{ font-family:-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--txt); margin:0; padding:24px; }}
  h1 {{ font-size:22px; margin:0 0 4px; }}
  .sub {{ color:var(--mut); margin-bottom:18px; font-size:14px; }}
  .bigdice {{ background:var(--acc); color:#1a1a1a; border:none; border-radius:8px; padding:10px 18px; font-size:15px; font-weight:700; cursor:pointer; }}
  .bigdice:hover {{ filter:brightness(1.08); }}
  .toprow {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:18px; }}
  .search {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:9px 13px; color:var(--txt); font-size:14px; min-width:240px; }}
  .search:focus {{ outline:none; border-color:var(--acc); }}
  .toggle {{ background:var(--card); color:var(--txt); border:1px solid var(--line); border-radius:8px; padding:9px 14px; font-size:14px; cursor:pointer; }}
  .toggle.on {{ background:var(--acc); color:#1a1a1a; font-weight:600; border-color:var(--acc); }}
  .section-label {{ font-size:12px; text-transform:uppercase; letter-spacing:.05em; color:var(--mut); margin:14px 0 6px; }}
  .filters {{ margin-bottom:8px; display:flex; flex-wrap:wrap; gap:6px; align-items:center; }}
  .chip {{ display:inline-flex; border:1px solid var(--line); border-radius:6px; overflow:hidden; }}
  .filt {{ background:var(--card); color:var(--txt); border:none; padding:5px 11px; font-size:13px; cursor:pointer; }}
  .filt:hover {{ background:#333; }}
  .dice {{ background:#1f1f1f; border:none; border-left:1px solid var(--line); padding:5px 9px; cursor:pointer; font-size:13px; }}
  .dice:hover {{ background:#333; }}
  .clear {{ background:var(--acc); color:#1a1a1a; font-weight:600; border:none; border-radius:6px; padding:6px 12px; font-size:13px; cursor:pointer; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(330px,1fr)); gap:14px; margin-top:14px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px; }}
  .card.flash {{ outline:2px solid var(--acc); }}
  .card-head {{ display:flex; align-items:center; gap:8px; margin-bottom:8px; }}
  .pid {{ color:var(--mut); font-size:13px; }}
  .badge {{ font-size:12px; padding:2px 8px; border-radius:20px; background:#333; color:var(--acc); font-weight:600; }}
  .side {{ margin-left:auto; font-size:13px; }}
  .tps {{ font-family:ui-monospace,Menlo,Consolas,monospace; font-size:12px; color:var(--mut); word-break:break-all; background:#1f1f1f; padding:8px; border-radius:6px; margin-bottom:8px; }}
  .meta {{ font-size:12px; color:var(--mut); margin-bottom:12px; }}
  .src {{ color:var(--acc); }}
  .gamelink {{ color:var(--acc); text-decoration:none; border-bottom:1px dotted var(--acc); }}
  .gamelink:hover {{ filter:brightness(1.15); }}
  .btn {{ display:inline-block; background:var(--acc); color:#1a1a1a; text-decoration:none; font-weight:600; font-size:13px; padding:8px 14px; border-radius:7px; }}
  .btn:hover {{ filter:brightness(1.08); }}
  .count {{ color:var(--mut); font-size:13px; margin-left:8px; }}
</style></head>
<body>
  <h1>Tak Tinue Puzzles</h1>
  <div class="sub">{len(rows)} forced-win puzzles · click any to open in PTN Ninja</div>

  <div class="toprow">
    <button class="bigdice" onclick="randomVisible()">🎲 Random puzzle</button>
    <input class="search" id="search" type="text" placeholder="Search player name…"
           oninput="applyFilters()" autocomplete="off">
    <button class="toggle" id="humansToggle" onclick="toggleHumans()">Humans only: off</button>
  </div>

  <div class="section-label">Filter / randomize by depth</div>
  <div class="filters">{ply_filters}</div>

  <div class="section-label">Filter / randomize by source</div>
  <div class="filters">{src_filters}</div>

  <div class="filters" style="margin-top:10px;">
    <button class="clear" onclick="clearFilters()">Show all</button>
    <span class="count" id="count"></span>
  </div>

  <div class="grid" id="grid">
    {''.join(cards)}
  </div>
<script>
  const LINKS = {links_json};
  const cards = Array.from(document.querySelectorAll('.card'));
  let humansOnly = false;
  let plyFilter = null;     // number or null
  let srcFilter = null;     // string or null

  function matches(card) {{
    if (humansOnly && card.dataset.bot === '1') return false;
    if (plyFilter !== null && card.dataset.ply != plyFilter) return false;
    if (srcFilter !== null && card.dataset.source !== srcFilter) return false;
    const q = document.getElementById('search').value.trim().toLowerCase();
    if (q && !card.dataset.players.includes(q)) return false;
    return true;
  }}

  function applyFilters() {{
    let shown = 0;
    cards.forEach(c => {{
      const ok = matches(c);
      c.style.display = ok ? '' : 'none';
      if (ok) shown++;
    }});
    document.getElementById('count').textContent = shown + ' shown';
  }}

  function clearFilters() {{
    humansOnly = false; plyFilter = null; srcFilter = null;
    document.getElementById('search').value = '';
    document.getElementById('humansToggle').classList.remove('on');
    document.getElementById('humansToggle').textContent = 'Humans only: off';
    applyFilters();
  }}
  function filterPly(p) {{ plyFilter = p; srcFilter = null; applyFilters(); }}
  function filterSrc(s) {{ srcFilter = s; plyFilter = null; applyFilters(); }}
  function toggleHumans() {{
    humansOnly = !humansOnly;
    const b = document.getElementById('humansToggle');
    b.classList.toggle('on', humansOnly);
    b.textContent = 'Humans only: ' + (humansOnly ? 'on' : 'off');
    applyFilters();
  }}

  function openRandom(pool) {{
    if (!pool.length) {{ alert('No puzzles match the current filters.'); return; }}
    const card = pool[Math.floor(Math.random()*pool.length)];
    cards.forEach(c=>c.classList.remove('flash'));
    card.classList.add('flash');
    card.scrollIntoView({{behavior:'smooth', block:'center'}});
    window.open(LINKS[card.dataset.id], '_blank', 'noopener');
  }}
  // Random among what's currently visible (respects search + toggle + filters)
  function randomVisible() {{ openRandom(cards.filter(c => c.style.display !== 'none')); }}
  function randomPly(p) {{ openRandom(cards.filter(c => c.dataset.ply == p && (!humansOnly || c.dataset.bot==='0'))); }}
  function randomSrc(s) {{ openRandom(cards.filter(c => c.dataset.source === s && (!humansOnly || c.dataset.bot==='0'))); }}

  applyFilters();
</script>
</body></html>"""
    return page


def main():
    p = argparse.ArgumentParser(description="Generate browsable HTML puzzle index")
    p.add_argument("--db", default="puzzles.db")
    p.add_argument("--out", default="puzzles.html")
    p.add_argument("--source")
    p.add_argument("--min-ply", type=int)
    p.add_argument("--max-ply", type=int)
    p.add_argument("--no-open", action="store_true")
    args = p.parse_args()

    con = sqlite3.connect(args.db)
    page = build_index(con, args)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Wrote {args.out}")
    if not args.no_open:
        webbrowser.open('file://' + os.path.abspath(args.out))


if __name__ == "__main__":
    main()
