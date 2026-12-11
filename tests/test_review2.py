"""Regresi dari review tahap 2."""
import json

import pytest

from cpt.ai import AIError, clean_text, parse_and_validate
from cpt.models import Problem
from cpt.recommender import ai_pool, matches_focus


def P(i, rating, tags, cnt=0, name="n"):
    return Problem(id=f"{i}A", contest_id=i, index="A", name=name, rating=rating, tags=list(tags), solved_count=cnt)


def test_ai_pool_applies_focus_before_limit():
    popular = [P(i, 1200, ("implementation",), cnt=10_000 - i) for i in range(1, 200)]
    target = [P(500 + i, 1200, ("dp", "graphs"), cnt=1) for i in range(5)]
    pool = ai_pool(popular + target, set(), 1200, limit=80, focus_tags=["dp", "graphs"], match="all")
    assert {p.id for p in pool} == {p.id for p in target}  # semua 5 soal cocok sampai ke AI
    assert ai_pool(popular, set(), 1200, focus_tags=["dp"]) == []


def test_matches_focus():
    p = P(1, 800, ("dp", "math"))
    assert matches_focus(p, None) and matches_focus(p, []) and matches_focus(p, ["dp"], "any")
    assert matches_focus(p, ["dp", "math"], "all") and not matches_focus(p, ["dp", "graphs"], "all")
    assert not matches_focus(p, ["graphs"], "any")


CANDS = [P(1, 800, ("a",)), P(2, 1000, ("a",)), P(3, 1200, ("a",))]


def _j(*pairs):
    return json.dumps({"picks": [{"id": i, "role": r, "reason": "x"} for i, r in pairs]})


def test_ai_roles_reassigned_by_rating():
    ok = parse_and_validate(_j(("1A", "warmup"), ("2A", "target"), ("3A", "stretch")), CANDS)
    assert [(p.role, p.problem.id) for p in ok.picks] == [("warmup", "1A"), ("target", "2A"), ("stretch", "3A")]
    assert [p.role for p in parse_and_validate(_j(("2A", "target")), CANDS).picks] == ["target"]  # sebagian tetap sah
    bad = parse_and_validate(_j(("3A", "warmup"), ("1A", "stretch"), ("2A", "target")), CANDS)  # peran terbalik
    assert [(p.role, p.problem.id) for p in bad.picks] == [("warmup", "1A"), ("target", "2A"), ("stretch", "3A")]
    two = parse_and_validate(_j(("3A", "warmup"), ("1A", "stretch")), CANDS)
    assert [(p.role, p.problem.id) for p in two.picks] == [("warmup", "1A"), ("stretch", "3A")]


def test_clean_text_removes_terminal_escapes():
    assert clean_text("a\x1b]0;judul\x07b\x1b[31mc\r\n") == "a]0;judulb[31mc\n"
    assert "\x1b" not in clean_text("x\x1b[31mmerah\x1b[0m") and clean_text("baris\nbaru\ttab") == "baris\nbaru\ttab"


def test_reason_and_interpretation_cleaned():
    text = json.dumps({"interpretation": "i\x1b[31m", "picks": [{"id": "1A", "role": "target", "reason": "r\x1b]0;x\x07"}]})
    r = parse_and_validate(text, CANDS)
    assert "\x1b" not in r.interpretation and "\x1b" not in r.picks[0].reason and "\x07" not in r.picks[0].reason


import sys
import time

import httpx

from cpt.adapters.codeforces import CodeforcesAdapter, CodeforcesError
from cpt.ai import build_command, subprocess_runner
from cpt.config import AiCfg, ConfigError, load_config


def _adapter(tmp_path, payload):
    return CodeforcesAdapter(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload))),
                             tmp_path, min_interval=0)


@pytest.mark.parametrize("payload", [
    [], "teks", None,
    {"status": "OK", "result": {"problems": [{"contestId": 1, "index": "A", "tags": "bukan-list"}], "problemStatistics": []}},
    {"status": "OK", "result": {"problems": []}},  # tanpa problemStatistics
])
def test_problemset_malformed_is_codeforces_error(tmp_path, payload):
    with pytest.raises(CodeforcesError):
        _adapter(tmp_path, payload).fetch_problems()


@pytest.mark.parametrize("result", [
    [{"verdict": "OK", "problem": {"contestId": 1, "index": "A"}}],  # tanpa creationTimeSeconds
    [{"verdict": "OK", "creationTimeSeconds": "x", "problem": {"contestId": 1, "index": "A"}}],
    [{"verdict": "OK", "creationTimeSeconds": 1, "problem": {"contestId": 1, "index": "A", "tags": 5}}],
    "bukan-list",
])
def test_user_status_malformed_is_codeforces_error(tmp_path, result):
    with pytest.raises(CodeforcesError):
        _adapter(tmp_path, {"status": "OK", "result": result}).fetch_attempts("x")


def test_claude_command_disables_mcp_and_tools():
    cmd, _ = build_command("claude", "p")
    assert "--strict-mcp-config" in cmd and cmd[cmd.index("--tools") + 1] == ""


def test_timeout_kills_child_process_tree_quickly():
    code = ("import subprocess,sys,time;"
            "subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);time.sleep(30)")
    t0 = time.time()
    with pytest.raises(AIError, match="detik"):
        subprocess_runner([sys.executable, "-c", code], "", 1)
    assert time.time() - t0 < 15  # tidak menggantung menunggu anak yang memegang pipa


def test_aicfg_validation(tmp_path):
    with pytest.raises(Exception):
        AiCfg(agent="gpt")
    with pytest.raises(Exception):
        AiCfg(model="--dangerously-skip-permissions")
    assert AiCfg(model="gemini-4-neon-low").model == "gemini-4-neon-low" and AiCfg(model="").model == ""
    (tmp_path / "cpt.toml").write_text('[ai]\nagent = "gpt"\n')
    with pytest.raises(ConfigError, match="ai.agent"):
        load_config(tmp_path)
