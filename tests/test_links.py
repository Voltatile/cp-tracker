from cpt.models import Problem


def test_cf_url():
    assert Problem(id="1873E", contest_id=1873, index="E", name="x").url == "https://codeforces.com/problemset/problem/1873/E"
    assert Problem(id="1951B1", contest_id=1951, index="B1", name="x").url.endswith("/1951/B1")


def test_lc_url():
    assert Problem(platform="lc", id="lc:1", name="Two Sum", slug="two-sum").url == "https://leetcode.com/problems/two-sum/"
    assert Problem(platform="lc", id="lc:1", name="x").url is None
