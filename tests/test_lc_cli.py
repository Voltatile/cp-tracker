"""Rekomendasi & CLI LeetCode (offline)."""
import json
from datetime import date

from typer.testing import CliRunner

from cpt import cli
from cpt.cli import app
from cpt.config import DailyCfg
from cpt.models import Problem
from cpt.recommender import ai_pool_lc, recommend_lc
from cpt.store import write_json, write_jsonl

runner = CliRunner()
TODAY = date(2026, 12, 11)


def P(n, d="Easy", tags=("Array",), paid=False):
    return Problem(platform="lc", id=f"lc:{n}", name=f"Soal {n}", slug=f"soal-{n}", difficulty=d,
                   tags=list(tags), paid_only=paid)


CAT = [P(1), P(2), P(3), P(4, "Medium"), P(5, "Medium", ("Graph",)), P(6, "Medium"), P(7, "Hard"), P(8, "Hard", paid=True),
       P(9, "Easy", ("Graph", "Tree")), P(10, "Hard", ("Tree",))]


def roles(level, **kw):
    picks, cands = recommend_lc(CAT, kw.pop("solved", set()), level, [], DailyCfg(), TODAY, **kw)
    return {pk.role: pk.problem for pk in picks}, cands


def test_roles_follow_level_and_skip_paid_and_solved():
    r, _ = roles(2)
    assert (r["warmup"].difficulty, r["target"].difficulty, r["stretch"].difficulty) == ("Easy", "Medium", "Hard")
    assert all(not p.paid_only for p in r.values())
    r2, _ = roles(2, solved={f"lc:{i}" for i in (1, 2, 3, 9)})  # Easy habis -> tetangga terdekat, bukan kosong
    assert r2["warmup"].difficulty == "Medium"


def test_level_edges_and_none():
    assert roles(None)[0]["target"].difficulty == "Easy"
    assert roles(3)[0]["stretch"].difficulty == "Hard"  # tidak melewati Hard
    assert roles(1)[0]["warmup"].difficulty == "Easy"


def test_deterministic_unique_and_focus():
    a, _ = roles(2)
    b, _ = roles(2)
    assert a == b and len({p.id for p in a.values()}) == len(a)
    f, _ = roles(2, focus_tags=["Graph"])
    assert all("Graph" in p.tags for p in f.values())


def test_ai_pool_lc_filters():
    ids = {p.id for p in ai_pool_lc(CAT, {"lc:1"}, 1)}
    assert "lc:8" not in ids and "lc:1" not in ids and "lc:7" not in ids  # berbayar, selesai, jauh di atas level
    assert {"lc:4", "lc:2"} <= ids


# ---- CLI ----

def setup_ws(tmp_path, monkeypatch, level=2):
    (tmp_path / "cpt.toml").write_text('[accounts]\nleetcode = ["u"]\n', encoding="utf-8")
    t = tmp_path / ".cptrack"
    t.mkdir()
    write_json(t / "lc_problems.json", {"fetched_at": 0, "problems": [p.model_dump() for p in CAT]})
    write_json(t / "stats_lc.json", {"level": level, "level_name": "Medium", "solved_count": 1, "verified_count": 1,
                                     "tags": {"Array": {"solved": 1, "of": 6}}, "weak_tags": ["Graph"]})
    write_jsonl(t / "solved.jsonl", [
        {"platform": "lc", "id": "lc:1", "solved_at": "x", "verified": True},
        {"platform": "cf", "id": "1A", "solved_at": "x", "verified": True}])
    monkeypatch.chdir(tmp_path)
    return t


def test_daily_lc_shows_links_and_difficulty(tmp_path, monkeypatch):
    setup_ws(tmp_path, monkeypatch)
    r = runner.invoke(app, ["daily", "--platform", "lc"])
    assert r.exit_code == 0, r.output
    assert "https://leetcode.com/problems/soal-" in r.output and "Medium" in r.output and "lc:" not in r.output
    assert "Soal 1 " not in r.output  # soal yang sudah selesai tidak muncul


def test_daily_default_platform_from_config(tmp_path, monkeypatch):
    setup_ws(tmp_path, monkeypatch)
    (tmp_path / "cpt.toml").write_text('[daily]\nplatform = "lc"\n', encoding="utf-8")
    assert "leetcode.com/problems" in runner.invoke(app, ["daily"]).output


def test_bad_platform_and_missing_data(tmp_path, monkeypatch):
    setup_ws(tmp_path, monkeypatch)
    assert runner.invoke(app, ["daily", "--platform", "zzz"]).exit_code == 1
    assert runner.invoke(app, ["stats", "--platform", "zzz"]).exit_code == 1
    (tmp_path / ".cptrack" / "lc_problems.json").unlink()
    r = runner.invoke(app, ["daily", "--platform", "lc"])
    assert r.exit_code == 1 and "cpt sync" in r.output


def test_unknown_focus_tag_lists_lc_tags(tmp_path, monkeypatch):
    setup_ws(tmp_path, monkeypatch)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--focus", "Grahp"])
    assert r.exit_code == 1 and "Graph" in r.output


def test_stats_lc(tmp_path, monkeypatch):
    setup_ws(tmp_path, monkeypatch)
    r = runner.invoke(app, ["stats", "--platform", "lc"])
    assert r.exit_code == 0 and "Medium" in r.output and "Graph" in r.output and "Array" in r.output


def test_ask_lc_prompt_and_result(tmp_path, monkeypatch):
    setup_ws(tmp_path, monkeypatch)
    seen = {}

    def fake(cmd, stdin, timeout):
        seen["stdin"] = stdin
        lines = [l for l in stdin.splitlines() if l.startswith("lc:")]
        ids = [l.split(" | ")[0] for l in lines]
        by = sorted(ids, key=lambda i: next(p.hardness for p in CAT if p.id == i))
        return json.dumps({"interpretation": "ok", "picks": [
            {"id": by[0], "role": "warmup", "reason": "a"}, {"id": by[len(by) // 2], "role": "target", "reason": "b"},
            {"id": by[-1], "role": "stretch", "reason": "c"}]})

    monkeypatch.setattr(cli, "ai_runner", fake)
    r = runner.invoke(app, ["daily", "--platform", "lc", "--ask", "graph"])
    assert r.exit_code == 0, r.output
    assert "soal LeetCode" in seen["stdin"] and "difficulty" in seen["stdin"] and "Soal 8" not in seen["stdin"]
    assert "leetcode.com/problems/" in r.output and "Tafsiran AI: ok" in r.output
