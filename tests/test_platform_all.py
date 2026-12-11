"""daily --platform all: kandidat CF + LeetCode digabung, AI memilih, file kerja di folder platform masing-masing."""
import json

from typer.testing import CliRunner

from cpt import cli
from cpt.cli import app
from cpt.models import Problem
from cpt.store import write_json, write_jsonl
from cpt.tags import equivalents, make_focus_pred
from tests.test_lc_cli import CAT, setup_ws

runner = CliRunner()


def cf(cid, idx, rating, tags=("dp",)):
    return Problem(platform="cf", id=f"{cid}{idx}", contest_id=cid, index=idx, name=f"CF {cid}{idx}", rating=rating, tags=list(tags))


CFCAT = [cf(10, "A", 800), cf(11, "A", 1200, ("greedy",)), cf(12, "B", 1300), cf(13, "C", 1000)]


def ws_all(tmp_path, monkeypatch):
    t = setup_ws(tmp_path, monkeypatch)
    write_json(t / "problems.json", {"fetched_at": 0, "problems": [p.model_dump() for p in CFCAT]})
    write_json(t / "stats.json", {"level": 1000, "solved_count": 1, "verified_count": 1, "tags": {}, "weak_tags": ["dp"]})
    return t


def fake_ai(seen):
    def fake(cmd, stdin, timeout):
        seen["stdin"] = stdin
        ids = [l.split(" | ")[0] for l in stdin.splitlines() if l.startswith("lc:") or l[:2].isdigit()]
        pick = {"warmup": next(i for i in ids if i == "10A"), "target": "lc:4", "stretch": "12B"}
        return json.dumps({"interpretation": "campur", "picks": [
            {"id": v, "role": k, "reason": "r"} for k, v in pick.items()]})
    return fake


def test_all_requires_ask(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    r = runner.invoke(app, ["daily", "--platform", "all"])
    assert r.exit_code == 1 and "--ask" in r.output


def test_all_mixes_platforms_with_links_and_files(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", fake_ai(seen))
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "campur apa saja"])
    assert r.exit_code == 0, r.output
    assert "[CF]" in r.output and "[LC]" in r.output
    assert "codeforces.com/problemset/problem/10/A" in r.output and "leetcode.com/problems/soal-4" in r.output
    assert "Codeforces dan LeetCode" in seen["stdin"] and "CF rating" in seen["stdin"] and "LeetCode Medium" in seen["stdin"]
    assert (tmp_path / "today" / "cf" / "10A.cpp").is_file()
    assert any((tmp_path / "today" / "leetcode").glob("4.*"))
    assert (tmp_path / ".cptrack" / "daily" / f"{__import__('datetime').date.today().isoformat()}-all.md").is_file()


def test_all_orders_roles_by_normalized_tier(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)

    def swapped(cmd, stdin, timeout):  # AI salah urut: warmup=Hard CF, stretch=Easy CF
        return json.dumps({"interpretation": "", "picks": [
            {"id": "12B", "role": "warmup", "reason": "r"}, {"id": "lc:4", "role": "target", "reason": "r"},
            {"id": "10A", "role": "stretch", "reason": "r"}]})
    monkeypatch.setattr(cli, "ai_runner", swapped)
    out = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"]).output
    assert out.index("10A") < out.index("12B") < out.index("Soal 4")  # tier: 800=Easy, 1300=Medium(CF) lalu LC Medium; urutan stabil


def test_all_ai_failure_is_error_not_silent_fallback(tmp_path, monkeypatch):
    ws_all(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "ai_runner", lambda *a, **k: "bukan json")
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"])
    assert r.exit_code == 1 and "AI gagal" in r.output
    assert not (tmp_path / "today").exists()


def test_all_with_only_one_platform_data_still_works(tmp_path, monkeypatch):
    setup_ws(tmp_path, monkeypatch)  # hanya data LeetCode
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", fake_ai_lc_only(seen))
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"])
    assert r.exit_code == 0 and "[LC]" in r.output


def fake_ai_lc_only(seen):
    def fake(cmd, stdin, timeout):
        ids = [l.split(" | ")[0] for l in stdin.splitlines() if l.startswith("lc:")]
        return json.dumps({"interpretation": "", "picks": [
            {"id": ids[0], "role": "warmup", "reason": "r"}, {"id": ids[1], "role": "target", "reason": "r"},
            {"id": ids[2], "role": "stretch", "reason": "r"}]})
    return fake


def test_all_no_data_at_all(tmp_path, monkeypatch):
    (tmp_path / "cpt.toml").write_text("", encoding="utf-8")
    (tmp_path / ".cptrack").mkdir()
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"])
    assert r.exit_code == 1 and "cpt sync" in r.output


def test_all_excludes_solved_and_shown_today(tmp_path, monkeypatch):
    t = ws_all(tmp_path, monkeypatch)
    write_jsonl(t / "solved.jsonl", [{"platform": "cf", "id": "10A", "solved_at": "x", "verified": True}])
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", lambda c, s, t_: (seen.setdefault("s", s), "x")[1])
    runner.invoke(app, ["daily", "--platform", "all", "--ask", "x"])
    assert "10A |" not in seen["s"] and "lc:" in seen["s"]


# ---- tag alias ----

def test_tag_equivalents():
    assert "dynamic programming" in equivalents("dp") and "dp" in equivalents("Dynamic Programming")
    assert equivalents("tidak-ada") == frozenset({"tidak-ada"})


def test_focus_pred_crosses_platforms():
    pred = make_focus_pred(["dp"])
    assert pred(cf(1, "A", 800, ("dp",)))
    assert pred(Problem(platform="lc", id="lc:5", name="x", slug="x", difficulty="Easy", tags=["Dynamic Programming"]))
    assert not pred(cf(1, "B", 800, ("greedy",)))
    both = make_focus_pred(["dp", "graphs"], "all")
    assert not both(cf(1, "A", 800, ("dp",)))
    assert both(cf(1, "A", 800, ("dp", "graphs")))


def test_tier_normalization():
    assert [cf(1, "A", r).tier for r in (800, 999, 1000, 1499, 1500, 2400)] == [1, 1, 2, 2, 3, 3]
    assert [Problem(platform="lc", id="lc:1", name="x", slug="x", difficulty=d).tier for d in ("Easy", "Medium", "Hard")] == [1, 2, 3]
