"""Publish the public market data as daily Parquet files to a Hugging Face dataset.

The dataset itself is the only state: each run downloads the newest published
day, fetches every hour after it, and re-uploads the days it touched. A run can
therefore start on an empty machine (a CI runner) and be repeated safely.
"""

import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from importlib.resources import files
from pathlib import Path
from typing import Protocol

import duckdb
import httpx

from poe2lake import exchange

DAY_FILE = "exchange/day={day}/data.parquet"
DAY_PATTERN = re.compile(r"^exchange/day=(\d{4}-\d{2}-\d{2})/data\.parquet$")
DAY = 86400


class Hub(Protocol):
    def list_files(self, repo: str) -> list[str]: ...
    def download(self, repo: str, filename: str) -> Path: ...
    def upload(self, repo: str, folder: Path, message: str) -> None: ...


class HuggingFaceHub:
    """Hub backed by huggingface.co. Reads the write token from HF_TOKEN."""

    def __init__(self, token: str | None = None):
        from huggingface_hub import HfApi

        self.token = token or os.environ.get("HF_TOKEN")
        self.api = HfApi(token=self.token)

    def list_files(self, repo: str) -> list[str]:
        from huggingface_hub.errors import RepositoryNotFoundError

        try:
            return self.api.list_repo_files(repo, repo_type="dataset")
        except RepositoryNotFoundError:
            return []

    def download(self, repo: str, filename: str) -> Path:
        from huggingface_hub import hf_hub_download

        return Path(hf_hub_download(repo, filename, repo_type="dataset", token=self.token))

    def upload(self, repo: str, folder: Path, message: str) -> None:
        self.api.create_repo(repo, repo_type="dataset", exist_ok=True)
        self.api.upload_folder(repo_id=repo, folder_path=folder, repo_type="dataset", commit_message=message)


def day_start(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())


def latest_published_day(repo_files: list[str]) -> str | None:
    days = [m.group(1) for f in repo_files if (m := DAY_PATTERN.match(f))]
    return max(days, default=None)


def export_day(con: duckdb.DuckDBPyConnection, day: str, out_dir: Path) -> Path:
    path = out_dir / DAY_FILE.format(day=day)
    path.parent.mkdir(parents=True, exist_ok=True)
    start = day_start(day)
    con.execute(
        f"""COPY (
                SELECT * FROM raw.exchange_market
                WHERE change_id >= {start} AND change_id < {start + DAY}
                ORDER BY change_id, league, market_id
            ) TO '{path}' (FORMAT parquet, COMPRESSION zstd)"""
    )
    return path


def import_day(con: duckdb.DuckDBPyConnection, path: Path) -> None:
    """Load a published day back into the lake, so sync knows those hours are done."""
    con.execute("BEGIN")
    try:
        con.execute(f"INSERT OR REPLACE INTO raw.exchange_market SELECT * FROM read_parquet('{path}', hive_partitioning = false)")
        con.execute(
            f"""INSERT OR REPLACE INTO ops.exchange_hour
                SELECT change_id, count(*), 'published:{path.name}', now()
                FROM read_parquet('{path}', hive_partitioning = false) GROUP BY change_id"""
        )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def days_between(first: int, last: int) -> list[str]:
    d, end = datetime.fromtimestamp(first, UTC).date(), datetime.fromtimestamp(last, UTC).date()
    out: list[str] = []
    while d <= end:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def publish(
    con: duckdb.DuckDBPyConnection,
    hub: Hub,
    repo: str,
    since: int,
    data_dir: Path,
    until: int | None = None,
    client: httpx.Client | None = None,
    pause: float = exchange.REQUEST_PAUSE_SECONDS,
    log: Callable[[str], None] = print,
) -> list[str]:
    """Bring the dataset up to date. Returns the days uploaded (empty if nothing was new)."""
    latest = latest_published_day(hub.list_files(repo))
    if latest:
        import_day(con, hub.download(repo, DAY_FILE.format(day=latest)))
        since = max(since, day_start(latest))
        log(f"published up to {latest}; resuming from there")

    fetched = exchange.sync(con, since=since, raw_dir=data_dir / "raw" / "exchange",
                            until=until, client=client, pause=pause, log=log)
    if fetched == 0:
        log("nothing new to publish")
        return []

    last, = con.execute("SELECT max(change_id) FROM raw.exchange_market").fetchone()
    days = days_between(since, last)
    out_dir = data_dir / "publish"
    for day in days:
        export_day(con, day, out_dir)
    (out_dir / "README.md").write_text(files("poe2lake").joinpath("dataset_card.md").read_text())
    hub.upload(repo, out_dir, f"exchange: {fetched} hour(s), days {days[0]}..{days[-1]}")
    log(f"uploaded {len(days)} day file(s) to {repo}")
    return days
