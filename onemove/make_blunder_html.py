"""Blunder explorer: every move whose eval dropped >= a threshold, per player,
derived ENTIRELY from an existing pass DB - zero extra engine time.

How the drop is known without evaluating every legal move:
  1. 'mpv'   - the played move was one of the multipv lines: exact same-depth
              eval stored by mine_tp_deep (played_cp/played_rank columns).
  2. 'reply' - the next analyzed position IS the position after the played
              move; negamax gives drop = best_cp(ply) + best_cp(ply+1).
  3. 'road'  - no next row (e.g. the next position was skipped as win-in-1):
              if the opponent can complete a road right after the played move
              (tak_roads, engine-free), the move simply lost - max drop.
Rows with none of the three are skipped. Drops are reported in unified u
units (+/-100 scale via eval_scale.topaz_to_u; sentinels saturate at +/-100,
so a road-loss is an honest u(best)+100 with no clamping). Depth parity makes
'reply' drops noisier than 'mpv' by a few u - fine at blunder thresholds.

Usage: python3 make_blunder_html.py --db tp_pass.db --out blunders.html
       [--min-drop 0] (build floor in u; sliders do the filtering)
Works on tp_pass.db today and on tp_deep.db as it grows."""
import sqlite3, argparse, json, html
from tak_apply import apply_move, parse_tps, IllegalMove
from tak_roads import road_moves

try:
    from eval_scale import topaz_to_u
except ImportError:   # container/dev fallback approximating the calibration
    def topaz_to_u(cp):
        return 200.0 / (1.0 + 10.0 ** (-cp / 150.0)) - 100.0

def build_rows(db, min_drop):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    cols = {r[1] for r in con.execute("PRAGMA table_info(evals)")}
    has_pcp = "played_cp" in cols
    sel = ("SELECT source, game_id, ply, tps, to_move, played_move, move_number, "
           "player_white, player_black, game_result, best_move, best_cp"
           + (", played_cp" if has_pcp else "") +
           " FROM evals WHERE valid=1 AND best_cp IS NOT NULL AND played_move IS NOT NULL "
           "ORDER BY source, game_id, ply")
    rows = list(con.execute(sel))
    nxt = {(r[0], r[1], r[2]): r[11] for r in rows}   # (src,gid,ply) -> best_cp
    out, stats = [], {"mpv": 0, "reply": 0, "road": 0, "skipped": 0}
    for r in rows:
        (src, gid, ply, tps, tomove, played, mn, pw, pb, gres, best, bcp) = r[:12]
        pcp = r[12] if has_pcp else None
        if pcp is not None:
            drop, method = topaz_to_u(bcp) - topaz_to_u(pcp), "mpv"
        elif (src, gid, ply + 1) in nxt:
            drop, method = topaz_to_u(bcp) - topaz_to_u(-nxt[(src, gid, ply + 1)]), "reply"
        else:
            try:
                squares, side, _ = parse_tps(apply_move(tps, played))
                drop, method = ((topaz_to_u(bcp) + 100.0, "road")
                                if road_moves(squares, side) else (None, None))
            except (IllegalMove, ValueError):
                drop, method = None, None
        if drop is None:
            stats["skipped"] += 1; continue
        drop = max(0.0, drop)   # bounded <= 200 by the +/-100 scale
        if drop < min_drop: continue
        stats[method] += 1
        player = pw if tomove == "w" else pb
        ctx_u = max(-100, min(100, round(topaz_to_u(bcp)))) if bcp is not None else None
        out.append([gid, mn, "W" if tomove == "w" else "B", player or "?",
                    played, best, int(drop), method, tps, gres or "?",
                    f"{gid}.{ply}", ctx_u])
    con.close()
    out.sort(key=lambda r: (-r[0], r[1]))   # newest game first, then move order
    return out, stats

