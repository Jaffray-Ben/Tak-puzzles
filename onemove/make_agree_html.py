"""
HTML index for the two-engine agreement puzzles.

Filters:
  - Engine category:  agreed / takzero-only / topaz-only
  - Advantage band:   where you END UP if you MISS the best move
                      (very-disadvantaged .. very-advantaged)
  - Player search, humans-only toggle, random buttons

Each card shows BOTH evals:
  "Best move: +180"   (where you land if you find it)
  "If missed:  +120"  (where you land if you don't)  <- the band is based on this

Usage: python3 make_agree_html.py --db agree2.db
"""
import sqlite3, argparse, urllib.parse, html, webbrowser, os, json

KNOWN_BOTS = {
    "TakticianBot","TakticianBot_5x5","FriendlyBot","FPABot","Tiltak","TiltakBot",
    "TiltakBot_6s","AaaarghBot","Takkerus","TakkerusAI","cutak_bot","CutakBot",
    "CrumBot","kriTakBot","ShlktBot","BeginnerBot","IntuitionBot","FlatImproved",
    "Takky","AlphaTakBot_5x5","AlphaBot","TakkenBot","TakkenBot_6s","Slate",
    "Topaz_Bot","TakZero_Bot","robocrab","verekai",
}
def is_bot(n):
    if not n: return False
    if n in KNOWN_BOTS: return True
    l = n.lower()
    return l.endswith("bot") or "_bot" in l

def ptn_ninja_link(tps, pid, size=6, komi=2):
    ptn = f'[Size "{size}"]\n[Komi "{komi}"]\n[TPS "{tps}"]\n'
    return (f"https://ptn.ninja/{urllib.parse.quote(ptn, safe='')}"
            f"&disableBoard=false&name=Puzzle+{pid}")

CAT_LABEL = {
    "agreed": "Both engines",
    "takzero-only": "TakZero only",
    "topaz-only": "Topaz only",
}
BAND_ORDER = ["very-disadvantaged","somewhat-disadvantaged","even",
              "somewhat-advantaged","very-advantaged"]
BAND_LABEL = {
    "very-disadvantaged": "Very behind",
    "somewhat-disadvantaged": "Somewhat behind",
    "even": "Even",
    "somewhat-advantaged": "Somewhat ahead",
    "very-advantaged": "Very ahead",
}

