"""数据抓取 + 估值计算。输出一个可直接渲染的 dict。"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

CN_TZ = timezone(timedelta(hours=8))
OZ_TO_G = 31.1034768
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
}
_CACHE: dict[str, tuple[float, object]] = {}


def load_config(path: str | os.PathLike | None = None) -> dict:
    p = Path(path or os.environ.get("GM_CONFIG", Path(__file__).with_name("config.json")))
    return json.loads(p.read_text(encoding="utf-8"))


def http_get(url: str, headers: dict | None = None, timeout: int = 12, retries: int = 2) -> bytes:
    err: Exception | None = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(0.4 * (i + 1))
    raise err  # type: ignore[misc]


def cached(key: str, ttl: float, fn):
    hit = _CACHE.get(key)
    now = time.time()
    if hit and now - hit[0] < ttl:
        return hit[1]
    val = fn()
    _CACHE[key] = (now, val)
    return val


# ---------------------------------------------------------------- quotes
def sina_fields(code: str) -> list[str]:
    raw = http_get(
        f"https://hq.sinajs.cn/list={code}",
        {"Referer": "https://finance.sina.com.cn"},
        timeout=8,
    ).decode("gbk", "ignore")
    m = re.search(r'"([^"]*)"', raw)
    if not m or not m.group(1):
        raise RuntimeError(f"empty {code}")
    return m.group(1).split(",")


def _median(items: list[dict]) -> tuple[float, float]:
    vals = sorted(i["price"] for i in items)
    n = len(vals)
    mid = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
    dev = (vals[-1] - vals[0]) / mid * 100 if n > 1 and mid else 0.0
    return mid, dev


def get_gold() -> dict:
    qs: list[dict] = []
    try:
        f = sina_fields("hf_XAU")
        qs.append({"src": "新浪 hf_XAU", "price": float(f[0]),
                   "prev": float(f[1] or f[0]), "time": f[6]})
    except Exception:  # noqa: BLE001
        pass
    try:
        j = json.loads(http_get("https://api.gold-api.com/price/XAU", timeout=8))
        qs.append({"src": "gold-api.com", "price": float(j["price"]),
                   "prev": None, "time": str(j.get("updatedAt", ""))[11:16] + "Z"})
    except Exception:  # noqa: BLE001
        pass
    if not qs:
        raise RuntimeError("金价所有来源不可用")
    mid, dev = _median(qs)
    prev = qs[0].get("prev") or mid
    return {"price": mid, "prev": prev, "chg": (mid / prev - 1) * 100 if prev else 0.0,
            "quotes": qs, "dev": dev, "time": qs[0].get("time", "")}


def get_dxy(yahoo_close: float) -> dict:
    qs = [{"src": "Yahoo DX-Y.NYB", "price": float(yahoo_close), "time": "日收"}]
    try:
        f = sina_fields("DINIW")
        qs.append({"src": "新浪 DINIW", "price": float(f[1]), "time": f[0][:5]})
    except Exception:  # noqa: BLE001
        pass
    mid, dev = _median(qs)
    return {"price": mid, "quotes": qs, "dev": dev}


def get_cny(yahoo_rate: float) -> dict:
    qs = [{"src": "Yahoo CNY=X", "price": float(yahoo_rate), "time": "实时"}]
    try:
        f = sina_fields("fx_susdcny")
        qs.append({"src": "新浪 fx_susdcny", "price": float(f[1]), "time": f[0]})
    except Exception:  # noqa: BLE001
        pass
    mid, dev = _median(qs)
    return {"price": mid, "quotes": qs, "dev": dev}


def get_shfe() -> dict | None:
    try:
        f = sina_fields("nf_AU0")
        last = float(f[8])
        return {"price": last, "prev": float(f[10]) if f[10] else last, "src": "新浪 nf_AU0"}
    except Exception:  # noqa: BLE001
        return None


def sina_kline(symbol: str = "AU0") -> list[tuple[str, float]]:
    """新浪内盘期货日线（沪金主连）。"""
    raw = http_get(
        "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
        f"var%20_{symbol}=/InnerFuturesNewService.getDailyKLine?symbol={symbol}",
        {"Referer": "https://finance.sina.com.cn"},
        timeout=10,
    ).decode("utf-8", "ignore")
    m = re.search(r"\[.*\]", raw, re.S)
    if not m:
        return []
    arr = json.loads(m.group(0))
    out = []
    for x in arr:
        c = x.get("c")
        if c:
            out.append((str(x["d"]), float(c)))
    return out


def get_usdcny_spot() -> float | None:
    try:
        j = json.loads(http_get(
            "https://query1.finance.yahoo.com/v8/finance/chart/CNY=X?interval=1d&range=5d",
            timeout=8))
        return float(j["chart"]["result"][0]["meta"]["regularMarketPrice"])
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- history
def yahoo_hist(symbol: str, rng: str = "5y", period1: int | None = None) -> pd.DataFrame:
    if period1:
        url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
               f"{urllib.parse.quote(symbol, safe='')}?interval=1d"
               f"&period1={period1}&period2={int(time.time())}")
    else:
        url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
               f"{urllib.parse.quote(symbol, safe='')}?interval=1d&range={rng}")
    j = json.loads(http_get(url, timeout=12))
    res = j["chart"]["result"][0]
    ts = res.get("timestamp") or []
    cl = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    rows = []
    for t, c in zip(ts, cl):
        if c is None:
            continue
        idx = (pd.Timestamp(int(t), unit="s", tz="UTC")
               .tz_convert("Asia/Shanghai").normalize().tz_localize(None))
        rows.append((idx, float(c)))
    if not rows:
        raise RuntimeError(f"empty series {symbol}")
    df = pd.DataFrame(rows, columns=["ts", "close"]).set_index("ts").sort_index()
    return df[~df.index.duplicated(keep="last")]


# ---------------------------------------------------------------- scoring
def interp(points: list[list[float]], x: float) -> float:
    pts = sorted(points)
    if x <= pts[0][0]:
        return float(pts[0][1])
    if x >= pts[-1][0]:
        return float(pts[-1][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            return float(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
    return 50.0


def clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def zone_of(cfg: dict, v: float) -> tuple[str, str, str]:
    for thr, name, color, act in cfg["zones"]:
        if v >= thr:
            return name, color, act
    return "泡沫", "#dc2626", "减至底仓"


def rate_model(gold: pd.DataFrame, tnx: pd.DataFrame, be: float):
    """返回 (score, z, fair, mode, weekly_z_series)。"""
    j = pd.concat([gold["close"].rename("g"), tnx["close"].rename("y")],
                  axis=1, sort=True).dropna()
    if len(j) < 200:
        return 50.0, 0.0, 0.0, "n/a", []
    w = j.resample("W").last().dropna().tail(160)
    w["real"] = w["y"] - be
    if w["real"].std() < 1e-9:
        return 50.0, 0.0, 0.0, "n/a", []
    x = w["real"].to_numpy()
    y = np.log(w["g"].to_numpy())
    b, a = np.polyfit(x, y, 1)
    if -0.40 <= b <= -0.02:
        resid = y - (a + b * x)
        fair = float(np.exp(a + b * x[-1]))
        mode = "回归"
    else:
        k = 0.12
        c = float(np.mean(y + k * x))
        resid = y - (c - k * x)
        fair = float(np.exp(c - k * x[-1]))
        mode = "回退 k=0.12"
    sd = float(np.std(resid))
    mu = float(np.mean(resid))
    z = 0.0 if sd < 1e-9 else (resid[-1] - mu) / sd
    zs = [round(float(v), 3) for v in ((resid - mu) / sd if sd else resid * 0)] if sd else []
    ser = [[d.strftime("%Y-%m-%d"), zs[i]] for i, d in enumerate(w.index)][-60:] if zs else []
    return clamp(50 - 25 * z), float(z), fair, mode, ser


CPI_ANNUAL = {
    1999: 166.6, 2000: 172.2, 2001: 177.1, 2002: 179.9, 2003: 184.0,
    2004: 188.9, 2005: 195.3, 2006: 201.6, 2007: 207.3, 2008: 215.3,
    2009: 214.5, 2010: 218.1, 2011: 224.9, 2012: 229.6, 2013: 233.0,
    2014: 236.7, 2015: 237.0, 2016: 240.0, 2017: 245.1, 2018: 251.1,
    2019: 255.7, 2020: 258.8, 2021: 270.9, 2022: 292.7, 2023: 304.7,
    2024: 313.7, 2025: 324.1, 2026: 339.4,
}


def _cpi_fallback() -> pd.Series:
    """BLS 不可用时用年度均值插值（误差 <0.5%，只影响锚的绝对水平）。"""
    idx = pd.date_range("1999-01-31", "2026-12-31", freq="ME")
    pts = pd.Series({pd.Timestamp(y, 7, 1): v for y, v in CPI_ANNUAL.items()})
    return pts.reindex(pts.index.union(idx)).interpolate("time").reindex(idx)


def cpi_series(start_year: int = 2015) -> pd.Series:
    cache = Path(__file__).with_name("data") / "cpi.json"
    if cache.exists() and time.time() - cache.stat().st_mtime < 45 * 86400:
        try:
            raw = json.loads(cache.read_text())
            s = pd.Series({pd.Timestamp(k): v for k, v in raw.items()}).sort_index()
            if len(s) > 60:
                return s[s.index >= f"{start_year}-01-01"]
        except Exception:  # noqa: BLE001
            pass
    out: dict = {}
    try:
        y = start_year
        while y <= 2026:
            end = min(y + 9, 2026)
            url = ("https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0"
                   f"?startyear={y}&endyear={end}")
            j = json.loads(http_get(url, timeout=20))
            if "Results" not in j:
                raise RuntimeError(str(j.get("message")))
            for row in j["Results"]["series"][0]["data"]:
                try:
                    v = float(row["value"])
                except (TypeError, ValueError):
                    continue
                out[pd.Timestamp(int(row["year"]), int(row["period"][1:]), 1)] = v
            y = end + 1
        s = pd.Series(out).sort_index()
        s.index = s.index + pd.offsets.MonthEnd(0)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({d.strftime("%Y-%m-%d"): v for d, v in s.items()}))
        return s
    except Exception:  # noqa: BLE001
        return _cpi_fallback()


def score_frame(gold: pd.Series, tnx: pd.Series, cpi: pd.Series,
                aisc_map: dict, w: dict) -> pd.DataFrame:
    """v2：两个锚用历史分位，利率分量用动量方向。"""
    df = pd.DataFrame({"gold": gold}).join(tnx.rename("tnx"), how="left")
    df["tnx"] = df["tnx"].ffill()
    df["cpi"] = cpi.reindex(df.index, method="ffill")
    df = df.dropna(subset=["gold", "tnx", "cpi"])
    df["cpi_yoy"] = cpi.pct_change(12).reindex(df.index, method="ffill") * 100
    df["anchor"] = 850.0 * df["cpi"] / 77.8
    df["ratio"] = df["gold"] / df["anchor"]
    df["A"] = 100 * (1 - df["ratio"].rolling(2520, min_periods=1260).rank(pct=True))

    aisc = pd.Series([aisc_map.get(str(y)) for y in df.index.year], index=df.index)
    df["aisc"] = aisc.ffill().bfill()
    df["cratio"] = df["gold"] / df["aisc"]
    df["B"] = 100 * (1 - df["cratio"].rolling(2520, min_periods=1260).rank(pct=True))
    df[["A", "B"]] = df[["A", "B"]].fillna(50)

    wdf = df.resample("W").last().dropna(subset=["gold", "tnx", "cpi_yoy"])
    wdf = wdf[wdf["gold"] > 0]
    zs = []
    for i in range(160, len(wdf)):
        win = wdf.iloc[i - 156:i + 1]
        x = win["tnx"].to_numpy() - win["cpi_yoy"].to_numpy()
        yv = np.log(win["gold"].to_numpy())
        b, a = np.polyfit(x, yv, 1)
        r = yv - (a + b * x)
        sd = r.std() or 1e-9
        zs.append((wdf.index[i], (r[-1] - r.mean()) / sd))
    df["z"] = pd.Series(dict(zs)).reindex(df.index, method="ffill")
    df["C"] = np.clip(50 + 25 * df["z"], 0, 100)
    df["V"] = (w["real_anchor"] * df["A"] + w["cost"] * df["B"]
               + w["rate_residual"] * df["C"])
    return df


# ---------------------------------------------------------------- build
def build(cfg: dict, store=None, interval: int = 30) -> dict:
    now = datetime.now(CN_TZ)
    A = dict(cfg["anchors"])
    if store:
        row = store.latest_slow("aisc")
        if row:
            A["aisc_usd"], A["aisc_asof"] = row["value"], row["as_of"]
        row = store.latest_slow("cb_tonnes")
        if row:
            A["cb_monthly_tonnes"], A["cb_asof"] = row["value"], row["as_of"]
    rep: dict = {
        "ts": now.strftime("%Y-%m-%d %H:%M:%S"),
        "updated_epoch": int(now.timestamp() * 1000),
        "interval": interval,
        "errors": [],
    }

    with ThreadPoolExecutor(max_workers=6) as ex:
        fut = {
            "spot": ex.submit(get_gold),
            "gold": ex.submit(lambda: cached("gold", 300, lambda: yahoo_hist("GC=F"))),
            "dxy": ex.submit(lambda: cached("dxy", 600, lambda: yahoo_hist("DX-Y.NYB"))),
            "tnx": ex.submit(lambda: cached("tnx", 600, lambda: yahoo_hist("^TNX"))),
            "cny": ex.submit(get_usdcny_spot),
            "shfe": ex.submit(get_shfe),
            "cn": ex.submit(lambda: cached("cn", 300, sina_kline)),
        }
        spot = fut["spot"].result()
        gold = fut["gold"].result()
        dxy_df = fut["dxy"].result()
        tnx_df = fut["tnx"].result().copy()
        cny_spot = fut["cny"].result()
        shfe = fut["shfe"].result()
        try:
            cn_hist = fut["cn"].result()
        except Exception:  # noqa: BLE001
            cn_hist = []

    rep["spot"] = spot
    price = spot["price"]

    if float(tnx_df["close"].iloc[-1]) > 20:
        tnx_df["close"] = tnx_df["close"] / 10.0

    cny = get_cny(cny_spot) if cny_spot else {"price": None, "quotes": [], "dev": 0.0}
    rep["cny"] = cny

    dxy = get_dxy(float(dxy_df["close"].iloc[-1]))
    rep["dxy"] = dxy["price"]
    rep["dxy_60d"] = (dxy["price"] / float(dxy_df["close"].iloc[-61]) - 1) * 100
    rep["tnx"] = float(tnx_df["close"].iloc[-1])
    rep["real_yield"] = rep["tnx"] - A["breakeven_10y"]
    rep["ma200"] = float(gold["close"].rolling(200).mean().iloc[-1])
    rep["above_ma200"] = (price / rep["ma200"] - 1) * 100
    rep["trend"] = "上升" if price > rep["ma200"] else "下降"

    jj = pd.concat([gold["close"].rename("g"), dxy_df["close"].rename("d")],
                   axis=1, sort=True).dropna()
    rr = jj.pct_change().dropna()
    corr60 = float(rr.tail(60).corr().iloc[0, 1]) if len(rr) > 60 else 0.0
    corr1y = float(rr.tail(250).corr().iloc[0, 1]) if len(rr) > 250 else corr60
    rep["usd"] = {"corr60": corr60, "corr1y": corr1y}
    corr_ser = rr["g"].rolling(60).corr(rr["d"]).tail(250)
    dxy_tail = dxy_df["close"].tail(250)

    W = cfg["weights"]
    aisc_map = dict(cfg.get("aisc_history", {}))
    aisc_map[str(datetime.now(CN_TZ).year)] = float(A["aisc_usd"])
    g10 = cached("gold10", 600, lambda: yahoo_hist(
        "GC=F", period1=int(time.time()) - 11 * 365 * 86400))
    t10 = cached("tnx10", 600, lambda: yahoo_hist(
        "^TNX", period1=int(time.time()) - 11 * 365 * 86400)).copy()
    if float(t10["close"].iloc[-1]) > 20:
        t10["close"] = t10["close"] / 10.0
    cpi = cached("cpi", 86400, cpi_series)
    sf = score_frame(g10["close"], t10["close"], cpi, aisc_map, W)

    anchor_now = 850.0 * float(cpi.iloc[-1]) / 77.8
    ratio_now = price / anchor_now
    a_frac = float((sf["ratio"].tail(2520) <= ratio_now).mean())
    s_anchor = clamp(100 * (1 - a_frac))

    aisc_now = float(A["aisc_usd"])
    cr_now = price / aisc_now
    c_frac = float((sf["cratio"].tail(2520) <= cr_now).mean())
    s_cost = clamp(100 * (1 - c_frac))

    z_last = float(sf["z"].iloc[-1]) if not pd.isna(sf["z"].iloc[-1]) else 0.0
    s_rate = clamp(50 + 25 * z_last)
    real_now = float(sf["tnx"].iloc[-1] - sf["cpi_yoy"].iloc[-1])

    ww = sf.resample("W").last().dropna(subset=["gold", "tnx", "cpi_yoy"]).tail(157)
    xw = ww["tnx"].to_numpy() - ww["cpi_yoy"].to_numpy()
    yw = np.log(ww["gold"].to_numpy())
    b_fit, a_fit = np.polyfit(xw, yw, 1)
    pred = a_fit + b_fit * xw
    ss_res = float(((yw - pred) ** 2).sum())
    ss_tot = float(((yw - yw.mean()) ** 2).sum()) or 1e-9
    r2 = 1 - ss_res / ss_tot
    fair = float(np.exp(a_fit + b_fit * real_now))

    s_cb = interp(cfg["bands"]["cb"], A["cb_monthly_tonnes"])
    adj = 3.0 if A["cb_monthly_tonnes"] >= 80 else (-3.0 if A["cb_monthly_tonnes"] <= 40 else 0.0)

    v = clamp(W["real_anchor"] * s_anchor + W["cost"] * s_cost +
              W["rate_residual"] * s_rate + adj)

    rep.update({"score": v,
                "factors": {
                    "real_anchor": {"ratio": ratio_now, "score": s_anchor, "pct": a_frac * 100},
                    "cost": {"ratio": cr_now, "score": s_cost, "pct": c_frac * 100},
                    "rate": {"z": z_last, "score": s_rate, "fair": fair, "mode": "动量"},
                    "cb": {"tonnes": A["cb_monthly_tonnes"], "score": s_cb, "adj": adj},
                },
                "fit": {"b": float(b_fit), "a": float(a_fit), "r2": r2,
                        "n": int(len(ww)), "real_now": real_now,
                        "fair": fair, "anchor_now": anchor_now},
                "calib": {"quantiles": [float(q) for q in
                                        sf["V"].quantile([0.1, 0.25, 0.5, 0.75, 0.9])],
                          "n": int(len(sf)),
                          "from": sf.index[0].strftime("%Y-%m-%d"),
                          "median": float(sf["V"].median())}})

    # --- 分位阈值 → 价格阶梯
    rs = np.sort(sf["ratio"].tail(2520).to_numpy())
    cs = np.sort(sf["cratio"].tail(2520).to_numpy())

    def A_p(p: float) -> float:
        return 100 * (1 - np.searchsorted(rs, p / anchor_now) / len(rs))

    def B_p(p: float) -> float:
        return 100 * (1 - np.searchsorted(cs, p / aisc_now) / len(cs))

    def v_at(p: float) -> float:
        return clamp(W["real_anchor"] * A_p(p) + W["cost"] * B_p(p) +
                     W["rate_residual"] * s_rate + adj)

    def solve(target: float):
        lo, hi = 300.0, 30000.0
        if v_at(lo) < target or v_at(hi) > target:
            return None
        for _ in range(80):
            mid = (lo + hi) / 2
            if v_at(mid) > target:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    qs = [float(q) for q in sf["V"].quantile([0.90, 0.75, 0.50, 0.25, 0.10])]
    reach = [(q, solve(q)) for q in qs]
    reach = [(q, p) for q, p in reach if p is not None]
    add_px = next((p for q, p in reach if q == qs[2]), None)
    trim_px = next((p for q, p in reach if q == qs[3]), None)
    rep["add_price"], rep["trim_price"] = add_px, trim_px
    rep["add_gap"] = (add_px / price - 1) * 100 if add_px else None
    rep["trim_gap"] = (trim_px / price - 1) * 100 if trim_px else None

    names = ["重仓买入", "买入", "加仓", "持有", "减仓"]
    poss = ["80–100%", "60–80%", "45–60%", "30–45%", "15–30%"]
    cols = ["#15803d", "#16a34a", "#65a30d", "#ca8a04", "#ea580c"]
    ladder = []
    prev = None
    for i, (q, p) in enumerate(reach):
        ladder.append({"lo": prev, "hi": p, "action": names[min(i, 4)],
                       "pos": poss[min(i, 4)], "color": cols[min(i, 4)],
                       "score": f"P{int(q * 100)}", "v_hi": q})
        prev = p
    ladder.append({"lo": prev, "hi": None, "action": "清仓", "pos": "0–10%",
                   "color": "#b91c1c", "score": "低于 P10", "v_hi": 0.0})
    rep["ladder"] = ladder

    cur = next((z for z in ladder
                if (z["lo"] is None or price >= z["lo"]) and
                   (z["hi"] is None or price < z["hi"])), None)
    rep["add_price"] = cur["lo"] if cur else None
    rep["trim_price"] = cur["hi"] if cur else None
    rep["add_gap"] = (rep["add_price"] / price - 1) * 100 if rep["add_price"] else None
    rep["trim_gap"] = (rep["trim_price"] / price - 1) * 100 if rep["trim_price"] else None
    rep["action"] = cur["action"] if cur else "持有"
    rep["color"] = cur["color"] if cur else "#ca8a04"
    rep["zone"] = rep["action"]


    # 沪金 / 汇率
    rep["shfe"] = shfe
    if cny["price"]:
        rep["implied_cny_g"] = price * cny["price"] / OZ_TO_G
        if rep["shfe"]:
            rep["shfe_premium"] = (rep["shfe"]["price"] / rep["implied_cny_g"] - 1) * 100

    # 序列（图表）
    ma = gold["close"].rolling(200).mean()
    tail = gold["close"].tail(250)
    rep["series"] = {
        "dates": [d.strftime("%m-%d") for d in tail.index],
        "price": [round(float(v), 1) for v in tail],
        "ma": [None if pd.isna(ma.get(d)) else round(float(ma.get(d)), 1) for d in tail.index],
        "anchor": [round(float(v), 1) for v in sf["A"].tail(250)],
        "cost": [round(float(v), 1) for v in sf["B"].tail(250)],
        "anchor_dates": [d.strftime("%m-%d") for d in sf.tail(250).index],
        "rate": [[d.strftime("%Y-%m-%d"), round(float(z), 3)]
                 for d, z in sf["z"].dropna().tail(60).items()],
        "cb": (store.slow_series("cb_tonnes", 24) if store else []),
        "dxy": [round(float(v), 2) for v in dxy_tail],
        "corr": [None if pd.isna(v) else round(float(v), 3) for v in corr_ser],
        "real": [None if pd.isna(v) else round(float(v), 2)
                 for v in (tnx_df["close"] - A["breakeven_10y"]).reindex(tail.index)],
        "cn": [round(float(v), 1) for _, v in cn_hist[-250:]],
        "cn_dates": [d for d, _ in cn_hist[-250:]],
    }
    if len(cn_hist) >= 2:
        rep["cn"] = {"last": cn_hist[-1][1], "prev": cn_hist[-2][1], "n": len(cn_hist)}

    # 数据源清单
    def q(name, unit, items, tol, manual=False):
        dev = 0.0
        if len(items) > 1:
            vals = sorted(i["price"] for i in items)
            dev = (vals[-1] - vals[0]) / ((vals[0] + vals[-1]) / 2) * 100
        return {"name": name, "unit": unit, "items": items, "dev": dev,
                "tol": tol, "manual": manual}

    now_ts = time.time()

    def c_age(key: str) -> float:
        hit = _CACHE.get(key)
        return max(0.0, now_ts - hit[0]) if hit else 0.0

    for it in spot["quotes"]:
        it["age"], it["freq"] = 0.0, "实时"
    for it in dxy["quotes"]:
        live = it["src"].startswith("新浪")
        it["age"] = 0.0 if live else c_age("dxy")
        it["freq"] = "实时" if live else "日"
    for it in cny["quotes"]:
        it["age"], it["freq"] = 0.0, "实时"

    rep["ages"] = {"tnx": c_age("tnx"), "gold": c_age("gold"), "dxy": c_age("dxy")}

    rep["sources"] = [
        q("COMEX 历史", "USD/oz", [{"src": "Yahoo GC=F", "price": float(gold["close"].iloc[-1]),
                                   "time": "日线", "age": c_age("gold"), "freq": "日"}], 0),
        q("现货金价", "USD/oz", spot["quotes"], 0.5),
        q("美元指数", "", dxy["quotes"], 0.3),
        q("USD/CNY", "", cny["quotes"], 0.3),
        q("沪金主连", "元/克", [{"src": rep["shfe"]["src"], "price": rep["shfe"]["price"],
                                "time": "实时", "age": 0.0, "freq": "实时"}] if rep["shfe"] else [], 0.05),
        q("10Y 名义利率", "%", [{"src": "Yahoo ^TNX", "price": rep["tnx"], "time": "日收",
                                "age": c_age("tnx"), "freq": "日"}], 0.1),
        q("AISC", "USD/oz", [{"src": "WGC（手工）", "price": A["aisc_usd"], "time": A["aisc_asof"],
                             "age": None, "freq": "季"}], 0, True),
        q("央行购金", "吨/月", [{"src": "WGC（手工）", "price": A["cb_monthly_tonnes"], "time": A["cb_asof"],
                               "age": None, "freq": "月"}], 0, True),
    ]

    if store:
        try:
            store.save_snapshot({
                "ts": int(now.timestamp()), "spot": price, "dxy": rep["dxy"],
                "cny": cny["price"], "tnx": rep["tnx"], "real_yield": rep["real_yield"],
                "score": v, "zone": zone, "anchor_ratio": price / A["cpi_adjusted_1980_peak"],
                "cost_ratio": price / A["aisc_usd"], "rate_z": z_resid,
                "add_price": add_px, "trim_price": trim_px,
            })
            first = store.first_snapshot()
            if first and first["ts"] < int(now.timestamp()) and first["spot"]:
                rep["delta"] = {
                    "spot_pct": (price / first["spot"] - 1) * 100,
                    "score": (v - first["score"]) if first["score"] is not None else None,
                    "since": datetime.fromtimestamp(first["ts"], CN_TZ).strftime("%H:%M"),
                }
        except Exception as e:  # noqa: BLE001
            rep["errors"].append(f"store: {e}")

    end = datetime.now(CN_TZ)
    rep["ts"] = end.strftime("%Y-%m-%d %H:%M:%S")
    rep["updated_epoch"] = int(end.timestamp() * 1000)
    return rep
