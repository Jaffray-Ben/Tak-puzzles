"""V2 BUILDER (candidate) - writes one_move_puzzles_v2.html so the original
page stays untouched while the proof-sweep fix is evaluated.

Build one_move_puzzles.html DIRECTLY from a pass DB - no verification stage.

Selection: every valid position with gap_u >= --min-gap (default 20u), i.e.
Topaz's best move beats its second by at least that much on the unified scale.
The old mining flag (50-80u band-scaled) is ignored; the page carries a GAP
SLIDER so viewers set their own forcedness bar, blunder-explorer style.
Excluded structurally: decided games (gap_u NULL beyond the cp cap), win-in-1
positions (find-the-road, not a puzzle), certain-win positions when eval_scale
is importable (same rule the judge used).
Dedup: same-game chains (<=10 plies apart) with the same best move collapse to
the strongest instance, shown with "+N similar".
Tags: road-defense (opponent threatens a road) and found-in-game (player played
it) - both view-time tri-state toggles, never drops.

Usage: python3 make_puzzles_html.py --db tp_deep.db  [--out one_move_puzzles.html]
       [--min-gap 20]
Works on tp_pass.db too (missing tag columns are computed on the fly).
"""
import sqlite3, argparse, json, html, urllib.parse
from tak_roads import classify_position

try:
    from eval_scale import topaz_to_u
except ImportError:   # container/dev fallback approximating the calibration
    def topaz_to_u(cp):
        return 200.0 / (1.0 + 10.0 ** (-cp / 150.0)) - 100.0

try:
    from ptn_moves import norm_move
except ImportError:
    def norm_move(m): return m.replace("*", "").strip() if m else m

try:
    from eval_scale import topaz_to_u, CERTAIN_WIN_U
    def certain_win(bcp): return topaz_to_u(bcp) > CERTAIN_WIN_U
except ImportError:
    def certain_win(bcp): return False   # container fallback; real rule on your box

BANDS = [("very-disadvantaged", -10**9, -100), ("somewhat-disadvantaged", -100, -25),
         ("even", -25, 25), ("somewhat-advantaged", 25, 100),
         ("very-advantaged", 100, 10**9)]
def _uclamp(u):
    return max(-100, min(100, round(u)))

def band_of(scp):
    if scp is None: return ""
    for name, lo, hi in BANDS:
        if lo <= scp < hi: return name
    return ""

def build_rows(db, min_gap, find_floor, min_depth, sweep=None):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    cols = {r[1] for r in con.execute("PRAGMA table_info(evals)")}
    has_tags = "road_threats" in cols and "found_in_game" in cols
    sel = ("SELECT source, game_id, ply, tps, to_move, played_move, move_number, "
           "player_white, player_black, game_result, best_move, best_cp, second_cp, "
           "gap_u, depth" + (", road_threats, found_in_game" if has_tags else "") +
           " FROM evals WHERE valid=1 AND gap_u IS NOT NULL AND gap_u >= ? "
           "AND best_move IS NOT NULL ORDER BY game_id, ply")
    raw = []
    n_win1 = n_cert = n_shallow = n_hopeless = n_proved = 0
    for r in con.execute(sel, (min_gap,)):
        (src, gid, ply, tps, tm, played, mn, pw, pb, res, best, bcp, scp,
         gap, depth) = r[:15]
        if certain_win(bcp):
            n_cert += 1; continue
        if depth is not None and depth < min_depth:
            n_shallow += 1; continue          # mining search starved/proof-collapsed
        if bcp is not None and topaz_to_u(bcp) < find_floor:
            n_hopeless += 1; continue         # best move still hopeless - no payoff
        if sweep and sweep.get((src, gid, ply)) in ("loss", "early", "win"):
            n_proved += 1; continue           # proof sweep says position is decided
                                               # (win included: proof-confirmed forced
                                               # wins are dropped for consistency with
                                               # the mined certain-win exclusion above)
        road = r[15] if has_tags and r[15] is not None else None
        found = r[16] if has_tags and r[16] is not None else None
        if road is None:
            c = classify_position(tps)
            if c["win_in_1"]:
                n_win1 += 1; continue
            road = c["opp_threats"]
        if found is None:
            found = int(bool(played and best and norm_move(played) == norm_move(best)))
        raw.append(dict(gid=gid, ply=ply, tps=tps, tm=tm, played=played, mn=mn,
                        pw=pw or "?", pb=pb or "?", res=res or "?", best=best,
                        bcp=bcp, scp=scp, gap=gap, depth=depth, road=road,
                        found=found))
    con.close()
    # dedup: same game + same normed best within 10 plies -> keep max gap
    out = []
    i = 0
    raw.sort(key=lambda r: (r["gid"], r["ply"]))
    while i < len(raw):
        chain = [raw[i]]
        j = i + 1
        while (j < len(raw) and raw[j]["gid"] == chain[-1]["gid"]
               and raw[j]["ply"] - chain[-1]["ply"] <= 10
               and norm_move(raw[j]["best"]) == norm_move(chain[0]["best"])):
            chain.append(raw[j]); j += 1
        keep = max(chain, key=lambda r: r["gap"])
        keep["dupn"] = len(chain) - 1
        out.append(keep); i = j
    out.sort(key=lambda r: (-r["gid"], r["ply"]))   # newest games first
    stats = dict(kept=len(out), dups=len(raw) - len(out), win1=n_win1,
                 cert=n_cert, shallow=n_shallow, hopeless=n_hopeless,
                 proved=n_proved)
    return out, stats

