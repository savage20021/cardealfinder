"""Download a public Australian postcode -> lat/long dataset so the
matching engine can post-filter listings by distance.

Usage:  python scripts/download_postcodes.py

Writes data/au_postcodes.csv with columns: postcode,lat,long.
Source: Matthew Proctor's public-domain australian_postcodes dataset.
"""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

import httpx

URL = "https://www.matthewproctor.com/Content/postcodes/australian_postcodes.csv"
OUT = Path(__file__).resolve().parent.parent / "data" / "au_postcodes.csv"


def main() -> int:
    print(f"Downloading {URL} ...")
    resp = httpx.get(URL, timeout=120, follow_redirects=True)
    resp.raise_for_status()

    reader = csv.DictReader(io.StringIO(resp.text))
    rows = []
    for row in reader:
        pc = (row.get("postcode") or "").strip()
        lat = (row.get("lat") or row.get("Lat") or "").strip()
        lon = (row.get("long") or row.get("Long") or "").strip()
        locality = (row.get("locality") or "").strip()
        state = (row.get("state") or "").strip()
        if pc and lat and lon and lat != "0":
            rows.append({
                "postcode": pc.zfill(4),
                "locality": locality.title(),
                "state": state.upper(),
                "lat": lat,
                "long": lon,
            })

    if not rows:
        print("No usable rows found — dataset format may have changed.")
        return 1

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["postcode", "locality", "state", "lat", "long"]
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} postcodes to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
