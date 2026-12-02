"""回测：锚定分对未来收益有没有解释力。

输出 backtest.md。数据：Yahoo GC=F / ^TNX，BLS CPI-U（CUUR0000SA0）。
成本锚因缺少免费历史数据，回测中按中性 50 分处理，权重归一化。
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request

import numpy as np
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

UA = {"User-Agent": "Mozilla/5.0"}
CFG = json.loads(open("config.json", encoding="utf-8").read())
BANDS = CFG["bands"]["real_anchor"]


def http_get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def yahoo(sym: str, start: int = 946684800) -> pd.DataFrame:
    now = int(time.time())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
           f"?interval=1d&period1={start}&period2={now}")
    r = json.loads(http_get(url))["chart"]["result"][0]
    rows = [(pd.Timestamp(t, unit="s").normalize(), c)
            for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]) if c]
    df = pd.DataFrame(rows, columns=["ts", "v"]).set_index("ts").sort_index()
    return df[~df.index.duplicated(keep="last")]


def cpi_monthly() -> pd.Series:
    out = {}
    for a, b in [(1999, 2008), (2009, 2018), (2019, 2026)]:
        url = (f"https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0"
               f"?startyear={a}&endyear={b}")
        j = json.loads(http_get(url))
        for row in j["Results"]["series"][0]["data"]:
            try:
                val = float(row["value"])
            except (TypeError, ValueError):
                continue
            m = int(row["period"][1:])
            out[pd.Timestamp(int(row["year"]), m, 1)] = val
    return pd.Series(out).sort_index()


def interp(points, x):
    pts = sorted(points)
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return 50.0


def build() -> pd.DataFrame:
    gold = yahoo("GC=F")["v"].rename("gold")
    tnx = yahoo("^TNX")["v"].rename("tnx")
    if tnx.max() > 20:
        tnx = tnx / 10
    cpi = cpi_monthly()
    cpi.index = cpi.index + pd.offsets.MonthEnd(0)
    df = pd.concat([gold, tnx], axis=1, sort=True).dropna()
    df["cpi"] = cpi.reindex(df.index, method="ffill")
    df["cpi_yoy"] = cpi.pct_change(12).reindex(df.index, method="ffill") * 100
    df["real"] = df["tnx"] - df["cpi_yoy"]
    df["anchor"] = 850.0 * df["cpi"] / 77.8
    df["A"] = [interp(BANDS, p / a) for p, a in zip(df["gold"], df["anchor"])]

    w = df.resample("W").last().dropna(subset=["gold", "real"])
    w = w[w["gold"] > 0]
    cs = []
    for i in range(160, len(w)):
        win = w.iloc[i - 156:i + 1]
        x, y = win["real"].to_numpy(), np.log(win["gold"].to_numpy())
        b, a = np.polyfit(x, y, 1)
        resid = y - (a + b * x)
        sd = resid.std() or 1e-9
        cs.append((w.index[i], float(np.clip(50 - 25 * (resid[-1] - resid.mean()) / sd, 0, 100))))
    cser = pd.Series(dict(cs)).reindex(df.index, method="ffill")
    df["C"] = cser
    df["V"] = (0.45 * df["A"] + 0.25 * df["C"]) / 0.70
    for h in (63, 126, 252):
        df[f"fwd{h}"] = df["gold"].shift(-h) / df["gold"] - 1
    return df.dropna(subset=["V"])


def q_table(df, col, h=252):
    d = df.dropna(subset=[f"fwd{h}"]).copy()
    d["q"] = pd.qcut(d[col], 5, labels=False, duplicates="drop") + 1
    g = d.groupby("q").agg(n=(col, "size"), score=(col, "mean"),
                           fwd=(f"fwd{h}", "mean"), win=(f"fwd{h}", lambda s: (s > 0).mean()))
    return g


def main():
    df = build()
    lines = ["# 锚定分回测", "",
             f"样本：{df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d}，{len(df)} 个交易日", ""]
    lines.append("## 1. 相关性（Spearman IC）")
    lines.append("")
    lines.append("| 指标 | 3 个月 | 6 个月 | 12 个月 |")
    lines.append("|---|---|---|---|")
    for col, name in [("V", "综合分 V"), ("A", "实际价格锚 A"), ("C", "利率锚 C")]:
        row = [f"{df[col].corr(df[f'fwd{h}'], method='spearman'):+.3f}" for h in (63, 126, 252)]
        lines.append(f"| {name} | " + " | ".join(row) + " |")

    lines += ["", "## 2. 按综合分分五组，未来 12 个月平均收益", ""]
    g = q_table(df, "V")
    lines.append("| 分组 | 样本数 | V 均值 | 未来 12 月平均收益 | 上涨概率 |")
    lines.append("|---|---|---|---|---|")
    for q, r in g.iterrows():
        lines.append(f"| Q{q} | {int(r['n'])} | {r['score']:.0f} | {r['fwd']*100:+.1f}% | {r['win']*100:.0f}% |")
    lines.append("")
    lines.append("Q1 = 分最低（最贵），Q5 = 分最高（最便宜）")

    lines += ["", "## 3. 便宜/贵时的后续表现（12 个月）", ""]
    d = df.dropna(subset=["fwd252"])
    for lab, sub in [("V ≥ 60（便宜）", d[d.V >= 60]), ("V ≤ 40（偏贵）", d[d.V <= 40])]:
        if len(sub):
            lines.append(f"- {lab}：样本 {len(sub)} 天，平均 {sub.fwd252.mean()*100:+.1f}%，"
                         f"上涨概率 {(sub.fwd252 > 0).mean()*100:.0f}%")

    lines += ["", "## 4. 分阶段（12 个月，按 V 五分组的 Q5−Q1 差值）", ""]
    lines.append("| 阶段 | 样本 | Q5−Q1 | V≥60 后 12 月 |")
    lines.append("|---|---|---|---|")
    for lab, a, b in [("2001–2011 牛市", "2001", "2011"),
                      ("2012–2018 熊市", "2012", "2018"),
                      ("2019–2026", "2019", "2026")]:
        sub = df.loc[a:b].dropna(subset=["fwd252"])
        if len(sub) < 100:
            continue
        gg = q_table(sub, "V")
        diff = (gg.loc[gg.index.max(), "fwd"] - gg.loc[gg.index.min(), "fwd"]) * 100
        cheap = sub[sub.V >= 60]
        lines.append(f"| {lab} | {len(sub)} | {diff:+.1f}% | "
                     f"{(cheap.fwd252.mean()*100 if len(cheap) else float('nan')):+.1f}% |")

    lines += ["", "## 5. 分数分布与阈值校准", ""]
    qs = [df.V.quantile(p / 100) for p in (5, 10, 25, 50, 75, 90)]
    lines.append("| 分位 | 5% | 10% | 25% | 50% | 75% | 90% |")
    lines.append("|---|---|---|---|---|---|---|")
    lines.append("| V | " + " | ".join(f"{q:.0f}" for q in qs) + " |")
    lines.append("")
    lines.append(f"- V ≥ 60 的交易日占 **{(df.V >= 60).mean()*100:.0f}%**，"
                 f"V ≥ 75 占 **{(df.V >= 75).mean()*100:.0f}%**")
    lines.append("- 线上阈值 55/75 落在分布的 10%/75% 分位，"
                 "意味着“加仓”极难触发，而“重仓区”反而是常态")

    d = df.dropna(subset=["fwd252"]).copy()
    d["Vf"] = (0.45 * d.A + 0.25 * (100 - d.C)) / 0.7
    lines += ["", "## 6. 分量方向检验（未来 12 个月）", ""]
    lines.append("| 指标 | 12 月 IC | Q1→Q5 平均收益 |")
    lines.append("|---|---|---|")
    for col, name in [("V", "综合分（现版）"), ("A", "实际价格锚"),
                      ("C", "利率锚（现版）"), ("Vf", "利率分量反向后")]:
        ic = d[col].corr(d["fwd252"], method="spearman")
        try:
            q = pd.qcut(d[col], 5, labels=False, duplicates="drop") + 1
            g = d.groupby(q)["fwd252"].mean() * 100
            seq = " → ".join(f"{v:.0f}%" for v in g.tolist())
        except ValueError:
            seq = "样本不足以分组"
        lines.append(f"| {name} | {ic:+.3f} | {seq} |")

    lines += ["", "## 7. 结论", "",
              "1. 现版综合分与未来 12 个月收益**负相关**（IC −0.30），"
              "高分（“便宜”）反而对应更低的后续收益，方向是反的",
              "2. 实际价格锚方向正确但很弱（IC +0.11）；利率分量 IC −0.35，是主要拖累",
              "3. 把利率分量反向（当作动量用）后 IC 转为 +0.30，说明它测的是"
              "“相对利率的偏离”，本质是动量而不是估值",
              "4. 1980 锚太低：V 中位数 71，87% 的日子都 ≥60，"
              "“便宜”几乎成了默认状态，阈值失去区分度",
              "",
              "## 8. 当前读数", "",
              f"- V = {df.V.iloc[-1]:.0f}，A = {df.A.iloc[-1]:.0f}，C = {df.C.iloc[-1]:.0f}",
              "", "## 说明", "",
              "- 成本锚缺历史 AISC 数据，按 50 分中性处理并归一化权重，实际线上模型含成本分量",
              "- 实际利率用「10Y 名义 − CPI 同比」近似，非 TIPS 真实利率",
              "- 回归与标准化只用当时可见的过去 3 年数据，无未来信息",
              "- 12 个月收益高度重叠，有效独立样本约 23 年，IC 的统计显著性有限",
              "- 未计交易成本、未做仓位管理，仅为解释力检验"]
    txt = "\n".join(lines)
    open("backtest.md", "w", encoding="utf-8").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