CSS = """
:root{--bg:#0e0f12;--panel:#17181c;--panel2:#1d1f24;--bd:#2a2d34;--bd2:#343842;
--tx:#d7dae0;--mut:#8b9099;--mut2:#6b7079;--teal:#2dd4bf;--blue:#7fb2ff;
--orange:#ffb27f;--orangebg:#3d2716;--green:#5bd67a;--red:#ff7a7a;--greenbg:#12321a}
*{box-sizing:border-box}
body{font-family:system-ui,sans-serif;background:var(--bg);color:var(--tx);margin:0;padding:20px 26px 60px}
h1{font-size:20px;margin:0 0 2px}.sub{color:var(--mut2);font-size:12px;margin-bottom:14px}
.controls{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:16px}
input[type=text]{background:var(--panel2);border:1px solid var(--bd2);color:var(--tx);
border-radius:8px;padding:8px 12px;font-size:13px;min-width:190px;outline:none}
input[type=range]{width:200px;accent-color:var(--teal)}
.lbl{font-size:13px;color:var(--mut)}.val{font-weight:700;color:var(--teal)}
.btn{background:var(--panel2);border:1px solid var(--bd2);border-radius:8px;
padding:7px 13px;font-size:13px;cursor:pointer;user-select:none}
.btn:hover{border-color:#4a505c}.count{color:var(--mut);font-size:13px;margin-left:auto}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}
.card{background:var(--panel);border:1px solid var(--bd);border-radius:11px;
padding:13px 14px;display:flex;flex-direction:column;gap:8px;font-size:13px}
.card.hl{outline:2px solid var(--teal);outline-offset:1px}
.chdr{display:flex;gap:7px;align-items:center;flex-wrap:wrap}
.idx{color:var(--mut2);font-size:11px}.tomove{margin-left:auto;font-weight:600}
.tag{border-radius:11px;padding:2px 9px;font-size:11.5px;font-weight:600}
.tag.road{background:var(--orangebg);color:var(--orange)}
.tag.found{background:var(--greenbg);color:var(--green)}
.tag.gapb{background:#1a2c3d;color:var(--blue)}
.tag.band{background:transparent;color:var(--mut);font-weight:500;padding:0}
.lines{display:flex;flex-direction:column;gap:2px}
.ln{display:flex;justify-content:space-between}.ln .k{color:var(--mut)}
.find .v{color:var(--green);font-weight:600}.miss .v{color:var(--red);font-weight:600}
.tps{font-family:ui-monospace,monospace;font-size:10.5px;color:var(--mut);
background:var(--panel2);border:1px solid var(--bd);border-radius:6px;
padding:6px 8px;word-break:break-all;line-height:1.45}
.gmeta{font-size:12px;color:var(--mut)}.gmeta a{color:var(--blue);text-decoration:none}
.played b{color:var(--tx)}
.acts{display:flex;flex-direction:column;gap:6px}
.act{background:var(--panel2);border:1px solid var(--bd2);border-radius:8px;
padding:8px;text-align:center;text-decoration:none;color:#cfe4ff;cursor:pointer;display:block}
.act:hover{background:#23262d}
.sol-played .sol-btn{display:block}.sol-played.open .sol-btn{display:none}
.sol-played .sol-mv{display:none}.sol-played.open .sol-mv{display:block}
.sol{display:none;background:var(--panel2);border:1px solid var(--bd);border-radius:7px;
padding:8px;text-align:center}.sol.open{display:block}
.sol b{font-size:16px;color:var(--teal)}
.dupn{color:var(--mut2);font-size:11px}
.card.played{opacity:.55}
.tag.playedtag{background:#2a2d34;color:var(--mut)}
.dslider{position:relative;width:200px;height:20px;display:inline-flex;align-items:center}
.dslider .track{position:absolute;left:0;right:0;height:4px;border-radius:2px;background:var(--bd2)}
.dslider .fill{position:absolute;height:4px;border-radius:2px;background:var(--teal)}
.dslider input[type=range]{position:absolute;width:100%;margin:0;background:none;
pointer-events:none;-webkit-appearance:none;appearance:none;height:20px}
.dslider input[type=range]::-webkit-slider-thumb{pointer-events:auto;-webkit-appearance:none;
appearance:none;width:15px;height:15px;border-radius:50%;background:var(--teal);
border:2px solid var(--bg);cursor:pointer;box-shadow:0 0 0 1px var(--bd2)}
.dslider input[type=range]::-moz-range-thumb{pointer-events:auto;width:13px;height:13px;
border-radius:50%;background:var(--teal);border:2px solid var(--bg);cursor:pointer}
.dslider input[type=range]::-webkit-slider-runnable-track{background:transparent}
.dslider input[type=range]::-moz-range-track{background:transparent}
"""

