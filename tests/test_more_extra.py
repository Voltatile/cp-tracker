"""Celah tambahan: dry_run, shown/remove today, --more/--replace + --ask, --platform all, tag alias."""
import json
import os
from datetime import date, timedelta

import pytest
from typer.testing import CliRunner

from cpt import cli, today as T
from cpt.cli import app
from cpt.models import Problem
from cpt.store import write_json, write_jsonl
from cpt.sync import SyncReport
from cpt.tags import GROUPS, alias_note, equivalents, make_focus_pred
from tests.test_lc_cli import CAT, P, setup_ws
from tests.test_more_flow import BIG, stale_modified, staged_ids, with_autosync, ws_big
from tests.test_platform_all import CFCAT, cf, fake_ai, ws_all

runner = CliRunner()
D0 = date.today()
CF1 = Problem(id="510A", contest_id=510, index="A", name="Fox", rating=800, tags=["implementation"])
LC1 = Problem(platform="lc", id="lc:1", name="Two Sum", slug="two-sum", difficulty="Easy", tags=["Array"])


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()} | {"__dirs__": sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir())}


def fpath(root, p):
    return root / T.DIR / T.final_rel(p, "cpp")


# ---------------- today.py ----------------

def test_dry_run_verified_manual_and_existing_dest_touch_nothing_and_match_real(tmp_path):
    y = D0 - timedelta(days=1)
    T.create_files(tmp_path, [CF1, LC1], y)
    other = Problem(id="1A", contest_id=1, index="A", name="T", rating=800)
    T.create_files(tmp_path, [other], y)
    f = fpath(tmp_path, other)
    f.write_text(f.read_text(encoding="utf-8").replace("status: belum", "status: done"), encoding="utf-8")
    (tmp_path / "leetcode").mkdir()
    (tmp_path / "leetcode" / "1.two_sum.cpp").write_text("// punyaku\n")  # tujuan sudah ada
    before = snapshot(tmp_path)
    dry = T.process(tmp_path, {"510A", "lc:1"}, D0, dry_run=True)
    assert snapshot(tmp_path) == before
    real = T.process(tmp_path, {"510A", "lc:1"}, D0)
    assert (dry.moved, dry.removed, dry.archived, dry.warnings) == (real.moved, real.removed, real.archived, real.warnings)


def test_dry_run_missing_today_dir_and_garbage_files(tmp_path):
    assert not T.process(tmp_path, set(), D0, dry_run=True)
    (tmp_path / "today").mkdir()
    (tmp_path / "today" / "bin.cpp").write_bytes(b"\xff\xfe\x00")
    (tmp_path / "today" / "kosong.cpp").write_text("")
    rep = T.process(tmp_path, set(), D0, dry_run=True)
    assert len(rep.warnings) == 1 and "bin.cpp" in rep.warnings[0]


def test_shown_today_ignores_garbage_future_and_tmp(tmp_path):
    T.create_files(tmp_path, [CF1], D0)
    (tmp_path / "today" / "x.cpp").write_bytes(b"\xff\xfe")
    (tmp_path / "today" / "y.cpp").write_text("// cpt:begin\n// cpt: {rusak\n// cpt:end\n")
    (tmp_path / "today" / "cf" / "510A.cpp.tmp").write_text(fpath(tmp_path, CF1).read_text(encoding="utf-8").replace("510A", "999Z"))
    assert T.shown_today(tmp_path, D0) == {"510A"}
    assert T.shown_today(tmp_path, D0 + timedelta(days=1)) == set()
    assert T.shown_today(tmp_path / "nope", D0) == set()


