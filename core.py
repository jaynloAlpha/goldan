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
import gld_shares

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
    exchange_tz = res["meta"]["exchangeTimezoneName"]
    rows = []
    for t, c in zip(ts, cl):
        if c is None:
            continue
        idx = (pd.Timestamp(int(t), unit="s", tz="UTC")
               .tz_convert(exchange_tz).normalize().tz_localize(None))
        rows.append((idx, float(c)))
    if not rows:
        raise RuntimeError(f"empty series {symbol}")
    df = pd.DataFrame(rows, columns=["ts", "close"]).set_index("ts").sort_index()
    return df[~df.index.duplicated(keep="last")]


# ------------------------------------------------------ monthly valuation
MONTHS = 120
DATASETS = Path(__file__).with_name("datasets")


def _monthly(s: pd.Series) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce").copy()
    s.index = pd.DatetimeIndex(s.index).to_period("M").to_timestamp("M")
    s = s.sort_index(kind="stable")
    return s[~s.index.duplicated(keep="last")]


def valuation_frame(gold: pd.Series, cpi: pd.Series) -> pd.DataFrame:
    """Monthly closes and CPI already known at each month-end. Never backfill missing data."""
    prices = _monthly(gold)
    df = prices.rename("gold").to_frame().asfreq("ME")
    df["cpi"] = _monthly(cpi).reindex(df.index)
    df["real_price"] = df["gold"].where(df["gold"] > 0) / df["cpi"].where(df["cpi"] > 0)
    # Including this month in the rank then subtracting one gives exactly the number
    # of the preceding 120 observations at or below the current price, including ties.
    rank = df["real_price"].rolling(MONTHS + 1).rank(method="max")
    df["value_score"] = 100 * (MONTHS + 1 - rank) / MONTHS
    df["momentum_12m_pct"] = df["gold"].pct_change(12, fill_method=None) * 100
    return df


def official_reference(records: list[dict], asof) -> dict | None:
    """Latest published four-quarter totals, using annual releases when available."""
    asof = pd.Timestamp(asof).normalize()
    quarters, annuals = {}, {}
    for row in sorted(records, key=lambda r: str(r["available_date"])):
        day = pd.to_datetime(row["available_date"], errors="coerce")
        if pd.isna(day) or day > asof:
            continue
        match = re.fullmatch(r"(\d{4})(?:-?Q([1-4]))?", str(row["period"]).upper())
        if not match:
            continue
        year, quarter = match.groups()
        end_q = pd.Period(f"{year}Q{quarter or '4'}", freq="Q")
        if end_q.end_time.normalize() > day:
            continue
        cb = pd.to_numeric(row["cb_tonnes"], errors="coerce")
        mine = pd.to_numeric(row["mine_tonnes"], errors="coerce")
        if not np.isfinite(cb) or not np.isfinite(mine) or mine <= 0:
            continue
        entry = (float(cb), float(mine), day, row.get("source", ""))
        (quarters if quarter else annuals)[end_q] = entry
    candidates = [(q, [r], str(q.year)) for q, r in annuals.items()]
    for end_q in quarters:
        window = [end_q - i for i in (3, 2, 1, 0)]
        if all(q in quarters for q in window):
            candidates.append((end_q, [quarters[q] for q in window], f"{window[0]}–{end_q}"))
    if not candidates:
        return None
    end_q, rows, period = max(candidates, key=lambda a: (a[0], max(r[2] for r in a[1])))
    # An annual report can legitimately be the newest observation for a year.
    # Beyond one year plus a quarter for reporting, leave the data gap visible.
    if asof > end_q.end_time.normalize() + pd.DateOffset(months=15):
        return None
    cb, mine = sum(r[0] for r in rows), sum(r[1] for r in rows)
    return {"period": period, "period_end": str(end_q.end_time.date()),
            "available_date": str(max(r[2] for r in rows).date()),
            "cb_tonnes": cb, "mine_tonnes": mine, "pct": 100 * cb / mine,
            "source": rows[-1][3]}


def official_intensity(records: list[dict], asof) -> float | None:
    ref = official_reference(records, asof)
    return ref["pct"] if ref else None


def _market_history() -> pd.DataFrame:
    # Each CPI observation in this dataset is the most recent release available
    # at that month-end. Missing inputs leave a gap in the score.
    path = DATASETS / "market_monthly.csv"
    if not path.exists():
        return pd.DataFrame(columns=["gold", "cpi", "tips"], index=pd.DatetimeIndex([]))
    return pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()


