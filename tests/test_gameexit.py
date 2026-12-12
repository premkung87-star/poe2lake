"""Records copied from `log show --style ndjson` on macOS, trimmed to the fields used."""

import shutil
from datetime import datetime
from pathlib import Path

import pytest

from poe2lake import clientlog, gameexit
from poe2lake.db import connect

SAMPLE = Path(__file__).parent / "fixtures" / "Client.sample.txt"
LABEL = "gui/501/application.com.GGG.PathOfExile2.87706.87720"


def record(pid, timestamp, message):
    return {"timestamp": timestamp, "subsystem": f"{LABEL} [{pid}]", "eventMessage": message}


CRASH = record(4242, "2026-12-12 20:30:05.803450+0700",
               "exited due to SIGSEGV | sent by exc handler[4242], ran for 1805000ms")
ABORT = record(11880, "2026-12-12 17:58:43.370525+0700",
               "exited due to SIGABRT | sent by Path of Exile 2[11880], ran for 1778039ms")
CLEAN = record(8943, "2026-12-12 15:29:49.455393+0700", "exited due to exit(0), ran for 4557ms")


@pytest.fixture
def con():
    with connect(Path(":memory:")) as c:
        yield c


def test_parses_crash_abort_and_clean_exit():
    assert gameexit.parse_record(CRASH) == {
        "pid": 4242, "exited_at": datetime(2026, 12, 12, 20, 30, 5, 803450),
        "signal": "SIGSEGV", "exit_code": None, "sent_by": "exc handler[4242]", "ran_for_ms": 1805000,
    }
    assert gameexit.parse_record(ABORT)["signal"] == "SIGABRT"
    assert gameexit.parse_record(CLEAN) == {
        "pid": 8943, "exited_at": datetime(2026, 12, 12, 15, 29, 49, 455393),
        "signal": None, "exit_code": 0, "sent_by": None, "ran_for_ms": 4557,
    }


def test_ignores_records_that_are_not_exits():
    assert gameexit.parse_record(record(1, "2026-12-12 20:30:05.0+0700", "service state: exited")) is None
    assert gameexit.parse_record({"count": 0, "finished": 1}) is None


def test_ingest_is_idempotent(con):
    assert gameexit.ingest(con, [CRASH, CLEAN]) == 2
    assert gameexit.ingest(con, [CRASH, CLEAN]) == 0


def test_play_session_reports_how_the_game_exited(con, tmp_path):
    log = tmp_path / "Client.txt"
    shutil.copy(SAMPLE, log)
    clientlog.ingest(con, log)
    query = "SELECT pid, exit_signal, crashed FROM core.play_session"

    assert con.execute(query).fetchall() == [(4242, None, None)]  # exit not seen yet
    gameexit.ingest(con, [CRASH])
    assert con.execute(query).fetchall() == [(4242, "SIGSEGV", True)]


def test_exit_long_after_the_log_ends_belongs_to_another_process(con, tmp_path):
    log = tmp_path / "Client.txt"
    shutil.copy(SAMPLE, log)
    clientlog.ingest(con, log)
    gameexit.ingest(con, [record(4242, "2026-12-13 09:00:00.0+0700", "exited due to exit(0), ran for 5ms")])
    assert con.execute("SELECT crashed FROM core.play_session").fetchall() == [(None,)]
