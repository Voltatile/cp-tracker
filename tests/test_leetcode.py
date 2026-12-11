"""Adapter LeetCode, offline (MockTransport)."""
import json

import httpx
import pytest

from cpt.adapters import leetcode as lc
from cpt.adapters.leetcode import LeetCodeAdapter, LeetCodeError


def q(n, slug, diff="Easy", paid=False, tags=("Array",), fid=None):
    return {"frontendQuestionId": fid or str(n), "title": slug.title(), "titleSlug": slug, "difficulty": diff,
            "paidOnly": paid, "topicTags": [{"name": t, "slug": t.lower()} for t in tags]}


def make(tmp_path, handler, **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LeetCodeAdapter(client, tmp_path, sleep=lambda s: None, **kw)


def catalog_handler(total_pages_data, calls):
    def h(req):
        body = json.loads(req.content)
        calls.append(body["variables"])
        if "recentAcSubmissionList" in body["query"]:
            return httpx.Response(200, json={"data": {"recentAcSubmissionList": [
                {"id": "99", "title": "Two Sum", "titleSlug": "two-sum", "timestamp": "1700000000"},
                {"id": "98", "title": "Zzz", "titleSlug": "tidak-ada", "timestamp": "1700000001"}]}})
        skip = body["variables"]["s"]
        page = total_pages_data[skip // lc.PAGE]
        return httpx.Response(200, json={"data": {"problemsetQuestionList": {
            "total": sum(len(p) for p in total_pages_data), "questions": page}}})
    return h


def test_fetch_problems_paginates_and_filters(tmp_path, monkeypatch):
    monkeypatch.setattr(lc, "PAGE", 2)
    pages = [[q(1, "two-sum", tags=("Array", "Hash Table")), q(2, "add-two", "Medium", paid=True)],
             [q(3, "x", "Hard"), q(0, "lcp", fid="LCP 01")]]
    calls = []
    ps = make(tmp_path, catalog_handler(pages, calls)).fetch_problems()
    assert [p.id for p in ps] == ["lc:1", "lc:2", "lc:3"]  # LCP dibuang
    assert ps[0].tags == ["Array", "Hash Table"] and ps[0].difficulty == "Easy" and ps[0].platform == "lc"
    assert ps[1].paid_only and ps[0].url == "https://leetcode.com/problems/two-sum/"
    assert len(calls) == 2


def test_cache_used_then_stale_fallback(tmp_path):
    calls = []
    now = [1000.0]
    ad = make(tmp_path, catalog_handler([[q(1, "two-sum")]], calls), clock=lambda: now[0], cache_days=1)
    ad.fetch_problems(); n = len(calls)
    ad.fetch_problems()
    assert len(calls) == n  # dari cache
    now[0] += 3 * 86400  # kedaluwarsa + situs gagal -> pakai cache lama dengan peringatan
    bad = make(tmp_path, lambda r: httpx.Response(403), clock=lambda: now[0], cache_days=1)
    with pytest.warns(UserWarning, match="cache"):
        assert [p.id for p in bad.fetch_problems()] == ["lc:1"]


@pytest.mark.parametrize("resp", [
    httpx.Response(403, text="cloudflare"),
    httpx.Response(200, text="<html>"),
    httpx.Response(200, json={"errors": [{"message": "x"}]}),
    httpx.Response(200, json={"data": {"problemsetQuestionList": {"total": "abc", "questions": []}}}),
    httpx.Response(200, json={"data": {"problemsetQuestionList": {"total": 0, "questions": []}}}),
])
def test_bad_responses_are_friendly_errors(tmp_path, resp):
    with pytest.raises(LeetCodeError):
        make(tmp_path, lambda r: resp).fetch_problems()


def test_network_error(tmp_path):
    def boom(req):
        raise httpx.ConnectError("down")
    with pytest.raises(LeetCodeError, match="gagal"):
        make(tmp_path, boom).fetch_problems()


def test_recent_ac_maps_slug_and_skips_unknown(tmp_path):
    calls = []
    ad = make(tmp_path, catalog_handler([[q(1, "two-sum")]], calls))
    at = ad.fetch_recent_ac("budi", ad.fetch_problems())
    assert [(a.id, a.verdict, a.account, a.submission_id, a.platform) for a in at] == [("lc:1", "OK", "budi", 99, "lc")]
    assert at[0].time.startswith("2023-11-14")


def test_recent_ac_empty_username_and_bad_shape(tmp_path):
    ad = make(tmp_path, lambda r: httpx.Response(200, json={"data": {"recentAcSubmissionList": [{"x": 1}]}}))
    with pytest.raises(LeetCodeError, match="kosong"):
        ad.fetch_recent_ac("", [])
    with pytest.raises(LeetCodeError, match="tidak sesuai"):
        ad.fetch_recent_ac("budi", [])
    empty = make(tmp_path, lambda r: httpx.Response(200, json={"data": {"recentAcSubmissionList": None}}))
    assert empty.fetch_recent_ac("budi", []) == []
