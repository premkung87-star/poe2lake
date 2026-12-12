"""poe2lake command line."""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from poe2lake import clientlog, exchange, gameexit, publish
from poe2lake.db import DEFAULT_DATA_DIR, connect

# Conquerors of Wraeclast (PoE2 1.0) launched on 2026-12-11. Start the day before.
DEFAULT_SINCE = "2026-12-10T00:00:00+00:00"


def _cmd_exchange(args) -> int:
    since = int(datetime.fromisoformat(args.since).timestamp())
    with connect(args.db) as con:
        n = exchange.sync(con, since=since, raw_dir=args.data_dir / "raw" / "exchange")
    print(f"exchange: fetched {n} new hour(s)")
    return 0


def _cmd_log(args) -> int:
    path = Path(args.path).expanduser() if args.path else clientlog.find_client_log()
    if path is None or not path.is_file():
        print("log: Client.txt not found. Launch the game once, or pass --path / set POE2_CLIENT_LOG.",
              file=sys.stderr)
        return 1
    with connect(args.db) as con:
        n = clientlog.ingest(con, path)
        print(f"log: loaded {n} new line(s) from {path}")
        if Path(gameexit.LOG_BINARY).exists() and (since := gameexit.default_since(con)):
            n = gameexit.ingest(con, gameexit.read_records(since))
            print(f"log: loaded {n} new game exit(s) from the macOS unified log")
    return 0


def _cmd_publish(args) -> int:
    since = int(datetime.fromisoformat(args.since).timestamp())
    with connect(args.db) as con:
        publish.publish(con, publish.HuggingFaceHub(), args.repo, since=since, data_dir=args.data_dir)
    return 0


def _cmd_status(args) -> int:
    with connect(args.db) as con:
        hours, first, last = con.execute(
            "SELECT count(*), min(change_id), max(change_id) FROM ops.exchange_hour").fetchone()
        span = (f"{datetime.fromtimestamp(first, UTC):%Y-%m-%d %H:%M}Z .. "
                f"{datetime.fromtimestamp(last, UTC):%Y-%m-%d %H:%M}Z") if hours else "none"
        print(f"exchange hours: {hours} ({span})")
        lines, = con.execute("SELECT count(*) FROM raw.client_log_line").fetchone()
        print(f"log lines: {lines}")
        for event_type, n in con.execute(
            "SELECT event_type, count(*) FROM core.client_event GROUP BY 1 ORDER BY 2 DESC").fetchall():
            print(f"  {event_type}: {n}")
        sessions, crashes = con.execute(
            "SELECT count(*), count(*) FILTER (crashed) FROM core.play_session").fetchone()
        print(f"play sessions: {sessions}, crashed: {crashes}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="poe2lake")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--db", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("exchange", help="fetch hourly currency-exchange snapshots")
    p.add_argument("--since", default=DEFAULT_SINCE, help="ISO timestamp, default: league start")
    p.set_defaults(func=_cmd_exchange)

    p = sub.add_parser("log", help="ingest new lines from Client.txt")
    p.add_argument("--path", help="path to Client.txt (default: auto-detect)")
    p.set_defaults(func=_cmd_log)

    p = sub.add_parser("publish", help="update the public Hugging Face dataset (needs HF_TOKEN)")
    p.add_argument("--repo", required=True, help="dataset repo id, for example you/poe2-currency-exchange")
    p.add_argument("--since", default=DEFAULT_SINCE, help="ISO timestamp used when the dataset is empty")
    p.set_defaults(func=_cmd_publish)

    sub.add_parser("status", help="show what the lake holds").set_defaults(func=_cmd_status)

    args = parser.parse_args(argv)
    args.db = args.db or args.data_dir / "poe2.duckdb"
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
