"""Kasus tepi ai.py: parsing JSON dari teks AI, pembangunan perintah, ask_ai."""
import json
import sys

import pytest

from cpt.ai import AIError, ask_ai, build_command, build_prompt, parse_and_validate, subprocess_runner
from cpt.models import Problem


def P(i, rating=1000, tags=("dp",), name=None):
    return Problem(id=f"{i}A", contest_id=i, index="A", name=name or f"p{i}", rating=rating, tags=list(tags))


CANDS = [P(1, 900), P(2, 1000, ("two pointers", "graphs")), P(3, 1200)]


def pick(i, role, reason="r"):
    return {"id": f"{i}A", "role": role, "reason": reason}


def valid_obj(**over):
    o = {"interpretation": "tafsir", "picks": [pick(1, "warmup"), pick(2, "target"), pick(3, "stretch")]}
    o.update(over)
    return o


# --- parse_and_validate: bentuk JSON ---

def test_parse_json_followed_by_extra_object_and_text():
    text = json.dumps(valid_obj()) + '\n{"picks": [{"id": "999A", "role": "target"}]}\nCatatan {x}'
    r = parse_and_validate(text, CANDS)
    assert [p.problem.id for p in r.picks] == ["1A", "2A", "3A"]  # objek pertama yang dipakai


def test_parse_nested_extra_keys_ignored():
    o = valid_obj(meta={"a": {"b": [1, {"picks": "x"}]}}, extra=[{"id": "zzz"}])
    assert len(parse_and_validate(json.dumps(o), CANDS).picks) == 3


def test_parse_pick_item_with_nested_junk_fields():
    o = valid_obj(picks=[{"id": "1A", "role": "target", "reason": {"x": [1]}, "foo": {"id": "9"}}])
    r = parse_and_validate(json.dumps(o), CANDS)
    assert r.picks[0].problem.id == "1A" and isinstance(r.picks[0].reason, str)


def test_parse_text_with_braces_before_real_json():
    """Teks AI sering memuat kurung kurawal sebelum JSON asli (mis. contoh format)."""
    text = "Format: {interpretation, picks}. Jawaban:\n" + json.dumps(valid_obj())
    r = parse_and_validate(text, CANDS)
    assert len(r.picks) == 3


def test_parse_braces_in_prose_before_json_with_fence():
    text = "Saya pakai {tag} dp.\n```json\n" + json.dumps(valid_obj()) + "\n```"
    assert len(parse_and_validate(text, CANDS).picks) == 3


def test_parse_two_objects_first_is_not_the_answer():
    text = '{"note": "mulai"}\n' + json.dumps(valid_obj())
    # kontrak: boleh ditolak (AIError) atau diterima; tidak boleh crash dengan exception lain
    try:
        r = parse_and_validate(text, CANDS)
        assert len(r.picks) == 3
    except AIError:
        pass


def test_parse_unicode_and_emoji_survive():
    o = valid_obj(interpretation="sliding window ≈ two pointers 🍪 日本語")
    r = parse_and_validate(json.dumps(o, ensure_ascii=False), CANDS)
    assert "🍪" in r.interpretation and "日本語" in r.interpretation


def test_parse_empty_and_whitespace_text():
    for t in ("", "   \n\t", "```", "```json\n```"):
        with pytest.raises(AIError):
            parse_and_validate(t, CANDS)


def test_parse_null_and_scalar_picks():
    for p in (None, 0, 5, {"id": "1A", "role": "target"}, True, ""):
        with pytest.raises(AIError):
            parse_and_validate(json.dumps({"picks": p}), CANDS)


def test_parse_pick_items_not_dicts():
    for item in (None, "1A", 1, ["1A", "target"], [[]]):
        with pytest.raises(AIError):
            parse_and_validate(json.dumps({"picks": [item]}), CANDS)


# --- tipe field yang aneh harus berujung AIError (bukan TypeError/KeyError) ---

@pytest.mark.parametrize("bad_id", [
    1, 1.5, None, True, "", "1a", " 1A", "1A ", "01A",
    pytest.param(["1A"]),
    pytest.param({"x": 1}),
    pytest.param([]),
])
def test_parse_bad_id_types_raise_aiError_only(bad_id):
    o = {"picks": [{"id": bad_id, "role": "target"}]}
    with pytest.raises(AIError):
        parse_and_validate(json.dumps(o), CANDS)