CSS = """
body{font-family:system-ui,sans-serif;background:#0e0f12;color:#d7dae0;margin:0;padding:20px 26px}
h1{font-size:20px;margin:0 0 2px}.sub{color:#6b7079;font-size:12px;margin-bottom:14px}
.controls{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin-bottom:14px}
input[type=text]{background:#1d1f24;border:1px solid #343842;color:#d7dae0;border-radius:8px;
padding:8px 12px;font-size:13px;min-width:200px;outline:none}
input[type=range]{width:220px;accent-color:#2dd4bf}
.lbl{font-size:13px;color:#8b9099}.val{font-weight:700;color:#2dd4bf;min-width:64px;display:inline-block}
.count{color:#8b9099;font-size:13px;margin-left:auto}
.row{background:#17181c;border:1px solid #2a2d34;border-radius:9px;padding:10px 13px;
margin-bottom:8px;display:flex;gap:14px;align-items:center;flex-wrap:wrap;font-size:13px}
.who{min-width:150px}.who b{color:#fff}.who .c{color:#6b7079;font-size:11px}
.mv{font-family:ui-monospace,monospace}.mv b{color:#2dd4bf}.mv s{color:#ff7a7a;text-decoration:none}
.drop{border-radius:10px;padding:2px 10px;font-weight:700;font-size:12px;margin-left:auto}
.d1{background:#3d3416;color:#e8d9a0}.d2{background:#3d2716;color:#ffb27f}.d3{background:#3b1212;color:#ff7a7a}
.meta{color:#6b7079;font-size:11.5px}.meta a{color:#7fb2ff;text-decoration:none}
.m-road{color:#ff7a7a;font-size:11px}.m-mpv,.m-reply{color:#4a505c;font-size:11px}
.note{color:#6b7079;font-size:12px;margin:10px 0}
.btn{background:#1d1f24;border:1px solid #343842;border-radius:8px;padding:7px 13px;font-size:13px;cursor:pointer;user-select:none}.btn:hover{border-color:#4a505c}
.row.hl{outline:2px solid #2dd4bf;outline-offset:1px}
.pid{color:#6b7079;font-size:11px}
.sol{cursor:pointer}.sol .q{color:#7fb2ff;font-size:12px;border-bottom:1px dashed #3a4a66}
.sol .a{display:none}.sol.open .a{display:inline}.sol.open .q{display:none}
.row.played{opacity:.55}
.tag.playedtag{background:#2a2d34;color:#8b9099;border-radius:11px;padding:2px 9px;font-size:11px}
.dslider{position:relative;width:200px;height:20px;display:inline-flex;align-items:center}
.dslider .track{position:absolute;left:0;right:0;height:4px;border-radius:2px;background:#343842}
.dslider .fill{position:absolute;height:4px;border-radius:2px;background:#2dd4bf}
.dslider input[type=range]{position:absolute;width:100%;margin:0;background:none;
pointer-events:none;-webkit-appearance:none;appearance:none;height:20px}
.dslider input[type=range]::-webkit-slider-thumb{pointer-events:auto;-webkit-appearance:none;
appearance:none;width:15px;height:15px;border-radius:50%;background:#2dd4bf;
border:2px solid #0e0f12;cursor:pointer;box-shadow:0 0 0 1px #343842}
.dslider input[type=range]::-moz-range-thumb{pointer-events:auto;width:13px;height:13px;
border-radius:50%;background:#2dd4bf;border:2px solid #0e0f12;cursor:pointer}
.dslider input[type=range]::-webkit-slider-runnable-track{background:transparent}
.dslider input[type=range]::-moz-range-track{background:transparent}
"""

def build_html(rows, out_path, min_drop, stats, db):
    payload = json.dumps(rows, separators=(",", ":"))
    doc = f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tak blunder explorer</title><style>{CSS}</style></head><body>
<h1>Blunder explorer</h1>
<div class="sub">from {html.escape(db)} &middot; {len(rows)} moves with drop &ge; {min_drop}u
 (mpv {stats["mpv"]} &middot; reply {stats["reply"]} &middot; road {stats["road"]})</div>
<div class="controls">
  <input type="text" id="player" placeholder="Search player&hellip;">
  <span class="btn" id="playedToggle">Played: shown</span>
</div>
<div class="controls">
  <span class="lbl">drop <span class="val" id="dv"></span></span>
  <span class="dslider" id="dSlider">
    <span class="track"></span><span class="fill" id="dFill"></span>
    <input type="range" id="drop" min="{min_drop}" max="200" step="5" value="{max(25, min_drop)}">
    <input type="range" id="dmax" min="{min_drop}" max="200" step="5" value="200">
  </span>
  <span class="lbl">position was <span class="val" id="cv"></span></span>
  <span class="dslider" id="cSlider">
    <span class="track"></span><span class="fill" id="cFill"></span>
    <input type="range" id="ctxmin" min="-100" max="100" step="5" value="-100">
    <input type="range" id="ctxmax" min="-100" max="100" step="5" value="100">
  </span>
  <span class="btn" id="rand">&#127922; Random</span>
  <span class="count" id="count"></span>
</div>
<div class="note">drops in unified u (&plusmn;100 eval scale); 'road' method = the move
allowed a road next turn, priced as a full loss. Showing the worst 500 matches.</div>
<div id="list"></div>
<script>
const R={payload};
const g=id=>document.getElementById(id);
const list=g('list'),pi=g('player'),
      di=g('drop'),dx=g('dmax'),
      dv=g('dv'),
      ct=g('count'),rb=g('rand');
let pinned=null, playedMode=0;
const MODES=['shown','hidden','only'];

