"""End-to-end CLI (CliRunner + subprocess) dengan data sintetis, semua offline."""
import json
import os
import subprocess
import sys
from datetime import date

import httpx
import pytest
from typer.testing import CliRunner

from cpt import cli
from cpt.adapters.codeforces import CodeforcesAdapter
from cpt.cli import app
from cpt.store import read_json, read_jsonl, write_json, write_jsonl

runner = CliRunner()
REAL_CLIENT = httpx.Client


def prob(cid, idx, rating=None, tags=("math",)):
    d = {"contestId": cid, "index": idx, "name": f"P{cid}{idx}", "tags": list(tags)}
    if rating is not None:
        d["rating"] = rating
    return d


CATALOG = [prob(1, "A", 1000), prob(2, "A", 900), prob(3, "A", 1000, ("dp",)), prob(4, "A", 1000),
           prob(5, "A", 1200, ("dp",)), prob(6, "A", 800), prob(7, "A", 1200), prob(8, "A")]
PROBLEMS = {"status": "OK", "result": {
    "problems": CATALOG,
    "problemStatistics": [{"contestId": c["contestId"], "index": c["index"], "solvedCount": 10 + c["contestId"]}
                          for c in CATALOG]}}


def sub(sid, t, verdict, problem):
    d = {"id": sid, "creationTimeSeconds": t, "programmingLanguage": "C++20", "problem": problem}
    if verdict:
        d["verdict"] = verdict
    return d


def status(extra=()):
    return {"status": "OK", "result": [
        sub(1, 1000, "WRONG_ANSWER", CATALOG[0]),
        sub(2, 2000, "OK", CATALOG[0]),
        sub(3, 3000, "OK", CATALOG[2]),
        *extra]}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("CPT_HOME", str(tmp_path))
    assert runner.invoke(app, ["init", str(tmp_path)]).exit_code == 0
    cfg = tmp_path / "cpt.toml"
    cfg.write_text(cfg.read_text().replace('cf = []', 'cf = ["tester"]'))
    (tmp_path / "cf" / "1A.cpp").write_text("x")
    return tmp_path


