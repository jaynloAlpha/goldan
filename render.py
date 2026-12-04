"""黄金估值、价格趋势与样本外检验的静态看板。"""
from __future__ import annotations

import json
from html import escape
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
.pnote{font-size:11px;color:#8a96a5}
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
.note{color:#8a96a5;font-size:11px;line-height:1.9;padding-top:4px}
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
        return '<div class="empty">GC=F 日线不足</div>'
    W, H, L, R, T, B = 880, 300, 52, 74, 12, 26
    basis = r["valuation_quote"]["spot_basis"]
    add = r["add_price"] / basis if r.get("add_price") is not None else None
    trim = r["trim_price"] / basis if r.get("trim_price") is not None else None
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
        bands.append(f'<text x="{W-R+8}" y="{Y(trim)+16:.1f}" fill="#dc2626" font-size="11">区间上沿</text>')
        bands.append(f'<text x="{W-R+8}" y="{Y(add)-8:.1f}" fill="#16a34a" font-size="11">区间下沿</text>')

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
    if not r.get("ladder"):
        return '<div class="empty">需要连续 120 个已知 CPI 和金价的月末观测。</div>'
    rows = []
    for z in r["ladder"]:
        lo, hi = z["lo"], z["hi"]
        if lo is None:
            px = f"&lt; {hi:,.2f}"
            cn = f"&lt; {hi*conv:,.2f}" if conv else ""
        elif hi is None:
            px = f"≥ {lo:,.2f}"
            cn = f"≥ {lo*conv:,.2f}" if conv else ""
        else:
            px = f"[{lo:,.2f}, {hi:,.2f})"
            cn = f"[{lo*conv:,.2f}, {hi*conv:,.2f})" if conv else ""
        cur = ((lo is None or price >= lo) and (hi is None or price < hi))
        cn_html = f'<div class="pxc">{cn} 元/克</div>' if cn else ""
        rows.append(
            f'<tr class="{"cur" if cur else ""}" style="color:{z["color"]}">'
            f'<td class="px">{px}{cn_html}</td><td class="act" style="color:{z["color"]}">{z["action"]}</td>'
            f'<td class="sc">{escape(z["score"])}</td></tr>')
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

    line = " ".join(f"{'M' if i == 0 or values[i - 1] is None else 'L'} {X(i):.1f} {Y(v):.1f}"
                    for i, v in enumerate(values) if v is not None)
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


def fmt(value, spec=".2f", suffix=""):
    return f"{value:{spec}}{suffix}" if value is not None else "—"


def _references(r):
    f = r["factors"]
    structural = f.get("official_intensity") or {}
    gld = f.get("gld_flow") or {}
    publication = structural.get("available_date")
    cost, cb = f["cost"], f["cb"]
    specs = [
        ("10 年 TIPS 实际收益率", fmt(r.get("real_yield"), ".2f", "%"),
         f"{r.get('real_yield_source', '')} · 观测日 {r.get('real_yield_asof') or '缺失'}"),
        ("央行净购金 / 矿产金", fmt(structural.get("pct"), ".1f", "%"),
         f"{structural.get('period', '')} · 已发布 {publication} · "
         f"{fmt(structural.get('cb_tonnes'), ',.1f')} / {fmt(structural.get('mine_tonnes'), ',.1f')} 吨"
         if publication else "暂无已发布且在有效期内的全年或连续四季记录"),
        ("GLD 季度净申赎", fmt(gld.get("pct"), "+.2f", "%"),
         f"季度末 {gld['period']} · SEC 申报日 {gld['filed']}" if gld else "暂无有效的连续两季申报"),
        ("金价 / 矿山维持成本", fmt(cost.get("ratio"), ".2f", " 倍"),
         f"AISC {fmt(cost.get('aisc'), ',.0f')} 美元/盎司 · {cost.get('asof') or '缺失'}"),
        ("央行月度报告净购金", fmt(cb.get("tonnes"), ",.1f", " 吨"),
         f"报告所属月 {cb.get('asof') or '缺失'}"),
    ]
    rows = [f"<tr><td>{escape(name)}</td><td><b>{escape(value)}</b></td><td>{escape(source)}</td></tr>"
            for name, value, source in specs]
    return '<table class="ev"><tbody>' + "".join(rows) + "</tbody></table>"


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

def _evidence_table(title, items, names, contrasts=()):
    parts = [f"<h3>{title}</h3>"]
    for horizon, item in items.items():
        if not item.get("n"):
            parts.append(f'<p class="note">{horizon} 个月持有期 · 共同样本或训练数据不足。</p>')
            continue
        parts.append(f'<p class="note">{horizon} 个月持有期 · {item["start"]} 至 {item["end"]} · '
                     f'{item["n"]} 个预测月 · {item["nonoverlapping_windows"]} 个互不重叠持有期</p>')
        parts.append('<div class="tablewrap"><table class="ev"><thead><tr><th>模型</th>'
                     '<th>RMSE</th><th>MAE</th><th>ΔRMSE</th><th>秩相关 IC</th></tr></thead><tbody>')
        for key, label in names:
            stats = item["models"][key]
            parts.append(f'<tr><td>{label}</td><td>{fmt(stats["rmse_pp"])}</td><td>{fmt(stats["mae_pp"])}</td>'
                         f'<td>{fmt(stats["delta_rmse_pp"], "+.2f")}</td><td>{fmt(stats["ic"], ".3f")}</td></tr>')
        parts.append('</tbody></table></div>')
        for key, label in contrasts:
            pair = item.get("contrasts", {}).get(key)
            if pair is None:
                continue
            ci = pair["delta_rmse_95pct_pp"]
            uncertainty = (f'95% 区间 [{ci[0]:+.2f}, {ci[1]:+.2f}]'
                           if ci else "样本不足以估计区块区间")
            parts.append(f'<p class="note">{label}，RMSE 变化 '
                         f'{pair["delta_rmse_pp"]:+.2f} 个百分点 · {uncertainty}</p>')
    return "".join(parts)


def _evidence():
    path = Path(__file__).with_name("backtest.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if data.get("schema_version") != 3:
        return '<div class="empty">尚无本版样本外结果，可运行 python backtest.py 生成。</div>'
    parts = ['<p class="fx">同一张表内的模型共用训练月份和预测月份。误差单位为百分点，ΔRMSE 为相对表内基线的变化。</p>']
    baseline = ("baseline", "估值＋动量基线")
    tips = ("tips", "基线＋TIPS")
    mean = ("mean", "训练期平均超额收益")
    if data.get("gld_flow"):
        parts.append(_evidence_table("GLD 季度净申赎", data["gld_flow"],
                                     [mean, baseline, tips, ("gld", "基线＋GLD 净申赎"),
                                      ("tips_gld", "基线＋TIPS＋GLD 净申赎")],
                                     [("gld_given_tips", "已有 TIPS 时再加 GLD 净申赎")]))
    if data.get("official_tips_interaction"):
        parts.append(_evidence_table("央行购金与 TIPS 的交互", data["official_tips_interaction"],
                                     [mean, baseline, tips, ("both", "基线＋TIPS＋央行购金"),
                                      ("tips_official_interaction", "再加 TIPS 与央行购金的乘积")],
                                     [("interaction_given_both", "加法模型再加交互项")]))
    dollar_names = [("mean", "训练期平均超额收益"), baseline, ("dollar", "基线＋广义美元"), ("tips", "基线＋TIPS"),
                    ("dollar_tips", "基线＋广义美元＋TIPS")]
    if data.get("dollar_tips"):
        parts.append(_evidence_table("广义美元与 TIPS · 现行指数", data["dollar_tips"], dollar_names,
                                     [("dollar_given_tips", "已有 TIPS 时加入美元")]))
    if data.get("dollar_tips_linked"):
        parts.append(_evidence_table("广义美元与 TIPS · 旧新口径衔接", data["dollar_tips_linked"], dollar_names,
                                     [("dollar_given_tips", "已有 TIPS 时加入美元")]))
    parts.append(_evidence_table("央行购金与 TIPS", data["horizons"], [
        baseline, ("tips", "基线＋TIPS"), ("official", "基线＋央行需求"), ("both", "基线＋央行需求＋TIPS")]))
    return "".join(parts)


def render_html(r, cfg):
    f = r["factors"]
    price = r["spot"]["price"]
    color = r["color"]
    quote = r["valuation_quote"]
    anchor = f["real_anchor"]
    basis = quote["spot_basis"]
    momentum = f["momentum"]["return_pct"]
    score = r["score"]
    score_text = fmt(score, ".1f", " / 100")
    source_rows = []
    for source in r.get("sources", []):
        info = " · ".join(f'{escape(str(it["src"]))} {escape(str(it.get("time") or ""))}'
                          for it in source["items"]) or "数据缺失"
        source_rows.append(f'<tr><td>{escape(source["name"])}</td><td>{info}</td></tr>')
    ser = r["series"]
    dates = ser["anchor_dates"]
    value_chart = _spark(ser["anchor"], "#e6bf72", ref=50, dates=dates)
    mom_chart = _spark(ser["momentum"], "#80aee0", ref=0, dates=dates, digits=1)
    js = JS.replace("__PERIOD__", str(r["interval"])).replace("__UPDATED__", str(r["updated_epoch"]))
    cn_note = ""
    if r.get("shfe_premium") is not None:
        cn_note = (f'<div class="note">沪金期货相对折算现货的价差 {r["shfe_premium"]:+.2f}%。'
                   '其中包含期现基差与报价时差。</div>')
    percentile = fmt(anchor.get("pct"), ".1f", "%")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Cache-Control" content="no-store">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>黄金估值监控</title><style>{CSS}
h3{{font-size:13px;margin-top:12px;color:#b4c0cd}}summary{{cursor:pointer;font-weight:600}}
.tablewrap{{overflow-x:auto}}.hrow b{{color:#e6edf3}}.ev td:first-child{{color:#aebbc8}}
</style></head><body><div class="wrap">
<header class="top"><h1>黄金估值监控</h1><div class="ts">{escape(r['ts'])} 北京时间 · <b id="cd">{r['interval']}</b>s</div></header>
<div class="prog"><i id="pb" style="background:{color}"></i></div><div class="stale" id="stale"></div>
<section class="hero"><div class="hl">实际金价 · 十年历史位置</div>
<div class="ha" style="color:{color}">{escape(r["zone"])}</div>
<div class="hrow"><div><span>估值分 · 高分较便宜</span><b>{score_text}</b></div>
<div><span>实际金价历史分位</span><b>{percentile}</b></div>
<div><span>12 个月金价动量</span><b>{fmt(momentum, "+.1f", "%")}</b></div>
<div><span>现货 · 美元/盎司</span><b>{price:,.2f}</b></div></div></section>
<section class="panel"><div class="phead"><h2 class="ptitle">COMEX 黄金连续期货</h2>
<div class="pnote">近一年 · 美元/盎司</div></div>{_chart(r)}
<div class="note">GC=F 估值报价 {fmt(quote["price"], ",.2f")} 美元/盎司 · {escape(quote["date"])}。虚线标示当前档位的期货价格边界。</div></section>
<section class="panel"><div class="phead"><h2 class="ptitle">现货等值区间</h2><div class="pnote">美元/盎司</div></div>
{_ladder(r)}<div class="note">按本次现货与期货报价比 {basis:.5f} 折算。人民币金额使用本次 USD/CNY，单位为元/克。</div></section>
<section class="panel"><div class="phead"><h2 class="ptitle">估值与趋势</h2><div class="pnote">按月观察</div></div>
<h3>实际金价估值分 · {score_text}</h3>{value_chart}
<div class="note">金价除以当时可得的季调 CPI。历史分位取此前 120 个月末，估值分 = 100 − 历史分位。当前可比月数 {anchor['window_n']}。</div>
<div class="note">CPI {fmt(anchor.get('cpi'), '.3f')} · {escape(anchor.get('cpi_asof') or '缺失')}</div>
<h3>12 个月金价动量 · {fmt(momentum, '+.1f', '%')}</h3>{mom_chart}
<div class="note">本次 GC=F 报价相对 12 个月前月末收盘的涨跌幅。</div></section>
<section class="panel"><div class="phead"><h2 class="ptitle">利率、需求与成本参考</h2></div>{_references(r)}</section>
<section class="panel"><div class="phead"><h2 class="ptitle">国内金价 · 沪金主连</h2><div class="pnote">近一年 · 元/克</div></div>
{_cn_chart(r)}{cn_note}</section>
<details class="panel"><summary>新增锚点的样本外检验</summary>{_evidence()}</details>
<details class="panel"><summary>数据来源与观测时间</summary><table class="ev"><tbody>{''.join(source_rows)}</tbody></table></details>
</div><div class="tt" id="tt"></div><script>{js}</script></body></html>"""
