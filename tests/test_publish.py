import shutil
from pathlib import Path

import duckdb
import httpx
import pytest

from poe2lake import publish
from poe2lake.db import connect
from tests.test_exchange import PAYLOAD

DAY1 = "2026-12-12"
T0 = publish.day_start(DAY1)          # 2026-12-12 00:00Z


class FakeHub:
    """A Hugging Face dataset kept in a local folder."""

    def __init__(self, root: Path):
        self.root = root
        self.commits: list[str] = []

    def list_files(self, repo):
        return [str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file()]

    def download(self, repo, filename):
        return self.root / filename

    def upload(self, repo, folder, message):
        shutil.copytree(folder, self.root, dirs_exist_ok=True)
        self.commits.append(message)


def cdn(requested: list[int]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(int(request.url.path.rsplit("/", 1)[1]))
        return httpx.Response(200, json=PAYLOAD)
    return httpx.Client(transport=httpx.MockTransport(handler))


def run(tmp_path: Path, hub: FakeHub, until: int, requested: list[int]) -> list[str]:
    """One CI run: a fresh machine with an empty lake."""
    work = tmp_path / f"run{len(hub.commits)}-{until}"
    with connect(Path(":memory:")) as con:
        return publish.publish(con, hub, "me/poe2", since=T0, data_dir=work, until=until,
                               client=cdn(requested), pause=0, log=lambda _: None)


@pytest.fixture
def hub(tmp_path):
    root = tmp_path / "hub"
    root.mkdir()
    return FakeHub(root)


def hours_in(hub: FakeHub, day: str) -> list[int]:
    path = hub.root / publish.DAY_FILE.format(day=day)
    return [r[0] for r in duckdb.sql(f"SELECT DISTINCT change_id FROM '{path}' ORDER BY 1").fetchall()]


def test_first_run_publishes_every_hour_and_a_card(tmp_path, hub):
    requested = []
    assert run(tmp_path, hub, T0 + 2 * 3600, requested) == [DAY1]
    assert hours_in(hub, DAY1) == [T0, T0 + 3600, T0 + 7200]
    assert "Currency Exchange" in (hub.root / "README.md").read_text()


def test_next_run_on_a_fresh_machine_fetches_only_new_hours(tmp_path, hub):
    run(tmp_path, hub, T0 + 2 * 3600, [])
    requested = []
    run(tmp_path, hub, T0 + 4 * 3600, requested)
    assert requested == [T0 + 3 * 3600, T0 + 4 * 3600]
    assert hours_in(hub, DAY1) == [T0 + h * 3600 for h in range(5)]


def test_nothing_new_makes_no_commit(tmp_path, hub):
    run(tmp_path, hub, T0 + 3600, [])
    assert run(tmp_path, hub, T0 + 3600, []) == []
    assert len(hub.commits) == 1


def test_a_run_crossing_midnight_writes_both_days(tmp_path, hub):
    run(tmp_path, hub, T0 + 23 * 3600, [])
    assert run(tmp_path, hub, T0 + 25 * 3600, []) == [DAY1, "2026-12-13"]
    assert len(hours_in(hub, DAY1)) == 24
    assert len(hours_in(hub, "2026-12-13")) == 2
