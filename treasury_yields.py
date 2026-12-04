"""Federal Reserve H.15 daily 10-year constant-maturity TIPS yields, in percent."""
from io import BytesIO
from pathlib import Path
import time
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import Request, urlopen

import pandas as pd


CACHE = Path(__file__).resolve().parent / "data" / "market_sources"
H15 = ("https://www.federalreserve.gov/datadownload/Output.aspx?rel=H15"
       "&series=0b98a66d3ff5e1ea0fbf88adc59b387f&lastobs=&from=&to="
       "&filetype=csv&label=include&layout=seriescolumn")
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10&cosd=2003-01-01&coed="


def _parse(raw: bytes, h15: bool) -> pd.Series:
    if h15:
        day, value = "Time Period", "RIFLGFCY10_XII_N.B"
        rows = pd.read_csv(BytesIO(raw), skiprows=5, usecols=[day, value], na_values=["ND"])
    else:
        day, value = "observation_date", "DFII10"
        rows = pd.read_csv(BytesIO(raw), usecols=[day, value], na_values=["."])
    rows[day] = pd.to_datetime(rows[day], format="%Y-%m-%d")
    result = pd.to_numeric(rows.set_index(day)[value], errors="raise").dropna().sort_index()
    if result.index.has_duplicates:
        raise ValueError("Duplicate daily TIPS observations")
    return result.rename("DFII10")


def _through(series: pd.Series, cutoff: pd.Timestamp) -> pd.Series:
    result = series.loc[:cutoff]
    if result.empty or result.index[0] != pd.Timestamp("2003-01-02"):
        raise ValueError("Missing start of the H.15 10-year TIPS history")
    months = pd.period_range("2003-01", (cutoff - pd.Timedelta(days=7)).to_period("M"), freq="M")
    if len(months.difference(result.index.to_period("M").unique())) or (cutoff - result.index[-1]).days > 7:
        raise ValueError(f"Incomplete H.15 10-year TIPS history through {cutoff.date()}")
    return result


def real_yields(cutoff: pd.Timestamp, *, live: bool = False) -> pd.Series:
    """Return all daily observations published for 2003 onwards through the cutoff."""
    cutoff = pd.Timestamp(cutoff).normalize()
    CACHE.mkdir(parents=True, exist_ok=True)
    sources = [(H15, CACHE / "h15-inflation.csv", True),
               (FRED + str(cutoff.date()), CACHE / f"fred-dfii10-{cutoff.date()}.csv", False)]
    # A complete cached raw file can be used entirely offline.
    last_good = None
    for _, path, h15 in sources:
        if path.exists():
            try:
                candidate = _through(_parse(path.read_bytes(), h15), cutoff)
            except ValueError:
                continue
            if not live or time.time() - path.stat().st_mtime < 21600:
                return candidate
            if last_good is None or candidate.index[-1] > last_good.index[-1]:
                last_good = candidate
    failures = []
    for url, path, h15 in sources:
        try:
            with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as response:
                raw = response.read()
            values = _through(_parse(raw, h15), cutoff)
        except (URLError, TimeoutError, ValueError) as error:
            failures.append(str(error))
            continue
        with NamedTemporaryFile(dir=CACHE, delete=False) as handle:
            handle.write(raw)
            tmp = Path(handle.name)
        try:
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return values
    if last_good is not None:
        return last_good
    raise RuntimeError("Downloading 10-year real yields failed: " + " / ".join(failures))