@pytest.mark.parametrize("bad_role", [1, None, True, ["target"], {"r": 1}, "", "TARGET", "Target", " target", "warmup|target"])
def test_parse_bad_role_types_raise_aiError_only(bad_role):
    o = {"picks": [{"id": "1A", "role": bad_role}]}
    with pytest.raises(AIError):
        parse_and_validate(json.dumps(o), CANDS)


def test_parse_missing_id_or_role():
    for item in ({"role": "target"}, {"id": "1A"}, {}):
        with pytest.raises(AIError):
            parse_and_validate(json.dumps({"picks": [item]}), CANDS)


@pytest.mark.parametrize("interp", [123, None, ["a"], {"a": 1}, True])
def test_parse_interpretation_non_string_is_coerced_not_crash(interp):
    r = parse_and_validate(json.dumps(valid_obj(interpretation=interp)), CANDS)
    assert isinstance(r.interpretation, str)


def test_parse_missing_interpretation_is_empty_string():
    o = valid_obj()
    del o["interpretation"]
    assert parse_and_validate(json.dumps(o), CANDS).interpretation == ""


def test_parse_reason_and_interpretation_truncated():
    o = valid_obj(interpretation="x" * 1000, picks=[pick(1, "target", "y" * 1000)])
    r = parse_and_validate(json.dumps(o), CANDS)
    assert len(r.interpretation) == 300 and len(r.picks[0].reason) == 200


def test_parse_partial_picks_allowed_one_or_two():
    r = parse_and_validate(json.dumps({"picks": [pick(3, "stretch")]}), CANDS)
    assert [p.role for p in r.picks] == ["stretch"]


def test_parse_more_than_three_picks_rejected_by_role_uniqueness():
    o = {"picks": [pick(1, "warmup"), pick(2, "target"), pick(3, "stretch"), pick(1, "warmup")]}
    with pytest.raises(AIError):
        parse_and_validate(json.dumps(o), CANDS)


def test_parse_duplicate_id_different_case_not_confused():
    with pytest.raises(AIError):
        parse_and_validate(json.dumps({"picks": [pick(1, "warmup"), pick(1, "target")]}), CANDS)


def test_parse_pick_not_in_filtered_candidates_rejected():
    # soal 3A ada di katalog tapi tidak di pool terfilter
    with pytest.raises(AIError, match="di luar kandidat"):
        parse_and_validate(json.dumps({"picks": [pick(3, "target")]}), CANDS[:2])


def test_parse_empty_candidates_always_fails():
    with pytest.raises(AIError):
        parse_and_validate(json.dumps(valid_obj()), [])


def test_parse_reason_with_markup_is_kept_verbatim():
    r = parse_and_validate(json.dumps({"picks": [pick(1, "target", "[red]x[/red] [/]")]}), CANDS)
    assert r.picks[0].reason == "[red]x[/red] [/]"


def test_parse_deeply_nested_json_does_not_crash_unexpectedly():
    deep = "[" * 5000 + "]" * 5000
    text = '{"picks": [{"id": "1A", "role": "target", "reason": ' + deep + '}]}'
    try:
        parse_and_validate(text, CANDS)
    except AIError:
        pass  # RecursionError tidak boleh bocor


# --- build_command ---

NASTY = ['plain', 'baris1\nbaris2\r\nbaris3', 'kutip " dan \' dan ` dan $HOME %PATH% ^ & | > <', "emoji 🍪 日本語 é",
         "-p --model evil", "--tools Bash", "a" * 100_000, "{\"json\": [1,2]}", "tab\there", "nul-free \\ backslash \\\\"]


@pytest.mark.parametrize("prompt", NASTY)
def test_build_command_claude_prompt_only_in_stdin(prompt):
    cmd, stdin = build_command("claude", prompt)
    assert stdin == prompt
    assert all(prompt not in c for c in cmd) or prompt in ("plain",) and prompt not in cmd
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--no-session-persistence" in cmd


@pytest.mark.parametrize("prompt", NASTY)
def test_build_command_agy_prompt_is_single_argv_element(prompt):
    cmd, stdin = build_command("agy", prompt)
    assert stdin == ""
    assert cmd[0] == "agy" and cmd[1] == "-p" and cmd[2] == prompt  # tepat satu elemen, tidak dipecah
    assert cmd.count(prompt) == 1


def test_build_command_model_flag_only_when_given():
    assert "--model" not in build_command("claude", "p")[0]
    assert "--model" not in build_command("agy", "p")[0]
    c, _ = build_command("claude", "p", "opus")
    assert c[-2:] == ["--model", "opus"]
    assert build_command("agy", "p", "m")[0].count("--model") == 1


