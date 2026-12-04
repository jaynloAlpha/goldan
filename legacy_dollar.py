"""Freeze the goods-only JAN97=100 broad dollar series before the February 2019 switch."""
from __future__ import annotations

import calendar
import csv
from datetime import date, datetime
from decimal import Decimal
import json
import re

from broad_dollar import BASE, ROOT, cached, month_ends, parse_release, plain, select_observation


def parse_legacy_release(page: str) -> tuple[date, list[tuple[date, Decimal]]]:
    if not re.search(r"<pre(?:\s|>)", page, re.I):
        return parse_release(page, series_base="JAN97=100")

    # Reports through May 2011 use aligned text. Holidays leave a column blank.
    header = re.search(r"(?im)^.*COUNTRY\s+UNIT[^\r\n]*", page)
    row = re.search(r"(?im)^\s*1\)\s*BROAD\s+JAN97=100[^\r\n]*", page)
    release = re.search(r"Release Date:\s*([A-Za-z]+\s+\d{1,2},\s*\d{4})", plain(page), re.I)
    if not header or not row or not release:
        raise ValueError("Missing fixed-width legacy H.10 table or release date")
    published = datetime.strptime(release[1], "%B %d, %Y").date()
    columns = list(re.finditer(r"([A-Za-z]{3})\.?\s*(\d{1,2})", header[0]))
    if len(columns) != 5:
        raise ValueError(f"Unexpected weekday columns in {published} H.10")
    observations = []
    for value in re.finditer(r"\d+\.\d+", row[0].lstrip("\r\n")):
        column = min(columns, key=lambda field: abs(value.end() - field.end()))
        if abs(value.end() - column.end()) >= 6:
            raise ValueError(f"Misaligned JAN97=100 observation in {published} H.10")
        month = list(calendar.month_abbr).index(column[1].title())
        observed = date(published.year - int(month > published.month), month, int(column[2]))
        if not 0 <= (published - observed).days <= 21 or (observations and observed <= observations[-1][0]):
            raise ValueError(f"Unexpected observation {observed} in {published} H.10")
        observations.append((observed, Decimal(value[0])))
    return published, observations


def month_row(end: date, stamps: list[str]) -> dict:
    observed, value, published, url = select_observation(end, stamps, parse_legacy_release)
    return {"date": end, "broad_dollar": value, "broad_dollar_observed": observed,
            "broad_dollar_published": published, "source": url}


def main():
    releases = json.loads(cached("releaseDates.json", BASE + "releaseDates.json"))
    stamps = sorted({d for year in releases for m in year["Months"] for d in m["Dates"]}, reverse=True)
    rows = [month_row(end, stamps) for end in month_ends(date(2010, 8, 1), date(2019, 1, 31))]
    path = ROOT / "datasets" / "broad_dollar_legacy.csv"
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)
    print(f"{path}: {len(rows)} months, {rows[0]['date']} to {rows[-1]['date']}")


if __name__ == "__main__":
    main()
