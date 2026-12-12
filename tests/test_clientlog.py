"""The sample log is synthetic, written in the documented Client.txt format."""

import shutil
from pathlib import Path

import pytest

from poe2lake import clientlog
from poe2lake.db import connect

SAMPLE = Path(__file__).parent / "fixtures" / "Client.sample.txt"


@pytest.fixture
def con():
    with connect(Path(":memory:")) as c:
        yield c


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "Client.txt"
    shutil.copy(SAMPLE, path)
    return path


def events(con):
    return con.execute(
        "SELECT event_type, zone_name, area_code, area_level, character_name, character_class, character_level"
        " FROM core.client_event ORDER BY byte_offset"
    ).fetchall()


def test_parses_game_events_and_ignores_chat_that_imitates_them(con, log):
    assert clientlog.ingest(con, log) == 11
    assert events(con) == [
        ("instance_connect", None, None, None, None, None, None),
        ("area_generated", None, "G1_1", 1, None, None, None),
        ("zone_entered", "The Riverbank", None, None, None, None, None),
        ("level_up", None, None, None, "NewbieExile", "Warrior", 2),
        ("death", None, None, None, "NewbieExile", None, None),
        ("area_generated", None, "G1_town", 2, None, None, None),
        ("zone_entered", "Clearfell Encampment", None, None, None, None, None),
        ("level_up", None, None, None, "NewbieExile", "Blood Mage", 3),
    ]


def test_rerun_loads_nothing_new(con, log):
    clientlog.ingest(con, log)
    assert clientlog.ingest(con, log) == 0
    assert con.execute("SELECT count(*) FROM raw.client_log_line").fetchone() == (11,)


def test_waits_for_a_partly_written_line(con, log):
    clientlog.ingest(con, log)
    with log.open("a") as f:
        f.write("2026/12/12 21:00:00 3600000 a1b2c3 [INFO Client 4242] : You have ent")
    assert clientlog.ingest(con, log) == 0
    with log.open("a") as f:
        f.write("ered The Grelwood.\n")
    assert clientlog.ingest(con, log) == 1
    assert events(con)[-1][1] == "The Grelwood"


def test_a_replaced_log_is_a_new_source(con, log):
    clientlog.ingest(con, log)
    log.write_text("2026/12/13 09:00:00 1 ff [INFO Client 77] : You have entered Clearfell.\n")
    assert clientlog.ingest(con, log) == 1
    assert con.execute("SELECT count(DISTINCT source_id) FROM raw.client_log_line").fetchone() == (2,)


def test_one_session_per_game_launch(con, log):
    clientlog.ingest(con, log)
    assert con.execute("SELECT pid, minutes, log_lines FROM core.play_session").fetchall() == [(4242, 30.0, 11)]
