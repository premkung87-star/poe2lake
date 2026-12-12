"""Record how each game process exited, from the macOS unified log.

Client.txt stops mid-line when the client crashes, so it cannot tell a crash
from a quit. launchd logs the exit of every app it launched, with the signal
or exit code. This reads that system log; it never touches the game.
"""

import json
import re
import subprocess
from collections.abc import Iterable, Iterator
from datetime import datetime

import duckdb

LOG_BINARY = "/usr/bin/log"

# launchd puts the job label and pid in `subsystem`, the outcome in `eventMessage`:
#   gui/501/application.com.GGG.PathOfExile2.87706.87720 [9491]
#   exited due to SIGSEGV | sent by exc handler[9491], ran for 5931393ms
PREDICATE = 'subsystem CONTAINS "com.GGG.PathOfExile2" AND eventMessage BEGINSWITH "exited due to "'
PID = re.compile(r"\[(\d+)\]$")
EXIT = re.compile(
    r"^exited due to (?:exit\((?P<code>-?\d+)\)|(?P<signal>SIG\w+))"
    r"(?: \| sent by (?P<sent_by>.+?))?, ran for (?P<ran_for>\d+)ms$"
)


def parse_record(rec: dict) -> dict | None:
    exit_match = EXIT.match(rec.get("eventMessage", ""))
    pid_match = PID.search(rec.get("subsystem", ""))
    if not (exit_match and pid_match):
        return None
    # `log show` prints local wall-clock time, the same clock Client.txt uses.
    exited_at = datetime.strptime(rec["timestamp"], "%Y-%m-%d %H:%M:%S.%f%z").replace(tzinfo=None)
    code = exit_match["code"]
    return {
        "pid": int(pid_match[1]),
        "exited_at": exited_at,
        "signal": exit_match["signal"],
        "exit_code": int(code) if code is not None else None,
        "sent_by": exit_match["sent_by"],
        "ran_for_ms": int(exit_match["ran_for"]),
    }


def read_records(since: datetime) -> Iterator[dict]:
    """Exit records since `since` (local time). The system keeps them for a few days only."""
    out = subprocess.run(
        [LOG_BINARY, "show", "--style", "ndjson", "--start", f"{since:%Y-%m-%d %H:%M:%S}",
         "--predicate", PREDICATE],
        capture_output=True, text=True, check=True,
    ).stdout
    for line in out.splitlines():
        if line.strip():
            yield json.loads(line)


def ingest(con: duckdb.DuckDBPyConnection, records: Iterable[dict]) -> int:
    rows = [r for r in map(parse_record, records) if r is not None]
    before, = con.execute("SELECT count(*) FROM raw.game_exit").fetchone()
    con.executemany(
        "INSERT OR IGNORE INTO raw.game_exit VALUES (?, ?, ?, ?, ?, ?)",
        [(r["pid"], r["exited_at"], r["signal"], r["exit_code"], r["sent_by"], r["ran_for_ms"])
         for r in rows],
    )
    after, = con.execute("SELECT count(*) FROM raw.game_exit").fetchone()
    return after - before


def default_since(con: duckdb.DuckDBPyConnection) -> datetime | None:
    """Resume from the last exit seen, else from the first log line."""
    since, = con.execute(
        "SELECT coalesce((SELECT max(exited_at) FROM raw.game_exit),"
        " (SELECT min(logged_at) FROM raw.client_log_line))"
    ).fetchone()
    return since