let PLAYED;
try {{ PLAYED = new Set(JSON.parse(localStorage.getItem('tak_blunders_played')||'[]')); }}
catch(e) {{ PLAYED = new Set(); }}
function markPlayed(id){{
  if(PLAYED.has(id)) return;
  PLAYED.add(id);
  try {{ localStorage.setItem('tak_blunders_played', JSON.stringify([...PLAYED])); }}
  catch(e) {{}}
}}
function dualSlider(minId, maxId, fillId, onChange){{
  const lo=g(minId), hi=g(maxId), fill=g(fillId);
  function clamp(){{
    if(+lo.value > +hi.value) lo.value = hi.value;
    const range = +lo.max - +lo.min || 1;
    const l = 100*(+lo.value - lo.min)/range, r = 100*(+hi.value - lo.min)/range;
    fill.style.left = l+'%'; fill.style.width = Math.max(0, r-l)+'%';
    onChange();
  }}
  lo.addEventListener('input', clamp);
  hi.addEventListener('input', ()=>{{ if(+hi.value < +lo.value) hi.value = lo.value; clamp(); }});
  clamp();
}}
function q(s){{return encodeURIComponent(s).replace(/[!'()*]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase());}}
function ninja(tps,id){{
  const ptn='[Size "6"]\\n[Komi "2"]\\n[TPS "'+tps+'"]\\n';
  return 'https://ptn.ninja/'+q(ptn)+'&disableBoard=false&name=Blunder+'+id;
}}
function filtered(){{
  const q=pi.value.trim().toLowerCase(), lo=+di.value, hi=+dx.value;
  const cm=+g('ctxmin').value, cx=+g('ctxmax').value;
  return R.filter(r=>{{
    if(!(r[6]>=lo&&r[6]<=hi)) return false;
    if(q && !r[3].toLowerCase().includes(q)) return false;
    if(r[11]!=null && !(r[11]>=cm && r[11]<=cx)) return false;
    if(cm>-100||cx<100){{ if(r[11]==null) return false; }}   // unknown context excluded once narrowed
    if(playedMode===1 && PLAYED.has(r[10])) return false;
    if(playedMode===2 && !PLAYED.has(r[10])) return false;
    return true;
  }});
}}
function rowHTML(r,hl){{
  const[gid,mn,c,pl,played,best,drop,meth,tps,res,id,ctx]=r;
  const dc=drop>=100?'d3':drop>=50?'d2':'d1';
  const dl='\\u2212'+drop+'u';
  const playedT=PLAYED.has(id)?`<span class="tag playedtag">played</span>`:'';
  return `<div class="row${{hl?' hl':''}}${{PLAYED.has(id)?' played':''}}"><span class="who"><b>${{pl}}</b> <span class="c">(${{c}})</span>${{playedT}}</span>
    <span class="mv">
      <span class="sol" onclick="this.classList.add('open')"><span class="q">show played</span><s class="a">${{played}}</s></span>
      &middot;
      <span class="sol" onclick="this.classList.add('open')"><span class="q">show best</span><b class="a">${{best}}</b></span>
    </span>
    <span class="m-${{meth}}">${{meth}}</span>
    <span class="meta"><span class="pid">#${{id}}</span> &middot; move ${{mn}} &middot;
      <a href="https://playtak.com/games/${{gid}}/ninjaviewer" target="_blank">game #${{gid}}</a>
      &middot; ${{res}} &middot;
      <a href="${{ninja(tps,id)}}" target="_blank" onclick="markPlayed('${{id}}');this.closest('.row').classList.add('played')">PTN Ninja &#8599;</a></span>
    <span class="drop ${{dc}}">${{dl}}</span></div>`;
}}
function ctxLabel(v){{
  if(v<=-70) return 'losing badly';
  if(v<=-25) return 'losing';
  if(v<25) return 'roughly even';
  if(v<70) return 'winning';
  return 'winning big';
}}
function render(){{
  dv.textContent=di.value+'u \\u2013 '+dx.value+'u';
  g('cv').textContent=ctxLabel(+g('ctxmin').value)+' \\u2013 '+ctxLabel(+g('ctxmax').value);
  const m=filtered();
  ct.textContent=m.length+' moves';
  if(pinned&&!m.includes(pinned)) pinned=null;
  let arr=m.slice(0,500);
  if(pinned) arr=[pinned,...m.filter(r=>r!==pinned).slice(0,499)];
  list.innerHTML=arr.map(r=>rowHTML(r,r===pinned)).join('');
}}
function cyc(btn,label,cur){{const v=(cur+1)%3;btn.textContent=label+': '+MODES[v];return v;}}
g('playedToggle').onclick=()=>{{playedMode=cyc(g('playedToggle'),'Played',playedMode);pinned=null;render();}};
rb.onclick=()=>{{
  const m=filtered(); if(!m.length)return;
  pinned=m[Math.floor(Math.random()*m.length)];
  markPlayed(pinned[10]);
  render();
  window.open(ninja(pinned[8],pinned[10]),'_blank');
}};
pi.oninput=()=>{{pinned=null;render();}};
dualSlider('drop','dmax','dFill',()=>{{pinned=null;render();}});
dualSlider('ctxmin','ctxmax','cFill',()=>{{pinned=null;render();}});
render();
</script></body></html>"""
    with open(out_path, "w") as f:
        f.write(doc)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tp_deep.db")
    ap.add_argument("--out", default="blunders.html")
    ap.add_argument("--min-drop", type=int, default=0,
                    help="build-time floor; 0 embeds every computable move "
                         "and the sliders do all the filtering")
    a = ap.parse_args()
    rows, stats = build_rows(a.db, a.min_drop)
    build_html(rows, a.out, a.min_drop, stats, a.db)
    print(f"{len(rows)} blunder rows ({stats}) -> {a.out}")

if __name__ == "__main__":
    main()
