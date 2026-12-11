import httpx
import pytest

from cpt.adapters.codeforces import CodeforcesAdapter, CodeforcesError

PROBLEMS = {"status": "OK", "result": {
    "problems": [
        {"contestId": 1, "index": "A", "name": "Theatre Square", "rating": 1000, "tags": ["math"]},
        {"contestId": 2, "index": "B", "name": "No rating", "tags": []},
        {"index": "Z", "name": "tanpa contest"},
    ],
    "problemStatistics": [{"contestId": 1, "index": "A", "solvedCount": 500}],
}}
STATUS = {"status": "OK", "result": [
    {"id": 11, "creationTimeSeconds": 2000, "verdict": "OK", "programmingLanguage": "C++20",
     "problem": {"contestId": 1, "index": "A", "name": "Theatre Square", "rating": 1000, "tags": ["math"]}},
    {"id": 10, "creationTimeSeconds": 1000, "verdict": "WRONG_ANSWER",
     "problem": {"contestId": 1, "index": "A", "name": "Theatre Square", "rating": 1000, "tags": ["math"]}},
    {"id": 12, "creationTimeSeconds": 3000,  # belum ada verdict
     "problem": {"contestId": 3, "index": "C", "name": "x"}},
]}


def make(tmp_path, handler, clock=None, **kw):
    calls = []

    def wrapped(req):
        calls.append(req.url.path)
        return handler(req)

    sleeps = []
    t = [1000.0]
    a = CodeforcesAdapter(
        httpx.Client(transport=httpx.MockTransport(wrapped)), tmp_path,
        sleep=sleeps.append, clock=clock or (lambda: t[0]), **kw)
    return a, calls, sleeps, t


def ok(req):
    if "problemset" in req.url.path:
        return httpx.Response(200, json=PROBLEMS)
    return httpx.Response(200, json=STATUS)


def test_fetch_problems_and_cache(tmp_path):
    a, calls, _, _ = make(tmp_path, ok)
    ps = a.fetch_problems()
    assert [p.id for p in ps] == ["1A", "2B"] and ps[0].solved_count == 500 and ps[1].rating is None
    a.fetch_problems()
    assert len(calls) == 1  # kedua dari cache


def test_cache_expires(tmp_path):
    a, calls, _, t = make(tmp_path, ok)
    a.fetch_problems()
    t[0] += 8 * 86400
    a.fetch_problems()
    assert len(calls) == 2


def test_failed_status_falls_back_to_stale_cache(tmp_path):
    a, calls, _, t = make(tmp_path, ok)
    a.fetch_problems()
    t[0] += 8 * 86400
    a2, _, _, _ = make(tmp_path, lambda r: httpx.Response(200, json={"status": "FAILED", "comment": "limit"}),
                       clock=lambda: t[0])
    with pytest.warns(UserWarning):
        assert len(a2.fetch_problems()) == 2


def test_failed_without_cache_raises(tmp_path):
    a, *_ = make(tmp_path, lambda r: httpx.Response(200, json={"status": "FAILED", "comment": "handle not found"}))
    with pytest.raises(CodeforcesError, match="handle not found"):
        a.fetch_problems()


def test_attempts_sorted_and_filtered(tmp_path):
    a, *_ = make(tmp_path, ok)
    attempts, probs = a.fetch_attempts("tourist")
    assert [x.verdict for x in attempts] == ["WRONG_ANSWER", "OK"]
    assert [p.id for p in probs] == ["1A"]


def test_empty_handle(tmp_path):
    a, *_ = make(tmp_path, ok)
    with pytest.raises(CodeforcesError, match="cf_handle"):
        a.fetch_attempts("")


def test_rate_limit_sleeps_between_calls(tmp_path):
    a, _, sleeps, _ = make(tmp_path, ok)
    a.fetch_problems()
    a.fetch_attempts("x")
    assert len(sleeps) == 1 and sleeps[0] == pytest.approx(2.0)


def test_network_error_is_wrapped(tmp_path):
    def boom(req):
        raise httpx.ConnectError("down")
    a, *_ = make(tmp_path, boom)
    with pytest.raises(CodeforcesError):
        a.fetch_problems()


@pytest.mark.parametrize("junk", ['{"fetched_at": 1, "probl', '{"problems": []}', '{"fetched_at": 1, "problems": [{"x": 1}]}', "[]"])
def test_corrupt_cache_is_refetched(tmp_path, junk):
    (tmp_path / "problems.json").write_text(junk)
    a, calls, _, _ = make(tmp_path, ok)
    assert len(a.fetch_problems()) == 2 and len(calls) == 1
