"""E2E CLI: multi-akun, --focus/--match, --ask, cache rusak, config rusak. Semua offline."""
import json

import pytest
from typer.testing import CliRunner

from cpt import cli
from cpt.cli import app
from cpt.store import read_json, write_json
from test_cli_e2e import CATALOG, PROBLEMS, REAL_CLIENT, do_sync, prob, serve, status, sub, ws  # noqa: F401

import httpx
from cpt.adapters.codeforces import CodeforcesAdapter

runner = CliRunner()
TRACK = ".cptrack"
SPLIT = "Kandidat (id | nama | rating | tag):\n"


def cands_of(ws_):
    return json.loads((ws_ / TRACK / "candidates.json").read_text(encoding="utf-8"))


def set_cfg(ws_, text):
    (ws_ / "cpt.toml").write_text(text, encoding="utf-8")


def prompt_ids(stdin):
    return [ln.split(" | ")[0] for ln in stdin.split(SPLIT)[1].splitlines() if ln]


def prompt_ids_by_rating(stdin):
    """ID kandidat urut rating naik (AI palsu harus menaati aturan warmup <= target <= stretch)."""
    rows = [ln.split(" | ") for ln in stdin.split(SPLIT)[1].splitlines() if ln]
    return [r[0] for r in sorted(rows, key=lambda r: int(r[2].split()[1]))]


def fake_ai(seen, picks_n=3):
    def f(cmd, stdin, timeout):
        seen.update(cmd=cmd, stdin=stdin, timeout=timeout)
        ids = prompt_ids_by_rating(stdin)
        return json.dumps({"interpretation": "tafsir", "picks": [
            {"id": i, "role": r, "reason": "alasan"} for i, r in zip(ids, ["warmup", "target", "stretch"][:picks_n])]})
    return f


# --- multi-akun lewat CLI ---