def build(con):
    cols = [c[1] for c in con.execute("PRAGMA table_info(puzzles)")]
    has_band = "band" in cols
    sel = ("SELECT id,tps,to_move,category,best_move,played_move,"
           "topaz_cp,topaz_second_cp,topaz_gap,tz_gap,"
           "source,game_id,player_white,player_black,game_result,move_number"
           + (",band" if has_band else "") + " FROM puzzles ORDER BY id")
    data = []
    for r in con.execute(sel):
        (pid,tps,tomove,cat,best,played,tpcp,tpsec,tpgap,tzgap,
         src,gid,pw,pb,res,movenum) = r[:16]
        band = r[16] if has_band and len(r) > 16 else None
        data.append({
            "id": pid, "tps": tps,
            "side": "White" if tomove == 'w' else "Black",
            "cat": cat, "cat_label": CAT_LABEL.get(cat, cat),
            "band": band, "band_label": BAND_LABEL.get(band, band or "?"),
            "best": best, "played": played,
            "cp_best": tpcp, "cp_missed": tpsec, "cp_gap": tpgap,
            "tz_gap_pct": round(tzgap/10) if tzgap is not None else None,
            "source": src or "?", "game_id": gid,
            "pw": pw or "?", "pb": pb or "?", "result": res or "?",
            "move_number": movenum,
            "bot": 1 if (is_bot(pw) or is_bot(pb)) else 0,
            "link": ptn_ninja_link(tps, pid),
            "players": f"{(pw or '').lower()} {(pb or '').lower()}",
        })

    cats = ["agreed","takzero-only","topaz-only"]
    ccount = {c: sum(1 for d in data if d["cat"] == c) for c in cats}
    bcount = {b: sum(1 for d in data if d["band"] == b) for b in BAND_ORDER}

    cat_btns = "".join(
        f'<span class="chip"><button class="filt" data-cat="{c}">{CAT_LABEL[c]} ({ccount[c]})</button>'
        f'<button class="dice" data-rcat="{c}">🎲</button></span>'
        for c in cats if ccount[c] > 0)
    band_btns = "".join(
        f'<span class="chip"><button class="filt" data-band="{b}">{BAND_LABEL[b]} ({bcount[b]})</button>'
        f'<button class="dice" data-rband="{b}">🎲</button></span>'
        for b in BAND_ORDER if bcount[b] > 0)

    page = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Tak Agreement Puzzles</title><style>
 :root{--bg:#1a1a1a;--card:#262626;--line:#3a3a3a;--txt:#e8e8e8;--mut:#9a9a9a;
       --acc:#6ab0d4;--gold:#d4a76a;--good:#7fc47f;--bad:#d47f7f}
 *{box-sizing:border-box}
 body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--txt);margin:0;padding:24px}
 h1{font-size:22px;margin:0 0 4px}.sub{color:var(--mut);margin-bottom:16px;font-size:14px}
 .about{background:var(--card);border:1px solid var(--line);border-radius:10px;
        padding:12px 16px;margin-bottom:18px;max-width:900px}
 .about summary{cursor:pointer;font-weight:600;color:var(--acc);font-size:14px;outline:none}
 .aboutbody{font-size:13px;line-height:1.55;color:#c9c9c9;margin-top:10px}
 .aboutbody p{margin:0 0 10px}
 .aboutbody ul{margin:0 0 10px;padding-left:20px}
 .aboutbody li{margin-bottom:5px}
 .aboutbody b{color:var(--txt)}
 .toprow{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:14px}
 .bigdice{background:var(--acc);color:#1a1a1a;border:none;border-radius:8px;padding:10px 18px;font-size:15px;font-weight:700;cursor:pointer}
 .search{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:9px 13px;color:var(--txt);font-size:14px;min-width:220px}
 .toggle{background:var(--card);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:9px 14px;font-size:14px;cursor:pointer}
 .toggle.on{background:var(--acc);color:#1a1a1a;font-weight:600}
 .lbl{font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);margin:12px 0 5px}
 .filters{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
 .chip{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}
 .filt{background:var(--card);color:var(--txt);border:none;padding:6px 11px;font-size:13px;cursor:pointer}
 .filt:hover,.filt.active{background:var(--acc);color:#1a1a1a}
 .dice{background:#1f1f1f;border:none;border-left:1px solid var(--line);padding:6px 9px;cursor:pointer}
 .clear{background:var(--acc);color:#1a1a1a;font-weight:600;border:none;border-radius:6px;padding:6px 12px;font-size:13px;cursor:pointer}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:14px;margin-top:16px}
 .card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
 .card.agreed{border-color:var(--gold)}
 .head{display:flex;align-items:center;gap:8px;margin-bottom:10px;flex-wrap:wrap}
 .pid{color:var(--mut);font-size:13px}
 .badge{font-size:11px;padding:2px 8px;border-radius:20px;background:#333;color:var(--acc);font-weight:600}
 .badge.agreed{background:#3a2f1c;color:var(--gold)}
 .bandbadge{font-size:11px;padding:2px 8px;border-radius:20px;background:#2b2b2b;color:var(--mut)}
 .side{margin-left:auto;font-size:13px}
 .evals{background:#1f1f1f;border-radius:6px;padding:9px 11px;margin-bottom:9px;font-size:13px}
 .evrow{display:flex;justify-content:space-between;padding:1px 0}
 .evrow .k{color:var(--mut)}
 .pos{color:var(--good);font-weight:600}
 .neg{color:var(--bad);font-weight:600}
 .tps{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:11px;color:var(--mut);word-break:break-all;background:#1f1f1f;padding:7px;border-radius:6px;margin-bottom:8px}
 .meta{font-size:12px;color:var(--mut);margin-bottom:6px}
 .gamelink{color:var(--acc);text-decoration:none;border-bottom:1px dotted var(--acc)}
 .played{font-size:12px;color:var(--mut);margin-bottom:10px}
 .btn{display:inline-block;background:var(--acc);color:#1a1a1a;text-decoration:none;font-weight:600;font-size:13px;padding:8px 14px;border-radius:7px}
 .sol{margin-top:10px}
 .revealbtn{background:#1f1f1f;color:var(--mut);border:1px solid var(--line);border-radius:6px;padding:5px 10px;font-size:12px;cursor:pointer}
 .solv{font-size:13px;color:var(--acc);margin-left:8px}
 .solv.hidden{display:none}
 .count{color:var(--mut);font-size:13px;margin-left:8px}
</style></head><body>
 <h1>Tak Only-Move Puzzles</h1>
 <div class="sub">__N__ puzzles · 6×6 · komi 2</div>
 <details class="about" open>
   <summary>What are these?</summary>
   <div class="aboutbody">
     <p>Each puzzle is a position from a real PlayTak game where <b>one move is clearly
     better than every alternative</b> — and the player <b>did not find it</b>. Your job
     is to find the move they missed.</p>

     <p><b>How they were found.</b> Two independent engines analyse every position:
     <b>TakZero</b> (a neural network using Monte-Carlo search, judging by win
     probability) and <b>Topaz</b> (a classical alpha-beta engine, judging by
     positional evaluation in centipawns). Each engine ranks the legal moves on its
     own and decides for itself whether one move stands clearly above the rest.</p>

     <p><b>Engine agreement</b> tells you which engines flagged the position:</p>
     <ul>
       <li><b>Both engines</b> — two very different engines independently picked the
           <i>same</i> move and each considered it decisively best. The strongest
           evidence, and the rarest.</li>
       <li><b>TakZero only</b> / <b>Topaz only</b> — one engine sees a clear best move
           and the other doesn't. Still a real puzzle, judged by a single engine.</li>
     </ul>

     <p><b>If you miss it</b> bands sort puzzles by <i>what happens when you play the
     second-best move</i>, not by how good the position looks right now. A position can
     look fine while being one mistake from collapse — that failure branch is what makes
     it a puzzle, so it's what we sort by. Every card shows both numbers: where you land
     if you find the move, and where you land if you don't.</p>

     <p><b>Filters applied.</b> Positions that are already decided are excluded (nothing
     beyond ±300 cp, where the game is effectively over), as are forced wins — those are
     tinue puzzles, a different thing. Openings (first 6 moves) are skipped. Topaz must
     both engines are judged on one unified scale (Topaz's centipawns are converted to
     win-probability terms using an empirically measured curve), and the required swing
     grows continuously with how winning the position already is: 25 win-probability
     points when level or behind, ramping to 40 at a certain win — because small margins
     matter most when you can't afford a mistake. Positions where either engine could not produce a reliable evaluation (search too shallow, or an alternative that could not be valued) are discarded entirely rather than judged on bad data.</p>

     <p>Click <b>Open in PTN Ninja</b> to solve a position, or the <b>game link</b> to
     see how it actually played out. Solutions are hidden until you ask for them.</p>
   </div>
 </details>
 <div class="toprow">
   <button class="bigdice" id="bigRandom">🎲 Random puzzle</button>
   <input class="search" id="search" placeholder="Search player…" autocomplete="off">
   <button class="toggle" id="humansToggle">Humans only: off</button>
 </div>
 <div class="lbl">Engine agreement</div>
 <div class="filters" id="catFilters">__CATS__</div>
 <div class="lbl">If you miss the move, you end up…</div>
 <div class="filters" id="bandFilters">__BANDS__</div>
 <div class="filters" style="margin-top:12px">
   <button class="clear" id="clearBtn">Show all</button><span class="count" id="count"></span>
 </div>
 <div class="grid" id="grid"></div>
<script>
 const DATA = __DATA__;
 let humansOnly=false, catFilter=null, bandFilter=null;
 const grid=document.getElementById('grid');
 const esc=s=>(s+'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
 const cls=v=>v>0?'pos':(v<0?'neg':'');
 const sgn=v=>(v>0?'+':'')+v;

 function card(p){
   const ag = p.cat==='agreed' ? ' agreed':'';
   let evals = '';
   if(p.cp_best!==null){
     evals = `<div class="evals">
       <div class="evrow"><span class="k">If you find it</span>
         <span class="${cls(p.cp_best)}">${sgn(p.cp_best)} cp</span></div>
       <div class="evrow"><span class="k">If you miss it</span>
         <span class="${cls(p.cp_missed)}">${sgn(p.cp_missed)} cp</span></div>
       <div class="evrow"><span class="k">Swing</span>
         <span>${p.cp_gap!==null?`${p.cp_gap}u`:'–'}${p.tz_gap_pct!==null?` · TakZero ${p.tz_gap_pct}%`:''}</span></div>
     </div>`;
   }
   return `<div class="card${ag}">
     <div class="head">
       <span class="pid">#${p.id}</span>
       <span class="badge${ag}">${esc(p.cat_label)}</span>
       ${p.band?`<span class="bandbadge">${esc(p.band_label)}</span>`:''}
       <span class="side">${p.side} to move</span>
     </div>
     ${evals}
     <div class="tps">${p.tps}</div>
     <div class="meta"><a class="gamelink" href="https://playtak.com/games/${p.game_id}/ninjaviewer" target="_blank" rel="noopener">Game #${p.game_id}</a> · ${esc(p.pw)} vs ${esc(p.pb)} · ${p.result} · move ${p.move_number}</div>
     ${p.played?`<div class="played">Played <b>${esc(p.played)}</b> instead</div>`:''}
     <a class="btn" href="${p.link}" target="_blank" rel="noopener">Open in PTN&nbsp;Ninja ↗</a>
     ${p.best?`<div class="sol"><button class="revealbtn" data-id="${p.id}">Show solution</button><span class="solv hidden" id="s-${p.id}">Best: <b>${esc(p.best)}</b></span></div>`:''}
   </div>`;
 }
 function visible(){
   const q=document.getElementById('search').value.trim().toLowerCase();
   return DATA.filter(p=>{
     if(humansOnly && p.bot===1) return false;
     if(catFilter && p.cat!==catFilter) return false;
     if(bandFilter && p.band!==bandFilter) return false;
     if(q && !p.players.includes(q)) return false;
     return true;
   });
 }
 function render(){
   const v=visible();
   grid.innerHTML=v.map(card).join('');
   document.getElementById('count').textContent=v.length+' shown';
 }
 function openRandom(pool){
   if(!pool.length){alert('No puzzles match.');return;}
   window.open(pool[Math.floor(Math.random()*pool.length)].link,'_blank','noopener');
 }
 document.getElementById('search').addEventListener('input',render);
 document.getElementById('humansToggle').addEventListener('click',e=>{
   humansOnly=!humansOnly;e.target.classList.toggle('on',humansOnly);
   e.target.textContent='Humans only: '+(humansOnly?'on':'off');render();
 });
 document.getElementById('clearBtn').addEventListener('click',()=>{
   humansOnly=false;catFilter=null;bandFilter=null;
   document.getElementById('search').value='';
   const h=document.getElementById('humansToggle');h.classList.remove('on');h.textContent='Humans only: off';
   document.querySelectorAll('.filt.active').forEach(b=>b.classList.remove('active'));render();
 });
 document.getElementById('bigRandom').addEventListener('click',()=>openRandom(visible()));
 document.querySelectorAll('#catFilters .filt').forEach(b=>{
   b.addEventListener('click',()=>{
     const c=b.dataset.cat;catFilter=(catFilter===c)?null:c;
     document.querySelectorAll('#catFilters .filt.active').forEach(x=>x.classList.remove('active'));
     if(catFilter)b.classList.add('active');render();
   });
 });
 document.querySelectorAll('#bandFilters .filt').forEach(b=>{
   b.addEventListener('click',()=>{
     const v=b.dataset.band;bandFilter=(bandFilter===v)?null:v;
     document.querySelectorAll('#bandFilters .filt.active').forEach(x=>x.classList.remove('active'));
     if(bandFilter)b.classList.add('active');render();
   });
 });
 document.querySelectorAll('#catFilters .dice').forEach(b=>{
   b.addEventListener('click',()=>openRandom(
     DATA.filter(p=>p.cat===b.dataset.rcat && (!humansOnly||p.bot===0))));
 });
 document.querySelectorAll('#bandFilters .dice').forEach(b=>{
   b.addEventListener('click',()=>openRandom(
     DATA.filter(p=>p.band===b.dataset.rband && (!humansOnly||p.bot===0))));
 });
 grid.addEventListener('click',e=>{
   if(e.target.classList.contains('revealbtn')){
     const s=document.getElementById('s-'+e.target.dataset.id);
     if(s){s.classList.toggle('hidden');
       e.target.textContent=s.classList.contains('hidden')?'Show solution':'Hide solution';}
   }
 });
 render();
</script></body></html>"""
    return (page.replace("__N__", str(len(data)))
                .replace("__CATS__", cat_btns)
                .replace("__BANDS__", band_btns)
                .replace("__DATA__", json.dumps(data)))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="agree2.db")
    p.add_argument("--out", default="agreement.html")
    p.add_argument("--no-open", action="store_true")
    a = p.parse_args()
    con = sqlite3.connect(a.db)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(build(con))
    print(f"Wrote {a.out}")
    if not a.no_open:
        webbrowser.open("file://" + os.path.abspath(a.out))

if __name__ == "__main__":
    main()
