"""HTML index for the two-engine agreement puzzles.
Filters: category (agreed / takzero-only / topaz-only), player search, humans-only.
For 'agreed' puzzles the Topaz cp is shown as the reference eval.

Usage: python3 make_agree_index.py --db agreement.db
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
    "agreed": "Both engines agree",
    "takzero-only": "TakZero only",
    "topaz-only": "Topaz only",
}

def build(con, args):
    rows = list(con.execute(
        "SELECT id,tps,to_move,category,best_move,played_move,"
        "tz_best_win,tz_second_win,tz_gap,topaz_cp,topaz_margin,"
        "source,game_id,player_white,player_black,game_result,move_number "
        "FROM puzzles ORDER BY category, id"))

    data = []
    for (pid,tps,tomove,cat,best,played,tzbw,tzsw,tzgap,tpcp,tpmar,
         src,gid,pw,pb,result,movenum) in rows:
        # white-centric TakZero eval (100=White winning, 50=even)
        def wpct(permille):
            if permille is None: return None
            v = permille if tomove == 'w' else (1000 - permille)
            return round(v/10.0)
        data.append({
            "id": pid, "tps": tps,
            "side": "White" if tomove=='w' else "Black",
            "cat": cat, "cat_label": CAT_LABEL.get(cat, cat),
            "best": best, "played": played,
            "tz_best_w": wpct(tzbw), "tz_second_w": wpct(tzsw),
            "tz_gap": round(tzgap/10.0) if tzgap is not None else None,
            "topaz_cp": tpcp, "topaz_margin": tpmar,
            "source": src or "?", "game_id": gid,
            "pw": pw or "?", "pb": pb or "?", "result": result or "?",
            "move_number": movenum,
            "bot": 1 if (is_bot(pw) or is_bot(pb)) else 0,
            "link": ptn_ninja_link(tps, pid),
            "players": f"{(pw or '').lower()} {(pb or '').lower()}",
        })

    cats = ["agreed","takzero-only","topaz-only"]
    counts = {c: sum(1 for d in data if d["cat"]==c) for c in cats}
    btns = "".join(
        f'<span class="chip"><button class="filt" data-cat="{c}">{CAT_LABEL[c]} ({counts[c]})</button>'
        f'<button class="dice" data-rcat="{c}">🎲</button></span>'
        for c in cats if counts[c] > 0)

    page = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Tak Agreement Puzzles</title><style>
 :root{--bg:#1a1a1a;--card:#262626;--line:#3a3a3a;--txt:#e8e8e8;--mut:#9a9a9a;--acc:#6ab0d4;--gold:#d4a76a}
 *{box-sizing:border-box}
 body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--txt);margin:0;padding:24px}
 h1{font-size:22px;margin:0 0 4px}.sub{color:var(--mut);margin-bottom:18px;font-size:14px}
 .toprow{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:16px}
 .bigdice{background:var(--acc);color:#1a1a1a;border:none;border-radius:8px;padding:10px 18px;font-size:15px;font-weight:700;cursor:pointer}
 .search{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:9px 13px;color:var(--txt);font-size:14px;min-width:220px}
 .toggle{background:var(--card);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:9px 14px;font-size:14px;cursor:pointer}
 .toggle.on{background:var(--acc);color:#1a1a1a;font-weight:600}
 .filters{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px;align-items:center}
 .chip{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}
 .filt{background:var(--card);color:var(--txt);border:none;padding:6px 12px;font-size:13px;cursor:pointer}
 .filt:hover,.filt.active{background:var(--acc);color:#1a1a1a}
 .dice{background:#1f1f1f;border:none;border-left:1px solid var(--line);padding:6px 9px;cursor:pointer}
 .clear{background:var(--acc);color:#1a1a1a;font-weight:600;border:none;border-radius:6px;padding:6px 12px;font-size:13px;cursor:pointer}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:14px;margin-top:14px}
 .card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
 .card.agreed{border-color:var(--gold)}
 .head{display:flex;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap}
 .pid{color:var(--mut);font-size:13px}
 .catbadge{font-size:11px;padding:2px 8px;border-radius:20px;background:#333;color:var(--acc);font-weight:600}
 .catbadge.agreed{background:#3a2f1c;color:var(--gold)}
 .side{margin-left:auto;font-size:13px}
 .evals{font-size:12px;color:var(--mut);margin-bottom:8px}
 .ev{display:inline-block;margin-right:10px}
 .ev b{color:var(--txt)}
 .tps{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;color:var(--mut);word-break:break-all;background:#1f1f1f;padding:8px;border-radius:6px;margin-bottom:8px}
 .meta{font-size:12px;color:var(--mut);margin-bottom:6px}
 .gamelink{color:var(--acc);text-decoration:none;border-bottom:1px dotted var(--acc)}
 .played{font-size:12px;color:var(--mut);margin-bottom:10px}
 .btn{display:inline-block;background:var(--acc);color:#1a1a1a;text-decoration:none;font-weight:600;font-size:13px;padding:8px 14px;border-radius:7px}
 .solution{margin-top:10px}
 .revealbtn{background:#1f1f1f;color:var(--mut);border:1px solid var(--line);border-radius:6px;padding:5px 10px;font-size:12px;cursor:pointer}
 .sol{font-size:13px;color:var(--acc);margin-left:8px}
 .sol.hidden{display:none}
 .count{color:var(--mut);font-size:13px;margin-left:8px}
</style></head><body>
 <h1>Tak Agreement Puzzles</h1>
 <div class="sub">__N__ puzzles · TakZero + Topaz · positions where the player <b>missed</b> the move</div>
 <div class="toprow">
   <button class="bigdice" id="bigRandom">🎲 Random puzzle</button>
   <input class="search" id="search" placeholder="Search player…" autocomplete="off">
   <button class="toggle" id="humansToggle">Humans only: off</button>
 </div>
 <div class="filters" id="catFilters">__BTNS__</div>
 <div class="filters"><button class="clear" id="clearBtn">Show all</button><span class="count" id="count"></span></div>
 <div class="grid" id="grid"></div>
<script>
 const DATA = __DATA__;
 let humansOnly=false, catFilter=null;
 const grid=document.getElementById('grid');
 const esc=s=>(s+'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

 function evalLine(p){
   let parts=[];
   if(p.cat==='agreed' && p.topaz_cp!==null){
     parts.push(`<span class="ev">Topaz <b>${p.topaz_cp>0?'+':''}${p.topaz_cp} cp</b> (margin ${p.topaz_margin})</span>`);
   }
   if(p.tz_best_w!==null){
     parts.push(`<span class="ev">TakZero W <b>${p.tz_best_w}% → ${p.tz_second_w}%</b> (−${p.tz_gap}%)</span>`);
   }
   if(p.cat==='topaz-only' && p.topaz_cp!==null){
     parts.push(`<span class="ev">Topaz <b>${p.topaz_cp>0?'+':''}${p.topaz_cp} cp</b></span>`);
   }
   return parts.join('');
 }
 function card(p){
   const agreed = p.cat==='agreed' ? ' agreed':'';
   return `<div class="card${agreed}">
     <div class="head">
       <span class="pid">#${p.id}</span>
       <span class="catbadge${agreed}">${esc(p.cat_label)}</span>
       <span class="side">${p.side} to move</span>
     </div>
     <div class="evals">${evalLine(p)}</div>
     <div class="tps">${p.tps}</div>
     <div class="meta"><a class="gamelink" href="https://playtak.com/games/${p.game_id}/ninjaviewer" target="_blank" rel="noopener">Game #${p.game_id}</a> · ${esc(p.pw)} vs ${esc(p.pb)} · ${p.result} · move ${p.move_number}</div>
     ${p.played?`<div class="played">Played <b>${esc(p.played)}</b> instead</div>`:''}
     <a class="btn" href="${p.link}" target="_blank" rel="noopener">Open in PTN&nbsp;Ninja ↗</a>
     ${p.best?`<div class="solution"><button class="revealbtn" data-id="${p.id}">Show solution</button><span class="sol hidden" id="sol-${p.id}">Best: <b>${esc(p.best)}</b></span></div>`:''}
   </div>`;
 }
 function visible(){
   const q=document.getElementById('search').value.trim().toLowerCase();
   return DATA.filter(p=>{
     if(humansOnly && p.bot===1) return false;
     if(catFilter && p.cat!==catFilter) return false;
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
   humansOnly=false;catFilter=null;document.getElementById('search').value='';
   const h=document.getElementById('humansToggle');h.classList.remove('on');h.textContent='Humans only: off';
   document.querySelectorAll('.filt.active').forEach(b=>b.classList.remove('active'));render();
 });
 document.getElementById('bigRandom').addEventListener('click',()=>openRandom(visible()));
 document.querySelectorAll('#catFilters .filt').forEach(b=>{
   b.addEventListener('click',()=>{
     const c=b.dataset.cat;catFilter=(catFilter===c)?null:c;
     document.querySelectorAll('.filt.active').forEach(x=>x.classList.remove('active'));
     if(catFilter)b.classList.add('active');render();
   });
 });
 document.querySelectorAll('#catFilters .dice').forEach(b=>{
   b.addEventListener('click',()=>{
     const c=b.dataset.rcat;
     openRandom(DATA.filter(p=>p.cat===c && (!humansOnly||p.bot===0)));
   });
 });
 grid.addEventListener('click',e=>{
   if(e.target.classList.contains('revealbtn')){
     const s=document.getElementById('sol-'+e.target.dataset.id);
     if(s){s.classList.toggle('hidden');
       e.target.textContent=s.classList.contains('hidden')?'Show solution':'Hide solution';}
   }
 });
 render();
</script></body></html>"""
    page = (page.replace("__N__", str(len(data)))
                .replace("__BTNS__", btns)
                .replace("__DATA__", json.dumps(data)))
    return page

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="agreement.db")
    p.add_argument("--out", default="agreement.html")
    p.add_argument("--no-open", action="store_true")
    a = p.parse_args()
    con = sqlite3.connect(a.db)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(build(con, a))
    print(f"Wrote {a.out}")
    if not a.no_open:
        webbrowser.open("file://" + os.path.abspath(a.out))

if __name__ == "__main__":
    main()
