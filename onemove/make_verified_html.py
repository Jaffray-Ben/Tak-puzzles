"""Render agreement_verified.html from verified.db, styled to match agreement.html.
Board is replaced by an "Open in PTN Ninja" link (per request).

PTN Ninja URL: reuses the proven builder from make_agree_html.py if importable
(so links match agreement.html exactly); otherwise falls back to a TPS-header
PTN passed via query string. If the fallback links misbehave, tell me the name
of the URL function in make_agree_html.py and I'll wire it directly.

Standalone: python3 make_verified_html.py --db verified.db --out agreement_verified.html
Also called by verify.py at the end of every run. Never reads the pass DBs.
"""
import sqlite3, argparse, html, json, datetime, urllib.parse

# ---- PTN Ninja link: prefer the project's own builder --------------------
_ninja_fn = None
for _name in ("ptn_ninja_url", "ninja_url", "ptn_ninja_link", "ninja_link",
              "ptnninja_url", "make_ninja_url", "ptn_link"):
    try:
        _mod = __import__("make_agree_html", fromlist=[_name])
        if hasattr(_mod, _name):
            _ninja_fn = getattr(_mod, _name); break
    except Exception:
        pass

def ptn_ninja_url(tps, size=6, name="onemove"):
    if _ninja_fn:
        try:
            return _ninja_fn(tps)                       # match agreement.html exactly
        except TypeError:
            try: return _ninja_fn(tps, size)
            except Exception: pass
    # fallback: minimal PTN with a TPS header, passed via query string
    ptn = f'[Size "{size}"]\n[TPS "{tps}"]\n'
    return "https://ptn.ninja/?" + urllib.parse.urlencode({"name": name, "ptn": ptn})

# ---- band: prefer topaz_judge so labels match mining ---------------------
try:
    from topaz_judge import advantage_band as _adv_band
except Exception:
    _adv_band = None

def band_of(row):
    if row["band"]:
        return row["band"]
    if _adv_band and row["topaz_second_cp"] is not None:
        try: return _adv_band(row["topaz_second_cp"])
        except Exception: return None
    return None