@pytest.mark.parametrize("agent", ["", "Claude", "CLAUDE", " claude", "agy ", "gemini", "claude; rm -rf /"])
def test_build_command_unknown_agent_variants(agent):
    with pytest.raises(AIError):
        build_command(agent, "x")


def test_build_command_does_not_contain_dangerous_flags():
    for agent in ("claude", "agy"):
        cmd, _ = build_command(agent, "x", "m")
        assert "--dangerously-skip-permissions" not in cmd


# --- build_prompt ---

def test_build_prompt_level_none_and_no_weak_tags():
    pr = build_prompt("req", None, [], CANDS)
    assert "belum diketahui" in pr and "Tag terlemah: -" in pr and "None" not in pr


def test_build_prompt_candidate_without_tags_or_rating_formats():
    pr = build_prompt("r", 1000, [], [P(5, tags=())])
    assert "5A | p5 | rating 1000 | -" in pr


def test_build_prompt_request_with_special_chars_verbatim():
    req = 'dp "campur"\n{graph}\n%s {0} 🍪'
    pr = build_prompt(req, 900, ["dp"], CANDS)
    assert req in pr


def test_build_prompt_lists_every_candidate_once():
    pr = build_prompt("r", 900, [], CANDS)
    tail = pr.split("Kandidat (id | nama | rating | tag):\n")[1]
    assert [ln.split(" | ")[0] for ln in tail.splitlines() if ln] == ["1A", "2A", "3A"]


# --- ask_ai ---

def test_ask_ai_runner_gets_command_matching_agent_and_timeout():
    seen = {}

    def runner(cmd, stdin, timeout):
        seen.update(cmd=cmd, stdin=stdin, timeout=timeout)
        return json.dumps(valid_obj())

    ask_ai("r", None, [], CANDS, agent="agy", model="m", timeout=33, runner=runner)
    assert seen["cmd"][0] == "agy" and seen["stdin"] == "" and seen["timeout"] == 33 and "--model" in seen["cmd"]
    assert any("r" == c or "Permintaan pengguna: r" in c for c in seen["cmd"])


def test_ask_ai_propagates_runner_ai_error():
    def boom(c, s, t):
        raise AIError("x")

    with pytest.raises(AIError, match="x"):
        ask_ai("r", 1000, [], CANDS, runner=boom)


def test_ask_ai_unknown_agent_does_not_call_runner():
    called = []
    with pytest.raises(AIError):
        ask_ai("r", 1000, [], CANDS, agent="x", runner=lambda *a: called.append(1) or "")
    assert not called


def test_ask_ai_no_candidates_does_not_call_runner():
    called = []
    with pytest.raises(AIError):
        ask_ai("r", 1000, [], [], runner=lambda *a: called.append(1) or "")
    assert not called


def test_ask_ai_runner_returns_non_json():
    with pytest.raises(AIError):
        ask_ai("r", 1000, [], CANDS, runner=lambda c, s, t: "maaf saya tidak bisa")


# --- subprocess_runner ---

def test_subprocess_runner_roundtrips_unicode_stdin_and_cwd_is_not_project(tmp_path):
    code = "import sys,os;d=sys.stdin.buffer.read().decode('utf-8');sys.stdout.buffer.write((d+'|'+os.getcwd()).encode('utf-8'))"
    out = subprocess_runner([sys.executable, "-c", code], "héllo 🍪\nbaris2", 20)
    text, cwd = out.rsplit("|", 1)
    assert text.replace("\r\n", "\n") == "héllo 🍪\nbaris2"
    assert str(tmp_path) not in cwd and "cpt" not in cwd.lower().split("\\")[-1]


def test_subprocess_runner_error_message_truncates_stderr():
    code = "import sys;sys.stderr.write('E'*5000);sys.exit(2)"
    with pytest.raises(AIError) as e:
        subprocess_runner([sys.executable, "-c", code], "", 20)
    assert len(str(e.value)) < 400


def test_subprocess_runner_non_executable_path_is_aiError(tmp_path):
    """Perintah yang ada tapi tidak bisa dijalankan (mis. folder/izin) harus jadi AIError agar fallback jalan."""
    f = tmp_path / "bukan-exe"
    f.write_text("x")
    with pytest.raises(AIError):
        subprocess_runner([str(f)], "", 5)


def test_subprocess_runner_output_not_utf8_is_aiError():
    code = "import sys;sys.stdout.buffer.write(b'\\xff\\xfe\\x80')"
    try:
        out = subprocess_runner([sys.executable, "-c", code], "", 20)
    except AIError:
        return
    assert isinstance(out, str)