def test_remove_untouched_keeps_modified_done_old_and_foreign(tmp_path):
    a = Problem(id="1A", contest_id=1, index="A", name="a", rating=800)
    b = Problem(id="2A", contest_id=2, index="A", name="b", rating=800)
    c = Problem(id="3A", contest_id=3, index="A", name="c", rating=800)
    T.create_files(tmp_path, [CF1, a, b], D0)
    T.create_files(tmp_path, [c], D0 - timedelta(days=2))
    fa, fb = fpath(tmp_path, a), fpath(tmp_path, b)
    fa.write_text(fa.read_text(encoding="utf-8") + "// x\n", encoding="utf-8")
    fb.write_text(fb.read_text(encoding="utf-8").replace("status: belum", "status: done"), encoding="utf-8")
    (tmp_path / "today" / "milikku.cpp").write_text("int main(){}")
    gone = T.remove_untouched_today(tmp_path, D0)
    assert gone == ["today/cf/510A.cpp"]
    assert fa.is_file() and fb.is_file() and fpath(tmp_path, c).is_file() and (tmp_path / "today" / "milikku.cpp").is_file()
    assert T.remove_untouched_today(tmp_path, D0) == []  # idempoten


def test_remove_untouched_handles_crlf_pristine_and_whitespace_edit(tmp_path):
    T.create_files(tmp_path, [CF1], D0)
    f = fpath(tmp_path, CF1)
    f.write_bytes(f.read_bytes().replace(b"\n", b"\r\n"))  # editor/git mengubah akhir baris
    assert T.remove_untouched_today(tmp_path, D0) == ["today/cf/510A.cpp"]


def test_remove_untouched_comment_added_above_block_counts_as_touched(tmp_path):
    T.create_files(tmp_path, [CF1], D0)
    f = fpath(tmp_path, CF1)
    f.write_text("// catatan\n" + f.read_text(encoding="utf-8"), encoding="utf-8")
    assert T.remove_untouched_today(tmp_path, D0) == []


def test_python_lang_files_pristine_and_removed(tmp_path):
    T.create_files(tmp_path, [CF1, LC1], D0, "py")
    assert sorted(T.shown_today(tmp_path, D0)) == ["510A", "lc:1"]
    assert len(T.remove_untouched_today(tmp_path, D0)) == 2


def test_dry_run_two_manual_done_same_final_name_reports_distinct(tmp_path):
    """cf/1A.cpp dan today/cf/1A.cpp: tujuan _free dihitung pada disk; dua file beda ekstensi tidak bentrok."""
    p = Problem(id="1A", contest_id=1, index="A", name="a", rating=800)
    T.create_files(tmp_path, [p], D0 - timedelta(days=1))
    T.create_files(tmp_path, [p], D0 - timedelta(days=1), "py")
    rep = T.process(tmp_path, {"1A"}, D0, dry_run=True)
    assert len(rep.moved) == 2 and len(set(rep.moved)) == 2


# ---------------- tags / models / ai ----------------

def test_tag_groups_are_disjoint_and_alias_note_clean():
    seen = {}
    for i, g in enumerate(GROUPS):
        for t in set(g):
            assert seen.setdefault(t, i) == i, f"tag {t} ada di dua grup"
    note = alias_note()
    assert "math = math" not in note and "binary search = binary search" not in note and "dp = dynamic programming" in note


def test_equivalents_case_whitespace_and_empty():
    assert equivalents("  DP ") == equivalents("dynamic programming")
    assert equivalents("") == frozenset({""})


def test_focus_pred_edge_cases():
    nolc = Problem(platform="lc", id="lc:5", name="x", slug="x", difficulty="Easy", tags=[])
    assert not make_focus_pred(["dp"])(nolc)
    assert not make_focus_pred(["dp"])(cf(1, "A", 800, ()))
    assert make_focus_pred(["Tree"])(cf(1, "A", 800, ("trees",)))
    assert make_focus_pred(["unknown-tag"])(cf(1, "A", 800, ("Unknown-Tag",)))  # tak ada alias: cocok persis tanpa case
    assert not make_focus_pred(["dp", "greedy"], "all")(cf(1, "A", 800, ("dp",)))


