"""Freeze the modern nominal broad dollar index from dated Federal Reserve H.10 releases."""
from __future__ import annotations

import argparse
import calendar
import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
import html
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "data" / "market_sources" / "h10"
BASE = "https://www.federalreserve.gov/releases/h10/"
REBASE_DATE = date(2019, 6, 24)
REBASE_FACTOR = Decimal("1.014163")


def cached(name: str, url: str, refresh: bool = False) -> str:
    path = CACHE / name
    if refresh or not path.exists():
        request = Request(url, headers={"User-Agent": "gold-monitor H10 data preparation"})
        with urlopen(request, timeout=35) as response:
            content = response.read()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_bytes().decode("utf-8", errors="replace")


def plain(cell: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", cell)).split())


def parse_release(page: str, series_base: str = "JAN06=100") -> tuple[date, list[tuple[date, Decimal]]]:
    match = re.search(r"Release Date:\s*([A-Za-z]+\s+\d{1,2},\s*\d{4})", plain(page), re.I)
    if not match:
        raise ValueError("Missing the dated H.10 release header")
    published = datetime.strptime(match[1], "%B %d, %Y").date()
    headers = values = None
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.I | re.S):
        cells = [plain(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.I | re.S)]
        if len(cells) < 3:
            continue
        if cells[0].upper() == "COUNTRY":
            headers = cells[2:]
        if "BROAD" in cells[0].upper() and cells[1].upper().replace(" ", "") == series_base:
            values = cells[2:]
    if headers is None or values is None or len(headers) != len(values):
        raise ValueError(f"Missing {series_base} broad dollar series in {published} release")
    observations = []
    for label, value in zip(headers, values):
        if not re.fullmatch(r"\d+(?:\.\d+)?", value):
            continue
        month_name, day = label.replace(".", "").split()
        month = list(calendar.month_abbr).index(month_name[:3].title())
        observed = date(published.year - int(month > published.month), month, int(day))
        if not 0 <= (published - observed).days <= 21:
            raise ValueError(f"Unexpected observation {observed} in {published} release")
        observations.append((observed, Decimal(value)))
    return published, observations


def month_ends(start: date, through: date):
    cursor = start.replace(day=1)
    while cursor <= through:
        end = cursor.replace(day=calendar.monthrange(cursor.year, cursor.month)[1])
        if end <= through:
            yield end
        cursor = end + timedelta(days=1)


def select_observation(end: date, releases: list[str], parse):
    for stamp in releases:
        scheduled = datetime.strptime(stamp, "%Y%m%d").date()
        if scheduled > end:
            continue
        if (end - scheduled).days > 18:
            break
        url = f"{BASE}{stamp}/"
        issue_date, observations = parse(cached(stamp + ".html", url))
        published = max(scheduled, issue_date)
        if published > end or not observations:
            continue
        observed, raw = max(observations)
        return observed, raw, published, url
    raise ValueError(f"No eligible dated H.10 release for {end}")


def month_row(end: date, releases: list[str]) -> dict:
    observed, raw, published, url = select_observation(end, releases, parse_release)
    # Keep the original Jan 2, 2006 base. Convert the new readings only after the switch.
    level = raw / REBASE_FACTOR if published >= REBASE_DATE else raw
    return {"date": end, "broad_dollar": f"{level:.8f}", "broad_dollar_observed": observed,
            "broad_dollar_published": published, "broad_dollar_raw": raw, "source": url}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "datasets" / "broad_dollar.csv")
    parser.add_argument("--refresh-calendar", action="store_true")
    args = parser.parse_args()
    start = date(2019, 2, 1)
    if args.through < date(2019, 2, 28) or args.through >= date.today() or (
        args.through.day != calendar.monthrange(args.through.year, args.through.month)[1]
    ):
        parser.error("--through must be a completed month end from February 2019 onwards")
    data = json.loads(cached("releaseDates.json", BASE + "releaseDates.json", args.refresh_calendar))
    releases = sorted({d for year in data for m in year["Months"] for d in m["Dates"]}, reverse=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = list(pool.map(lambda end: month_row(end, releases), month_ends(start, args.through)))
    tmp = args.output.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(args.output)
    print(f"{args.output}: {len(rows)} months, {rows[0]['date']} to {rows[-1]['date']}")


if __name__ == "__main__":
    main()
