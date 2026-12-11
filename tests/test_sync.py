from cpt.adapters.codeforces import CodeforcesError
from cpt.config import AccountsCfg, Config, Workspace, cf_handles
import pytest
from cpt.models import Attempt, Problem
from cpt.scanner import scan
from cpt.store import read_jsonl
from cpt.sync import build_solved, run_sync


def A(pid, verdict, t, sid):
    return Attempt(id=pid, verdict=verdict, time=t, submission_id=sid)


def P(pid, rating=1000):
    return Problem(id=pid, contest_id=int(pid[:-1]), index=pid[-1], name="n" + pid, rating=rating, tags=["math"])


class Fake:
    name = "cf"

    def fetch_attempts(self, handle):
        return [A("1A", "WRONG_ANSWER", "2026-01-01T00:00:00+00:00", 1),
                A("1A", "OK", "2026-01-02T00:00:00+00:00", 2),
                A("1A", "OK", "2026-01-03T00:00:00+00:00", 3),
                A("9Z", "WRONG_ANSWER", "2026-01-04T00:00:00+00:00", 4)], [P("9Z")]

    def fetch_problems(self):
        return [P("1A"), P("5C")]


def make_ws(tmp_path):
    (tmp_path / "cf").mkdir()
    for n in ["1A.cpp", "5C.cpp", "1154.cpp"]:
        (tmp_path / "cf" / n).write_text("x")
    (tmp_path / ".cptrack").mkdir()
    return Workspace(root=tmp_path, config=Config(accounts=AccountsCfg(cf=["akun1"])))


def test_build_solved(tmp_path):
    ws = make_ws(tmp_path)
    fk = Fake()
    att, seen = fk.fetch_attempts("x")
    meta = {p.id: p for p in seen + fk.fetch_problems()}
    s = {x.id: x for x in build_solved(att, meta, scan(ws.root))}
    assert s["1A"].verified and s["1A"].attempts == 2 and s["1A"].solved_at.startswith("2026-01-02")
    assert s["1A"].file == "cf/1A.cpp" and s["1A"].rating == 1000
    assert not s["5C"].verified and s["5C"].file == "cf/5C.cpp"  # file tanpa AC
    assert "9Z" not in s  # percobaan gagal tanpa file → bukan solved


def test_run_sync_idempotent(tmp_path):
    ws = make_ws(tmp_path)
    rep = run_sync(ws, Fake())
    assert (rep.verified, rep.local_only, rep.attempts) == (1, 1, 4) and rep.unparsed == ["cf/1154.cpp"]
    first = (ws.track / "solved.jsonl").read_bytes(), (ws.track / "attempts.jsonl").read_bytes()
    run_sync(ws, Fake())
    assert ((ws.track / "solved.jsonl").read_bytes(), (ws.track / "attempts.jsonl").read_bytes()) == first
    assert len(read_jsonl(ws.track / "solved.jsonl")) == 2


class MultiFake(Fake):
    """Akun kedua menyelesaikan 5C; akun pertama menyelesaikan 1A. Submission id unik antar akun."""

    def fetch_attempts(self, handle):
        if handle == "akun1":
            return [A("1A", "OK", "2026-01-02T00:00:00+00:00", 2)], []
        if handle == "akun2":
            return [A("5C", "WRONG_ANSWER", "2026-01-03T00:00:00+00:00", 7),
                    A("5C", "OK", "2026-01-04T00:00:00+00:00", 8)], []
        raise CodeforcesError("handle not found")


def test_multi_account_merges_ac(tmp_path):
    ws = make_ws(tmp_path)
    ws.config.accounts.cf = ["akun1", "akun2"]
    rep = run_sync(ws, MultiFake())
    assert rep.accounts == 2 and rep.verified == 2 and rep.local_only == 0
    rows = {r["id"]: r for r in read_jsonl(ws.track / "solved.jsonl")}
    assert rows["5C"]["verified"] and rows["5C"]["attempts"] == 2
    accs = {(r["id"], r["account"]) for r in read_jsonl(ws.track / "attempts.jsonl")}
    assert accs == {("1A", "akun1"), ("5C", "akun2")}


def test_multi_account_failure_aborts_without_partial_write(tmp_path):
    ws = make_ws(tmp_path)
    ws.config.accounts.cf = ["akun1", "hantu"]
    with pytest.raises(CodeforcesError, match="hantu"):
        run_sync(ws, MultiFake())
    assert not (ws.track / "solved.jsonl").exists()


def test_cf_handles_merges_legacy_and_dedups():
    cfg = Config(accounts=AccountsCfg(cf=["A", " b "]))
    cfg.user.cf_handle = "a"
    assert cf_handles(cfg) == ["A", "b"]
    assert cf_handles(Config()) == []