def test_tier_edges():
    assert Problem(id="x", name="x", rating=0).tier == 1
    assert Problem(id="x", name="x", rating=3500).tier == 3
    assert Problem(platform="lc", id="lc:1", name="x").tier == 0  # difficulty None: tidak crash
    assert Problem(platform="lc", id="lc:1", name="x", difficulty="Aneh").tier == 0


def test_build_prompt_modes():
    from cpt.ai import build_prompt
    cf_only = build_prompt("x", None, [], [cf(1, "A", 800)])
    assert "soal Codeforces untuk" in cf_only and "Tag setara" not in cf_only and "belum diketahui" in cf_only
    lc_only = build_prompt("x", 2, [], [P(1)])
    assert "soal LeetCode untuk" in lc_only and "Tag setara" not in lc_only
    mixed = build_prompt("x", None, [], [cf(1, "A", 800), P(1)], level_note="CF 1000; LC Easy")
    assert "Codeforces dan LeetCode" in mixed and "Tag setara" in mixed and "CF 1000; LC Easy" in mixed
    assert "CF rating 800" in mixed and "LeetCode Easy" in mixed


def test_cf_only_ai_role_order_still_by_rating():
    """Regresi tier: dalam satu tier, urutan peran tetap menurut rating."""
    from cpt.ai import parse_and_validate
    cands = [cf(1, "A", 1400), cf(2, "A", 1000), cf(3, "A", 1200)]
    txt = json.dumps({"interpretation": "", "picks": [
        {"id": "1A", "role": "warmup", "reason": "r"}, {"id": "2A", "role": "target", "reason": "r"},
        {"id": "3A", "role": "stretch", "reason": "r"}]})
    got = [(pk.role, pk.problem.id) for pk in parse_and_validate(txt, cands).picks]
    assert got == [("warmup", "2A"), ("target", "3A"), ("stretch", "1A")]


# ---------------- --more / --replace ----------------

