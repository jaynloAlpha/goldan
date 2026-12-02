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
def yahoo_hist(symbol: str, rng: str = "5y") -> pd.DataFrame:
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

    s_anchor = interp(cfg["bands"]["real_anchor"], price / A["cpi_adjusted_1980_peak"])
    s_cost = interp(cfg["bands"]["cost"], price / A["aisc_usd"])
    s_rate, z_resid, fair, mode, z_ser = rate_model(gold, tnx_df, A["breakeven_10y"])
    s_cb = interp(cfg["bands"]["cb"], A["cb_monthly_tonnes"])
    adj = 3.0 if A["cb_monthly_tonnes"] >= 80 else (-3.0 if A["cb_monthly_tonnes"] <= 40 else 0.0)

    W = cfg["weights"]
    v = clamp(W["real_anchor"] * s_anchor + W["cost"] * s_cost +
              W["rate_residual"] * s_rate + adj)
    zone, color, action = zone_of(cfg, v)

    rep.update({"score": v, "zone": zone, "color": color, "action": action,
                "factors": {
                    "real_anchor": {"ratio": price / A["cpi_adjusted_1980_peak"], "score": s_anchor},
                    "cost": {"ratio": price / A["aisc_usd"], "score": s_cost},
                    "rate": {"z": z_resid, "score": s_rate, "fair": fair, "mode": mode},
                    "cb": {"tonnes": A["cb_monthly_tonnes"], "score": s_cb, "adj": adj},
                }})

    # 触发价
    def v_at(p: float) -> float:
        return clamp(W["real_anchor"] * interp(cfg["bands"]["real_anchor"], p / A["cpi_adjusted_1980_peak"]) +
                     W["cost"] * interp(cfg["bands"]["cost"], p / A["aisc_usd"]) +
                     W["rate_residual"] * s_rate + adj)

    def solve(target: float):
        lo, hi = 500.0, 20000.0
        if v_at(lo) < target or v_at(hi) > target:
            return None
        for _ in range(80):
            mid = (lo + hi) / 2
            if v_at(mid) > target:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    THS = [75, 65, 55, 45, 35, 25]
    PS = {t: solve(t) for t in THS}
    add_px, trim_px = PS.get(55), PS.get(45)
    rep["add_price"], rep["trim_price"] = add_px, trim_px
    rep["add_gap"] = (add_px / price - 1) * 100 if add_px else None
    rep["trim_gap"] = (trim_px / price - 1) * 100 if trim_px else None

    ACT = {75: ("重仓买入", "80–100%", "#15803d"),
           65: ("买入", "60–80%", "#16a34a"),
           55: ("加仓", "50–60%", "#65a30d"),
           45: ("持有", "35–50%", "#ca8a04"),
           35: ("减仓", "20–35%", "#ea580c"),
           25: ("卖出", "10–20%", "#dc2626")}
    ladder = []
    avail = [(t, PS[t]) for t in THS if PS[t] is not None]
    if avail:
        first_t, first_p = avail[0]
        ladder.append({"lo": None, "hi": first_p, "action": "重仓买入",
                       "pos": "80–100%", "color": "#15803d", "score": f"≥{first_t}"})
        for (t, p), (nt, np_) in zip(avail, avail[1:]):
            act, pos, col = ACT[nt]
            ladder.append({"lo": p, "hi": np_, "action": act, "pos": pos,
                           "color": col, "score": f"{nt}–{t}"})
        t_last, p_last = avail[-1]
        ladder.append({"lo": p_last, "hi": None, "action": "清仓", "pos": "0–10%",
                       "color": "#dc2626", "score": f"<{t_last}"})
    rep["ladder"] = ladder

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
        "anchor": [round(float(v) / A["cpi_adjusted_1980_peak"], 4) for v in tail],
        "cost": [round(float(v) / A["aisc_usd"], 4) for v in tail],
        "rate": z_ser,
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