def _complete_market_months(market: pd.DataFrame, daily_gold: pd.Series,
                            through: pd.Timestamp) -> pd.DataFrame:
    """Extend only past the frozen history; released CPI vintages are never interpolated."""
    from prepare_market import PCPI, cpi_vintages

    if not market.empty and market.index[-1] >= through:
        return market
    first = (market.index[-1] + pd.offsets.MonthEnd(1) if len(market)
             else daily_gold.index[0].to_period("M").to_timestamp("M"))
    months = pd.date_range(first, through, freq="ME")
    if months.empty:
        return market
    def load_vintages():
        try:
            raw = http_get(PCPI, timeout=12, retries=1)
            return cpi_vintages(through, raw=raw)
        except (OSError, ValueError, ImportError):
            return pd.DataFrame(columns=["cpi", "cpi_period", "cpi_vintage"])

    vintages = cached(f"live_pcpi_{through:%Y-%m}", 21600, load_vintages)
    # Core quote dates and frozen month-ends both use the exchange time zone.
    prices = daily_gold.loc[:through].resample("ME").last()
    extra = prices.reindex(months).rename("gold").to_frame().join(vintages)
    return pd.concat([market, extra]).sort_index()


def _current_tips() -> pd.Series:
    from treasury_yields import real_yields

    today = pd.Timestamp(datetime.now(CN_TZ).date())
    return real_yields(today, live=True).tail(320)


# Each score interval retains its identity when multiple price thresholds coincide.
BANDS = [(80, "历史低位", "#15803d"), (60, "历史偏低", "#65a30d"),
         (40, "历史中位", "#a16207"), (20, "历史偏高", "#ea580c"),
         (0, "历史高位", "#b91c1c")]


def number(v):
    return float(v) if pd.notna(v) and np.isfinite(v) else None