def build_html(rows, out_path, min_gap, stats, db):
    gmax = max((r["gap"] for r in rows), default=120)
    slider_max = min(150, max(60, int(gmax)))
    payload = json.dumps([[f'{r["gid"]}.{r["ply"]}', r["gid"], r["mn"],
                           "W" if r["tm"] == "w" else "B", r["pw"], r["pb"],
                           r["res"], r["played"], r["best"], int(r["gap"]),
                           r["bcp"], r["scp"], band_of(r["scp"]), int(r["road"]),
                           int(r["found"]), r["dupn"], r["tps"],
                           _uclamp(topaz_to_u(r["bcp"])) if r["bcp"] is not None else None,
                           (None if r["scp"] is None else
                            _uclamp(topaz_to_u(r["bcp"]) - r["gap"])
                            if abs(r["scp"]) >= 300 and r["bcp"] is not None else
                            _uclamp(topaz_to_u(r["scp"])))]
                          for r in rows],
                         separators=(",", ":"))
    doc = f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tak only-move puzzles</title><style>{CSS}</style></head><body>
<h1>Tak only-move puzzles</h1>
<div class="sub">{len(rows)} puzzles &middot; gap floor {min_gap}u &middot; slide the bar to set how forced "only" must be
 &middot; {stats["dups"]} near-duplicates collapsed</div>
<div class="controls">
  <input type="text" id="player" placeholder="Search player or game ID&hellip;">
  <span class="btn" id="humans">Humans only: off</span>
  <span class="btn" id="road">Road defenses: shown</span>
  <span class="btn" id="found">Found in game: shown</span>
  <span class="btn" id="playedToggle">Played: shown</span>
</div>
<div class="controls">
  <span class="lbl">find <span class="val" id="fv"></span></span>
  <span class="dslider" id="fSlider">
    <span class="track"></span><span class="fill" id="fFill"></span>
    <input type="range" id="fmin" min="-100" max="100" step="5" value="-100">
    <input type="range" id="fmax" min="-100" max="100" step="5" value="100">
  </span>
  <span class="lbl">miss <span class="val" id="mv"></span></span>
  <span class="dslider" id="mSlider">
    <span class="track"></span><span class="fill" id="mFill"></span>
    <input type="range" id="mmin" min="-100" max="100" step="5" value="-100">
    <input type="range" id="mmax" min="-100" max="100" step="5" value="100">
  </span>
</div>
<div class="controls">
  <span class="lbl">gap <span class="val" id="gv"></span></span>
  <span class="dslider" id="gSlider">
    <span class="track"></span><span class="fill" id="gFill"></span>
    <input type="range" id="gap" min="{min_gap}" max="{slider_max}" step="5" value="{min_gap}">
    <input type="range" id="gapx" min="{min_gap}" max="{slider_max}" step="5" value="{slider_max}">
  </span>
  <span class="btn" id="rand">&#127922; Random</span>
  <span class="count" id="count"></span>
</div>
<div class="grid" id="grid"></div>
<script>
const R={payload};
const g=id=>document.getElementById(id);
let pinned=null, humans=false, roadMode=0, foundMode=0, playedMode=0;
const MODES=['shown','hidden','only'];

