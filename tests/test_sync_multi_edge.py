"""Multi-akun Codeforces: gabungan AC, idempotensi, kegagalan, duplikasi."""
import pytest

from cpt.adapters.codeforces import CodeforcesError
from cpt.config import AccountsCfg, Config, Workspace
from cpt.models import Attempt, Problem
from cpt.store import read_jsonl
from cpt.sync import run_sync


def A(pid, verdict, t, sid):
    return Attempt(id=pid, verdict=verdict, time=t, submission_id=sid)


def P(pid, rating=1000):
    return Problem(id=pid, contest_id=int(pid[:-1]), index=pid[-1], name="n" + pid, rating=rating, tags=["math"])


class Fake:
    name = "cf"

    def __init__(self, data, catalog=()):
        self.data, self.catalog, self.calls = data, list(catalog), []

    def fetch_attempts(self, handle):
        self.calls.append(handle)
        if handle not in self.data:
            raise CodeforcesError("handle not found")
        return list(self.data[handle]), []

    def fetch_problems(self):
        return self.catalog


def ws_for(tmp_path, cf, legacy=""):
    (tmp_path / "cf").mkdir(exist_ok=True)
    (tmp_path / ".cptrack").mkdir(exist_ok=True)
    cfg = Config(accounts=AccountsCfg(cf=cf))
    cfg.user.cf_handle = legacy
    return Workspace(root=tmp_path, config=cfg)


T = lambda d: f"2026-01-{d:02d}T00:00:00+00:00"  # noqa: E731
CAT = [P("1A"), P("2A"), P("3A")]


def snap(ws):
    return (ws.track / "solved.jsonl").read_bytes(), (ws.track / "attempts.jsonl").read_bytes(), \
        (ws.track / "stats.json").read_bytes()


def test_duplicate_handles_different_case_fetched_once(tmp_path):
    ws = ws_for(tmp_path, ["Tourist", "tourist", "TOURIST"], legacy="tOuRiSt")
    fk = Fake({"Tourist": [A("1A", "OK", T(1), 1)]}, CAT)
    rep = run_sync(ws, fk)
    assert fk.calls == ["Tourist"] and rep.accounts == 1 and rep.attempts == 1


def test_legacy_handle_merged_with_accounts(tmp_path):
    ws = ws_for(tmp_path, ["a"], legacy="b")
    fk = Fake({"a": [A("1A", "OK", T(1), 1)], "b": [A("2A", "OK", T(2), 2)]}, CAT)
    rep = run_sync(ws, fk)
    assert fk.calls == ["a", "b"] and rep.verified == 2 and rep.accounts == 2


def test_legacy_only_still_works(tmp_path):
    ws = ws_for(tmp_path, [], legacy="solo")
    rep = run_sync(ws, Fake({"solo": [A("1A", "OK", T(1), 1)]}, CAT))
    assert rep.accounts == 1 and rep.verified == 1


def test_no_accounts_raises_and_writes_nothing(tmp_path):
    ws = ws_for(tmp_path, ["", "  "])
    with pytest.raises(CodeforcesError, match="belum ada akun"):
        run_sync(ws, Fake({}))
    assert not (ws.track / "solved.jsonl").exists()


def test_same_problem_ac_in_both_accounts_counts_once_earliest_time(tmp_path):
    ws = ws_for(tmp_path, ["a", "b"])
    fk = Fake({"a": [A("1A", "OK", T(5), 50)], "b": [A("1A", "WRONG_ANSWER", T(1), 10), A("1A", "OK", T(3), 30)]}, CAT)
    rep = run_sync(ws, fk)
    assert rep.verified == 1 and rep.attempts == 3
    row = read_jsonl(ws.track / "solved.jsonl")[0]
    assert row["solved_at"] == T(3) and row["attempts"] == 2  # WA dari akun b + AC pertama (akun b)


def test_same_submission_in_two_accounts_counted_once(tmp_path):
    """Submission tim muncul di tiap anggota; id Codeforces unik global, jadi hitung sekali."""
    ws = ws_for(tmp_path, ["a", "b"])
    fk = Fake({"a": [A("1A", "WRONG_ANSWER", T(1), 7), A("1A", "OK", T(2), 8)],
               "b": [A("1A", "WRONG_ANSWER", T(1), 7), A("1A", "OK", T(2), 8)]}, CAT)
    rep = run_sync(ws, fk)
    att = read_jsonl(ws.track / "attempts.jsonl")
    assert rep.attempts == 2 and len(att) == 2 and {x["submission_id"] for x in att} == {7, 8}
    assert read_jsonl(ws.track / "solved.jsonl")[0]["attempts"] == 2


def test_attempts_counted_only_for_account_that_got_ac(tmp_path):
    ws = ws_for(tmp_path, ["a", "b"])
    fk = Fake({"a": [A("1A", "WRONG_ANSWER", T(1), 10), A("1A", "WRONG_ANSWER", T(2), 11)],
               "b": [A("1A", "OK", T(3), 20)]}, CAT)
    run_sync(ws, fk)
    assert read_jsonl(ws.track / "solved.jsonl")[0]["attempts"] == 1  # salah di akun lain tidak ikut dihitung


def test_identical_time_and_sid_tie_break_is_stable_across_account_order(tmp_path):
    data = {"a": [A("1A", "OK", T(1), 7)], "b": [A("1A", "OK", T(1), 7)]}
    out = []
    for order in (["a", "b"], ["b", "a"]):
        d = tmp_path / "_".join(order)
        d.mkdir()
        ws = ws_for(d, order)
        run_sync(ws, Fake(data, CAT))
        out.append(snap(ws))
    assert out[0] == out[1]