def price_ladder(sample: pd.Series, cpi: float, spot_basis: float) -> list[dict]:
    prices = np.sort(np.asarray(sample, dtype=float)) * cpi * spot_basis
    if (len(prices) != MONTHS or not np.isfinite(prices).all() or prices.min() <= 0):
        return []
    ladder, lower = [], None
    for cutoff, label, color in BANDS:
        higher = float(prices[(100 - cutoff) * MONTHS // 100 - 1]) if cutoff else None
        if higher is None or lower != higher:
            ladder.append({"lo": lower, "hi": higher, "action": label, "color": color,
                           "pos": "", "score": f"{cutoff} < 分数 ≤ {cutoff + 20}" if cutoff else "0 ≤ 分数 ≤ 20",
                           "v_hi": cutoff})
        lower = higher
    return ladder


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
            "tips": ex.submit(lambda: cached("tips_live", 21600, _current_tips)),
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

    market = _market_history()
    today = pd.Timestamp(now.date())
    # A frozen month-end history must not reveal a later publication on an earlier date.
    market = market.loc[market.index <= today]
    try:
        tips = fut["tips"].result()
        tips = tips.loc[tips.index <= today]
        tips_source = "美联储 H.15 · 10年通胀保值国债"
        if tips.empty:
            raise ValueError("No published TIPS yields")
    except Exception:
        tips = pd.to_numeric(market["tips"], errors="coerce").dropna()
        if "tips_observed" in market:
            tips.index = pd.to_datetime(market.loc[tips.index, "tips_observed"])
            tips = tips.loc[~tips.index.isna()]
        tips_source = "美国财政部 10Y 实际收益率（月度快照）"
    rep["real_yield"] = float(tips.iloc[-1]) if len(tips) else None
    rep["real_yield_asof"] = str(tips.index[-1].date()) if len(tips) else None
    rep["real_yield_source"] = tips_source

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

    closes = gold["close"].dropna()
    latest_day = closes.index[-1]
    model_price = float(closes.iloc[-1])
    observation_month = latest_day.to_period("M").to_timestamp("M")
    # Month-end snapshots contain the published Philadelphia Fed CPI vintage
    # for that date. This also keeps live and research historical closes identical.
    observed = market.loc[market.index <= latest_day]
    previous_month = observation_month - pd.offsets.MonthEnd()
    observed = _complete_market_months(observed, closes, previous_month)
    monthly_gold = _monthly(observed["gold"])
    monthly_gold.loc[observation_month] = model_price
    known_cpi = _monthly(observed["cpi"])
    cpi_asof = "缺失"
    if not observed.empty and pd.notna(observed["cpi"].iloc[-1]):
        current_release = observed.iloc[-1]
        cpi_period = current_release.get("cpi_period", "")
        vintage = current_release.get("cpi_vintage", str(observed.index[-1].date()))
        cpi_asof = f"{cpi_period} · {vintage} 月版"
        # Value carries forward only from an adjacent published monthly snapshot.
        if observation_month.to_period("M").ordinal - observed.index[-1].to_period("M").ordinal <= 1:
            known_cpi.loc[observation_month] = current_release["cpi"]
    sf = valuation_frame(monthly_gold, known_cpi)
    current = sf.iloc[-1]
    effective_cpi = number(current["cpi"])
    if effective_cpi is None:
        rep["errors"].append("最近月末的 CPI 实时版本缺失，暂停输出估值分。")
    sample = sf["real_price"].iloc[:-1].tail(MONTHS)
    score = number(current["value_score"])
    basis = price / model_price
    ladder = price_ladder(sample, effective_cpi, basis) if score is not None else []
    cur = next((r for r in ladder if (r["lo"] is None or price >= r["lo"])
                and (r["hi"] is None or price < r["hi"])), None)
    add_px, trim_px = (cur["lo"], cur["hi"]) if cur else (None, None)
    aisc = A.get("aisc_usd")
    cr_now = price / aisc if aisc and aisc > 0 else None
    official_path = DATASETS / "official_gold.csv"
    records = pd.read_csv(official_path).to_dict("records") if official_path.exists() else []
    structural = official_reference(records, today)
    gld_path = DATASETS / "gld_shares.csv"
    gld_flow = None
    if gld_path.is_file():
        try:
            gld_flow = gld_shares.reference(gld_shares.load_filings(gld_path), today.date())
        except (OSError, ValueError, KeyError) as exc:
            rep["errors"].append(f"GLD 季报数据不可用：{exc}")
    rep.update({
        "model_version": 3, "score": score, "ladder": ladder,
        "zone": cur["action"] if cur else "历史数据不足",
        "action": cur["action"] if cur else "历史数据不足",
        "color": cur["color"] if cur else "#64748b",
        "valuation_quote": {"symbol": "GC=F", "price": model_price,
                            "date": str(latest_day.date()), "spot_basis": basis},
        "factors": {
            "real_anchor": {"score": score, "pct": 100 - score if score is not None else None,
                            "cpi": effective_cpi, "cpi_asof": cpi_asof,
                            "window_n": int(sample.count()), "window_months": MONTHS},
            "cost": {"ratio": cr_now, "aisc": aisc, "asof": A.get("aisc_asof")},
            "cb": {"tonnes": A.get("cb_monthly_tonnes"), "asof": A.get("cb_asof")},
            "momentum": {"return_pct": number(current["momentum_12m_pct"]), "window": 12},
            "official_intensity": structural,
            "gld_flow": gld_flow,
        },
        "add_price": add_px, "trim_price": trim_px,
        "add_gap": (add_px / price - 1) * 100 if add_px else None,
        "trim_gap": (trim_px / price - 1) * 100 if trim_px else None,
    })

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
        "anchor": [number(v) for v in sf["value_score"].tail(120)],
        "cost": [], "rate": [],
        "anchor_dates": [d.strftime("%Y-%m") for d in sf.tail(120).index],
        "momentum": [number(v) for v in sf["momentum_12m_pct"].tail(120)],
        "cb": (store.slow_series("cb_tonnes", 24) if store else []),
        "dxy": [round(float(v), 2) for v in dxy_tail],
        "corr": [number(v) for v in corr_ser],
        "real": [number(v) for v in tips.reindex(tail.index, method="ffill")],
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
        q("10Y TIPS 实际收益率", "%", [{"src": tips_source, "price": rep["real_yield"],
          "time": rep["real_yield_asof"], "age": None, "freq": "日"}] if rep["real_yield"] is not None else [], 0),
        q("CPI（季调）", "指数", [{"src": "费城联储 PCPI 实时版本", "price": effective_cpi, "time": cpi_asof,
          "age": None, "freq": "月"}] if effective_cpi is not None else [], 0),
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
                "score": score, "zone": rep["zone"], "anchor_ratio": None,
                "cost_ratio": cr_now, "rate_z": None,
                "add_price": add_px, "trim_price": trim_px,
            })
            first = store.first_snapshot()
            if first and first["ts"] < int(now.timestamp()) and first["spot"]:
                rep["delta"] = {
                    "spot_pct": (price / first["spot"] - 1) * 100,
                    "score": None,  # Older snapshot scores used a different definition.
                    "since": datetime.fromtimestamp(first["ts"], CN_TZ).strftime("%H:%M"),
                }
        except Exception as e:  # noqa: BLE001
            rep["errors"].append(f"store: {e}")

    end = datetime.now(CN_TZ)
    rep["ts"] = end.strftime("%Y-%m-%d %H:%M:%S")
    rep["updated_epoch"] = int(end.timestamp() * 1000)
    return rep
