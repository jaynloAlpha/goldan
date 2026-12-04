"""Build and read point-in-time GLD shares outstanding from SEC filings."""
from __future__ import annotations

import argparse
import calendar
import csv
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
SOURCE = "https://data.sec.gov/api/xbrl/companyfacts/CIK0001222333.json"
FILING_ROOT = "https://www.sec.gov/Archives/edgar/data/1222333/"
DEFAULT_INPUT = ROOT / "data" / "market_sources" / "gld_companyfacts.json"
DEFAULT_OUTPUT = ROOT / "datasets" / "gld_shares.csv"
TAGS = ("CommonStockSharesOutstanding", "TemporaryEquitySharesOutstanding", "SharesOutstanding")
FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A"}


def quarter_end(day: date) -> bool:
    return day.month % 3 == 0 and day.day == calendar.monthrange(day.year, day.month)[1]


@dataclass(frozen=True)
class Filing:
    observed: date
    filed: date
    shares: int
    accession: str

    def source(self) -> str:
        return f"{FILING_ROOT}{self.accession.replace('-', '')}/{self.accession}-index.htm"


def first_filings(companyfacts: dict) -> list[Filing]:
    if companyfacts["cik"] != 1222333:
        raise ValueError("The EDGAR archive must belong to SPDR Gold Trust")
    tags = companyfacts["facts"]["us-gaap"]
    first = {}
    for tag in TAGS:
        for row in tags.get(tag, {}).get("units", {}).get("shares", []):
            if row["form"] not in FORMS or "start" in row:
                continue
            observed = date.fromisoformat(row["end"])
            filed = date.fromisoformat(row["filed"])
            if not quarter_end(observed) or not 0 <= (filed - observed).days <= 100:
                continue
            filing = Filing(observed, filed, int(row["val"]), row["accn"])
            earlier = first.get(observed)
            if earlier is None or filing.filed < earlier.filed:
                first[observed] = filing
            elif filing.filed == earlier.filed and filing.shares != earlier.shares:
                raise ValueError(f"Conflicting first filings for {observed}")
    if not first or any(f.shares <= 0 for f in first.values()):
        raise ValueError("No valid GLD quarterly shares")
    return [first[period] for period in sorted(first)]


def load_filings(path: Path) -> list[Filing]:
    with path.open(encoding="utf-8", newline="") as stream:
        rows = [Filing(date.fromisoformat(row["quarter_end"]), date.fromisoformat(row["filed"]),
                       int(row["shares"]), row["accession"]) for row in csv.DictReader(stream)]
    if (len({f.observed for f in rows}) != len(rows)
            or any(not quarter_end(f.observed) or f.filed < f.observed or f.shares <= 0 for f in rows)):
        raise ValueError("Invalid GLD quarterly filing data")
    return sorted(rows, key=lambda f: f.observed)


def reference(filings: list[Filing], asof: date) -> dict | None:
    # EDGAR's extracted filing dates lack times. Use only dates before the decision.
    available = {f.observed: f for f in filings if f.filed < asof}
    if not available:
        return None
    end = max(available)
    current = available[end]
    previous = available.get(end.replace(month=end.month - 2, day=1) - timedelta(days=1))
    if previous is None or (asof - end).days > 183:
        return None
    return {"pct": 100 * (current.shares / previous.shares - 1), "period": end.isoformat(),
            "available_date": (max(current.filed, previous.filed) + timedelta(days=1)).isoformat(),
            "filed": current.filed.isoformat(), "source": current.source(),
            "previous_source": previous.source()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    archive = args.archive
    if args.refresh or not archive.exists():
        request = Request(SOURCE, headers={"User-Agent": "GoldMonitor/1.0 (public filing research)"})
        with urlopen(request, timeout=30) as response:
            raw = response.read()
        filings = first_filings(json.loads(raw))
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_bytes(raw)
    else:
        filings = first_filings(json.loads(archive.read_text(encoding="utf-8-sig")))
    tmp = args.output.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("quarter_end", "filed", "shares", "accession", "source"))
        writer.writerows((f.observed, f.filed, f.shares, f.accession, f.source()) for f in filings)
    tmp.replace(args.output)
    print(f"{len(filings)} GLD filings: {filings[0].observed} to {filings[-1].observed}")


if __name__ == "__main__":
    main()
