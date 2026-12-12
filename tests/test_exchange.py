import gzip
import json
from pathlib import Path

import httpx
import pytest

from poe2lake import exchange
from poe2lake.db import connect

EX, DIV = "Metadata/Items/Currency/CurrencyAddModToRare", "Metadata/Items/Currency/CurrencyModValues"
HOUR_A = 1797048000

# Shape copied from a real response for 2026-12-12 06:00Z, trimmed to one market.
PAYLOAD = {
    "next_change_id": HOUR_A + 3600,
    "markets": [{
        "league": "Conquerors of Wraeclast",
        "market_id": f"{DIV}|{EX}",
        "market_pair": [DIV, EX],
        "volume_traded": {DIV: 1095, EX: 43140},
        "lowest_stock": {DIV: 14, EX: 673},
        "highest_stock": {DIV: 46, EX: 2325},
        "lowest_ratio": {DIV: 1, EX: 44},
        "highest_ratio": {DIV: 1, EX: 35},
    }],
}


@pytest.fixture
def con():
    with connect(Path(":memory:")) as c:
        yield c


def test_store_hour_lands_raw_file_and_rows(con, tmp_path):
    assert exchange.store_hour(con, HOUR_A, PAYLOAD, tmp_path) == 1
    with gzip.open(tmp_path / f"{HOUR_A}.json.gz", "rt") as f:
        assert json.load(f) == PAYLOAD
    row = con.execute(
        "SELECT base_short, quote_short, volume_base, volume_quote,"
        " quote_per_base_at_lowest, quote_per_base_at_highest, round(quote_per_base_traded, 2) FROM core.exchange_rate"
    ).fetchone()
    assert row == ("CurrencyModValues", "CurrencyAddModToRare", 1095, 43140, 44.0, 35.0, 39.4)


def test_store_hour_twice_keeps_one_copy(con, tmp_path):
    exchange.store_hour(con, HOUR_A, PAYLOAD, tmp_path)
    exchange.store_hour(con, HOUR_A, PAYLOAD, tmp_path)
    assert con.execute("SELECT count(*) FROM raw.exchange_market").fetchone() == (1,)


def test_never_requests_an_unsettled_hour():
    now = HOUR_A + 5 * 3600 + 120  # 07:02 past HOUR_A+5h
    assert exchange.latest_settled_hour(now) == HOUR_A + 3 * 3600


def test_sync_fetches_only_missing_hours(con, tmp_path):
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(int(request.url.path.rsplit("/", 1)[1]))
        return httpx.Response(200, json=PAYLOAD)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    exchange.store_hour(con, HOUR_A + 3600, PAYLOAD, tmp_path)
    n = exchange.sync(con, since=HOUR_A, until=HOUR_A + 2 * 3600, raw_dir=tmp_path,
                      client=client, pause=0, log=lambda _: None)
    assert n == 2
    assert requested == [HOUR_A, HOUR_A + 2 * 3600]
    assert exchange.sync(con, since=HOUR_A, until=HOUR_A + 2 * 3600, raw_dir=tmp_path,
                         client=client, pause=0, log=lambda _: None) == 0
