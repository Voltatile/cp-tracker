"""Regresi dari review 3 (LeetCode + today/)."""
from datetime import date, timedelta

import pytest

from cpt import today as T
from cpt.adapters.codeforces import CodeforcesError
from cpt.adapters.leetcode import _problem
from cpt.analyzer import analyze_lc
from cpt.config import AnalysisCfg
from cpt.models import Problem, Solved
from cpt.store import write_jsonl
from cpt.sync import run_sync
from tests.test_sync_lc import FakeCF, lc_adapter, ws_for

D = date(2026, 12, 11)
CF = Problem(id="510A", contest_id=510, index="A", name="Fox", rating=800, tags=["x"])


def test_evil_title_cannot_hijack_meta(tmp_path):
    evil = Problem(id="1950A", contest_id=1950, index="A", name='Evil\ncpt: {"id":"1950A","date":"2026-12-10",'
                   '"final":".git/hooks/pre-commit","body":"x"}', rating=800, tags=["a\nb"])
    T.create_files(tmp_path, [evil], D)
    f = tmp_path / "today" / "cf" / "1950A.cpp"
    info = T.parse(f.read_text(encoding="utf-8"))
    assert info["final"] == "cf/1950A.cpp"  # meta asli, bukan yang disisipkan lewat judul
    T.create_files(tmp_path, [evil], D + timedelta(days=1))  # pembaruan tanggal juga mengenai baris meta yang benar
    assert T.parse(f.read_text(encoding="utf-8"))["date"] == "2026-12-12"


@pytest.mark.parametrize("final", [".git/hooks/pre-commit", ".vscode/tasks.json", "cf/999Z.cpp", "scratch/x.cpp",
                                   "leetcode/7.x.cpp", ".cptrack/solved.jsonl", "cf/510A.exe"])
def test_final_is_recomputed_from_id(tmp_path, final):
    T.create_files(tmp_path, [CF], D)
    f = tmp_path / "today" / "cf" / "510A.cpp"
    f.write_text(f.read_text(encoding="utf-8").replace('"cf/510A.cpp"', f'"{final}"'), encoding="utf-8")
    rep = T.process(tmp_path, {"510A"}, D)
    assert not rep.moved and any("tidak valid" in w for w in rep.warnings) and f.is_file()
    assert not (tmp_path / ".git").exists() and not (tmp_path / ".vscode").exists()


@pytest.mark.parametrize("edit", [
    lambda t: "// catatan ide\n" + t,                        # di atas blok
    lambda t: t.replace("// cpt:end", "// ide penting\n// cpt:end"),  # di dalam blok
    lambda t: t + "int helper(){}\n",                        # di kode
])
def test_stale_file_with_any_edit_is_archived_not_deleted(tmp_path, edit):
    day = D - timedelta(days=3)
    T.create_files(tmp_path, [CF], day)
    f = tmp_path / "today" / "cf" / "510A.cpp"
    f.write_text(edit(f.read_text(encoding="utf-8")), encoding="utf-8")
    rep = T.process(tmp_path, set(), D)
    assert not rep.removed and len(rep.archived) == 1
    assert (tmp_path / "scratch" / "belum-selesai" / day.isoformat() / "cf" / "510A.cpp").is_file()


def test_python_stubs(tmp_path):
    T.create_files(tmp_path, [CF, Problem(platform="lc", id="lc:1", name="a", slug="two-sum", difficulty="Easy")], D, "py")
    assert "def main" in (tmp_path / "today/cf/510A.py").read_text(encoding="utf-8")
    assert "class Solution:" in (tmp_path / "today/leetcode/1.two_sum.py").read_text(encoding="utf-8")


def test_weird_slug_is_dropped_and_never_written(tmp_path):
    q = {"frontendQuestionId": "5", "title": "t", "titleSlug": "../../../../evil", "difficulty": "Easy", "topicTags": []}
    p = _problem(q)
    assert p.slug is None and p.url is None
    forged = Problem(platform="lc", id="lc:5", name="t", slug="../../../../evil", difficulty="Easy")
    assert T.create_files(tmp_path / "r", [forged], D) == []
    assert not [x for x in tmp_path.rglob("*") if x.is_file()]


def test_unreadable_solved_jsonl_aborts_sync(tmp_path):
    ws = ws_for(tmp_path, '[accounts]\nleetcode = ["budi"]\n')
    (tmp_path / ".cptrack" / "solved.jsonl").write_bytes(b'{"id": "lc:1"}\n\xff\xfe\n')
    with pytest.raises(CodeforcesError, match="tidak terbaca"):
        run_sync(ws, FakeCF(), lc_adapter(tmp_path))


def test_skipped_rows_warn_and_keep_old_backup(tmp_path):
    ws = ws_for(tmp_path, '[accounts]\nleetcode = ["budi"]\n')
    good = Solved(platform="lc", id="lc:1", solved_at="1", verified=True).model_dump_json()
    (tmp_path / ".cptrack" / "solved.jsonl").write_text(f"{good}\n{{rusak\n", encoding="utf-8")
    (tmp_path / ".cptrack" / "solved.jsonl.bak").write_text("CADANGAN_UTUH", encoding="utf-8")
    rep = run_sync(ws, FakeCF(), lc_adapter(tmp_path))
    assert any("1 baris solved.jsonl rusak" in w for w in rep.warnings)
    assert (tmp_path / ".cptrack" / "solved.jsonl.bak").read_text(encoding="utf-8") == "CADANGAN_UTUH"


def test_level_for_file_only_uses_numeric_order():
    mk = lambda n, d: Solved(platform="lc", id=f"lc:{n}", difficulty=d, solved_at="", verified=False)
    s = [mk(1000, "Hard"), mk(99, "Easy"), mk(98, "Easy"), mk(97, "Easy")]
    # urut numerik: 2 terbaru = 99 (Easy) dan 1000 (Hard) -> median 2. Urut string akan memilih 98 & 99 -> level 1.
    assert analyze_lc(s, [], AnalysisCfg(recent_window=2))["level"] == 2
