import json

import pytest

from cpt.ai import AIError, ask_ai, build_command, build_prompt, parse_and_validate, subprocess_runner
from cpt.models import Problem


def P(i, rating=1000, tags=("dp",)):
    return Problem(id=f"{i}A", contest_id=i, index="A", name=f"p{i}", rating=rating, tags=list(tags))


CANDS = [P(1, 900), P(2, 1000, ("two pointers", "graphs")), P(3, 1200)]


def good(**over):
    obj = {"interpretation": "sliding window ≈ two pointers", "picks": [
        {"id": "3A", "role": "stretch", "reason": "r3"}, {"id": "1A", "role": "warmup", "reason": "r1"},
        {"id": "2A", "role": "target", "reason": "r2"}]}
    obj.update(over)
    return obj


def test_parse_valid_sorted_by_role_and_code_fence():
    text = "Tentu!\n```json\n" + json.dumps(good()) + "\n```\nsemoga membantu"
    r = parse_and_validate(text, CANDS)
    assert [p.role for p in r.picks] == ["warmup", "target", "stretch"]
    assert [p.problem.id for p in r.picks] == ["1A", "2A", "3A"]
    assert "two pointers" in r.interpretation


@pytest.mark.parametrize("text", [
    "tidak ada json",
    '{"picks": []}',
    '{"picks": "x"}',
    '{"picks": [{"id": "999A", "role": "target"}]}',  # soal karangan
    json.dumps(good(picks=[{"id": "1A", "role": "target"}, {"id": "1A", "role": "stretch"}])),  # id ganda
    json.dumps(good(picks=[{"id": "1A", "role": "target"}, {"id": "2A", "role": "target"}])),  # peran ganda
    json.dumps(good(picks=[{"id": "1A", "role": "boss"}])),  # peran tak dikenal
    '{"picks": [1, 2]}',
    "[1,2,3]",
    '{"picks": [{"id": "1A", "role": "target"}',  # JSON terpotong
])
def test_parse_rejects_invalid(text):
    with pytest.raises(AIError):
        parse_and_validate(text, CANDS)


def test_prompt_contains_only_public_data_and_request():
    pr = build_prompt("sliding window", 1100, ["dp"], CANDS)
    assert "sliding window" in pr and "2A | p2 | rating 1000 | two pointers, graphs" in pr
    assert "handle_pengguna_contoh" not in pr


def test_build_command_claude_no_tools_stdin():
    cmd, stdin = build_command("claude", "PROMPT")
    assert cmd[:2] == ["claude", "-p"] and "--tools" in cmd and cmd[cmd.index("--tools") + 1] == ""
    assert stdin == "PROMPT" and "PROMPT" not in cmd


def test_build_command_agy_and_unknown():
    cmd, stdin = build_command("agy", "PROMPT", model="m")
    assert cmd[:3] == ["agy", "-p", "PROMPT"] and cmd[-2:] == ["--model", "m"] and stdin == ""
    with pytest.raises(AIError):
        build_command("gpt", "x")


def test_ask_ai_uses_runner():
    seen = {}

    def runner(cmd, stdin, timeout):
        seen.update(cmd=cmd, stdin=stdin, timeout=timeout)
        return json.dumps(good())

    r = ask_ai("req", 1000, [], CANDS, runner=runner, timeout=7)
    assert len(r.picks) == 3 and seen["timeout"] == 7 and "req" in seen["stdin"]


def test_ask_ai_no_candidates():
    with pytest.raises(AIError):
        ask_ai("req", 1000, [], [])


def test_subprocess_runner_missing_binary_and_timeout():
    with pytest.raises(AIError, match="tidak ditemukan"):
        subprocess_runner(["binary-yang-tidak-ada-xyz"], "", 5)
    import sys
    with pytest.raises(AIError, match="detik"):
        subprocess_runner([sys.executable, "-c", "import time; time.sleep(5)"], "", 1)


def test_subprocess_runner_nonzero_exit():
    import sys
    with pytest.raises(AIError, match="kode 3"):
        subprocess_runner([sys.executable, "-c", "import sys; sys.exit(3)"], "", 10)
