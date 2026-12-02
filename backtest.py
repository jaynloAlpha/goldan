"""回测 v2：分位化锚定 + 动量方向的利率分量。

输出 backtest.md 与 backtest.json（网页读取）。
样本 2003–2026，日频；分位在样本内计算（轻微前视，已注明）。
"""
from __future__ import annotations

import json
import sys
import time

import numpy as np
import pandas as pd

import core

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CFG = core.load_config()
W = CFG["weights"]


def load() -> pd.DataFrame:
    g = core.yahoo_hist("GC=F", period1=946684800)["close"].rename("gold")
    t = core.yahoo_hist("^TNX", period1=946684800)["close"].rename("tnx")
    if t.max() > 20:
        t = t / 10
    cpi = core.cpi_series(1999)
    aisc = {str(y): v for y, v in CFG.get("aisc_history", {}).items()}
    sf = core.score_frame(g, t, cpi, aisc, W)
    for h in (63, 126, 252):
        sf[f"fwd{h}"] = sf["gold"].shift(-h) / sf["gold"] - 1
    return sf


def main() -> None:
    sf = load()
    last = sf.index[-1]
    out = {"range": [sf.index[0].strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")],
           "n": int(len(sf)), "ic": {}, "quintiles": [], "fit": {}, "calib": {}}

    d = sf.dropna(subset=["fwd252"])
    for col in ("V", "A", "B", "C"):
        out["ic"][col] = {str(h): round(float(sf[col].corr(sf[f"fwd{h}"], method="spearman")), 3)
                          for h in (63, 126, 252)}

    q = pd.qcut(d["V"], 5, labels=False, duplicates="drop") + 1
    g = d.groupby(q).agg(n=("V", "size"), v=("V", "mean"), fwd=("fwd252", "mean"))
    out["quintiles"] = [{"q": int(i), "n": int(r.n), "v": round(float(r.v), 1),
                         "fwd": round(float(r.fwd) * 100, 1)} for i, r in g.iterrows()]

    wdf = sf.resample("W").last().dropna(subset=["gold", "tnx", "cpi_yoy"]).tail(157)
    x = wdf["tnx"].to_numpy() - wdf["cpi_yoy"].to_numpy()
    y = np.log(wdf["gold"].to_numpy())
    b, a = np.polyfit(x, y, 1)
    pred = a + b * x
    r2 = 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    out["fit"] = {"b": round(float(b), 4), "a": round(float(a), 4), "r2": round(float(r2), 4),
                  "n": int(len(wdf)), "window": "3 年周度"}

    qs = sf["V"].quantile([0.1, 0.25, 0.5, 0.75, 0.9])
    out["calib"] = {"p10": round(float(qs[0.1]), 1), "p25": round(float(qs[0.25]), 1),
                    "p50": round(float(qs[0.5]), 1), "p75": round(float(qs[0.75]), 1),
                    "p90": round(float(qs[0.9]), 1),
                    "share_ge60": round(float((sf["V"] >= 60).mean()) * 100, 1)}
    out["now"] = {"V": round(float(sf["V"].iloc[-1]), 1),
                  "A": round(float(sf["A"].iloc[-1]), 1),
                  "B": round(float(sf["B"].iloc[-1]), 1),
                  "C": round(float(sf["C"].iloc[-1]), 1)}

    json.dump(out, open("backtest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    L = ["# 锚定分回测 v2", "",
         f"样本：{out['range'][0]} ~ {out['range'][1]}，{out['n']} 个交易日", "",
         "## 1. Spearman IC", "", "| 指标 | 3 月 | 6 月 | 12 月 |", "|---|---|---|---|"]
    for col, name in [("V", "综合分"), ("A", "实际价格锚"), ("B", "成本锚"), ("C", "利率动量")]:
        L.append(f"| {name} | " + " | ".join(str(out["ic"][col][str(h)]) for h in (63, 126, 252)) + " |")
    L += ["", "## 2. V 五分组（未来 12 个月）", "",
          "| 组 | 样本 | V 均值 | 平均收益 |", "|---|---|---|---|"]
    for r in out["quintiles"]:
        L.append(f"| Q{r['q']} | {r['n']} | {r['v']} | {r['fwd']:+.1f}% |")
    L += ["", "## 3. 拟合", "",
          f"- ln(金价) = {out['fit']['a']:.3f} + ({out['fit']['b']:.3f}) × 实际利率",
          f"- R² = {out['fit']['r2']:.3f}，窗口 {out['fit']['window']}，n = {out['fit']['n']}",
          "", "## 4. 校准", "",
          f"- V 分位：P10 {out['calib']['p10']} / P50 {out['calib']['p50']} / P90 {out['calib']['p90']}",
          f"- V≥60 占比 {out['calib']['share_ge60']}%",
          "", "## 5. 当前", "",
          f"- V {out['now']['V']}（A {out['now']['A']} / B {out['now']['B']} / C {out['now']['C']}）"]
    txt = "\n".join(L)
    open("backtest.md", "w", encoding="utf-8").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