CSS = """
:root{--bg:#0e0f12;--panel:#17181c;--panel2:#1d1f24;--bd:#2a2d34;--bd2:#343842;
--tx:#d7dae0;--mut:#8b9099;--mut2:#6b7079;--teal:#2dd4bf;--tealbg:#123b38;
--blue:#7fb2ff;--bluebg:#16233d;--orange:#ffb27f;--orangebg:#3d2716;
--purple:#d79bff;--purplebg:#2c1a3d;--green:#5bd67a;--red:#ff7a7a;--ok:#3a2;}
*{box-sizing:border-box}
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);
color:var(--tx);margin:0;padding:20px 26px 60px}
h1{margin:0 0 2px;font-size:20px;font-weight:600}
.sub{color:var(--mut2);font-size:12px;margin-bottom:16px}
.watermark{background:#3d3416;border:1px solid #6c5b2e;border-radius:8px;
padding:9px 13px;margin-bottom:14px;font-size:13px;color:#e8d9a0}
.controls{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:14px}
.seclabel{font-size:10.5px;letter-spacing:.09em;color:var(--mut2);
text-transform:uppercase;margin:12px 0 6px}
.chiprow{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.btn,.chip{background:var(--panel2);border:1px solid var(--bd2);color:var(--tx);
border-radius:8px;padding:7px 13px;font-size:13px;cursor:pointer;user-select:none;
display:inline-flex;align-items:center;gap:7px;transition:.12s}
.btn:hover,.chip:hover{border-color:#4a505c;background:#23262d}
.chip .ct{color:var(--mut);font-size:12px}
.chip.on{background:var(--tealbg);border-color:var(--teal);color:#c9fff7}
.chip.on .ct{color:#9fe9df}
.chip.cat-takzero-only.on{background:var(--bluebg);border-color:var(--blue);color:#dcebff}
.chip.cat-topaz-only.on{background:var(--orangebg);border-color:var(--orange);color:#ffe6d5}
.search{background:var(--panel2);border:1px solid var(--bd2);color:var(--tx);
border-radius:8px;padding:8px 12px;font-size:13px;min-width:180px;outline:none}
.search::placeholder{color:var(--mut2)}
.shown{color:var(--mut);font-size:13px;margin-left:4px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(322px,1fr));gap:15px;margin-top:8px}
.card{background:var(--panel);border:1px solid var(--bd);border-radius:11px;
padding:14px 15px;display:flex;flex-direction:column;gap:9px}
.card.hl{outline:2px solid var(--teal);outline-offset:1px}
.chdr{display:flex;align-items:center;gap:8px;font-size:13px}
.idx{color:var(--mut2);font-weight:600;font-size:12px}
.tomove{margin-left:auto;font-weight:600;color:var(--tx)}
.tag{border-radius:11px;padding:2px 9px;font-size:11.5px;font-weight:600}
.tag.cat-takzero-only{background:var(--bluebg);color:var(--blue)}
.tag.cat-topaz-only{background:var(--orangebg);color:var(--orange)}
.tag.cat-agreed{background:#123b1c;color:var(--green)}
.tag.band{background:transparent;color:var(--mut);font-weight:500;padding-left:0}
.tag.rec{background:var(--purplebg);color:var(--purple)}
.tag.roaddef{background:#3d2716;color:#ffb27f}
.tag.found{background:#26332a;color:#8fd6a5}
.tag.st-1{background:#123b1c;color:var(--green)}
.tag.st-0{background:#3b1212;color:var(--red)}
.tag.st-p{background:#26282e;color:var(--mut)}
.lines{font-size:13px;display:flex;flex-direction:column;gap:3px}
.ln{display:flex;justify-content:space-between}
.ln .k{color:var(--mut)} .find .v{color:var(--green);font-weight:600}
.miss .v{color:var(--red);font-weight:600} .swing .v{color:var(--mut);font-size:12px}
.tps{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:11px;color:var(--mut);
background:var(--panel2);border:1px solid var(--bd);border-radius:6px;padding:7px 8px;
word-break:break-all;line-height:1.45}
.gmeta{font-size:12px;color:var(--mut)} .gmeta a{color:var(--blue);text-decoration:none}
.gmeta a:hover{text-decoration:underline}
.played{font-size:12.5px;color:var(--mut)} .played b{color:var(--tx)}
.acts{display:flex;flex-direction:column;gap:7px;margin-top:2px}
.act{background:var(--panel2);border:1px solid var(--bd2);color:var(--tx);
border-radius:8px;padding:8px;font-size:13px;text-align:center;text-decoration:none;
cursor:pointer;display:block}
.act:hover{background:#23262d;border-color:#4a505c}
.act.ninja{color:#cfe4ff}
.sol{display:none;font-size:12.5px;background:var(--panel2);border:1px solid var(--bd);
border-radius:7px;padding:9px;margin-top:2px}
.sol.open{display:block}
.sol .best{font-size:15px;font-weight:700;color:var(--teal);margin-bottom:5px}
table.alts{border-collapse:collapse;width:100%;font-size:11.5px;margin-top:5px}
table.alts th,table.alts td{border:1px solid var(--bd);padding:2px 6px;text-align:right}
table.alts th{background:var(--panel);color:var(--mut)}
table.alts td:first-child,table.alts th:first-child{text-align:left}
.yes{color:var(--green);font-weight:700}.no{color:var(--red);font-weight:700}
.note{color:var(--mut2);font-size:11.5px;margin-top:4px}
.empty{color:var(--mut);font-size:14px;padding:40px;text-align:center}
"""

def fmt_cp(v):
    if v is None: return "&ndash;"
    return f"+{v:.0f} cp" if v > 0 else f"{v:.0f} cp"

def fmt_pct(pm):
    return f"{pm/10:.0f}%" if pm is not None else "&ndash;"

def fdate(ts):
    try:
        if ts and ts > 10**12: ts //= 1000
        return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d") if ts else "?"
    except Exception:
        return "?"

def status_tag(v):
    if v == 1: return '<span class="tag st-1">&#10003; verified</span>'
    if v == 0: return '<span class="tag st-0">&#10007; failed</span>'
    return '<span class="tag st-p">pending</span>'

def esc(s): return html.escape(str(s)) if s is not None else ""

