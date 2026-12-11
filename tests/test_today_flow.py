"""Alur penuh: daily membuat file di today/, sync memindahkannya dan mencatat hasilnya."""
from datetime import date, timedelta

from typer.testing import CliRunner

from cpt.cli import app
from cpt.store import read_jsonl
from cpt.sync import run_sync
from cpt import today as T
from tests.test_lc_cli import CAT, setup_ws
from tests.test_sync_lc import FakeCF, lc_adapter, ws_for

runner = CliRunner()


def test_daily_creates_files_and_respects_toggle(tmp_path, monkeypatch):
    setup_ws(tmp_path, monkeypatch)
    r = runner.invoke(app, ["daily", "--platform", "lc"])
    assert r.exit_code == 0 and "file kerja: today/leetcode/" in r.output
    files = [p for p in (tmp_path / "today").rglob("*.cpp")]
    assert len(files) == 3 and all("cpt:begin" in p.read_text(encoding="utf-8") for p in files)
    again = runner.invoke(app, ["daily", "--platform", "lc"])  # idempoten di hari yang sama
    assert again.exit_code == 0 and len(list((tmp_path / "today").rglob("*.cpp"))) == 3
    (tmp_path / "cpt.toml").write_text("[daily]\ncreate_files = false\n", encoding="utf-8")
    import shutil
    shutil.rmtree(tmp_path / "today")
    assert runner.invoke(app, ["daily", "--platform", "lc"]).exit_code == 0
    assert not (tmp_path / "today").exists()


def test_sync_moves_verified_and_manual_and_counts_them(tmp_path):
    ws = ws_for(tmp_path, '[accounts]\nleetcode = ["budi"]\n')
    from cpt.models import Problem
    p1 = Problem(platform="lc", id="lc:1", name="p1", slug="p1", difficulty="Easy", tags=["Array"])
    p2 = Problem(platform="lc", id="lc:2", name="p2", slug="p2", difficulty="Medium", tags=["Array"])
    T.create_files(tmp_path, [p1, p2], date.today())
    manual = tmp_path / "today" / "leetcode" / "1.p1.cpp"
    manual.write_text(manual.read_text(encoding="utf-8").replace("status: belum", "status: done"), encoding="utf-8")
    rep = run_sync(ws, FakeCF(), lc_adapter(tmp_path, recent=[(7, "p2")]))  # p2 AC lewat API, p1 manual
    assert len(rep.today.moved) == 2
    assert (tmp_path / "leetcode" / "1.p1.cpp").is_file() and (tmp_path / "leetcode" / "2.p2.cpp").is_file()
    rows = {r["id"]: r for r in read_jsonl(tmp_path / ".cptrack" / "solved.jsonl")}
    assert rows["lc:2"]["verified"] and rows["lc:2"]["file"] == "leetcode/2.p2.cpp"
    assert not rows["lc:1"]["verified"] and rows["lc:1"]["file"] == "leetcode/1.p1.cpp"  # manual: tercatat, bukan terverifikasi
    again = run_sync(ws, FakeCF(), lc_adapter(tmp_path, recent=[(7, "p2")]))
    assert not again.today.moved  # idempoten


def test_sync_cleans_yesterdays_unfinished(tmp_path):
    ws = ws_for(tmp_path, '[accounts]\nleetcode = ["budi"]\n')
    from cpt.models import Problem
    p1 = Problem(platform="lc", id="lc:1", name="p1", slug="p1", difficulty="Easy")
    p2 = Problem(platform="lc", id="lc:2", name="p2", slug="p2", difficulty="Medium")
    y = date.today() - timedelta(days=1)
    T.create_files(tmp_path, [p1, p2], y)
    f2 = tmp_path / "today" / "leetcode" / "2.p2.cpp"
    f2.write_text(f2.read_text(encoding="utf-8") + "// separuh\n", encoding="utf-8")
    rep = run_sync(ws, FakeCF(), lc_adapter(tmp_path))
    assert rep.today.removed == ["today/leetcode/1.p1.cpp"] and len(rep.today.archived) == 1
    assert (tmp_path / "scratch" / "belum-selesai" / y.isoformat() / "leetcode" / "2.p2.cpp").is_file()
    assert not [r for r in read_jsonl(tmp_path / ".cptrack" / "solved.jsonl")]  # belum selesai ≠ dikerjakan
