from datetime import date

from cpt.config import DailyCfg
from cpt.models import Problem
from cpt.recommender import recommend


def P(i, rating, tags=("math",), cnt=0):
    return Problem(id=f"{i}A", contest_id=i, index="A", name=f"p{i}", rating=rating, tags=list(tags), solved_count=cnt)


CATALOG = [P(1, 900, cnt=5), P(2, 1000, cnt=9), P(3, 1000, ("dp",), cnt=1), P(4, 1200, cnt=3), P(5, 1200, ("dp",), cnt=2),
           P(6, 1300, cnt=1), P(7, 1100, cnt=1), P(8, None)]
D = date(2026, 12, 11)


def test_roles_ratings_and_exclude_solved():
    picks, cands = recommend(CATALOG, {"2A"}, 1100, [], DailyCfg(), D)
    by = {p.role: p.problem for p in picks}
    assert by["warmup"].rating == 1000 and by["warmup"].id == "3A"  # 2A sudah AC
    assert by["target"].rating == 1100
    assert by["stretch"].rating == 1300
    assert "2A" not in {c.id for c in cands}
    assert len({p.problem.id for p in picks}) == 3


def test_deterministic_per_date():
    a = recommend(CATALOG, set(), 1100, [], DailyCfg(), D)[0]
    b = recommend(CATALOG, set(), 1100, [], DailyCfg(), D)[0]
    assert [p.problem.id for p in a] == [p.problem.id for p in b]


def test_target_prefers_weak_tag():
    picks, _ = recommend(CATALOG, set(), 1200, ["dp"], DailyCfg(candidate_pool=3), D)
    target = next(p for p in picks if p.role == "target")
    assert target.problem.id == "5A" and "dp" in target.reason


def test_no_level_defaults_and_widens():
    picks, _ = recommend([P(1, 900)], set(), None, [], DailyCfg(), D)
    assert [p.problem.id for p in picks][:1] == ["1A"]


def test_empty_catalog():
    assert recommend([], set(), 1000, [], DailyCfg(), D)[0] == []


def test_stretch_harder_than_target_and_no_duplicate_candidates():
    cat = [P(i, 800, cnt=i) for i in range(1, 8)] + [P(20, 900), P(21, 1000)]
    picks, cands = recommend(cat, set(), None, [], DailyCfg(), D)
    by = {p.role: p.problem.rating for p in picks}
    assert by["stretch"] > by["target"] >= by["warmup"]
    ids = [c.id for c in cands]
    assert len(ids) == len(set(ids))


def test_round_half_up():
    picks, _ = recommend([P(1, 1100), P(2, 1200)], set(), 1150, [], DailyCfg(warmup_delta=0, target_delta=0, stretch_delta=0), D)
    assert next(p for p in picks if p.role == "warmup").problem.rating == 1200  # 1150 -> 1200


from cpt.recommender import UnknownTags, check_tags


def test_focus_any_filters_all_roles():
    cat = [P(1, 900, ("dp",)), P(2, 1000, ("graphs",)), P(3, 1000, ("dp", "graphs")), P(4, 1100, ("math",)),
           P(5, 1200, ("greedy",))]
    picks, cands = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=["dp", "graphs"], match="any")
    assert picks and all({"dp", "graphs"} & set(p.problem.tags) for p in picks)
    assert all({"dp", "graphs"} & set(c.tags) for c in cands)


def test_focus_all_requires_every_tag():
    cat = [P(1, 900, ("dp",)), P(3, 1000, ("dp", "graphs")), P(5, 1200, ("graphs",))]
    picks, _ = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=["dp", "graphs"], match="all")
    assert [p.problem.id for p in picks] == ["3A"]


def test_check_tags_normalizes_and_suggests():
    cat = [P(1, 900, ("dp", "two pointers"))]
    assert check_tags(["DP", " two pointers "], cat) == ["dp", "two pointers"]
    with pytest.raises(UnknownTags) as e:
        check_tags(["two pointer", "zzzz"], cat)
    assert e.value.unknown["two pointer"] == ["two pointers"] and e.value.unknown["zzzz"] == []


import pytest  # noqa: E402


from cpt.recommender import ai_pool


def test_ai_pool_keeps_rare_tags_and_respects_limit_and_filters():
    common = [P(i, 1000, ("implementation",), cnt=10_000 - i) for i in range(1, 40)]
    rare = [P(100, 1100, ("graphs",), cnt=1), P(101, 1100, ("flows",), cnt=1)]
    out_of_band = [P(200, 2500, ("graphs",), cnt=99999)]
    solved = {"5A"}
    pool = ai_pool(common + rare + out_of_band, solved, 1000, limit=10)
    ids = {p.id for p in pool}
    assert len(pool) == 10 and "100A" in ids and "101A" in ids  # tag langka tidak tergusur yang populer
    assert "200A" not in ids and "5A" not in ids
    assert len(ids) == len(pool)
    assert len(ai_pool(common, set(), 1000, limit=500)) == len(common)


def test_check_tags_dedups():
    assert check_tags(["dp", "DP", " dp "], [P(1, 900, ("dp",))]) == ["dp"]