def test_account_order_does_not_change_outputs(tmp_path):
    data = {"a": [A("1A", "WRONG_ANSWER", T(1), 1), A("1A", "OK", T(4), 4), A("2A", "OK", T(2), 2)],
            "b": [A("1A", "OK", T(3), 3), A("3A", "COMPILATION_ERROR", T(5), 5)],
            "c": [A("3A", "OK", T(6), 6)]}
    outs = []
    for i, order in enumerate((["a", "b", "c"], ["c", "b", "a"], ["b", "c", "a"])):
        d = tmp_path / str(i)
        d.mkdir()
        ws = ws_for(d, order)
        run_sync(ws, Fake(data, CAT))
        outs.append(snap(ws))
    assert outs[0] == outs[1] == outs[2]


def test_rerun_is_idempotent_multi_account(tmp_path):
    ws = ws_for(tmp_path, ["a", "b"])
    data = {"a": [A("1A", "OK", T(1), 1)], "b": [A("2A", "OK", T(2), 1)]}
    run_sync(ws, Fake(data, CAT))
    first = snap(ws)
    run_sync(ws, Fake(data, CAT))
    assert snap(ws) == first


def test_attempts_account_field_filled_for_every_row(tmp_path):
    ws = ws_for(tmp_path, ["a", "b"])
    run_sync(ws, Fake({"a": [A("1A", "OK", T(1), 1), A("2A", "OK", T(2), 2)], "b": [A("3A", "OK", T(3), 3)]}, CAT))
    att = read_jsonl(ws.track / "attempts.jsonl")
    assert all(x["account"] in ("a", "b") for x in att)
    assert {x["id"]: x["account"] for x in att} == {"1A": "a", "2A": "a", "3A": "b"}


def test_account_uses_configured_spelling_not_fetched_data(tmp_path):
    ws = ws_for(tmp_path, ["MiXed"])
    run_sync(ws, Fake({"MiXed": [A("1A", "OK", T(1), 1)]}, CAT))
    assert read_jsonl(ws.track / "attempts.jsonl")[0]["account"] == "MiXed"


def test_failure_in_first_account_aborts_before_second_fetch(tmp_path):
    ws = ws_for(tmp_path, ["hantu", "b"])
    fk = Fake({"b": [A("1A", "OK", T(1), 1)]}, CAT)
    with pytest.raises(CodeforcesError, match="akun hantu"):
        run_sync(ws, fk)
    assert fk.calls == ["hantu"]


def test_failure_in_last_account_keeps_previous_files_untouched(tmp_path):
    ws = ws_for(tmp_path, ["a"])
    run_sync(ws, Fake({"a": [A("1A", "OK", T(1), 1)]}, CAT))
    before = snap(ws)
    ws.config.accounts.cf = ["a", "b", "hantu"]
    with pytest.raises(CodeforcesError, match="hantu"):
        run_sync(ws, Fake({"a": [A("2A", "OK", T(2), 2)], "b": []}, CAT))
    assert snap(ws) == before  # tidak ada penulisan setengah-setengah


def test_failure_in_fetch_problems_also_leaves_files_untouched(tmp_path):
    class Bad(Fake):
        def fetch_problems(self):
            raise CodeforcesError("katalog down")

    ws = ws_for(tmp_path, ["a"])
    with pytest.raises(CodeforcesError, match="katalog"):
        run_sync(ws, Bad({"a": [A("1A", "OK", T(1), 1)]}))
    assert not (ws.track / "solved.jsonl").exists()


def test_account_with_zero_submissions_is_ok(tmp_path):
    ws = ws_for(tmp_path, ["a", "kosong"])
    rep = run_sync(ws, Fake({"a": [A("1A", "OK", T(1), 1)], "kosong": []}, CAT))
    assert rep.accounts == 2 and rep.verified == 1


def test_all_accounts_zero_submissions(tmp_path):
    ws = ws_for(tmp_path, ["a"])
    rep = run_sync(ws, Fake({"a": []}, CAT))
    assert (rep.verified, rep.local_only, rep.attempts) == (0, 0, 0)
    assert read_jsonl(ws.track / "solved.jsonl") == []


def test_solved_from_one_account_local_file_from_other_still_verified(tmp_path):
    ws = ws_for(tmp_path, ["a", "b"])
    (tmp_path / "cf" / "2A.cpp").write_text("x")
    rep = run_sync(ws, Fake({"a": [], "b": [A("2A", "OK", T(1), 1)]}, CAT))
    row = read_jsonl(ws.track / "solved.jsonl")[0]
    assert rep.verified == 1 and row["verified"] and row["file"] == "cf/2A.cpp"


def test_ac_with_none_submission_id_and_ties(tmp_path):
    ws = ws_for(tmp_path, ["a", "b"])
    x = Attempt(id="1A", verdict="OK", time=T(1))
    run_sync(ws, Fake({"a": [x], "b": [x.model_copy()]}, CAT))
    assert len(read_jsonl(ws.track / "attempts.jsonl")) == 2


def test_problem_meta_missing_from_catalog_uses_attempt_seen_problem(tmp_path):
    class F(Fake):
        def fetch_attempts(self, handle):
            return [A("9Z", "OK", T(1), 1)], [P("9Z", 1500)]

    ws = ws_for(tmp_path, ["a"])
    run_sync(ws, F({}, CAT))
    row = read_jsonl(ws.track / "solved.jsonl")[0]
    assert row["rating"] == 1500 and row["name"] == "n9Z"