def build_html(db_path, out_path):
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    puzzles = list(con.execute(
        "SELECT * FROM puzzles ORDER BY game_id DESC, ply_key ASC"))
    refs = {}
    for r in con.execute("SELECT * FROM refutations"):
        refs.setdefault((r["source"], r["game_id"], r["ply_key"]), []).append(r)
    meta_row = con.execute("SELECT value FROM verify_meta WHERE key='last_run'").fetchone()
    meta = json.loads(meta_row[0]) if meta_row else {}

    ks = puzzles[0].keys() if puzzles else []
    has_road, has_found, has_dup = "road_tag" in ks, "found_in_game" in ks, "dup_of" in ks
    dupn = {}
    if has_dup:
        for p in puzzles:
            if p["dup_of"] is not None:
                k = (p["source"], p["game_id"], p["dup_of"])
                dupn[k] = dupn.get(k, 0) + 1
    vis = [p for p in puzzles
           if not (has_dup and p["dup_of"] is not None)]
    n = len(vis)
    n_ver = sum(1 for p in vis if p["verified"] == 1)
    n_fail = sum(1 for p in vis if p["verified"] == 0)
    n_pend = sum(1 for p in vis if p["verified"] is None)
    n_rec = sum(1 for p in vis if p["recovered"])
    n_dup = len(puzzles) - len(vis)
    cat_ct, band_ct = {}, {}
    bands, roads = {}, {}
    n_road = n_found = 0
    for p in vis:
        cat_ct[p["category"]] = cat_ct.get(p["category"], 0) + 1
        b = band_of(p); bands[p["id"]] = b
        if b: band_ct[b] = band_ct.get(b, 0) + 1
        rt = (p["road_tag"] or "") if has_road else ""
        roads[p["id"]] = "1" if rt.startswith("road-defense") else ""
        if roads[p["id"]]: n_road += 1
        if has_found and p["found_in_game"]: n_found += 1

    # band display order
    BAND_ORDER = ["very-disadvantaged", "somewhat-disadvantaged", "even",
                  "somewhat-advantaged", "very-advantaged"]  # topaz_judge names
    def band_key(b): return BAND_ORDER.index(b) if b in BAND_ORDER else 99

    single_cat = len(cat_ct) <= 1
    cards = []
    for i, p in enumerate(vis, 1):
        key = (p["source"], p["game_id"], p["ply_key"])
        b = bands[p["id"]]
        tomove = "Black to move" if p["to_move"] == "b" else "White to move"
        rec = '<span class="tag rec">recovered</span>' if p["recovered"] else ""
        swing = f'{p["topaz_gap"]}u' if p["topaz_gap"] is not None else "&ndash;"
        if p["tz_gap"] is not None:
            swing += f' &middot; TakZero {fmt_pct(p["tz_gap"])}'
        players = f'{esc(p["player_white"])} vs {esc(p["player_black"])}'
        is_bot = 1 if any("bot" in (x or "").lower()
                          for x in (p["player_white"], p["player_black"])) else 0
        gid = p["game_id"]
        game_link = f'https://www.playtak.com/games/{gid}'
        ninja = ptn_ninja_url(p["tps"])
        # solution panel
        alt_rows = ""
        for r in sorted(refs.get(key, []), key=lambda r: r["alt_move"]):
            if r["alt_move"].startswith("[ref]"): continue
            tick = lambda x: '<span class="yes">&#10003;</span>' if x else '<span class="no">&#10007;</span>'
            mtz = f'{r["margin_tz"]:.0f}' if r["margin_tz"] is not None else "&ndash;"
            mtp = f'{r["margin_tp"]:.0f}' if r["margin_tp"] is not None else "&ndash;"
            alt_rows += (f'<tr><td>{esc(r["alt_move"])}</td><td>{mtz}</td><td>{mtp}</td>'
                         f'<td>{tick(r["refuted_tz"])}{tick(r["refuted_tp"])}</td></tr>')
        alt_tbl = (f'<table class="alts"><tr><th>alternative</th><th>&Delta;TZ</th>'
                   f'<th>&Delta;TP</th><th>ref?</th></tr>{alt_rows}</table>') if alt_rows else ""
        note = f'<div class="note">{esc(p["verify_note"])}</div>' if p["verify_note"] else ""
        sol = (f'<div class="sol" id="sol{p["id"]}">'
               f'<div class="best">{esc(p["best_move"])}</div>'
               f'{status_tag(p["verified"])}{alt_tbl}{note}</div>')

        cat_badge = "" if single_cat else (
            f'<span class="tag cat-{esc(p["category"])}">'
            f'{esc(p["category"].replace("-", " "))}</span>')
        band_tag = f'<span class="tag band">{esc(b)}</span>' if b else ""
        road_tag_html = (f'<span class="tag roaddef">{esc(p["road_tag"])}</span>'
                         if roads[p["id"]] else "")
        found_html = ('<span class="tag found">found in game</span>'
                      if has_found and p["found_in_game"] else "")
        nsim = dupn.get((p["source"], p["game_id"], p["ply_key"]), 0)
        sim_html = (f' &middot; <span title="near-duplicates collapsed">+{nsim} similar</span>'
                    if nsim else "")
        cards.append(f'''
<div class="card" data-cat="{esc(p["category"])}" data-band="{esc(b or '')}" data-road="{roads[p["id"]]}" data-found="{1 if has_found and p["found_in_game"] else 0}"
     data-status="{'v' if p["verified"]==1 else 'f' if p["verified"]==0 else 'p'}"
     data-rec="{p["recovered"]}" data-bot="{is_bot}"
     data-players="{esc((p["player_white"] or '').lower())} {esc((p["player_black"] or '').lower())}">
  <div class="chdr"><span class="idx">#{i}</span>
    {cat_badge}{band_tag}{road_tag_html}{found_html}{rec}<span class="tomove">{tomove}</span></div>
  <div class="lines">
    <div class="ln find"><span class="k">If you find it</span><span class="v">{fmt_cp(p["topaz_cp"])}</span></div>
    <div class="ln miss"><span class="k">If you miss it</span><span class="v">{fmt_cp(p["topaz_second_cp"])}</span></div>
    <div class="ln swing"><span class="k">Swing</span><span class="v">{swing}</span></div>
  </div>
  <div class="tps">{esc(p["tps"])}</div>
  <div class="gmeta"><a href="{game_link}" target="_blank" rel="noopener">Game #{gid}</a>
    &middot; {players} &middot; {esc(p["game_result"])} &middot; move {p["move_number"]}{sim_html}</div>
  <div class="played">Played <b>{esc(p["played_move"])}</b> instead</div>
  <div class="acts">
    <a class="act ninja" href="{esc(ninja)}" target="_blank" rel="noopener">Open in PTN Ninja &#8599;</a>
    <span class="act" onclick="document.getElementById('sol{p["id"]}').classList.toggle('open')">Show solution</span>
  </div>
  {sol}
</div>''')

    # filter chips
    cat_chips = "".join(
        f'<span class="chip cat-{esc(c)}" data-f="cat" data-v="{esc(c)}">'
        f'{esc(c.replace("-"," "))} <span class="ct">({cat_ct[c]})</span></span>'
        for c in sorted(cat_ct))
    band_chips = "".join(
        f'<span class="chip" data-f="band" data-v="{esc(b)}">{esc(b)} '
        f'<span class="ct">({band_ct[b]})</span></span>'
        for b in sorted(band_ct, key=band_key))
    st_defs = [("v", "verified", n_ver), ("f", "failed", n_fail), ("p", "pending", n_pend)]
    st_chips = "".join(
        f'<span class="chip" data-f="status" data-v="{v}">{lbl} <span class="ct">({ct})</span></span>'
        for v, lbl, ct in st_defs if ct)
    rec_chip = (f'<span class="chip" data-f="rec" data-v="1">recovered '
                f'<span class="ct">({n_rec})</span></span>') if n_rec else ""

    cat_section = "" if len(cat_ct) <= 1 else (
        '<div class="seclabel">Engine agreement</div>'
        f'<div class="chiprow">{cat_chips}</div>')
    wm = ""
    if n_pend == n and n:
        wm = ("<div class='watermark'><b>DRY RUN</b> &mdash; candidate selection only; "
              "no play-and-evaluate verification performed yet. Cards show the pass-DB "
              "root evals; solutions fill in after a live run.</div>")
    when = esc(meta.get("when", "?"))

    js = """
const cards=[...document.querySelectorAll('.card')];
const active={cat:new Set(),band:new Set(),status:new Set(),rec:new Set()};
let roadMode=0,foundMode=0; // 0 shown, 1 hidden, 2 only
let search='';
function apply(){
  let shown=0;
  for(const c of cards){
    let ok=true;
    for(const dim of ['cat','band','status','rec']){
      if(active[dim].size && !active[dim].has(c.dataset[dim==='rec'?'rec':dim])) ok=false;
    }
    if(humansOnly && c.dataset.bot==='1') ok=false;
    if(roadMode===1 && c.dataset.road==='1') ok=false;
    if(roadMode===2 && c.dataset.road!=='1') ok=false;
    if(foundMode===1 && c.dataset.found==='1') ok=false;
    if(foundMode===2 && c.dataset.found!=='1') ok=false;
    if(search && !c.dataset.players.includes(search)) ok=false;
    c.style.display=ok?'':'none'; if(ok)shown++;
  }
  document.getElementById('shown').textContent=shown+' shown';
}
document.querySelectorAll('.chip[data-f]').forEach(ch=>{
  ch.onclick=()=>{const f=ch.dataset.f,v=ch.dataset.v;
    if(active[f].has(v)){active[f].delete(v);ch.classList.remove('on');}
    else{active[f].add(v);ch.classList.add('on');} apply();};
});
const MODES=['shown','hidden','only'];
const rb=document.getElementById('roadmode');
rb.onclick=()=>{roadMode=(roadMode+1)%3;
  rb.textContent='Road defenses: '+MODES[roadMode];
  rb.classList.toggle('on',roadMode>0);apply();};
const fb=document.getElementById('foundmode');
fb.onclick=()=>{foundMode=(foundMode+1)%3;
  fb.textContent='Found in game: '+MODES[foundMode];
  fb.classList.toggle('on',foundMode>0);apply();};
let humansOnly=false;
const hb=document.getElementById('humans');
hb.onclick=()=>{humansOnly=!humansOnly;
  hb.textContent='Humans only: '+(humansOnly?'on':'off');
  hb.classList.toggle('on',humansOnly);apply();};
document.getElementById('search').oninput=e=>{search=e.target.value.trim().toLowerCase();apply();};
document.getElementById('showall').onclick=()=>{
  for(const k in active)active[k].clear();
  document.querySelectorAll('.chip.on').forEach(c=>c.classList.remove('on'));
  humansOnly=false;hb.textContent='Humans only: off';hb.classList.remove('on');
  roadMode=0;rb.textContent='Road defenses: shown';rb.classList.remove('on');
  foundMode=0;fb.textContent='Found in game: shown';fb.classList.remove('on');
  document.getElementById('search').value='';search='';apply();};
document.getElementById('rand').onclick=()=>{
  const vis=cards.filter(c=>c.style.display!=='none');if(!vis.length)return;
  document.querySelectorAll('.card.hl').forEach(c=>c.classList.remove('hl'));
  const c=vis[Math.floor(Math.random()*vis.length)];
  c.classList.add('hl');c.scrollIntoView({behavior:'smooth',block:'center'});};
apply();
"""

    doc = f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tak only-move puzzles &mdash; verified</title><style>{CSS}</style></head><body>
