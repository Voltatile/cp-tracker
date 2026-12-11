"""Regresi temuan reviewer: _pristine ketat, --replace per platform, shown_today.json rusak, catatan harian ditambah."""
import json
from datetime import date, timedelta

from typer.testing import CliRunner

from cpt import cli, today as T
from cpt.cli import app
from cpt.models import Problem
from tests.test_more_flow import ws_big

runner = CliRunner()
D0 = date(2026, 12, 11)
CFP = Problem(platform="cf", id="1950A", contest_id=1950, index="A", name="x", rating=800, tags=["math"])
LCP = Problem(platform="lc", id="lc:1", name="x", slug="two-sum", difficulty="Easy", tags=["Array"])
LCNOURL = Problem(platform="lc", id="lc:1", name="x", slug=None, difficulty="Easy", tags=[])


def first(root):
    return next(T._staged(root))


def test_status_note_makes_file_not_pristine(tmp_path):
    T.create_files(tmp_path, [CFP], D0 - timedelta(days=1))
    f, text, _ = first(tmp_path)
    f.write_text(text.replace("status: belum", "status: belum - ide: prefix sum"), encoding="utf-8")
    rep = T.process(tmp_path, set(), D0)
    assert rep.removed == [] and len(rep.archived) == 1 and not f.exists()
    assert list((tmp_path / "scratch" / "belum-selesai").rglob("*.cpp"))


def test_extra_line_in_urlless_block_not_pristine(tmp_path):
    T.create_files(tmp_path, [LCNOURL], D0)
    f, text, _ = first(tmp_path)
    f.write_text(text.replace("// cpt:end", "// ide penting: pakai hashmap\n// cpt:end", 1), encoding="utf-8")
    assert T.remove_untouched_today(tmp_path, D0) == [] and f.is_file()


def test_untouched_files_are_still_pristine(tmp_path):
    T.create_files(tmp_path, [CFP, LCP, LCNOURL], D0)
    assert len(T.remove_untouched_today(tmp_path, D0)) == 3


def test_replace_scoped_to_platform(tmp_path):
    T.create_files(tmp_path, [CFP, LCP], D0)
    assert T.remove_untouched_today(tmp_path, D0, {"lc"}) == ["today/leetcode/1.two_sum.cpp"]
    assert (tmp_path / "today" / "cf" / "1950A.cpp").is_file()


def test_corrupt_shown_file_is_tolerated(tmp_path):
    (tmp_path / "shown_today.json").write_text(json.dumps({"date": D0.isoformat(), "ids": 5}), encoding="utf-8")
    assert T.load_shown(tmp_path, D0) == set()
    T.remember_shown(tmp_path, D0, ["lc:1"])
    assert T.load_shown(tmp_path, D0) == {"lc:1"}
    assert T.load_shown(tmp_path, D0 + timedelta(days=1)) == set()  # hari lain dibuang


def test_more_appends_to_daily_note(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    runner.invoke(app, ["daily", "--platform", "lc"])
    note = next((tmp_path / ".cptrack" / "daily").glob("*-lc.md"))
    first_text = note.read_text(encoding="utf-8")
    runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    now = note.read_text(encoding="utf-8")
    assert now.startswith(first_text) and "## Tambahan" in now


def test_candidates_written_for_all(tmp_path, monkeypatch):
    from tests.test_platform_all import ws_all, fake_ai
    ws_all(tmp_path, monkeypatch)
    cand = tmp_path / ".cptrack" / "candidates.json"
    monkeypatch.setattr(cli, "ai_runner", fake_ai({}))
    assert runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"]).exit_code == 0
    assert len(json.loads(cand.read_text(encoding="utf-8"))) >= 3
