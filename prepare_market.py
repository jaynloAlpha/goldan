"""Build frozen month-end observations for the valuation model and its backtest."""
from __future__ import annotations

import argparse
import io
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

from treasury_yields import real_yields


ROOT = Path(__file__).resolve().parent
PCPI = ("https://www.philadelphiafed.org/-/media/FRBP/Assets/Surveys-And-Data/"
        "real-time-data/data-files/xlsx/pcpiMvMd.xlsx")


def download(url: str, name: str) -> bytes:
    cache = ROOT / "data" / "market_sources" / name
    if cache.is_file():
        return cache.read_bytes()
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=45) as res:
        raw = res.read()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(raw)
    return raw


def closing_prices(symbol: str, cutoff: pd.Timestamp) -> pd.Series:
    end = int((cutoff + pd.Timedelta(days=1)).tz_localize("UTC").timestamp())
    query = urllib.parse.urlencode(dict(interval="1d", period1=946684800, period2=end))
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol, safe="")
    raw = download(f"{url}?{query}", f"{symbol.strip('^').replace('=', '-')}-{end}.json")
    data = json.loads(raw)["chart"]["result"][0]
    idx = pd.to_datetime(data["timestamp"], unit="s", utc=True)
    dates = idx.tz_convert(data["meta"]["exchangeTimezoneName"]).tz_localize(None).normalize()
    series = pd.Series(data["indicators"]["quote"][0]["close"], index=dates, dtype=float).dropna()
    return series.loc[:cutoff].resample("ME").last()


def cpi_vintages(cutoff: pd.Timestamp, raw: bytes | None = None) -> pd.DataFrame:
    if raw is None:
        raw = download(PCPI, f"pcpi-{cutoff.date()}.xlsx")
    table = pd.read_excel(io.BytesIO(raw), dtype=object)
    results = []
    for column in table.columns[1:]:
        match = re.fullmatch(r"PCPI(\d\d)M(\d{1,2})", str(column), re.I)
        if not match:
            continue
        short_year, month = map(int, match.groups())
        year = (1900 if short_year >= 90 else 2000) + short_year
        vintage = pd.Timestamp(year, month, 1) + pd.offsets.MonthEnd()
        if vintage > cutoff:
            continue
        values = pd.to_numeric(table[column], errors="coerce").dropna()
        if values.empty:
            continue
        row = values.index[-1]
        period = re.fullmatch(r"(\d{4})[:\s-]*M?(\d{1,2})", str(table.iloc[row, 0]).strip(), re.I)
        if not period:
            raise ValueError(f"Unexpected CPI period {table.iloc[row, 0]}")
        reference = pd.Period(year=int(period[1]), month=int(period[2]), freq="M")
        if reference >= vintage.to_period("M"):
            raise ValueError(f"CPI observation precedes publication: {reference} {vintage}")
        results.append((vintage, float(values[row]), str(reference), str(vintage.to_period("M"))))
    if not results:
        raise ValueError("No PCPI monthly vintages found")
    return pd.DataFrame(results, columns=["date", "cpi", "cpi_period", "cpi_vintage"]).set_index("date")


def build(cutoff: pd.Timestamp) -> pd.DataFrame:
    if not cutoff.is_month_end or cutoff >= pd.Timestamp.now(tz="UTC").tz_localize(None).normalize():
        raise ValueError("Choose a completed calendar month-end")
    gold = closing_prices("GC=F", cutoff)
    frame = gold.rename("gold").to_frame()
    frame["tradable_gold"] = closing_prices("GLD", cutoff)
    frame = frame.join(cpi_vintages(cutoff))
    # Skip month-end's own observation even when available. Its release can follow the close.
    tips = real_yields(cutoff)
    for date in frame.index:
        prior = tips.loc[:date - pd.Timedelta(days=4)]
        if len(prior) and (date - prior.index[-1]).days <= 10:
            frame.loc[date, ["tips", "tips_observed"]] = [prior.iloc[-1], str(prior.index[-1].date())]
    bill = closing_prices("^IRX", cutoff).reindex(frame.index)
    days = frame.index.to_series().diff().dt.days
    growth = (1 - bill.shift(1) / 100 * 91 / 360) ** (-days / 91)
    growth.iloc[0] = 1
    if growth.isna().any():
        raise ValueError("Missing prior T-bill yield for the cash proxy")
    frame["cash_index"] = 100 * growth.cumprod()
    if frame.index[-1] != cutoff or frame.iloc[-1][["gold", "tradable_gold", "cpi", "tips", "cash_index"]].isna().any():
        raise ValueError("Incomplete final market observation")
    return frame.rename_axis("date")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", required=True, help="Completed month-end, YYYY-MM-DD")
    args = parser.parse_args()
    market = build(pd.Timestamp(args.through))
    dest = ROOT / "datasets" / "market_monthly.csv"
    dest.parent.mkdir(exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    market.to_csv(tmp, float_format="%.8f")
    tmp.replace(dest)
    print(f"{len(market)} month-ends through {market.index[-1].date()} -> {dest}")
