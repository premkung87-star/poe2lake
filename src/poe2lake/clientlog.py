"""Ingest the game's Client.txt log incrementally.

Reading the log file is the method GGG's third-party policy allows: this module
only reads a file the game has already written, and never touches the game.
"""

import hashlib
import os
import re
from datetime import UTC, datetime
from pathlib import Path

import duckdb

# 2026/12/12 14:03:11 123456789 a1b2c3d4 [INFO Client 1234] : You have entered Clearfell.
PREFIX = re.compile(
    r"^(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}) (\d+) \S+ \[(\w+) Client (\d+)\] ?(.*)$"
)
CHUNK_BYTES = 8 * 1024 * 1024

# Where Client.txt may live. The native macOS PoE2 client shipped on 2026-12-11
# and its log path is not yet documented; these are guesses from PoE1 and the
# Steam layout. Set POE2_CLIENT_LOG to override.
CANDIDATE_PATHS = [
    "~/Library/Caches/com.GGG.PathOfExile2/Logs/Client.txt",
    "~/Library/Application Support/Path of Exile 2/logs/Client.txt",
    "~/Library/Application Support/Path of Exile 2/Cache/Logs/Client.txt",
    "/Volumes/*/SteamLibrary/steamapps/common/Path of Exile 2/logs/Client.txt",
    "~/Library/Application Support/Steam/steamapps/common/Path of Exile 2/logs/Client.txt",
]


def find_client_log() -> Path | None:
    if env := os.environ.get("POE2_CLIENT_LOG"):
        return Path(env).expanduser()
    for pattern in CANDIDATE_PATHS:
        expanded = Path(pattern).expanduser()
        matches = sorted(Path("/").glob(str(expanded).lstrip("/"))) if "*" in pattern else [expanded]
        for path in matches:
            if path.is_file():
                return path
    return None


def parse_line(line: str) -> tuple[datetime | None, int | None, str | None, int | None, str | None]:
    m = PREFIX.match(line)
    if not m:
        return None, None, None, None, None
    stamp, tick, level, pid, message = m.groups()
    return datetime.strptime(stamp, "%Y/%m/%d %H:%M:%S"), int(tick), level, int(pid), message


def source_id_of(path: Path) -> str | None:
    """Hash of the first line: stable while the file grows, new if it is replaced."""
    with path.open("rb") as f:
        first = f.readline(4096)
    return hashlib.sha256(first).hexdigest()[:16] if first.endswith(b"\n") else None


def ingest(con: duckdb.DuckDBPyConnection, path: Path) -> int:
    """Load complete lines appended since the last run. Returns lines loaded."""
    source_id = source_id_of(path)
    if source_id is None:
        return 0
    row = con.execute("SELECT bytes_read FROM ops.log_cursor WHERE source_id = ?", [source_id]).fetchone()
    offset = row[0] if row else 0
    if offset > path.stat().st_size:
        offset = 0

    loaded = 0
    with path.open("rb") as f:
        f.seek(offset)
        while True:
            chunk = f.read(CHUNK_BYTES)
            if not chunk:
                break
            end = chunk.rfind(b"\n")
            if end == -1:
                break  # an incomplete last line: wait for the game to finish writing it
            complete = chunk[: end + 1]
            f.seek(offset + len(complete))

            rows = []
            pos = offset
            for raw in complete.splitlines(keepends=True):
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if text:
                    rows.append((source_id, pos, *parse_line(text), text))
                pos += len(raw)

            con.execute("BEGIN")
            try:
                if rows:
                    con.executemany(
                        "INSERT OR IGNORE INTO raw.client_log_line VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
                    )
                offset += len(complete)
                con.execute(
                    "INSERT OR REPLACE INTO ops.log_cursor VALUES (?, ?, ?, ?)",
                    [source_id, str(path), offset, datetime.now(UTC)],
                )
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
            loaded += len(rows)
    return loaded