def serve_multi(monkeypatch, by_handle, fail=()):
    def handler(req):
        if "problemset" in req.url.path:
            return httpx.Response(200, json=PROBLEMS)
        h = req.url.params["handle"]
        if h in fail:
            return httpx.Response(200, json={"status": "FAILED", "comment": f"handle: {h} not found"})
        return httpx.Response(200, json={"status": "OK", "result": by_handle[h]})

    monkeypatch.setattr(cli.httpx, "Client", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(cli, "CodeforcesAdapter", lambda client, cache_dir, cache_days: CodeforcesAdapter(
        client, cache_dir, cache_days, min_interval=0))


def test_cli_multi_account_sync_merges(ws, monkeypatch):
    set_cfg(ws, '[user]\ncf_handle = "lama"\n[accounts]\ncf = ["satu", "dua"]\n')
    serve_multi(monkeypatch, {"lama": [sub(1, 10, "OK", CATALOG[0])], "satu": [sub(2, 20, "OK", CATALOG[2])],
                              "dua": [sub(3, 30, "OK", CATALOG[4])]})
    r = runner.invoke(app, ["sync"])
    assert r.exit_code == 0 and "3 soal AC" in r.output and "dari 3 akun" in r.output
    from cpt.store import read_jsonl
    accs = {x["account"] for x in read_jsonl(ws / TRACK / "attempts.jsonl")}
    assert accs == {"satu", "dua", "lama"}


def test_cli_multi_account_one_fails_exit_1_no_files(ws, monkeypatch):
    set_cfg(ws, '[accounts]\ncf = ["ok", "hantu"]\n')
    serve_multi(monkeypatch, {"ok": [sub(1, 10, "OK", CATALOG[0])]}, fail=("hantu",))
    r = runner.invoke(app, ["sync"])
    assert r.exit_code == 1 and "hantu" in r.output and "Traceback" not in r.output
    assert not (ws / TRACK / "solved.jsonl").exists() and not (ws / TRACK / "stats.json").exists()


def test_cli_sync_duplicate_handle_case_counts_one_account(ws, monkeypatch):
    set_cfg(ws, '[user]\ncf_handle = "Tester"\n[accounts]\ncf = ["tester"]\n')
    serve_multi(monkeypatch, {"tester": [sub(1, 10, "OK", CATALOG[0])], "Tester": [sub(1, 10, "OK", CATALOG[0])]})
    r = runner.invoke(app, ["sync"])
    assert r.exit_code == 0 and "dari 1 akun" in r.output


# --- konfigurasi rusak lewat CLI ---

@pytest.mark.parametrize("cmd", ["sync", "stats", "daily"])
@pytest.mark.parametrize("text,frag", [("[analysis\n", "tidak valid"), ("[daily]\ncandidate_pool = 1\n", "candidate_pool"),
                                       ('[accounts]\ncf = "x"\n', "accounts.cf")])
def test_cli_bad_config_is_friendly(ws, cmd, text, frag):
    set_cfg(ws, text)
    r = runner.invoke(app, [cmd])
    assert r.exit_code == 1 and frag in r.output and "Traceback" not in r.output
    assert r.exception is None or isinstance(r.exception, SystemExit)


def test_cli_bad_config_with_brackets_in_error_not_rich_markup_crash(ws):
    set_cfg(ws, '[daily]\ncandidate_pool = "[/red]"\n')
    r = runner.invoke(app, ["daily"])
    assert r.exit_code == 1 and (r.exception is None or isinstance(r.exception, SystemExit))


# --- cache problems.json rusak ---

@pytest.mark.parametrize("content", ["", "{", "null", "[]", '{"fetched_at": 1}', '{"fetched_at": 1, "problems": null}',
                                     '{"fetched_at": 1, "problems": [{"id": 1}]}', '{"fetched_at": "x", "problems": []}'])
def test_sync_recovers_from_corrupt_problems_cache(ws, monkeypatch, content):
    (ws / TRACK / "problems.json").write_text(content, encoding="utf-8")
    do_sync(monkeypatch)
    cache = read_json(ws / TRACK / "problems.json")
    assert cache["problems"]  # diambil ulang & ditulis ulang


@pytest.mark.parametrize("content", [
    pytest.param("{"),
    pytest.param(""),
    pytest.param('{"fetched_at": 1}'),
    pytest.param('{"problems": [{"id": 1}]}'),
    "[]"])
def test_daily_with_corrupt_problems_cache_no_traceback(ws, monkeypatch, content):
    do_sync(monkeypatch)
    (ws / TRACK / "problems.json").write_text(content, encoding="utf-8")
    r = runner.invoke(app, ["daily"])
    assert r.exit_code in (0, 1)
    assert r.exception is None or isinstance(r.exception, SystemExit), repr(r.exception)


@pytest.mark.parametrize("fname,content", [
    pytest.param("stats.json", "{"),
    pytest.param("stats.json", '{"level": 1000}'),
    pytest.param("solved.jsonl", "{bad\n")])
def test_daily_with_corrupt_derived_files_no_traceback(ws, monkeypatch, fname, content):
    do_sync(monkeypatch)
    (ws / TRACK / fname).write_text(content, encoding="utf-8")
    r = runner.invoke(app, ["daily"])
    assert r.exception is None or isinstance(r.exception, SystemExit), repr(r.exception)


def test_stats_with_corrupt_stats_no_traceback(ws, monkeypatch):
    do_sync(monkeypatch)
    (ws / TRACK / "stats.json").write_text("{", encoding="utf-8")
    r = runner.invoke(app, ["stats"])
    assert r.exception is None or isinstance(r.exception, SystemExit), repr(r.exception)


# --- --focus / --match ---

def test_focus_all_and_any_via_cli(ws, monkeypatch):
    do_sync(monkeypatch)
    r = runner.invoke(app, ["daily", "--focus", "dp,math", "--match", "all"])
    assert r.exit_code == 0 and cands_of(ws) == []  # tidak ada soal dengan dp DAN math
    assert "Tidak ada kandidat" in r.output
    r = runner.invoke(app, ["daily", "--focus", "dp,math", "--match", "any"])
    assert r.exit_code == 0 and cands_of(ws)


@pytest.mark.parametrize("focus", ["", " ", ",", ",,", " , ,"])
def test_focus_blank_equals_no_focus(ws, monkeypatch, focus):
    do_sync(monkeypatch)
    base = runner.invoke(app, ["daily"]).output
    r = runner.invoke(app, ["daily", "--focus", focus])
    assert r.exit_code == 0 and r.output == base


def test_focus_case_spaces_and_trailing_comma(ws, monkeypatch):
    do_sync(monkeypatch)
    r = runner.invoke(app, ["daily", "--focus", " DP , ,"])
    assert r.exit_code == 0 and all("dp" in c["tags"] for c in cands_of(ws))


def test_focus_unknown_shows_suggestion_and_does_not_write_daily(ws, monkeypatch):
    do_sync(monkeypatch)
    r = runner.invoke(app, ["daily", "--focus", "dpp,zzzzzz"])
    assert r.exit_code == 1 and "dpp" in r.output and "maksud kamu: dp" in r.output and "zzzzzz" in r.output
    assert not (ws / TRACK / "daily").exists()


def test_focus_tag_with_rich_markup_chars_is_escaped(ws, monkeypatch):
    do_sync(monkeypatch)
    r = runner.invoke(app, ["daily", "--focus", "[bold]x[/bold]"])
    assert r.exit_code == 1 and "[bold]x" in r.output


def test_match_invalid_checked_before_workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(app, ["daily", "--match", "ALL"])
    assert r.exit_code == 1 and "any atau all" in r.output


def test_match_without_focus_is_harmless(ws, monkeypatch):
    do_sync(monkeypatch)
    assert runner.invoke(app, ["daily", "--match", "all"]).exit_code == 0


# --- --ask ---

def test_ask_prompt_never_contains_handle_account_or_paths(ws, monkeypatch):
    do_sync(monkeypatch)
    set_cfg(ws, '[user]\ncf_handle = "RAHASIA_HANDLE_Z9"\ntlx_handle = "TLX_RAHASIA_Q7"\n'
                '[accounts]\ncf = ["AKUN_RAHASIA_A1"]\nleetcode = ["LC_RAHASIA_L3"]\ntlx = ["TLX2_RAHASIA"]\n')
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", fake_ai(seen))
    r = runner.invoke(app, ["daily", "--ask", "campur dp dan math"])
    assert r.exit_code == 0 and "tafsir" in r.output
    blob = seen["stdin"] + " ".join(seen["cmd"])
    for secret in ("RAHASIA", "tester", str(ws), str(ws).replace("\\", "/"), "cpt.toml", ".cptrack", "solved", "attempts"):
        assert secret.lower() not in blob.lower(), secret
    assert "campur dp dan math" in seen["stdin"]


def test_ask_prompt_agy_args_never_contain_handle(ws, monkeypatch):
    do_sync(monkeypatch)
    set_cfg(ws, '[user]\ncf_handle = "RAHASIA_HANDLE_Z9"\n[accounts]\ncf = ["AKUN_RAHASIA"]\n[ai]\nagent = "agy"\nmodel = "mm"\n')
    seen = {}

    def f(cmd, stdin, timeout):
        seen.update(cmd=cmd, stdin=stdin)
        ids = prompt_ids(cmd[2])
        return json.dumps({"picks": [{"id": ids[0], "role": "target", "reason": "r"}]})

    monkeypatch.setattr(cli, "ai_runner", f)
    r = runner.invoke(app, ["daily", "--ask", "x"])
    assert r.exit_code == 0 and seen["cmd"][0] == "agy" and seen["stdin"] == ""
    assert "rahasia" not in " ".join(seen["cmd"]).lower() and "mm" in seen["cmd"]


def test_ask_uses_timeout_and_model_from_config(ws, monkeypatch):
    do_sync(monkeypatch)
    set_cfg(ws, '[ai]\nagent = "claude"\nmodel = "opus"\ntimeout = 42\n')
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", fake_ai(seen))
    runner.invoke(app, ["daily", "--ask", "x"])
    assert seen["timeout"] == 42 and seen["cmd"][-2:] == ["--model", "opus"]


def test_ask_excludes_solved_and_unrated_from_prompt(ws, monkeypatch):
    do_sync(monkeypatch)
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", fake_ai(seen))
    runner.invoke(app, ["daily", "--ask", "x"])
    ids = prompt_ids(seen["stdin"])
    assert ids and not set(ids) & {"1A", "3A", "8A"}


def test_ask_with_focus_filters_pool_in_prompt_and_candidates(ws, monkeypatch):
    do_sync(monkeypatch)
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", fake_ai(seen, picks_n=1))
    r = runner.invoke(app, ["daily", "--ask", "apa saja", "--focus", "dp"])
    assert r.exit_code == 0
    ids = prompt_ids(seen["stdin"])
    assert ids == ["5A"]  # hanya dp yang belum AC (3A sudah AC)
    assert {c["id"] for c in cands_of(ws)} == {"5A"}


def test_ask_with_focus_match_all_two_tags_empty_pool_falls_back_without_calling_ai(ws, monkeypatch):
    do_sync(monkeypatch)
    called = []
    monkeypatch.setattr(cli, "ai_runner", lambda *a: called.append(1) or "{}")
    r = runner.invoke(app, ["daily", "--ask", "x", "--focus", "dp,math", "--match", "all"])
    assert r.exit_code == 0 and not called
    assert "tidak ada kandidat" in r.output and "Tidak ada kandidat yang cocok" in r.output
    assert cands_of(ws) == []


def test_ask_with_unknown_focus_errors_before_calling_ai(ws, monkeypatch):
    do_sync(monkeypatch)
    called = []
    monkeypatch.setattr(cli, "ai_runner", lambda *a: called.append(1) or "{}")
    r = runner.invoke(app, ["daily", "--ask", "x", "--focus", "zzzz"])
    assert r.exit_code == 1 and not called


def test_ask_when_catalog_empty_pool_empty_message(ws, monkeypatch):
    do_sync(monkeypatch)
    write_json(ws / TRACK / "problems.json", {"fetched_at": 0, "problems": []})
    called = []
    monkeypatch.setattr(cli, "ai_runner", lambda *a: called.append(1) or "{}")
    r = runner.invoke(app, ["daily", "--ask", "x"])
    assert r.exit_code == 0 and not called and "Tidak ada kandidat yang cocok" in r.output


def test_ask_with_level_none(ws, monkeypatch):
    do_sync(monkeypatch, {"status": "OK", "result": [sub(1, 1, "OK", CATALOG[7])]})  # hanya soal tanpa rating
    assert read_json(ws / TRACK / "stats.json")["level"] is None
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", fake_ai(seen))
    r = runner.invoke(app, ["daily", "--ask", "x"])
    assert r.exit_code == 0 and "belum diketahui" in seen["stdin"] and "None" not in seen["stdin"]
    assert all(800 - 200 <= int(ln.split("rating ")[1].split(" ")[0]) <= 800 + 300
               for ln in seen["stdin"].split(SPLIT)[1].splitlines() if ln)


@pytest.mark.parametrize("ask", ["", "   ", "\t\n"])
def test_blank_ask_never_calls_ai(ws, monkeypatch, ask):
    do_sync(monkeypatch)
    called = []
    monkeypatch.setattr(cli, "ai_runner", lambda *a: called.append(1) or "{}")
    r = runner.invoke(app, ["daily", "--ask", ask])
    assert r.exit_code == 0 and not called and "Meminta" not in r.output


def test_ask_special_chars_unicode_and_markup_in_request_and_output(ws, monkeypatch):
    do_sync(monkeypatch)
    req = 'dp "campur" [red]x[/red] {0} 🍪 日本語\nbaris dua'
    seen = {}

    def f(cmd, stdin, timeout):
        seen["stdin"] = stdin
        ids = prompt_ids(stdin)
        return json.dumps({"interpretation": "[bold]tafsir[/bold] 🍪", "picks": [
            {"id": ids[0], "role": "target", "reason": "[red]alasan[/red]"}]}, ensure_ascii=False)

    monkeypatch.setattr(cli, "ai_runner", f)
    r = runner.invoke(app, ["daily", "--ask", req])
    assert r.exit_code == 0, r.output
    assert req in seen["stdin"]
    assert "[bold]tafsir[/bold]" in r.output and "[red]alasan[/red]" in r.output  # markup tidak ditelan Rich
    md = next((ws / TRACK / "daily").glob("*.md")).read_text(encoding="utf-8")
    assert "[red]alasan[/red]" in md


def test_ask_ai_picks_written_to_md_and_candidates_are_pool_not_picks_only(ws, monkeypatch):
    do_sync(monkeypatch)
    seen = {}
    monkeypatch.setattr(cli, "ai_runner", fake_ai(seen, picks_n=1))
    r = runner.invoke(app, ["daily", "--ask", "x"])
    assert r.exit_code == 0 and len(cands_of(ws)) == len(prompt_ids(seen["stdin"]))
    pick_lines = [ln for ln in r.output.splitlines() if "Pemanasan" in ln or "Target" in ln or "Tantangan" in ln]
    assert len(pick_lines) == 3  # 1 dari AI + 2 peran dilengkapi otomatis
    assert sum("alasan" in ln for ln in pick_lines) == 1 and len({ln.split(":")[1].split()[0] for ln in pick_lines}) == 3


@pytest.mark.parametrize("out", [
    "", "bukan json", '{"picks": 5}', '{"picks": [{"id": 5, "role": {"a": 1}}]}', "[]", "null", "{" * 10,
    pytest.param('{"picks": [{"id": ["5A"], "role": "target"}]}'),
    pytest.param('{"picks": [{"id": {"a": 1}, "role": "target"}]}'),
])
def test_ask_fallback_when_ai_returns_garbage_types(ws, monkeypatch, out):
    do_sync(monkeypatch)
    monkeypatch.setattr(cli, "ai_runner", lambda c, s, t: out)
    r = runner.invoke(app, ["daily", "--ask", "x"])
    assert r.exit_code == 0 and r.exception is None, repr(r.exception)
    assert "Pemanasan" in r.output and "AI tidak dipakai" in r.output


def test_ask_fallback_keeps_focus_filter(ws, monkeypatch):
    do_sync(monkeypatch)
    monkeypatch.setattr(cli, "ai_runner", lambda c, s, t: "bukan json")
    r = runner.invoke(app, ["daily", "--ask", "x", "--focus", "dp"])
    assert r.exit_code == 0 and "AI tidak dipakai" in r.output
    assert cands_of(ws) and all("dp" in c["tags"] for c in cands_of(ws))
    assert all("dp" in ln for ln in r.output.splitlines() if "Target" in ln)


def test_ask_runner_unexpected_exception_is_not_swallowed_silently_as_traceback(ws, monkeypatch):
    do_sync(monkeypatch)

    def boom(c, s, t):
        raise OSError("izin ditolak")

    monkeypatch.setattr(cli, "ai_runner", boom)
    r = runner.invoke(app, ["daily", "--ask", "x"])
    assert r.exit_code == 0 and "Pemanasan" in r.output  # seharusnya fallback, bukan crash