def serve(monkeypatch, status_body, calls=None):
    def handler(req):
        if calls is not None:
            calls.append(req.url.path)
        if "problemset" in req.url.path:
            return httpx.Response(200, json=PROBLEMS)
        return httpx.Response(200, json=status_body)

    monkeypatch.setattr(cli.httpx, "Client",
                        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(cli, "CodeforcesAdapter",
                        lambda client, cache_dir, cache_days: CodeforcesAdapter(
                            client, cache_dir, cache_days, min_interval=0))


def do_sync(monkeypatch, body=None):
    serve(monkeypatch, body or status())
    r = runner.invoke(app, ["sync"])
    assert r.exit_code == 0, r.output
    return r


def test_sync_writes_files(ws, monkeypatch):
    r = do_sync(monkeypatch)
    assert "2 soal AC terverifikasi" in r.output and "3 submission" in r.output
    solved = {s["id"]: s for s in read_jsonl(ws / ".cptrack" / "solved.jsonl")}
    assert solved["1A"]["verified"] and solved["1A"]["attempts"] == 2 and solved["1A"]["file"] == "cf/1A.cpp"
    assert solved["3A"]["verified"] and solved["3A"]["file"] is None
    assert len(read_jsonl(ws / ".cptrack" / "attempts.jsonl")) == 3
    assert read_json(ws / ".cptrack" / "stats.json")["solved_count"] == 2


def test_sync_idempotent_and_no_tmp_leftovers(ws, monkeypatch):
    do_sync(monkeypatch)
    snap = {p.name: p.read_bytes() for p in (ws / ".cptrack").glob("*.json*")}
    do_sync(monkeypatch)
    now = {p.name: p.read_bytes() for p in (ws / ".cptrack").glob("*.json*")}
    bak = now.pop("solved.jsonl.bak")  # cadangan sebelum menimpa: isinya solved.jsonl sync sebelumnya
    assert bak == snap["solved.jsonl"]
    assert now == snap
    assert not list(ws.rglob("*.tmp"))


def test_sync_reports_local_only_and_unparsed(ws, monkeypatch):
    (ws / "cf" / "9Z.cpp").write_text("x")
    (ws / "cf" / "notes.txt").write_text("x")
    r = do_sync(monkeypatch)
    assert "nama file tidak terbaca" in r.output and "cf/notes.txt" in r.output


def test_sync_empty_handle(ws, monkeypatch):
    (ws / "cpt.toml").write_text((ws / "cpt.toml").read_text().replace('["tester"]', '[]'))
    calls = []
    serve(monkeypatch, status(), calls)
    r = runner.invoke(app, ["sync"])
    assert r.exit_code == 1 and "belum ada akun" in r.output
    assert not (ws / ".cptrack" / "solved.jsonl").exists()


def test_sync_api_failure_exit_1(ws, monkeypatch):
    serve(monkeypatch, {"status": "FAILED", "comment": "handle: not found"})
    r = runner.invoke(app, ["sync"])
    assert r.exit_code == 1 and "not found" in r.output


def test_sync_without_workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("CPT_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    for cmd in ("sync", "stats", "daily"):
        r = runner.invoke(app, [cmd])
        assert r.exit_code == 1 and "cpt init" in r.output


def test_sync_compilation_error_and_testing_not_solved(ws, monkeypatch):
    p9 = prob(9, "A", 1100)
    body = status([sub(4, 4000, "COMPILATION_ERROR", p9), sub(5, 5000, "TESTING", p9),
                   sub(6, 6000, None, prob(10, "A", 1100))])  # tanpa verdict -> dilewati
    do_sync(monkeypatch, body)
    ids = {s["id"] for s in read_jsonl(ws / ".cptrack" / "solved.jsonl")}
    assert "9A" not in ids and "10A" not in ids
    att = read_jsonl(ws / ".cptrack" / "attempts.jsonl")
    assert {a["verdict"] for a in att if a["id"] == "9A"} == {"COMPILATION_ERROR", "TESTING"}
    assert not any(a["id"] == "10A" for a in att)


def test_sync_ok_after_compilation_error_counts_attempts(ws, monkeypatch):
    p9 = prob(9, "A", 1100)
    body = status([sub(4, 4000, "COMPILATION_ERROR", p9), sub(5, 5000, "OK", p9)])
    do_sync(monkeypatch, body)
    s = {x["id"]: x for x in read_jsonl(ws / ".cptrack" / "solved.jsonl")}
    assert s["9A"]["verified"] and s["9A"]["attempts"] == 2


def test_sync_unrated_problem(ws, monkeypatch):
    body = status([sub(7, 7000, "OK", CATALOG[7])])  # 8A tanpa rating
    do_sync(monkeypatch, body)
    s = {x["id"]: x for x in read_jsonl(ws / ".cptrack" / "solved.jsonl")}
    assert s["8A"]["verified"] and s["8A"]["rating"] is None
    st = read_json(ws / ".cptrack" / "stats.json")
    assert st["solved_count"] == 3 and st["level"] == 1000  # median hanya dari soal ber-rating


def test_stats_only_unrated_solved(ws, monkeypatch):
    do_sync(monkeypatch, {"status": "OK", "result": [sub(1, 1, "OK", CATALOG[7])]})
    r = runner.invoke(app, ["stats"])
    assert r.exit_code == 0 and "belum ada soal ber-rating" in r.output


def test_stats_before_sync(ws):
    r = runner.invoke(app, ["stats"])
    assert r.exit_code == 1 and "cpt sync" in r.output


def test_daily_before_sync(ws):
    r = runner.invoke(app, ["daily"])
    assert r.exit_code == 1 and "cpt sync" in r.output
    assert not (ws / ".cptrack" / "daily").exists()


def test_stats_after_sync(ws, monkeypatch):
    do_sync(monkeypatch)
    r = runner.invoke(app, ["stats"])
    assert r.exit_code == 0
    assert "Level" in r.output and "1000" in r.output and "math" in r.output
    assert "data belum cukup" in r.output  # attempted < min_attempts


def test_daily_after_sync(ws, monkeypatch):
    do_sync(monkeypatch)
    r = runner.invoke(app, ["daily"])
    assert r.exit_code == 0, r.output
    today = date.today().isoformat()
    md = (ws / ".cptrack" / "daily" / f"{today}.md").read_text(encoding="utf-8")
    assert md.startswith(f"# Soal harian {today}")
    cands = json.loads((ws / ".cptrack" / "candidates.json").read_text(encoding="utf-8"))
    assert cands
    cand_ids = {c["id"] for c in cands}
    # soal yang sudah AC tidak boleh muncul; soal tanpa rating juga tidak
    assert not cand_ids & {"1A", "3A", "8A"}
    for sid in ("1A", "3A", "8A"):
        assert sid not in md and sid not in r.output.replace("P1A", "")
    assert "Pemanasan" in r.output and "Target" in r.output


def test_daily_skips_problem_with_local_file(ws, monkeypatch):
    # file lokal 4A tanpa AC: tidak dihitung selesai (level/statistik), tapi sudah dikerjakan -> tidak disarankan lagi
    (ws / "cf" / "4A.cpp").write_text("x")
    do_sync(monkeypatch)
    runner.invoke(app, ["daily"])
    cands = json.loads((ws / ".cptrack" / "candidates.json").read_text(encoding="utf-8"))
    assert "4A" not in {c["id"] for c in cands}
    assert read_json(ws / ".cptrack" / "stats.json")["solved_count"] == len(
        [1 for r in (ws / ".cptrack" / "solved.jsonl").read_text(encoding="utf-8").splitlines() if '"verified": true' in r or '"verified":true' in r])


def test_daily_rerun_same_day_deterministic(ws, monkeypatch):
    do_sync(monkeypatch)
    a = runner.invoke(app, ["daily"]).output
    b = runner.invoke(app, ["daily"]).output
    assert a == b


def test_daily_no_candidates(ws, monkeypatch):
    do_sync(monkeypatch)
    write_json(ws / ".cptrack" / "problems.json", {"fetched_at": 0, "problems": []})
    r = runner.invoke(app, ["daily"])
    assert r.exit_code == 0 and "Tidak ada kandidat" in r.output
    assert read_json(ws / ".cptrack" / "candidates.json") == []


def test_daily_cp1252_stdout_subprocess(ws, monkeypatch):
    """Regresi: emoji di output daily tidak boleh crash saat stdout cp1252."""
    do_sync(monkeypatch)
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "CPT_HOME": str(ws), "PYTHONUTF8": "0"}
    p = subprocess.run([sys.executable, "-c", "from cpt.cli import app; app()", "daily"],
                       env=env, capture_output=True, cwd=str(ws), timeout=60)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    out = p.stdout.decode("utf-8")
    assert "🍪" in out and "Traceback" not in p.stderr.decode("utf-8", "replace")
    assert (ws / ".cptrack" / "daily" / f"{date.today().isoformat()}.md").is_file()


def test_daily_md_is_utf8(ws, monkeypatch):
    do_sync(monkeypatch)
    runner.invoke(app, ["daily"])
    raw = (ws / ".cptrack" / "daily" / f"{date.today().isoformat()}.md").read_bytes()
    assert "🍪".encode() in raw


# --- store ---

def test_store_jsonl_roundtrip_atomic(tmp_path):
    p = tmp_path / "sub" / "x.jsonl"
    rows = [{"b": 1, "a": "é🍪"}, {"a": 2}]
    write_jsonl(p, iter(rows))
    assert read_jsonl(p) == rows
    assert not list(tmp_path.rglob("*.tmp"))
    write_jsonl(p, [])
    assert read_jsonl(p) == [] and not list(tmp_path.rglob("*.tmp"))


def test_store_defaults_and_blank_lines(tmp_path):
    assert read_jsonl(tmp_path / "none.jsonl") == []
    assert read_json(tmp_path / "none.json", default=5) == 5
    f = tmp_path / "b.jsonl"
    f.write_text('{"a": 1}\n\n  \n{"a": 2}\n', encoding="utf-8")
    assert read_jsonl(f) == [{"a": 1}, {"a": 2}]


def test_store_write_failure_keeps_old_file(tmp_path):
    p = tmp_path / "x.json"
    write_json(p, {"v": 1})
    with pytest.raises(TypeError):
        write_json(p, {"v": object()})
    assert read_json(p) == {"v": 1}
    assert not list(tmp_path.glob("*.tmp"))


def test_daily_focus_tag_and_unknown_tag(ws, monkeypatch):
    do_sync(monkeypatch)
    cat = read_json(ws / ".cptrack" / "problems.json")["problems"]
    tag = next(t for p in cat for t in p["tags"])
    r = runner.invoke(app, ["daily", "--focus", tag])
    assert r.exit_code == 0
    cands = json.loads((ws / ".cptrack" / "candidates.json").read_text(encoding="utf-8"))
    assert all(tag in c["tags"] for c in cands)
    bad = runner.invoke(app, ["daily", "--focus", "tagngawur"])
    assert bad.exit_code == 1 and "Tag tidak dikenal" in bad.output
    assert runner.invoke(app, ["daily", "--match", "x"]).exit_code == 1


def _ids_of_catalog(ws):
    return [p["id"] for p in read_json(ws / ".cptrack" / "problems.json")["problems"]]


def test_daily_ask_uses_ai_picks_from_candidates(ws, monkeypatch):
    do_sync(monkeypatch)
    import cpt.cli as cli
    seen = {}

    def fake(cmd, stdin, timeout):
        seen["stdin"] = stdin
        rows = [line.split(" | ") for line in stdin.split("Kandidat (id | nama | rating | tag):\n")[1].splitlines() if line]
        ids = [r[0] for r in sorted(rows, key=lambda r: int(r[2].split()[1]))]  # urut rating: warmup <= target <= stretch
        roles = ["warmup", "target", "stretch"]
        return json.dumps({"interpretation": "tafsir-uji", "picks": [
            {"id": i, "role": r, "reason": "alasan-uji"} for i, r in zip(ids, roles)]})

    monkeypatch.setattr(cli, "ai_runner", fake)
    r = runner.invoke(app, ["daily", "--ask", "mau yang pakai dp"])
    assert r.exit_code == 0 and "tafsir-uji" in r.output and "alasan-uji" in r.output
    assert "mau yang pakai dp" in seen["stdin"] and "tester" not in seen["stdin"]  # handle tidak bocor
    cands = {c["id"] for c in json.loads((ws / ".cptrack" / "candidates.json").read_text(encoding="utf-8"))}
    assert cands <= set(_ids_of_catalog(ws))


def test_daily_ask_falls_back_when_ai_invents_problem(ws, monkeypatch):
    do_sync(monkeypatch)
    import cpt.cli as cli
    monkeypatch.setattr(cli, "ai_runner", lambda c, i, t: '{"picks":[{"id":"99999Z","role":"target","reason":"x"}]}')
    r = runner.invoke(app, ["daily", "--ask", "apa saja"])
    assert r.exit_code == 0 and "AI tidak dipakai" in r.output and "di luar kandidat" in r.output
    assert "Tantangan" in r.output and "Pemanasan" in r.output  # tetap ada rekomendasi otomatis
    pick_lines = [ln for ln in r.output.splitlines() if "Pemanasan" in ln or "Target" in ln or "Tantangan" in ln]
    assert len(pick_lines) == 3 and not any("99999Z" in ln for ln in pick_lines)


def test_daily_ask_falls_back_when_agent_missing(ws, monkeypatch):
    do_sync(monkeypatch)
    import cpt.cli as cli
    from cpt.ai import AIError

    def boom(c, i, t):
        raise AIError("perintah 'claude' tidak ditemukan di PATH")

    monkeypatch.setattr(cli, "ai_runner", boom)
    r = runner.invoke(app, ["daily", "--ask", "apa saja"])
    assert r.exit_code == 0 and "tidak ditemukan" in r.output and "Pemanasan" in r.output
