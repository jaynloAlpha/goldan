"""HTML 渲染：一页只回答两个问题——现在做什么、什么价位做什么。"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

CSS = r"""
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0b0f14;color:#e6edf3;font:14px/1.55 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;-webkit-font-smoothing:antialiased}
.wrap{max-width:880px;margin:0 auto;padding:24px 18px 56px}
.top{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:14px}
h1{font-size:17px;font-weight:650;letter-spacing:.4px}
.ts{color:#6b7280;font-size:12px}
.ts b{color:#c9d1d9;font-variant-numeric:tabular-nums}
.stale{display:none;background:#3a1d1d;border:1px solid #7f1d1d;color:#fca5a5;border-radius:10px;padding:9px 12px;font-size:12px;margin-bottom:12px}
.panel{background:#0f151d;border:1px solid #1a232e;border-radius:14px;padding:16px 18px;margin-bottom:12px}
.hero{background:#0f151d;border:1px solid #1a232e;border-radius:14px;padding:20px;margin-bottom:12px}
.hl{color:#8b949e;font-size:12px;letter-spacing:.6px}
.ha{font-size:38px;font-weight:750;line-height:1.15;margin:2px 0 4px}
.hp{color:#9aa4b2;font-size:13px}
.hpd{font-size:11.5px;color:#5b6673;margin-top:5px}
.hrow{display:flex;gap:28px;margin-top:16px;flex-wrap:wrap}
.hrow div{display:flex;flex-direction:column;gap:2px}
.hrow span{color:#6b7280;font-size:11px}
.hrow b{font-size:17px;font-variant-numeric:tabular-nums;font-weight:650}
.g{color:#16a34a}.r{color:#dc2626}
.phead{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:10px}
.ptitle{font-size:13px;font-weight:600;color:#c9d1d9}
.pnote{font-size:11px;color:#5b6673}
table{width:100%;border-collapse:collapse}
.lad td{padding:9px 8px;border-top:1px solid #141c26;font-size:13px}
.lad tr:first-child td{border-top:0}
.lad .px{font-variant-numeric:tabular-nums;color:#c9d1d9;white-space:nowrap}
.lad .act{font-weight:600;white-space:nowrap}
.lad .pos{color:#8b949e;font-size:12px;white-space:nowrap}
.lad .sc{color:#5b6673;font-size:11px;text-align:right;white-space:nowrap}
.lad tr.cur{background:#16202b}
.lad tr.cur td:first-child{box-shadow:inset 3px 0 0 currentColor}
.anch{display:grid;grid-template-columns:104px 64px 1fr 52px;gap:10px;align-items:center;padding:11px 0;border-top:1px solid #141c26}
.arow{display:grid;grid-template-columns:104px 64px 1fr 52px;gap:10px;align-items:center;padding:11px 0;border-top:1px solid #141c26}
.arow:first-child{border-top:0}
.asrc{grid-column:1/-1;display:flex;gap:6px;flex-wrap:wrap;font-size:10.5px;color:#6b7280;margin-top:-2px}
.aspark{grid-column:1/-1;margin-top:2px;opacity:.85}
.chip{background:#131b24;border:1px solid #1c2530;border-radius:6px;padding:2px 6px;white-space:nowrap}
.chip i{font-style:normal;margin-left:4px}
.prog{height:2px;background:#161f29;border-radius:2px;margin:-6px 0 14px;overflow:hidden}
.prog i{display:block;height:100%;width:100%;transition:width .9s linear}
.cd{font-variant-numeric:tabular-nums;color:#9aa4b2}
.pxc{font-size:10.5px;color:#5b6673;font-weight:400;margin-top:2px}
.empty{color:#6b7280;text-align:center;padding:22px 0;font-size:12px}
.tt{position:fixed;display:none;z-index:99;background:#1b2531;border:1px solid #2a3644;color:#e6edf3;font-size:11.5px;padding:4px 8px;border-radius:6px;pointer-events:none;white-space:nowrap}
.fx{font-size:12px;color:#9aa4b2;line-height:2.05}
.fx code{color:#e6edf3;background:#131b24;padding:1px 5px;border-radius:4px;font-size:11.5px}
.ev{width:100%;border-collapse:collapse;font-size:11.5px;margin-top:6px}
.ev th{text-align:left;color:#6b7280;font-weight:500;padding:5px 6px;border-bottom:1px solid #1a232e}
.ev td{padding:5px 6px;border-bottom:1px solid #121a23;color:#c9d1d9}
.an{color:#c9d1d9;font-size:12.5px}
.av{font-size:15px;font-weight:650;font-variant-numeric:tabular-nums}
.ab{height:6px;border-radius:4px;background:linear-gradient(90deg,#16a34a33,#ca8a0433,#dc262633);position:relative}
.ab i{position:absolute;top:-3px;width:3px;height:12px;border-radius:2px;background:#e6edf3;transform:translateX(-50%)}
.aj{font-size:11.5px;text-align:right;font-weight:600}
.note{color:#5b6673;font-size:11px;line-height:1.9;padding-top:4px}
.note a{color:#58a6ff;text-decoration:none}
@media(max-width:640px){
  .ha{font-size:30px}.hrow{gap:18px}
  .anch{grid-template-columns:90px 56px 1fr 44px}
}
"""

JS = r"""
(function(){
  var period=__PERIOD__, updated=__UPDATED__;
  var cd=document.getElementById('cd'), st=document.getElementById('stale');
  var pb=document.getElementById('pb');
  var isFile = location.protocol === 'file:';
  var busy=false, lastCheck=0;
  function stale(msg){ if(st){ st.style.display='block'; st.textContent=msg; } }
  function tick(){
    if(isFile){ if(cd) cd.textContent='—';
      stale('本地文件模式：数据不会自动刷新。实时看板请运行 python app.py --serve --watch 30'); return; }
    var elapsed=(Date.now()-updated)/1000;
    if(elapsed > period*3){ if(cd) cd.textContent='—';
      stale('数据已 '+Math.floor(elapsed/60)+' 分钟未更新 · 检查监控进程'); return; }
    var left=period-elapsed;
    if(left>0){ if(cd) cd.textContent=Math.ceil(left);
      if(pb) pb.style.width=(left/period*100)+'%'; return; }
    if(cd) cd.textContent='更新中';
    if(pb) pb.style.width='0%';
    if(!busy && Date.now()-lastCheck > 1500){ lastCheck=Date.now(); check(); }
  }
  function check(){
    busy=true;
    fetch('latest.json?_='+Date.now(), {cache:'no-store'})
      .then(function(r){ return r.json(); })
      .then(function(j){
        var last=Number(sessionStorage.getItem('gm_reload')||0);
        if(j && j.updated_epoch && j.updated_epoch > updated+500 && Date.now()-last > 10000){
          sessionStorage.setItem('gm_reload', Date.now());
          location.reload();
        }
      })
      .catch(function(){})
      .finally(function(){ busy=false; });
  }
  window.addEventListener('load', function(){
    setTimeout(function(){ tick(); setInterval(tick,1000); }, 900);
  });
  document.querySelectorAll('.cd').forEach(function(el){
    var p=Number(el.dataset.period||30), u=Number(el.dataset.updated||0);
    function f(){
      var left=p-(Date.now()-u)/1000;
      el.textContent = left>90 ? Math.ceil(left/60)+'m' : (left>0 ? Math.ceil(left)+'s' : '刷新中');
    }
    f(); setInterval(f,1000);
  });
  var tip=document.getElementById('tt');
  document.querySelectorAll('svg[data-values]').forEach(function(svg){
    var vals=JSON.parse(svg.dataset.values||'[]'), ds=JSON.parse(svg.dataset.dates||'[]');
    var dg=Number(svg.dataset.digits||2);
    function show(e){
      if(!vals.length||!tip) return;
      var r=svg.getBoundingClientRect();
      var f=(e.clientX-r.left)/r.width;
      var i=Math.max(0,Math.min(vals.length-1,Math.round(f*(vals.length-1))));
      if(vals[i]==null) return;
      var txt=vals[i].toLocaleString('en-US',{minimumFractionDigits:dg,maximumFractionDigits:dg});
      tip.textContent=(ds[i]?ds[i]+' · ':'')+txt;
      tip.style.left=(e.clientX+12)+'px'; tip.style.top=(e.clientY-30)+'px';
      tip.style.display='block';
    }
    svg.addEventListener('mousemove', show);
    svg.addEventListener('mouseleave', function(){ if(tip) tip.style.display='none'; });
    svg.addEventListener('touchmove', function(e){ if(e.touches[0]) show(e.touches[0]); }, {passive:true});
  });
})();
"""


def _chart(r):
    s = r["series"]
    dates, price = s["dates"], s["price"]
    if len(price) < 20:
        return ""
    W, H, L, R, T, B = 880, 300, 52, 74, 12, 26
    add, trim = r.get("add_price"), r.get("trim_price")
    lo, hi = min(price), max(price)
    if add:
        lo = min(lo, add)
    if trim:
        hi = max(hi, trim)
    span = (hi - lo) or 1
    lo -= span * 0.08
    hi += span * 0.08
    n = len(price)

    def X(i):
        return L + (W - L - R) * i / max(1, n - 1)

    def Y(v):
        return T + (H - T - B) * (1 - (v - lo) / (hi - lo))

    bands = []
    if add and trim:
        bands.append((f'<rect x="{L}" y="{Y(hi):.1f}" width="{W-L-R}" '
                      f'height="{max(0, Y(trim)-Y(hi)):.1f}" fill="#dc2626" opacity="0.10"/>'))
        bands.append((f'<rect x="{L}" y="{Y(trim):.1f}" width="{W-L-R}" '
                      f'height="{max(0, Y(add)-Y(trim)):.1f}" fill="#6b7280" opacity="0.08"/>'))
        bands.append((f'<rect x="{L}" y="{Y(add):.1f}" width="{W-L-R}" '
                      f'height="{max(0, Y(lo)-Y(add)):.1f}" fill="#16a34a" opacity="0.12"/>'))
        bands.append(f'<text x="{W-R+8}" y="{Y(trim)+16:.1f}" fill="#dc2626" font-size="11">减仓区</text>')
        bands.append(f'<text x="{W-R+8}" y="{Y(add)-8:.1f}" fill="#16a34a" font-size="11">买入区</text>')

    grid = []
    for k in range(4):
        v = lo + (hi - lo) * k / 3
        y = Y(v)
        grid.append(f'<line x1="{L}" y1="{y:.1f}" x2="{W-R}" y2="{y:.1f}" stroke="#161f29"/>')
        grid.append(f'<text x="{L-8}" y="{y+4:.1f}" text-anchor="end" fill="#4b5563" font-size="10">{v:,.0f}</text>')

    line = " ".join(f"{'M' if i == 0 else 'L'} {X(i):.1f} {Y(v):.1f}" for i, v in enumerate(price))
    area = f"{line} L {X(n-1):.1f} {H-B} L {L} {H-B} Z"
    trig = []
    for val, color in ((add, "#16a34a"), (trim, "#dc2626")):
        if val:
            trig.append(f'<line x1="{L}" y1="{Y(val):.1f}" x2="{W-R}" y2="{Y(val):.1f}" '
                        f'stroke="{color}" stroke-width="1" stroke-dasharray="4 4" opacity="0.7"/>')
    ticks = "".join(
        f'<text x="{X(i):.1f}" y="{H-6}" text-anchor="middle" fill="#4b5563" font-size="10">{dates[i]}</text>'
        for i in (0, n // 3, 2 * n // 3, n - 1))
    cx, cy = X(n - 1), Y(price[-1])
    dv = json.dumps([round(float(v), 1) for v in price])
    dd = json.dumps(dates)
    return f'''<svg viewBox="0 0 {W} {H}" width="100%" preserveAspectRatio="xMidYMid meet" class="chart" data-values='{dv}' data-dates='{dd}' data-digits="0">
<defs><linearGradient id="ga" x1="0" y1="0" x2="0" y2="1">
<stop offset="0%" stop-color="{r['color']}" stop-opacity="0.22"/><stop offset="100%" stop-color="{r['color']}" stop-opacity="0"/>
</linearGradient></defs>
{''.join(grid)}{''.join(bands)}
<path d="{area}" fill="url(#ga)"/>
<path d="{line}" fill="none" stroke="{r['color']}" stroke-width="2" stroke-linejoin="round"/>
{''.join(trig)}
<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="{r['color']}" stroke="#0b0f14" stroke-width="2"/>
<text x="{cx-7:.1f}" y="{cy-11:.1f}" text-anchor="end" fill="#e6edf3" font-size="11" font-weight="700">{price[-1]:,.0f}</text>
{ticks}
</svg>'''


def _ladder(r):
    price = r["spot"]["price"]
    cny = r.get("cny") or {}
    conv = (cny.get("price") or 0) / 31.1034768
    rows = []
    for z in r.get("ladder", []):
        lo, hi = z["lo"], z["hi"]
        if lo is None:
            px = f"≤ {hi:,.0f}"
            cn = f"≤ {hi*conv:,.0f}" if conv else ""
        elif hi is None:
            px = f"≥ {lo:,.0f}"
            cn = f"≥ {lo*conv:,.0f}" if conv else ""
        else:
            px = f"{lo:,.0f} – {hi:,.0f}"
            cn = f"{lo*conv:,.0f} – {hi*conv:,.0f}" if conv else ""
        cur = ((lo is None or price >= lo) and (hi is None or price < hi))
        cn_html = f'<div class="pxc">{cn} 元/克</div>' if cn else ""
        rows.append(
            f'<tr class="{"cur" if cur else ""}" style="color:{z["color"]}">'
            f'<td class="px">{px}{cn_html}</td><td class="act" style="color:{z["color"]}">{z["action"]}</td>'
            f'<td class="pos">{z["pos"]}</td><td class="sc">{z["score"]}</td></tr>')
    return ('<table class="lad"><tbody>' + "".join(rows) + "</tbody></table>")


def _fresh(it, interval):
    a, freq = it.get("age"), it.get("freq", "")
    if a is None:
        return freq, "man"
    if freq == "实时":
        return f"{int(a)}s", ("ok" if a < max(180, interval * 3) else "warn")
    if freq == "日":
        t = f"{int(a/60)}m" if a < 3600 else (f"{a/3600:.1f}h" if a < 86400 else f"{a/86400:.1f}d")
        return t, ("ok" if a < 129600 else "warn")
    return freq, "ok"


def _spark(values, color, ref=None, cid="s", w=760, h=34, pad=2, dates=None, digits=2):
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    if ref is not None:
        lo, hi = min(lo, ref), max(hi, ref)
    span = (hi - lo) or 1.0
    lo -= span * 0.12
    hi += span * 0.12
    n = len(values)

    def X(i):
        return pad + (w - 2 * pad) * i / max(1, n - 1)

    def Y(v):
        return pad + (h - 2 * pad) * (1 - (v - lo) / (hi - lo))

    pts = [(X(i), Y(v)) for i, v in enumerate(values) if v is not None]
    line = " ".join(f"{'M' if k == 0 else 'L'} {x:.1f} {y:.1f}" for k, (x, y) in enumerate(pts))
    ref_svg = ""
    if ref is not None:
        ry = Y(ref)
        ref_svg = (f'<line x1="{pad}" y1="{ry:.1f}" x2="{w-pad}" y2="{ry:.1f}" '
                   f'stroke="#2a3644" stroke-width="1" stroke-dasharray="3 4"/>')
    dv = json.dumps([None if v is None else round(float(v), 4) for v in values])
    dd = json.dumps(dates) if dates else "[]"
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" preserveAspectRatio="none" '
            f'class="spark" data-values=\'{dv}\' data-dates=\'{dd}\' data-digits="{digits}">'
            f'{ref_svg}<path d="{line}" fill="none" stroke="{color}" stroke-width="1.6" '
            f'stroke-linejoin="round" stroke-linecap="round"/></svg>')


def _months_since(asof, today):
    if not asof:
        return None
    try:
        if "Q" in asof:
            y, q = asof.split("-Q")
            m = int(q) * 3
        else:
            parts = asof.split("-")
            y, m = parts[0], int(parts[1])
        d = date(int(y), m, 1)
        return max(0, (today.year - d.year) * 12 + (today.month - d.month))
    except Exception:  # noqa: BLE001
        return None


def _anchors(r):
    f = r["factors"]
    A = r["anchors"]
    S = {x["name"]: x for x in r.get("sources", [])}
    ser = r["series"]

    def chips(name, extra=""):
        x = S.get(name) or {}
        out = []
        for it in x.get("items", []):
            t, c = _fresh(it, r["interval"])
            out.append(f'<span class="chip">{it["src"]} <i class="{c}">{t}</i></span>')
        if extra:
            out.append(f'<span class="chip">{extra}</span>')
        return "".join(out)

    now = date.fromisoformat(r["ts"][:10])

    cd_price = (f'<span class="chip">下次刷新 <b class="cd" data-period="{r["interval"]}" '
                f'data-updated="{r["updated_epoch"]}">—</b></span>')
    rate_ts = r["updated_epoch"] - int(r.get("ages", {}).get("tnx", 0) * 1000)
    cd_rate = f'<span class="chip">下次抓取 <b class="cd" data-period="600" data-updated="{rate_ts}">—</b></span>'

    def pchip(label, asof, limit):
        m = _months_since(asof, now)
        if m is None:
            return f'<span class="chip">{label}</span>'
        cls = "warn" if m > limit else "ok"
        return f'<span class="chip">{label} <i class="{cls}">{m} 个月前</i></span>'

    specs = [
        ("实际价格锚", f["real_anchor"]["ratio"], "×", 0.5, 1.3, f["real_anchor"]["score"],
         f"历史分位 {f['real_anchor']['pct']:.0f}% · 1980 泡沫顶折算 {A['cpi_adjusted_1980_peak']:,}",
         cd_price
         + chips("现货金价")
         + pchip(f"CPI {A.get('cpi_asof', '')}", A.get("cpi_asof"), 18),
         ser["anchor"], 50.0),
        ("成本锚", f["cost"]["ratio"], "×", 1.1, 2.6, f["cost"]["score"],
         f"历史分位 {f['cost']['pct']:.0f}% · 矿山全维持成本 {A['aisc_usd']:,}",
         cd_price
         + chips("现货金价")
         + pchip(f"AISC {A['aisc_asof']}", A["aisc_asof"], 5),
         ser["cost"], 50.0),
        ("利率动量", f["rate"]["z"], "z", -2.0, 2.0, f["rate"]["score"],
         f"公允价 {f['rate']['fair']:,.0f}（实际利率 {r['real_yield']:.2f}%）",
         cd_rate
         + chips("10Y 名义利率")
         + f'<span class="chip">盈亏平衡 {A["breakeven_10y"]:.2f}% <i class="man">假设</i></span>',
         [v for _, v in ser["rate"]], 0.0),
    ]
    out = []
    for name, val, unit, lo, hi, score, desc, src_html, series, ref in specs:
        pct = max(0.0, min(100.0, (val - lo) / (hi - lo) * 100))
        verdict = "便宜" if score >= 60 else ("中性" if score >= 40 else "偏贵")
        vc = "#16a34a" if score >= 60 else ("#ca8a04" if score >= 40 else "#dc2626")
        shown = f"{val:+.2f}" if unit == "z" else f"{val:.2f}"
        dates_for = [d for d, _ in ser["rate"]] if name == "利率动量" else ser.get("anchor_dates", ser["dates"])
        out.append(f'''<div class="arow">
  <div class="an">{name}</div><div class="av">{shown}</div>
  <div><div class="ab"><i style="left:{pct:.0f}%"></i></div>
    <div style="font-size:10.5px;color:#5b6673;margin-top:5px">{desc}</div></div>
  <div class="aj" style="color:{vc}">{verdict}</div>
  <div class="asrc">{src_html}</div>
  <div class="aspark">{_spark(series, vc, ref=ref, cid=name[:2], dates=dates_for)}</div>
</div>''')
    return "".join(out)


def _cn_chart(r):
    s = r["series"]
    vals, ds = s.get("cn") or [], s.get("cn_dates") or []
    if len(vals) < 20:
        return '<div class="empty">国内数据暂不可用</div>'
    W, H, L, R, T, B = 880, 190, 46, 16, 10, 22
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    lo -= span * 0.12
    hi += span * 0.12
    n = len(vals)

    def X(i):
        return L + (W - L - R) * i / max(1, n - 1)

    def Y(v):
        return T + (H - T - B) * (1 - (v - lo) / (hi - lo))

    line = " ".join(f"{'M' if i == 0 else 'L'} {X(i):.1f} {Y(v):.1f}" for i, v in enumerate(vals))
    area = f"{line} L {X(n-1):.1f} {H-B} L {L} {H-B} Z"
    grid = []
    for k in range(3):
        v = lo + (hi - lo) * k / 2
        y = Y(v)
        grid.append(f'<line x1="{L}" y1="{y:.1f}" x2="{W-R}" y2="{y:.1f}" stroke="#161f29"/>')
        grid.append(f'<text x="{L-8}" y="{y+4:.1f}" text-anchor="end" fill="#4b5563" font-size="10">{v:,.0f}</text>')
    ticks = "".join(
        f'<text x="{X(i):.1f}" y="{H-5}" text-anchor="middle" fill="#4b5563" font-size="10">{ds[i][5:] if len(ds[i])>5 else ds[i]}</text>'
        for i in (0, n // 2, n - 1))
    cx, cy = X(n - 1), Y(vals[-1])
    dv = json.dumps([round(float(v), 1) for v in vals])
    dd = json.dumps([d[5:] if len(d) > 5 else d for d in ds])
    return f'''<svg viewBox="0 0 {W} {H}" width="100%" preserveAspectRatio="xMidYMid meet"
 class="chart" data-values='{dv}' data-dates='{dd}' data-digits="1">
<defs><linearGradient id="gc" x1="0" y1="0" x2="0" y2="1">
<stop offset="0%" stop-color="#f59e0b" stop-opacity="0.24"/><stop offset="100%" stop-color="#f59e0b" stop-opacity="0"/>
</linearGradient></defs>
{''.join(grid)}
<path d="{area}" fill="url(#gc)"/>
<path d="{line}" fill="none" stroke="#f59e0b" stroke-width="2" stroke-linejoin="round"/>
<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="#f59e0b" stroke="#0b0f14" stroke-width="2"/>
<text x="{cx-7:.1f}" y="{cy-11:.1f}" text-anchor="end" fill="#e6edf3" font-size="11" font-weight="700">{vals[-1]:,.1f}</text>
{ticks}
</svg>'''


def _formula(cfg):
    A = cfg["anchors"]

    def bd(name):
        return ", ".join(f"{x:.2f}→{y:.0f}" for x, y in cfg["bands"][name])

    return f'''<div class="fx">
<div><code>V = 0.45·A + 0.30·B + 0.25·C + adj</code></div>
<div><code>A</code> 实际价格锚 = 插值( P / {A['cpi_adjusted_1980_peak']:,} ; {bd('real_anchor')} )</div>
<div><code>B</code> 成本锚 = 插值( P / {A['aisc_usd']:,} ; {bd('cost')} )</div>
<div><code>C</code> 利率模型 = 50 − 25z ; z = 残差 / σ ; 残差 = lnP − (a + b·实际利率)，3 年周度回归，b 不为负时回退 k=0.12</div>
<div><code>adj</code> 央行购金：≥80 吨/月 +3，≤40 −3</div>
<div>档位价：对 V = 75/65/55/45/35/25 二分反解 P，得到上方操作阶梯</div>
<div style="color:#5b6673">实际利率 = 10Y 名义 − 盈亏平衡 {A['breakeven_10y']:.2f}%（假设值）</div>
</div>'''


def _evidence():
    p = Path(__file__).with_name("backtest.json")
    if not p.exists():
        return '<div class="fx">尚未生成回测结果，运行 <code>python backtest.py</code></div>'
    d = json.loads(p.read_text(encoding="utf-8"))
    ic, qs, fit, cal = d["ic"], d["quintiles"], d["fit"], d["calib"]
    rows = "".join(
        f"<tr><td>{name}</td>" +
        "".join(f"<td>{ic[key][str(h)]:+.3f}</td>" for h in (63, 126, 252)) + "</tr>"
        for key, name in [("V", "综合分"), ("A", "价格锚"), ("B", "成本锚"), ("C", "利率动量")])
    qrows = "".join(f"<tr><td>Q{q['q']}</td><td>{q['n']}</td><td>{q['v']}</td>"
                    f"<td>{q['fwd']:+.1f}%</td></tr>" for q in qs)
    return f'''<div class="fx">
<div style="color:#8b949e">样本 {d['range'][0]} ~ {d['range'][1]} · {d['n']} 个交易日 · 分位按滚动 10 年计算（无前视）</div>
<table class="ev"><thead><tr><th>指标</th><th>3 月 IC</th><th>6 月 IC</th><th>12 月 IC</th></tr></thead>
<tbody>{rows}</tbody></table>
<div style="margin-top:14px;color:#8b949e">按综合分五分组，未来 12 个月平均收益</div>
<table class="ev"><thead><tr><th>组</th><th>样本</th><th>V 均值</th><th>12 月收益</th></tr></thead>
<tbody>{qrows}</tbody></table>
<div style="margin-top:14px">
拟合：ln(金价) = {fit['a']:.3f} + ({fit['b']:.3f}) × 实际利率 · R² = {fit['r2']:.3f} · {fit['window']} · n={fit['n']}<br>
阈值：V 分位 P10 {cal['p10']} / P50 {cal['p50']} / P90 {cal['p90']} · V≥60 占 {cal['share_ge60']}%<br>
当前：V {d['now']['V']}（价格分位 {d['now']['A']} · 成本分位 {d['now']['B']} · 利率动量 {d['now']['C']}）
</div>
<div style="margin-top:12px;color:#5b6673;font-size:11px">
结论：综合分与未来收益正相关（12 月 IC {ic['V']['252']:+.2f}），但拆分看，贡献主要来自利率动量（{ic['C']['252']:+.2f}），
价格锚单独是 {ic['A']['252']:+.2f}。也就是说这个分数更像“动量+估值”的混合体，不是纯价值锚。
</div>
</div>'''


def render_html(r, cfg):
    price = r["spot"]["price"]
    ladder = r.get("ladder", [])
    cur = next((z for z in ladder
                if (z["lo"] is None or price >= z["lo"]) and (z["hi"] is None or price < z["hi"])), None)
    action = cur["action"] if cur else r["action"]
    pos = cur["pos"] if cur else ""
    color = cur["color"] if cur else r["color"]

    add, trim = r.get("add_price"), r.get("trim_price")
    add_gap, trim_gap = r.get("add_gap"), r.get("trim_gap")

    why = {"重仓买入": "价格已进入历史最低分位，安全边际足够",
           "买入": "价格偏低，可以建仓",
           "加仓": "价格回到便宜区，适合加仓",
           "持有": "不上不下，拿着等，不加不减",
           "减仓": "价格偏贵，先落袋一部分",
           "卖出": "明显偏贵，继续降仓位",
           "清仓": "极端偏贵，只留观察仓"}.get(action, "")

    add_txt = f"{add:,.0f}（{add_gap:+.1f}%）" if add else "—"
    trim_txt = f"{trim:,.0f}（{trim_gap:+.1f}%）" if trim else "—"
    js = JS.replace("__PERIOD__", str(r["interval"])).replace("__UPDATED__", str(r["updated_epoch"]))
    r["anchors"] = cfg["anchors"]

    srcs = r.get("sources", [])
    bits = []
    for s in srcs:
        if not s["items"]:
            continue
        t, _ = _fresh(s["items"][0], r["interval"])
        bits.append(f'{s["name"]} {t}')
    src_txt = " · ".join(bits) if bits else "—"

    d = r.get("delta")
    delta_txt = ""
    if d:
        delta_txt = f'自 {d["since"]} 起：金价 {d["spot_pct"]:+.2f}%'
        if d.get("score") is not None:
            delta_txt += f' · 估值分 {d["score"]:+.1f}'

    cn_chips = ""
    if r["series"].get("cn"):
        bits_cn = ['<span class="chip">新浪 AU0 日线</span>']
        if r.get("shfe"):
            bits_cn.append(f'<span class="chip">实时 nf_AU0 {r["shfe"]["price"]:,.1f}</span>')
        if "shfe_premium" in r:
            bits_cn.append(f'<span class="chip">内外溢价 {r["shfe_premium"]:+.2f}%</span>')
        cn_chips = "".join(bits_cn)

    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Cache-Control" content="no-store">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>黄金买卖决策</title><style>{CSS}</style></head><body><div class="wrap">
<div class="top"><h1>黄金买卖决策</h1>
  <div class="ts">更新 {r['ts'][11:]} · <b id="cd">{r['interval']}</b>s 后刷新</div></div>
<div class="prog"><i id="pb" style="background:{color}"></i></div>
<div class="stale" id="stale"></div>

<div class="hero">
  <div class="hl">现在该做什么</div>
  <div class="ha" style="color:{color}">{action}</div>
  <div class="hp">{why} · 目标仓位 <b style="color:#c9d1d9">{pos}</b></div>
  <div class="hpd">{delta_txt}</div>
  <div class="hrow">
    <div><span>现价</span><b>{price:,.0f}</b></div>
    <div><span>区间下沿</span><b class="g">{add_txt}</b></div>
    <div><span>区间上沿</span><b class="r">{trim_txt}</b></div>
    <div><span>估值分</span><b>{r['score']:.0f}</b></div>
  </div>
</div>

<div class="panel">
  <div class="phead"><div class="ptitle">价格与决策区间</div><div class="pnote">近一年 · 美元/盎司</div></div>
  {_chart(r)}
</div>

<div class="panel">
  <div class="phead"><div class="ptitle">国内金价 · 沪金主连</div><div class="pnote">元/克 · 近一年</div></div>
  {_cn_chart(r)}
  <div class="asrc">{cn_chips}</div>
</div>

<div class="panel">
  <div class="phead"><div class="ptitle">操作阶梯</div><div class="pnote">绿色区间买入，红色区间卖出</div></div>
  {_ladder(r)}
</div>

<div class="panel">
  <div class="phead"><div class="ptitle">三个锚的读数</div><div class="pnote">节奏由最慢的一环决定</div></div>
  {_anchors(r)}
</div>

<details class="panel">
  <summary>历史依据 · 回测与拟合（点开）</summary>
  {_evidence()}
</details>

<details class="panel">
  <summary>锚定判定公式（点开）</summary>
  {_formula(cfg)}
</details>

<div class="note">
数据：{src_txt}<br>
估值分 = 0.40×价格分位 + 0.20×成本分位 + 0.40×利率动量，央行 ±3 分。
价格/成本分位按滚动 10 年计算，分位越高越便宜。仅供决策参考，非投资建议。
</div>
</div>
<div class="tt" id="tt"></div>
<script>{js}</script></body></html>'''
