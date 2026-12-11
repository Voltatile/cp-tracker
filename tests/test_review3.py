"""Regresi dari temuan tester/review untuk fitur LeetCode + today/."""
import json
from datetime import date

import httpx
import pytest

from cpt import today as T
from cpt.adapters import leetcode as lc
from cpt.adapters.leetcode import LeetCodeAdapter
from cpt.models import Problem, Solved
from cpt.sync import _previous, build_solved_lc, run_sync
from tests.test_sync_lc import FakeCF, META, scanned_with, ws_for

D = date(2026, 12, 11)
CF = Problem(id="510A", contest_id=510, index="A", name="Fox", rating=800, tags=["x"])


def mk(tmp_path):
    T.create_files(tmp_path, [CF], D)
    return tmp_path / "today" / "cf" / "510A.cpp"


@pytest.mark.parametrize("line", ["// Status: done", "// STATUS: done", "//status:done", "# status: DONE"])
def test_status_line_is_case_insensitive(tmp_path, line):
    f = mk(tmp_path)
    f.write_text(f.read_text(encoding="utf-8").replace("// status: belum", line), encoding="utf-8")
    rep = T.process(tmp_path, set(), D)
    assert rep.moved and (tmp_path / "cf" / "510A.cpp").is_file()


@pytest.mark.parametrize("bad", ["../../x", "2026-1-1", "kemarin", ""])
def test_bad_date_means_untouched(tmp_path, bad):
    f = mk(tmp_path)
    f.write_text(f.read_text(encoding="utf-8").replace("2026-12-11", bad) + "// kode\n", encoding="utf-8")
    rep = T.process(tmp_path, set(), date(2030, 1, 1))
    assert not rep and f.is_file()


@pytest.mark.parametrize("final", ['""', '"."', '".."', '"a\\u0000b"', '"../../keluar.cpp"', '"C:/Windows/x.cpp"'])
def test_bad_final_never_crashes_or_escapes(tmp_path, final):
    root = tmp_path / "r"
    root.mkdir()
    f = mk(root)
    f.write_text(f.read_text(encoding="utf-8").replace('"cf/510A.cpp"', final), encoding="utf-8")
    T.process(root, {"510A"}, D)  # tidak boleh melempar
    outside = [p for p in tmp_path.rglob("*") if root not in p.parents and p != root and p.is_file()]
    assert not outside and not (tmp_path / "r_2").exists()


def test_reuse_keeps_crlf_and_survives_non_utf8(tmp_path):
    f = mk(tmp_path)
    f.write_bytes(f.read_bytes().replace(b"\n", b"\r\n"))
    T.create_files(tmp_path, [CF], date(2026, 12, 12))
    raw = f.read_bytes()
    assert b"\n" not in raw.replace(b"\r\n", b"") and b"2026-12-12" in raw
    f.write_bytes(raw + b"\xff\r\n")
    assert T.create_files(tmp_path, [CF], date(2026, 12, 13)) == ["today/cf/510A.cpp"]  # tidak crash
    assert f.read_bytes() == raw + b"\xff\r\n"  # file tak terbaca tidak ditulis ulang


# ---- LeetCode adapter ----

def adapter(tmp_path, handler):
    return LeetCodeAdapter(httpx.Client(transport=httpx.MockTransport(handler)), tmp_path, sleep=lambda s: None)


def test_non_ascii_digit_id_skipped_not_fatal(tmp_path):
    def h(req):
        qs = [{"frontendQuestionId": "²", "title": "x", "titleSlug": "x", "difficulty": "Easy", "topicTags": []},
              {"frontendQuestionId": "5", "title": "ok", "titleSlug": "ok", "difficulty": "Easy", "topicTags": []}]
        return httpx.Response(200, json={"data": {"problemsetQuestionList": {"total": 2, "questions": qs}}})
    assert [p.id for p in adapter(tmp_path, h).fetch_problems()] == ["lc:5"]


def test_repeating_pages_do_not_loop_forever(tmp_path):
    calls = []

    def h(req):
        calls.append(1)
        qs = [{"frontendQuestionId": "1", "title": "a", "titleSlug": "a", "difficulty": "Easy", "topicTags": []}]
        return httpx.Response(200, json={"data": {"problemsetQuestionList": {"total": 10**9, "questions": qs}}})
    assert len(adapter(tmp_path, h).fetch_problems()) == 1
    assert len(calls) <= 3


def test_empty_cache_is_ignored(tmp_path):
    (tmp_path / "lc_problems.json").write_text(json.dumps({"fetched_at": 10**12, "problems": []}))
    calls = []

    def h(req):
        calls.append(1)
        qs = [{"frontendQuestionId": "1", "title": "a", "titleSlug": "a", "difficulty": "Easy", "topicTags": []}]
        return httpx.Response(200, json={"data": {"problemsetQuestionList": {"total": 1, "questions": qs}}})
    assert len(adapter(tmp_path, h).fetch_problems()) == 1 and calls


# ---- sync ----

def test_previous_skips_bad_rows_only(tmp_path):
    ws = ws_for(tmp_path, "")
    good = Solved(platform="lc", id="lc:1", solved_at="1", verified=True).model_dump_json()
    (tmp_path / ".cptrack" / "solved.jsonl").write_text(f"[1]\n{{rusak\n{good}\n\n", encoding="utf-8")
    assert [s.id for s in _previous(ws, "lc")] == ["lc:1"]


def test_old_ac_keeps_metadata_when_missing_from_catalog(tmp_path):
    prev = [Solved(platform="lc", id="lc:99", name="Lama", difficulty="Hard", tags=["Graph"], solved_at="1", verified=True)]
    out = build_solved_lc([], META, scanned_with(tmp_path), prev)
    assert (out[0].name, out[0].difficulty, out[0].tags) == ("Lama", "Hard", ["Graph"])


def test_zero_ac_guard_runs_before_moving_files(tmp_path):
    from cpt.adapters.codeforces import CodeforcesError
    from cpt.store import write_jsonl
    ws = ws_for(tmp_path, '[accounts]\ncf = ["x"]\n')
    write_jsonl(tmp_path / ".cptrack" / "solved.jsonl", [Solved(id="1A", solved_at="1", verified=True).model_dump()])
    T.create_files(tmp_path, [CF], date.today())
    f = tmp_path / "today" / "cf" / "510A.cpp"
    f.write_text(f.read_text(encoding="utf-8").replace("status: belum", "status: done"), encoding="utf-8")
    with pytest.raises(CodeforcesError):
        run_sync(ws, FakeCF(), None)
    assert f.is_file() and not (tmp_path / "cf").exists()  # sync batal: tak ada file yang terpindah
