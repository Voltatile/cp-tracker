"""Sync LeetCode: gabung AC API + AC lama + file lokal; level difficulty; perlindungan data."""
import httpx
import pytest

from cpt.adapters.codeforces import CodeforcesError
from cpt.adapters.leetcode import LeetCodeAdapter
from cpt.analyzer import analyze_lc
from cpt.config import AnalysisCfg, Config, Workspace
from cpt.models import Attempt, Problem, Solved
from cpt.scanner import scan
from cpt.store import read_json, read_jsonl, write_jsonl
from cpt.sync import build_solved_lc, run_sync


def P(n, diff="Easy", tags=("Array",)):
    return Problem(platform="lc", id=f"lc:{n}", name=f"p{n}", slug=f"p{n}", difficulty=diff, tags=list(tags))


META = {p.id: p for p in [P(1), P(2, "Medium"), P(3, "Hard"), P(4, "Medium")]}


def A(n, t, acc="u"):
    return Attempt(platform="lc", id=f"lc:{n}", verdict="OK", time=t, submission_id=n, account=acc)


def scanned_with(tmp_path, *names):
    d = tmp_path / "leetcode"
    d.mkdir(exist_ok=True)
    for n in names:
        (d / n).write_text("x")
    return scan(tmp_path)


def test_build_union_and_unverified_files(tmp_path):
    prev = [Solved(platform="lc", id="lc:1", solved_at="2020-01-01T00:00:00+00:00", verified=True)]
    out = {s.id: s for s in build_solved_lc([A(2, "2024-01-01T00:00:00+00:00")], META,
                                            scanned_with(tmp_path, "3.x.cpp", "2.p2.cpp"), prev)}
    assert out["lc:1"].verified and out["lc:1"].name == "p1"  # AC lama tidak hilang walau API tak lagi memberinya
    assert out["lc:2"].verified and out["lc:2"].file == "leetcode/2.p2.cpp"
    assert not out["lc:3"].verified and out["lc:3"].attempts == 0 and out["lc:3"].difficulty == "Hard"


def test_earliest_ac_time_wins(tmp_path):
    prev = [Solved(platform="lc", id="lc:1", solved_at="2024-05-01T00:00:00+00:00", verified=True)]
    out = build_solved_lc([A(1, "2023-01-01T00:00:00+00:00")], META, scanned_with(tmp_path), prev)
    assert out[0].solved_at.startswith("2023")


def test_level_is_median_difficulty_and_weak_tags():
    cfg = AnalysisCfg()
    mk = lambda n, d, at: Solved(platform="lc", id=f"lc:{n}", difficulty=d, solved_at=at, tags=["Array"])
    s = [mk(1, "Easy", "1"), mk(2, "Medium", "2"), mk(3, "Medium", "3"), mk(4, "Hard", "4")]
    st = analyze_lc(s, [], cfg)
    assert st["level"] == 2 and st["level_name"] == "Medium" and st["solved_count"] == 4
    assert analyze_lc([], [], cfg)["level"] is None
    cat = [P(i, tags=("Array",)) for i in range(60)] + [P(100 + i, tags=("Graph",)) for i in range(60)]
    s2 = [Solved(platform="lc", id="lc:1", difficulty="Easy", solved_at="1", tags=["Array"])]
    assert analyze_lc(s2, cat, cfg)["weak_tags"][0] == "Graph"  # tag populer yang belum pernah dilatih


# ---- end-to-end run_sync dengan adapter palsu ----

class FakeCF:
    name = "cf"
    def fetch_problems(self): return []
    def fetch_attempts(self, h): return [], []


def ws_for(tmp_path, toml):
    (tmp_path / "cpt.toml").write_text(toml, encoding="utf-8")
    (tmp_path / ".cptrack").mkdir(exist_ok=True)
    import tomllib
    return Workspace(root=tmp_path, config=Config.model_validate(tomllib.loads(toml)))


def lc_adapter(tmp_path, ok=True, recent=()):
    import json
    def h(req):
        if not ok:
            return httpx.Response(403)
        body = json.loads(req.content)
        if "recentAc" in body["query"]:
            return httpx.Response(200, json={"data": {"recentAcSubmissionList": [
                {"id": str(i), "title": "t", "titleSlug": s, "timestamp": str(1700000000 + i)} for i, s in recent]}})
        qs = [{"frontendQuestionId": str(n), "title": f"p{n}", "titleSlug": f"p{n}", "difficulty": d,
               "paidOnly": False, "topicTags": [{"name": "Array"}]} for n, d in [(1, "Easy"), (2, "Medium")]]
        return httpx.Response(200, json={"data": {"problemsetQuestionList": {"total": 2, "questions": qs}}})
    return LeetCodeAdapter(httpx.Client(transport=httpx.MockTransport(h)), tmp_path / ".cptrack", sleep=lambda s: None)


def test_run_sync_lc_only_with_files_and_api(tmp_path):
    ws = ws_for(tmp_path, '[accounts]\nleetcode = ["budi"]\n')
    scanned_with(tmp_path, "1.p1.cpp")
    rep = run_sync(ws, FakeCF(), lc_adapter(tmp_path, recent=[(7, "p2")]))
    assert (rep.lc_verified, rep.lc_local_only, rep.lc_accounts, rep.accounts) == (1, 1, 1, 0)
    rows = {r["id"]: r for r in read_jsonl(tmp_path / ".cptrack" / "solved.jsonl")}
    assert rows["lc:2"]["verified"] and not rows["lc:1"]["verified"]
    assert read_json(tmp_path / ".cptrack" / "stats_lc.json")["level"] == 2


def test_lc_failure_does_not_break_and_keeps_old_rows(tmp_path):
    ws = ws_for(tmp_path, '[accounts]\nleetcode = ["budi"]\n')
    run_sync(ws, FakeCF(), lc_adapter(tmp_path, recent=[(7, "p2")]))
    (tmp_path / ".cptrack" / "lc_problems.json").unlink()  # tanpa cache, situs menolak
    rep = run_sync(ws, FakeCF(), lc_adapter(tmp_path, ok=False))
    assert any("LeetCode dilewati" in w for w in rep.warnings)
    assert {r["id"] for r in read_jsonl(tmp_path / ".cptrack" / "solved.jsonl")} == {"lc:2"}  # data lama aman


def test_nothing_configured_is_error(tmp_path):
    ws = ws_for(tmp_path, "")
    with pytest.raises(CodeforcesError, match="belum ada akun"):
        run_sync(ws, FakeCF(), lc_adapter(tmp_path))


def test_zero_ac_from_cf_after_history_is_refused(tmp_path):
    ws = ws_for(tmp_path, '[accounts]\ncf = ["x"]\n')
    write_jsonl(tmp_path / ".cptrack" / "solved.jsonl", [Solved(id="1A", solved_at="1", verified=True).model_dump()])
    with pytest.raises(CodeforcesError, match="0 AC"):
        run_sync(ws, FakeCF(), None)
    assert read_jsonl(tmp_path / ".cptrack" / "solved.jsonl")[0]["id"] == "1A"  # tidak ditimpa