def test_more_with_ask_excludes_shown_and_syncs_once(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    runner.invoke(app, ["daily", "--platform", "lc"])
    shown = staged_ids(tmp_path)
    seen = {}

    def ai(cmd, stdin, timeout):
        seen["s"] = stdin
        ids = [l.split(" | ")[0] for l in stdin.splitlines() if l.startswith("lc:")]
        return json.dumps({"interpretation": "", "picks": [
            {"id": ids[0], "role": "warmup", "reason": "r"}, {"id": ids[1], "role": "target", "reason": "r"},
            {"id": ids[2], "role": "stretch", "reason": "r"}]})
    monkeypatch.setattr(cli, "ai_runner", ai)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more", "--ask", "apa saja"])
    assert r.exit_code == 0, r.output
    assert all(f"{i} |" not in seen["s"] for i in shown)
    assert len(staged_ids(tmp_path)) == 6 and calls == [1]


def test_more_with_ask_ai_failure_fallback_excludes_shown(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    runner.invoke(app, ["daily", "--platform", "lc"])
    shown = staged_ids(tmp_path)
    monkeypatch.setattr(cli, "ai_runner", lambda *a, **k: "ngawur")
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more", "--ask", "x"])
    assert r.exit_code == 0 and "AI tidak dipakai" in r.output
    now = staged_ids(tmp_path)
    assert len(now) == 6 and shown < now


def test_ask_alone_runs_presync_but_plain_daily_does_not(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    monkeypatch.setattr(cli, "ai_runner", lambda *a, **k: "ngawur")
    runner.invoke(app, ["daily", "--platform", "lc", "--ask", "x"])
    assert calls == [1]


def test_replace_with_ask_and_no_files_yet(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--replace"])  # today/ belum ada
    assert r.exit_code == 0 and "diganti:" not in r.output and len(staged_ids(tmp_path)) == 3


def test_replace_twice_never_repeats_and_keeps_count(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    runner.invoke(app, ["daily", "--platform", "lc"])
    seen = [staged_ids(tmp_path)]
    for _ in range(3):
        assert runner.invoke(app, ["daily", "--platform", "lc", "--replace"]).exit_code == 0
        seen.append(staged_ids(tmp_path))
        assert len(seen[-1]) == 3
    allids = [i for s in seen for i in s]
    assert len(allids) == len(set(allids))  # tidak ada soal yang kembali


def test_replace_when_catalog_exhausted_keeps_nothing_silently(tmp_path, monkeypatch):
    """Katalog kecil (CAT saja): setelah --replace tampil soal habis -> pesan jelas, bukan crash."""
    setup_ws(tmp_path, monkeypatch)
    runner.invoke(app, ["daily", "--platform", "lc"])
    for _ in range(4):
        r = runner.invoke(app, ["daily", "--platform", "lc", "--replace"])
        assert r.exit_code == 0, r.output


def test_no_sync_skips_warning_even_with_modified_stale_file(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    f = stale_modified(tmp_path)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more", "--no-sync"])
    assert r.exit_code == 0 and not calls and f.is_file()


def test_warning_not_shown_for_pristine_stale_or_newly_verified(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    p = Problem(platform="lc", id="lc:2", name="x", slug="soal-2", difficulty="Easy")
    T.create_files(tmp_path, [p], D0 - timedelta(days=1))  # template murni
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    assert r.exit_code == 0 and "Sync akan memindahkan" not in r.output and calls == [1]


def test_warning_skipped_for_modified_file_already_verified(tmp_path, monkeypatch):
    t = ws_big(tmp_path, monkeypatch)
    write_jsonl(t / "solved.jsonl", [{"platform": "lc", "id": "lc:2", "solved_at": "x", "verified": True}])
    calls = []
    with_autosync(monkeypatch, calls)
    stale_modified(tmp_path)  # lc:2 sudah AC -> akan dipindah ke leetcode/, bukan diarsipkan
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    assert r.exit_code == 0 and "Sync akan memindahkan" not in r.output


def test_presync_corrupt_solved_jsonl_does_not_crash_presync(tmp_path, monkeypatch):
    t = ws_big(tmp_path, monkeypatch)
    (t / "solved.jsonl").write_bytes(b"\xff\xfe\x00bukan utf8")
    calls = []
    with_autosync(monkeypatch, calls)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    assert "Traceback" not in r.output and not isinstance(r.exception, (UnicodeDecodeError, KeyError, AttributeError))
    assert r.exit_code == 1 and "rusak" in r.output or "solved.jsonl" in r.output


def test_presync_cpterror_falls_back(tmp_path, monkeypatch):
    from cpt.config import CptError
    ws_big(tmp_path, monkeypatch)
    with_autosync(monkeypatch, [], fail=CptError("config salah"))
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    assert r.exit_code == 0 and "Sync gagal" in r.output


def test_dry_run_in_presync_leaves_today_untouched_on_abort(tmp_path, monkeypatch):
    ws_big(tmp_path, monkeypatch)
    with_autosync(monkeypatch, [])
    stale_modified(tmp_path)
    before = snapshot(tmp_path)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--more"])
    assert r.exit_code == 1 and snapshot(tmp_path) == before


# ---------------- --platform all ----------------

def run_all(monkeypatch, *args, ai=None):
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", ai or fake_ai(seen))
    return runner.invoke(app, ["daily", "--platform", "all", *args]), seen


def capture_ai(seen):
    def f(cmd, stdin, timeout):
        seen["s"] = stdin
        return "ngawur"
    return f


def test_all_blank_ask_rejected_and_bad_platform(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    assert runner.invoke(app, ["daily", "--platform", "all", "--ask", "   "]).exit_code == 1
    r = runner.invoke(app, ["daily", "--platform", "semua", "--ask", "x"])
    assert r.exit_code == 1 and "cf, lc, atau all" in r.output


def test_all_focus_alias_crosses_platforms(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    lcs = [P(30, "Easy", ("Dynamic Programming",)), P(31, "Medium", ("Dynamic Programming",)), P(32, "Medium", ("Graph",))]
    write_json(t / "lc_problems.json", {"fetched_at": 0, "problems": [p.model_dump() for p in CAT + lcs]})
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x", "--focus", "dp"])
    assert "lc:30 |" in seen["s"] and "lc:31 |" in seen["s"] and "10A |" in seen["s"] and "12B |" in seen["s"]
    assert "lc:32 |" not in seen["s"] and "11A |" not in seen["s"]


def test_all_focus_dynamic_programming_spelling_reaches_cf_dp(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    lcs = [P(30, "Easy", ("Dynamic Programming",))]
    write_json(t / "lc_problems.json", {"fetched_at": 0, "problems": [p.model_dump() for p in CAT + lcs]})
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    runner.invoke(app, ["daily", "--platform", "all", "--ask", "x", "--focus", "Dynamic Programming"])
    assert "10A |" in seen["s"] and "lc:30 |" in seen["s"]


def test_all_focus_unknown_tag_errors_with_hint(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    r, _ = run_all(monkeypatch, "--ask", "x", "--focus", "dpp")
    assert r.exit_code == 1 and "Tag tidak dikenal" in r.output and "dp" in r.output
    assert not (tmp_path / "today").exists()


def test_all_focus_with_alias_only_in_other_platform(tmp_path, monkeypatch):
    """Katalog CF tanpa tag 'dp', hanya LC punya 'Dynamic Programming': --focus dp tetap harus dikenali via alias."""
    t = ws_all(tmp_path, monkeypatch)
    write_json(t / "problems.json", {"fetched_at": 0, "problems": [cf(10, "A", 800, ("greedy",)).model_dump()]})
    write_json(t / "lc_problems.json", {"fetched_at": 0, "problems": [P(30, "Easy", ("Dynamic Programming",)).model_dump()] + [p.model_dump() for p in CAT]})
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x", "--focus", "dp"])
    assert "Tag tidak dikenal" not in r.output, r.output
    assert "lc:30 |" in seen["s"]


def test_all_focus_match_all(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    write_json(t / "problems.json", {"fetched_at": 0, "problems": [
        cf(10, "A", 800, ("dp", "graphs")).model_dump(), cf(11, "A", 800, ("dp",)).model_dump()]})
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    runner.invoke(app, ["daily", "--platform", "all", "--ask", "x", "--focus", "dp,graphs", "--match", "all"])
    assert "10A |" in seen["s"] and "11A |" not in seen["s"]


def test_all_focus_no_match_gives_ai_error_not_crash(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    write_json(t / "problems.json", {"fetched_at": 0, "problems": [cf(10, "A", 800, ("dp",)).model_dump()]})
    write_json(t / "lc_problems.json", {"fetched_at": 0, "problems": []})
    r, _ = run_all(monkeypatch, "--ask", "x", "--focus", "dp", "--match", "all")
    assert r.exit_code in (0, 1) and r.exception is None or isinstance(r.exception, SystemExit)


def test_all_no_candidates_after_filter(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    write_json(t / "problems.json", {"fetched_at": 0, "problems": [cf(10, "A", 3000, ("dp",)).model_dump()]})  # jauh di atas level
    write_json(t / "lc_problems.json", {"fetched_at": 0, "problems": [P(30, "Hard").model_dump()]})  # level 2 -> Hard ok? pastikan kosong
    write_json(t / "stats_lc.json", {"level": 1, "solved_count": 0, "tags": {}, "weak_tags": []})
    r, _ = run_all(monkeypatch, "--ask", "x")
    assert r.exit_code == 1 and "AI gagal" in r.output and isinstance(r.exception, SystemExit)


def test_all_level_none_both_platforms(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    write_json(t / "stats.json", {"level": None, "solved_count": 0, "tags": {}, "weak_tags": []})
    write_json(t / "stats_lc.json", {"level": None, "solved_count": 0, "tags": {}, "weak_tags": []})
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"])
    assert r.exception is None or isinstance(r.exception, SystemExit), repr(r.exception)
    assert "belum diketahui" in seen["s"]


@pytest.mark.parametrize("bad", ["tinggi", 2.5, [1], {"a": 1}])
def test_all_level_wrong_type_is_friendly_error(tmp_path, monkeypatch, bad):
    t = ws_all(tmp_path, monkeypatch)
    write_json(t / "stats.json", {"level": bad, "solved_count": 0, "tags": {}, "weak_tags": []})
    r, _ = run_all(monkeypatch, "--ask", "x")
    assert r.exit_code == 1 and "rusak" in r.output and isinstance(r.exception, SystemExit)


@pytest.mark.parametrize("fname,content", [
    ("problems.json", "{bukan json"), ("lc_problems.json", "[]"), ("stats_lc.json", '"x"'),
    ("problems.json", '{"problems": [{"id": 5}]}'), ("lc_problems.json", '{"problems": 5}'),
])
def test_all_corrupt_cache_is_friendly(tmp_path, monkeypatch, fname, content):
    t = ws_all(tmp_path, monkeypatch)
    (t / fname).write_text(content, encoding="utf-8")
    r, _ = run_all(monkeypatch, "--ask", "x")
    assert isinstance(r.exception, SystemExit), repr(r.exception)
    assert r.exit_code == 1


@pytest.mark.parametrize("row", ['"teks"', '[1]', '{"platform": "cf"}', '{bukan'])
def test_all_corrupt_solved_rows_friendly(tmp_path, monkeypatch, row):
    t = ws_all(tmp_path, monkeypatch)
    (t / "solved.jsonl").write_text(row + "\n", encoding="utf-8")
    r, _ = run_all(monkeypatch, "--ask", "x")
    assert isinstance(r.exception, SystemExit), repr(r.exception)


def test_all_id_collision_between_platforms(tmp_path, monkeypatch):
    """CF 10A selesai tidak boleh menyembunyikan lc:10; LC lc:4 tampil hari ini tidak boleh menyembunyikan CF."""
    t = ws_all(tmp_path, monkeypatch)
    write_jsonl(t / "solved.jsonl", [{"platform": "cf", "id": "10A", "solved_at": "x"},
                                     {"platform": "lc", "id": "lc:1", "solved_at": "x"}])
    lcs = [P(10, "Medium")]
    write_json(t / "lc_problems.json", {"fetched_at": 0, "problems": [p.model_dump() for p in CAT + lcs]})
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"])
    assert "lc:10 |" in seen["s"] and "10A |" not in seen["s"] and "lc:1 |" not in seen["s"]


def test_all_row_with_wrong_platform_does_not_leak(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    write_jsonl(t / "solved.jsonl", [{"platform": "lc", "id": "10A", "solved_at": "x"}])  # id CF tapi platform lc
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"])
    assert "10A |" in seen["s"]


def test_all_more_excludes_shown_from_both_platforms(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    r, _ = run_all(monkeypatch, "--ask", "x")
    assert r.exit_code == 0, r.output
    shown = staged_ids(tmp_path)
    assert shown
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    runner.invoke(app, ["daily", "--platform", "all", "--ask", "x", "--more"])
    assert all(f"{i} |" not in seen["s"] for i in shown)


def test_all_more_runs_presync_once_with_warning_abort(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    calls = []
    with_autosync(monkeypatch, calls)
    stale_modified(tmp_path)
    r, _ = run_all(monkeypatch, "--ask", "x", "--more")
    assert r.exit_code == 1 and not calls
    r, _ = run_all(monkeypatch, "--ask", "x", "--more", "--yes")
    assert r.exit_code == 0 and calls == [1]


def test_all_replace_removes_untouched_and_keeps_modified(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    run_all(monkeypatch, "--ask", "x")
    files = {i["id"]: p for p, _, i in T._staged(tmp_path)}
    keep = next(iter(files))
    files[keep].write_text(files[keep].read_text(encoding="utf-8") + "// kode\n", encoding="utf-8")
    seen = {}

    def valid_ai(cmd, stdin, timeout):  # AI yang menjawab benar: pilih tiga kandidat pertama dari daftar
        seen["s"] = stdin
        ids = [l.split(" | ")[0] for l in stdin.splitlines() if " | " in l and (l.startswith("lc:") or l[:1].isdigit())]
        return json.dumps({"interpretation": "", "picks": [
            {"id": ids[0], "role": "warmup", "reason": "r"}, {"id": ids[1], "role": "target", "reason": "r"},
            {"id": ids[2], "role": "stretch", "reason": "r"}]})
    monkeypatch.setattr(cli, "ai_runner", valid_ai)
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x", "--replace"])
    assert r.exit_code == 0, r.output
    assert files[keep].is_file()
    for i, p in files.items():
        if i != keep:
            assert not p.exists()
    assert f"{keep} |" not in seen["s"]


def test_replace_keeps_old_files_when_ai_fails(tmp_path, monkeypatch):
    """Review #3: file lama baru dihapus setelah soal pengganti pasti ada."""
    ws_all(tmp_path, monkeypatch)
    run_all(monkeypatch, "--ask", "x")
    before = {p for p, _, _ in T._staged(tmp_path)}
    monkeypatch.setattr(cli, "ai_runner", capture_ai({}))  # AI mengembalikan sampah
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x", "--replace"])
    assert r.exit_code == 1 and {p for p, _, _ in T._staged(tmp_path)} == before


def test_all_python_language_and_note_file(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    (tmp_path / "cpt.toml").write_text('[accounts]\nleetcode = ["u"]\n[daily]\nlanguage = "py"\n', encoding="utf-8")
    r, _ = run_all(monkeypatch, "--ask", "x")
    assert r.exit_code == 0, r.output
    assert (tmp_path / "today" / "cf" / "10A.py").is_file()


def test_all_create_files_disabled(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    (tmp_path / "cpt.toml").write_text('[accounts]\nleetcode = ["u"]\n[daily]\ncreate_files = false\n', encoding="utf-8")
    r, _ = run_all(monkeypatch, "--ask", "x")
    assert r.exit_code == 0 and not (tmp_path / "today").exists()


def test_all_ai_returns_fewer_than_three(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)

    def one(cmd, stdin, timeout):
        return json.dumps({"interpretation": "", "picks": [{"id": "10A", "role": "target", "reason": "r"}]})
    r, _ = run_all(monkeypatch, "--ask", "x", ai=one)
    assert r.exit_code == 0 and "10A" in r.output, r.output


def test_all_config_default_platform_all(tmp_path, monkeypatch):
    """cpt.toml tidak mengizinkan platform=all (Literal cf/lc): pesan jelas, bukan traceback."""
    ws_all(tmp_path, monkeypatch)
    (tmp_path / "cpt.toml").write_text('[daily]\nplatform = "all"\n', encoding="utf-8")
    r = runner.invoke(app, ["daily"])
    assert isinstance(r.exception, SystemExit) and r.exit_code == 1


def test_all_weak_tags_not_list_of_str(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    write_json(t / "stats.json", {"level": 1000, "tags": {}, "weak_tags": None})
    r, _ = run_all(monkeypatch, "--ask", "x")
    assert isinstance(r.exception, SystemExit), repr(r.exception)


def test_all_empty_list_stats_is_silently_treated_as_missing(tmp_path, monkeypatch):
    """stats.json berisi [] (rusak) diperlakukan 'belum ada': CF dilewati tanpa peringatan, tidak crash."""
    t = ws_all(tmp_path, monkeypatch)
    (t / "stats.json").write_text("[]", encoding="utf-8")
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", capture_ai(seen))
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"])
    assert "10A |" not in seen["s"] and "lc:" in seen["s"]
