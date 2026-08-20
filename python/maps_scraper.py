"""Google Maps / local business scraper built on the Scrapeless Scraper API.

Extracts the Google local pack (the "map results" block) as structured JSON:
business name, category, rating, review count, price level, phone, hours.

Usage:
    export SCRAPELESS_API_KEY=your_key
    python maps_scraper.py "plumbers in Austin, TX"
    python maps_scraper.py "coffee shops in San Francisco" --pages 3 --csv out.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Iterator

ENDPOINT = "https://api.scrapeless.com/api/v1/scraper/request"
ACTOR = "scraper.google.search"

# The local pack returns 20 places per request and ignores `num`.
# Additional pages come from the `start` offset.
PAGE_SIZE = 20
MAX_RETRIES = 4
RETRY_BACKOFF_SECONDS = 2
REQUEST_TIMEOUT_SECONDS = 180

# The actor also returns place_id, lsig, thumbnail and gps_coordinates for local
# results, but leaves them empty — they are dropped here rather than shipped blank.
# See "Field coverage" in the README.
CSV_COLUMNS = (
    "position",
    "title",
    "type",
    "rating",
    "reviews",
    "price",
    "phone",
    "hours",
    "address",
    "extensions",
    "phone_note",
)

# The actor sometimes puts opening hours or a service label in `phone`
# ("Closes 6 PM", "Online estimates"). Keep only locale-neutral phone-shaped
# values there: optional leading +, then Unicode decimal digits,
# spacing/punctuation, with at least this many digits. Anything else moves to
# `phone_note`.
MIN_PHONE_DIGITS = 7
PHONE_SHAPE = re.compile(r"^\+?[\d\s()./-]+$")


class ScrapelessError(RuntimeError):
    """Raised when the API cannot be reached or returns an unusable response."""


def _api_key() -> str:
    key = os.environ.get("SCRAPELESS_API_KEY") or os.environ.get("SCRAPELESS_KEY")
    if not key:
        raise ScrapelessError(
            "SCRAPELESS_API_KEY is not set. Get a key at "
            "https://app.scrapeless.com/passport/register and see .env.example"
        )
    return key


def _post(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    """POST with backoff. The API returns sporadic 400s that succeed on retry."""
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-api-token": api_key},
    )
    last_error: str = ""
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            last_error = f"HTTP {error.code}: {error.read().decode('utf-8', 'replace')[:200]}"
            if error.code not in (400, 408, 429, 500, 502, 503, 504):
                raise ScrapelessError(last_error) from error
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            last_error = f"{type(error).__name__}: {error}"

        if attempt < MAX_RETRIES - 1:
            time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))

    raise ScrapelessError(f"Failed after {MAX_RETRIES} attempts. Last error: {last_error}")


def _clean(value: Any) -> Any:
    """The actor pads several string fields with a leading space."""
    return value.strip() if isinstance(value, str) else value


def _split_contact(value: Any) -> dict[str, Any]:
    """Keep a phone-shaped value in `phone`; route other text to `phone_note`."""
    if not isinstance(value, str) or not value:
        return {"phone": value or None, "phone_note": None}
    if PHONE_SHAPE.fullmatch(value) and sum(character.isdigit() for character in value) >= MIN_PHONE_DIGITS:
        return {"phone": value, "phone_note": None}
    return {"phone": None, "phone_note": value}


def normalize_place(place: dict[str, Any]) -> dict[str, Any]:
    """Flatten one place into a stable, whitespace-clean record."""
    return {
        "position": place.get("position"),
        "title": _clean(place.get("title")),
        "type": _clean(place.get("type")),
        "rating": place.get("rating"),
        "reviews": place.get("reviews"),
        "reviews_original": _clean(place.get("reviews_original")),
        "price": _clean(place.get("price")),
        **_split_contact(_clean(place.get("phone"))),
        "hours": _clean(place.get("hours")),
        "address": _clean(place.get("address")),
        "extensions": [_clean(item) for item in place.get("extensions") or []],
    }


def fetch_page(query: str, start: int, api_key: str) -> list[dict[str, Any]]:
    """Fetch one page of local results. `tbm=lcl` selects the local pack."""
    payload: dict[str, Any] = {"actor": ACTOR, "input": {"q": query, "tbm": "lcl"}}
    if start:
        payload["input"]["start"] = start

    body = _post(payload, api_key)
    result = body.get("result", body)
    local = result.get("local_results") or {}
    places = local.get("places") if isinstance(local, dict) else local
    return places or []


def scrape(query: str, pages: int = 1) -> Iterator[dict[str, Any]]:
    """Yield deduplicated places across `pages`. Consecutive pages can repeat a row."""
    api_key = _api_key()
    seen: set[tuple[Any, Any]] = set()

    for page_index in range(pages):
        places = fetch_page(query, page_index * PAGE_SIZE, api_key)
        if not places:
            print(f"  page {page_index + 1}: no results, stopping", file=sys.stderr)
            return

        fresh = 0
        for place in places:
            record = normalize_place(place)
            # dedup on the raw contact string, so a row does not become "new"
            # merely because its non-phone text moved to phone_note
            identity = (record["title"], record["phone"] or record["phone_note"])
            if identity in seen:
                continue
            seen.add(identity)
            fresh += 1
            yield record

        print(f"  page {page_index + 1}: {len(places)} places, {fresh} new", file=sys.stderr)


def write_csv(rows: list[dict[str, Any]], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "extensions": "; ".join(row["extensions"])})


def main() -> int:
    parser = argparse.ArgumentParser(description="Scrape Google Maps local results via Scrapeless.")
    parser.add_argument("query", help='Search query, e.g. "plumbers in Austin, TX"')
    parser.add_argument("--pages", type=int, default=1, help="Pages to fetch (20 results each)")
    parser.add_argument("--out", help="Write JSON to this path instead of stdout")
    parser.add_argument("--csv", help="Also write a flat CSV to this path")
    args = parser.parse_args()

    print(f'Scraping local results for "{args.query}"...', file=sys.stderr)
    try:
        rows = list(scrape(args.query, args.pages))
    except ScrapelessError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    payload = {"query": args.query, "count": len(rows), "places": rows}
    text = json.dumps(payload, indent=2, ensure_ascii=False)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
        print(f"wrote {len(rows)} places to {args.out}", file=sys.stderr)
    else:
        print(text)

    if args.csv:
        write_csv(rows, args.csv)
        print(f"wrote CSV to {args.csv}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
