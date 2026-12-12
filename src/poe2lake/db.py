"""Open the DuckDB lake and bring its schema and views up to date."""

from importlib.resources import files
from pathlib import Path

import duckdb

DEFAULT_DATA_DIR = Path("data")
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "poe2.duckdb"


def _sql(name: str) -> str:
    return files("poe2lake.sql").joinpath(name).read_text()


def connect(db_path: Path = DEFAULT_DB_PATH) -> duckdb.DuckDBPyConnection:
    """Open the lake. Creating it if missing, and rebuilding views, are both idempotent."""
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute(_sql("schema.sql"))
    con.execute(_sql("views.sql"))
    return con