// -- played tracking (localStorage, keyed by stable game.ply id) --
let PLAYED;
try {{ PLAYED = new Set(JSON.parse(localStorage.getItem('tak_puzzles_played')||'[]')); }}
catch(e) {{ PLAYED = new Set(); }}
function markPlayed(id){{
  if(PLAYED.has(id)) return;
  PLAYED.add(id);
  try {{ localStorage.setItem('tak_puzzles_played', JSON.stringify([...PLAYED])); }}
  catch(e) {{}}
}}

// -- dual-handle range slider: two overlapping <input type=range>, this keeps
// the low handle from crossing the high one and paints the fill bar between them --
function dualSlider(minId, maxId, fillId, onChange){{
  const lo = g(minId), hi = g(maxId), fill = g(fillId);
  function clamp(){{
    if(+lo.value > +hi.value) lo.value = hi.value;
    const range = +lo.max - +lo.min || 1;
    const l = 100 * (+lo.value - lo.min) / range;
    const r = 100 * (+hi.value - lo.min) / range;
    fill.style.left = l + '%'; fill.style.width = Math.max(0, r - l) + '%';
    onChange();
  }}
  lo.addEventListener('input', clamp);
  hi.addEventListener('input', ()=>{{
    if(+hi.value < +lo.value) hi.value = lo.value;
    clamp();
  }});
  clamp();
}}
function q(s){{return encodeURIComponent(s).replace(/[!'()*]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase());}}
function ninja(tps,id){{
  const ptn='[Size "6"]\\n[Komi "2"]\\n[TPS "'+tps+'"]\\n';
  return 'https://ptn.ninja/'+q(ptn)+'&disableBoard=false&name=Puzzle+'+id;
}}
function filtered(){{
  const q=g('player').value.trim().toLowerCase(), th=+g('gap').value, hx=+g('gapx').value;
  const fm=+g('fmin').value, fx=+g('fmax').value, mm=+g('mmin').value, mx=+g('mmax').value;
  return R.filter(r=>{{
    if(r[9]<th||r[9]>hx) return false;
    if(r[17]==null||r[17]<fm||r[17]>fx) return false;
    if(r[18]==null?(mm>-100||mx<100):(r[18]<mm||r[18]>mx)) return false;
    if(q && !(r[4].toLowerCase().includes(q)||r[5].toLowerCase().includes(q)||String(r[1]).includes(q))) return false;
    if(humans && (r[4].toLowerCase().includes('bot')||r[5].toLowerCase().includes('bot'))) return false;
    if(roadMode===1 && r[13]>0) return false;
    if(roadMode===2 && r[13]===0) return false;
    if(foundMode===1 && r[14]===1) return false;
    if(foundMode===2 && r[14]===0) return false;
    if(playedMode===1 && PLAYED.has(r[0])) return false;
    if(playedMode===2 && !PLAYED.has(r[0])) return false;
    return true;
  }});
}}
function card(r,hl){{
  const[id,gid,mn,c,pw,pb,res,played,best,gap,bcp,scp,band,road,found,dupn,tps,ub,us]=r;
  const cp=v=>v==null?'&ndash;':(v>0?'+':'')+v+' cp';
  const roadT=road>0?`<span class="tag road">road-defense(${{road}})</span>`:'';
  const foundT=found?`<span class="tag found">found in game</span>`:'';
  const playedT=PLAYED.has(id)?`<span class="tag playedtag">played</span>`:'';
  const dupT=dupn>0?`<span class="dupn">+${{dupn}} similar</span>`:'';
  return `<div class="card${{hl?' hl':''}}${{PLAYED.has(id)?' played':''}}">
  <div class="chdr"><span class="idx">#${{id}}</span>
    <span class="tag gapb">${{gap}}u</span>${{roadT}}${{foundT}}${{playedT}}
    <span class="tag band">${{band}}</span>
    <span class="tomove">${{c==='W'?'White':'Black'}} to move</span></div>
  <div class="lines">
    <div class="ln find"><span class="k">If you find it</span><span class="v">${{cp(bcp)}} <small>(${{ub}}u)</small></span></div>
    <div class="ln miss"><span class="k">If you miss it</span><span class="v">${{scp!=null&&Math.abs(scp)>=300?(scp<0?'lost':'won'):cp(scp)}} <small>(${{us==null?'&ndash;':us+'u'}})</small></span></div>
  </div>
  <div class="tps">${{tps}}</div>
  <div class="gmeta"><a href="https://playtak.com/games/${{gid}}/ninjaviewer" target="_blank">Game #${{gid}}</a>
   &middot; ${{pw}} vs ${{pb}} &middot; ${{res}} &middot; move ${{mn}} ${{dupT}}</div>
  ${{found ? '' : (played ? `<div class="sol-played"><span class="act sol-btn" onclick="this.parentNode.classList.add('open')">Show played move</span><div class="sol-mv">Played <b>${{played}}</b> instead</div></div>` : '')}}
  <div class="acts">
    <a class="act" href="${{ninja(tps,id)}}" target="_blank" onclick="markPlayed('${{id}}');this.closest('.card').classList.add('played')">Open in PTN Ninja &#8599;</a>
    <span class="act" onclick="this.parentNode.nextElementSibling.classList.add('open');markPlayed('${{id}}');this.closest('.card').classList.add('played')">Show solution</span>
  </div>
  <div class="sol"><b>${{best}}</b></div>
</div>`;
}}
function render(){{
  g('gv').textContent=g('gap').value+'u \\u2013 '+g('gapx').value+'u';
  g('fv').textContent=g('fmin').value+'u \\u2013 '+g('fmax').value+'u';
  g('mv').textContent=g('mmin').value+'u \\u2013 '+g('mmax').value+'u';
  const m=filtered();
  g('count').textContent=m.length+' puzzles';
  if(pinned&&!m.includes(pinned)) pinned=null;
  let arr=m.slice(0,400);
  if(pinned) arr=[pinned,...m.filter(r=>r!==pinned).slice(0,399)];
  g('grid').innerHTML=arr.map(r=>card(r,r===pinned)).join('');
}}
function cyc(btn,label,cur){{const v=(cur+1)%3;btn.textContent=label+': '+MODES[v];return v;}}
g('road').onclick=()=>{{roadMode=cyc(g('road'),'Road defenses',roadMode);pinned=null;render();}};
g('found').onclick=()=>{{foundMode=cyc(g('found'),'Found in game',foundMode);pinned=null;render();}};
g('playedToggle').onclick=()=>{{playedMode=cyc(g('playedToggle'),'Played',playedMode);pinned=null;render();}};
g('humans').onclick=()=>{{humans=!humans;g('humans').textContent='Humans only: '+(humans?'on':'off');pinned=null;render();}};
g('player').oninput=()=>{{pinned=null;render();}};
dualSlider('gap','gapx','gFill',()=>{{pinned=null;render();}});
dualSlider('fmin','fmax','fFill',()=>{{pinned=null;render();}});
dualSlider('mmin','mmax','mFill',()=>{{pinned=null;render();}});
g('rand').onclick=()=>{{
  const m=filtered(); if(!m.length)return;
  pinned=m[Math.floor(Math.random()*m.length)];
  markPlayed(pinned[0]);
  render(); window.open(ninja(pinned[16],pinned[0]),'_blank');
}};
render();
</script></body></html>"""
    with open(out_path, "w") as f:
        f.write(doc)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tp_deep.db")
    ap.add_argument("--out", default="one_move_puzzles_v2.html")
    ap.add_argument("--min-gap", type=int, default=20)
    ap.add_argument("--find-floor", type=float, default=-100,
                    help="drop puzzles whose BEST move still evaluates below this "
                         "(u units); the least-bad-move-in-a-lost-game class. "
                         "-100 disables.")
    ap.add_argument("--min-depth", type=int, default=10,
                    help="drop rows mined at less than this depth (starved / "
                         "proof-collapsed searches). 0 disables.")
    ap.add_argument("--sweep-db", help="proof_sweep.db from proof_sweep.py; rows "
                    "whose position is proven decided (loss/win/early) are dropped")
    a = ap.parse_args()
    sweep = {}
    if a.sweep_db:
        sc = sqlite3.connect(f"file:{a.sweep_db}?mode=ro", uri=True)
        sweep = {(s, g, p): v for s, g, p, v in
                 sc.execute("SELECT source, game_id, ply, verdict FROM proof_sweep")}
        sc.close()
    rows, stats = build_rows(a.db, a.min_gap, a.find_floor, a.min_depth, sweep)
    build_html(rows, a.out, a.min_gap, stats, a.db)
    print(f"{stats['kept']} puzzles ({stats['dups']} dups collapsed, "
          f"{stats['win1']} win-in-1 + {stats['cert']} certain-win + "
          f"{stats['hopeless']} hopeless-best + {stats['shallow']} shallow-depth + "
          f"{stats['proved']} proof-decided excluded) -> {a.out}")

if __name__ == "__main__":
    main()
