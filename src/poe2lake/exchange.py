"""Collect hourly PoE2 currency-exchange snapshots from GGG's public CDN.

Each hour has a stable URL, https://web.poecdn.com/api/currency-exchange/poe2/<change_id>,
where change_id is a Unix timestamp on the hour. Past hours are immutable and
cached, so the collector can backfill any range and re-running it is safe.
"""

import gzip
import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import httpx

BASE_URL = "https://web.poecdn.com/api/currency-exchange/poe2"
USER_AGENT = "poe2lake/0.1 (personal open-source data project)"
HOUR = 3600
# A snapshot is requested only once its hour is this far in the past, so the
# collector never asks for (and never lets a CDN cache) an hour still in progress.
SETTLE_SECONDS = 2 * HOUR
REQUEST_PAUSE_SECONDS = 0.5


def floor_hour(ts: int) -> int:
    return ts - ts % HOUR


def latest_settled_hour(now: int | None = None) -> int:
    now = int(time.time()) if now is None else now
    return floor_hour(now - SETTLE_SECONDS)


def pending_hours(con: duckdb.DuckDBPyConnection, since: int, until: int) -> Iterator[int]:
    """Hours in [since, until] not yet fetched, oldest first."""
    done = {row[0] for row in con.execute(
        "SELECT change_id FROM ops.exchange_hour WHERE change_id BETWEEN ? AND ?", [since, until]
    ).fetchall()}
    for hour in range(floor_hour(since), until + 1, HOUR):
        if hour not in done:
            yield hour


def market_rows(change_id: int, payload: dict) -> list[tuple]:
    rows = []
    for m in payload.get("markets", []):
        base, quote = m["market_pair"]

        def side(field: str, item: str):
            return m.get(field, {}).get(item)

        rows.append((
            change_id, m["league"], m["market_id"], base, quote,
            side("volume_traded", base), side("volume_traded", quote),
            side("lowest_stock", base), side("lowest_stock", quote),
            side("highest_stock", base), side("highest_stock", quote),
            side("lowest_ratio", base), side("lowest_ratio", quote),
            side("highest_ratio", base), side("highest_ratio", quote),
        ))
    return rows


def store_hour(con: duckdb.DuckDBPyConnection, change_id: int, payload: dict, raw_dir: Path) -> int:
    """Land the raw JSON, then replace that hour's rows in one transaction."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{change_id}.json.gz"
    with gzip.open(raw_path, "wt", encoding="utf-8") as f:
        json.dump(payload, f)

    rows = market_rows(change_id, payload)
    con.execute("BEGIN")
    try:
        con.execute("DELETE FROM raw.exchange_market WHERE change_id = ?", [change_id])
        if rows:
            con.executemany(
                "INSERT INTO raw.exchange_market VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows
            )
        con.execute(
            "INSERT OR REPLACE INTO ops.exchange_hour VALUES (?, ?, ?, ?)",
            [change_id, len(rows), str(raw_path), datetime.now(UTC)],
        )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return len(rows)


def fetch_hour(client: httpx.Client, change_id: int) -> dict:
    response = client.get(f"{BASE_URL}/{change_id}")
    response.raise_for_status()
    return response.json()


def sync(
    con: duckdb.DuckDBPyConnection,
    since: int,
    raw_dir: Path,
    until: int | None = None,
    client: httpx.Client | None = None,
    pause: float = REQUEST_PAUSE_SECONDS,
    log=print,
) -> int:
    """Fetch every settled hour from `since` that the lake does not have yet. Returns hours fetched."""
    until = latest_settled_hour() if until is None else until
    own_client = client is None
    client = client or httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60)
    fetched = 0
    try:
        for change_id in pending_hours(con, since, until):
            count = store_hour(con, change_id, fetch_hour(client, change_id), raw_dir)
            fetched += 1
            log(f"{datetime.fromtimestamp(change_id, UTC):%Y-%m-%d %H:%M}Z  {count} markets")
            if pause:
                time.sleep(pause)
    finally:
        if own_client:
            client.close()
    return fetched