<h1>Tak only-move puzzles</h1>
<div class="sub">verification report &middot; last run {when} &middot; pass DBs read-only</div>
{wm}
<div class="controls">
  <span class="btn" id="rand">&#127922; Random puzzle</span>
  <input class="search" id="search" placeholder="Search player&hellip;">
  <span class="btn" id="humans">Humans only: off</span>
  <span class="btn" id="roadmode">Road defenses: shown</span>
  <span class="btn" id="foundmode">Found in game: shown</span>
</div>
{cat_section}
<div class="seclabel">If you miss the move, you end up&hellip;</div>
<div class="chiprow">{band_chips or '<span class="shown">band unavailable (topaz_judge not imported)</span>'}</div>
<div class="seclabel">Verification</div>
<div class="chiprow">{st_chips}{rec_chip}
  <span class="btn" id="showall" style="margin-left:6px">Show all</span>
  <span class="shown" id="shown">{n} shown</span></div>
<div class="grid">{''.join(cards) or '<div class="empty">no candidates</div>'}</div>
<script>{js}</script>
</body></html>"""
    with open(out_path, "w") as f:
        f.write(doc)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="verified.db")
    ap.add_argument("--out", default="agreement_verified.html")
    a = ap.parse_args()
    build_html(a.db, a.out)
    src = "make_agree_html" if _ninja_fn else "fallback (TPS-header)"
    print(f"-> {a.out}  (PTN Ninja links: {src})")

if __name__ == "__main__":
    main()
