"""daily --more / --replace, sync otomatis dan peringatan sebelum memindahkan file yang sudah diubah."""
from datetime import date, timedelta

import httpx
from typer.testing import CliRunner

from cpt import cli, today as T
from cpt.cli import app
from cpt.sync import SyncReport
from tests.test_lc_cli import CAT, P, setup_ws

runner = CliRunner()
BIG = [P(i, d) for i, d in [(n, ("Easy", "Medium", "Hard")[n % 3]) for n in range(20, 80)]]


def ws_big(tmp_path, monkeypatch):
    t = setup_ws(tmp_path, monkeypatch)
    from cpt.store import write_json
    write_json(t / "lc_problems.json", {"fetched_at": 0, "problems": [p.model_dump() for p in CAT + BIG]})
    return t


def staged_ids(tmp_path):
    return {i.get("id") for _, _, i in T._staged(tmp_path)}


def test_more_adds_new_disjoint_problems(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    assert runner.invoke(app, ["daily", "--platform", "lc"]).exit_code == 0
    first = staged_ids(tmp_path)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    assert r.exit_code == 0, r.output
    both = staged_ids(tmp_path)
    assert len(first) == 3 and len(both) == 6 and first < both  # tambahan, yang lama tetap


def test_replace_removes_untouched_and_never_repeats(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    runner.invoke(app, ["daily", "--platform", "lc"])
    first = staged_ids(tmp_path)
    keep = next(iter(first))
    f = next(p for p, _, i in T._staged(tmp_path) if i["id"] == keep)
    f.write_text(f.read_text(encoding="utf-8") + "// kodeku\n", encoding="utf-8")
    r = runner.invoke(app, ["daily", "--platform", "lc", "--replace"])
    assert r.exit_code == 0 and "diganti:" in r.output
    now = staged_ids(tmp_path)
    assert keep in now and f.is_file()  # yang sudah diubah tidak dihapus
    assert not (first - {keep}) & now  # yang diganti tidak muncul lagi


def test_default_daily_unchanged_without_more(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    runner.invoke(app, ["daily", "--platform", "lc"])
    a = staged_ids(tmp_path)
    runner.invoke(app, ["daily", "--platform", "lc"])
    assert staged_ids(tmp_path) == a


# ---- sync otomatis ----

def with_autosync(monkeypatch, calls, fail=None):
    monkeypatch.setattr(cli, "AUTO_SYNC", True)

    def fake(ws):
        calls.append(1)
        if fail:
            raise fail
        return SyncReport(0, 0, 0, 0, [])
    monkeypatch.setattr(cli, "sync_runner", fake)


def test_more_runs_sync_first_and_no_sync_skips(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    assert runner.invoke(app, ["daily", "--platform", "lc", "--more"]).exit_code == 0 and calls == [1]
    assert runner.invoke(app, ["daily", "--platform", "lc", "--more", "--no-sync"]).exit_code == 0 and calls == [1]
    assert runner.invoke(app, ["daily", "--platform", "lc"]).exit_code == 0 and calls == [1]  # tanpa --more/--ask: tidak sync


def test_sync_failure_falls_back_to_old_data(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    with_autosync(monkeypatch, [], fail=httpx.ConnectError("offline"))
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    assert r.exit_code == 0 and "Sync gagal" in r.output and "leetcode.com/problems" in r.output


def stale_modified(tmp_path):
    from cpt.models import Problem
    p = Problem(platform="lc", id="lc:2", name="x", slug="soal-2", difficulty="Easy")  # lc:1 sudah AC di fixture
    T.create_files(tmp_path, [p], date.today() - timedelta(days=1))
    f = tmp_path / "today" / "leetcode" / "2.soal_2.cpp"
    f.write_text(f.read_text(encoding="utf-8") + "// kodeku\n", encoding="utf-8")
    return f


def test_warning_aborts_when_not_interactive(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    f = stale_modified(tmp_path)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    assert r.exit_code == 1 and "2.soal_2.cpp" in r.output and "--yes" in r.output
    assert not calls and f.is_file()  # tidak sync, file tidak disentuh


def test_warning_yes_flag_proceeds(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    stale_modified(tmp_path)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more", "--yes"])
    assert r.exit_code == 0 and calls == [1]


def test_warning_interactive_confirm(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    stale_modified(tmp_path)
    assert runner.invoke(app, ["daily", "--platform", "lc", "--more"], input="n\n").exit_code == 1 and not calls
    assert runner.invoke(app, ["daily", "--platform", "lc", "--more"], input="y\n").exit_code == 0 and calls == [1]


def test_no_warning_when_nothing_to_move(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])  # today/ kosong
    assert r.exit_code == 0 and "Sync akan memindahkan" not in r.output and calls == [1]
