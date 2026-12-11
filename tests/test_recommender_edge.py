import random
from datetime import date, timedelta

import pytest

from cpt.config import DailyCfg
from cpt.models import Problem
from cpt.recommender import UnknownTags, ai_pool, check_tags, recommend, _round100

D = date(2026, 12, 11)


def P(i, rating, tags=("math",), cnt=0):
    return Problem(id=f"{i}A", contest_id=i, index="A", name=f"p{i}", rating=rating, tags=list(tags), solved_count=cnt)


# --- _round100 / pembulatan half-up ---

@pytest.mark.parametrize("x,want", [(1050, 1100), (1049, 1000), (1150, 1200), (1149, 1100), (850, 900), (849, 800),
                                    (800, 800), (0, 800), (-500, 800), (3500, 3500), (3549, 3500), (3550, 3600),
                                    (950, 1000), (2050, 2100)])
def test_round100_half_up_and_floor_at_800(x, want):
    assert _round100(x) == want


def test_level_between_buckets_rounds_up_for_target():
    cat = [P(1, 1000), P(2, 1100)]
    picks, _ = recommend(cat, set(), 1050, [], DailyCfg(warmup_delta=0, target_delta=0, stretch_delta=0), D)
    assert next(p for p in picks if p.role == "warmup").problem.rating == 1100


# --- katalog kosong / rating None / ekstrem ---

def test_focus_with_empty_catalog():
    assert recommend([], set(), 1000, [], DailyCfg(), D, focus_tags=["dp"], match="all") == ([], [])


def test_focus_matching_nothing_gives_no_picks_no_candidates():
    picks, cands = recommend([P(1, 1000, ("dp",))], set(), 1000, [], DailyCfg(), D, focus_tags=["graphs"])
    assert picks == [] and cands == []


def test_all_unrated_catalog():
    assert recommend([P(1, None), P(2, None)], set(), 1000, [], DailyCfg(), D) == ([], [])


def test_unrated_never_selected_even_with_focus():
    cat = [P(1, None, ("dp",)), P(2, 1000, ("dp",))]
    picks, cands = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=["dp"])
    assert {p.problem.id for p in picks} == {"2A"} and {c.id for c in cands} == {"2A"}


def test_all_solved_gives_nothing():
    cat = [P(1, 1000), P(2, 1000)]
    assert recommend(cat, {"1A", "2A"}, 1000, [], DailyCfg(), D) == ([], [])


@pytest.mark.parametrize("level", [0, -100, 1, 799, 3500, 5000, 10**6])
def test_extreme_levels_never_crash(level):
    cat = [P(i, r) for i, r in enumerate(range(800, 3600, 100), 1)]
    picks, cands = recommend(cat, set(), level, [], DailyCfg(), D)
    assert len({p.problem.id for p in picks}) == len(picks)
    assert all(p.problem.rating is not None for p in picks)


def test_very_low_level_clamps_to_800_not_below():
    cat = [P(1, 800), P(2, 900), P(3, 1100)]
    picks, _ = recommend(cat, set(), -300, [], DailyCfg(), D)
    assert next(p for p in picks if p.role == "warmup").problem.rating == 800


def test_very_high_level_beyond_catalog_widen_limit():
    # katalog maksimum 1500; level 3000 jauh di luar jangkauan +-400 -> tidak ada pilihan (bukan crash)
    cat = [P(1, 1400), P(2, 1500)]
    picks, cands = recommend(cat, set(), 3000, [], DailyCfg(), D)
    assert picks == [] and cands == []


def test_level_none_equals_level_800():
    cat = [P(i, 700 + 100 * i) for i in range(1, 8)]
    a = recommend(cat, set(), None, [], DailyCfg(), D)
    b = recommend(cat, set(), 800, [], DailyCfg(), D)
    assert [p.problem.id for p in a[0]] == [p.problem.id for p in b[0]]


# --- determinisme ---

def test_same_date_same_result_regardless_of_catalog_order():
    cat = [P(i, 1000, cnt=100 - i) for i in range(1, 30)] + [P(100 + i, 1100, cnt=i) for i in range(10)] \
        + [P(200 + i, 1300, cnt=i) for i in range(10)]
    a = recommend(cat, set(), 1100, [], DailyCfg(), D)[0]
    shuffled = cat[:]
    random.Random(1).shuffle(shuffled)
    b = recommend(shuffled, set(), 1100, [], DailyCfg(), D)[0]
    assert [p.problem.id for p in a] == [p.problem.id for p in b]


def test_different_dates_can_differ_but_each_is_stable():
    cat = [P(i, 1000, cnt=i) for i in range(1, 40)] + [P(100 + i, 1100) for i in range(1, 40)] + [P(300 + i, 1300) for i in range(1, 40)]
    seen = set()
    for k in range(10):
        d = D + timedelta(days=k)
        r1 = tuple(p.problem.id for p in recommend(cat, set(), 1100, [], DailyCfg(), d)[0])
        r2 = tuple(p.problem.id for p in recommend(cat, set(), 1100, [], DailyCfg(), d)[0])
        assert r1 == r2
        seen.add(r1)
    assert len(seen) > 1  # rotasi antar hari benar-benar terjadi


def test_choice_independent_of_hash_seed_uses_string_seed():
    # Random(str) deterministik antar proses; cukup cek tiga panggilan identik
    cat = [P(i, 1000) for i in range(1, 15)]
    ids = {tuple(p.problem.id for p in recommend(cat, set(), 1000, [], DailyCfg(), D)[0]) for _ in range(3)}
    assert len(ids) == 1


# --- urutan peran & duplikat ---

def test_stretch_not_easier_than_target_property():
    rng = random.Random(7)
    for trial in range(300):
        n = rng.randint(1, 25)
        cat = [P(i, rng.choice(range(800, 2000, 100)), cnt=rng.randint(0, 50)) for i in range(1, n + 1)]
        level = rng.choice([None, 800, 1000, 1250, 1500, 2500])
        picks, cands = recommend(cat, set(), level, [], DailyCfg(), D + timedelta(days=trial))
        by = {p.role: p.problem for p in picks}
        assert len({p.problem.id for p in picks}) == len(picks), (trial, cat, level)
        assert len({c.id for c in cands}) == len(cands)
        if "target" in by and "stretch" in by:
            assert by["stretch"].rating >= by["target"].rating, (trial, level, [(c.id, c.rating) for c in cat])


def test_single_problem_catalog_gives_one_pick_no_duplicates():
    picks, cands = recommend([P(1, 800)], set(), None, [], DailyCfg(), D)
    assert len(picks) == 1 and [c.id for c in cands] == ["1A"]


def test_two_problems_same_rating_distinct_roles():
    picks, _ = recommend([P(1, 800, cnt=2), P(2, 800, cnt=1)], set(), None, [], DailyCfg(), D)
    assert len({p.problem.id for p in picks}) == len(picks)


def test_candidates_exclude_picks_already_used_by_earlier_role():
    cat = [P(i, 1000) for i in range(1, 6)]
    picks, cands = recommend(cat, set(), 1000, [], DailyCfg(), D)
    assert len({p.problem.id for p in picks}) == len(picks)
    ids = [c.id for c in cands]
    assert len(ids) == len(set(ids))
    assert {p.problem.id for p in picks} <= set(ids)


def test_candidate_pool_size_limits_per_role_candidates():
    cat = [P(i, 1000, cnt=i) for i in range(1, 50)]
    _, cands = recommend(cat, set(), 1000, [], DailyCfg(candidate_pool=3), D)
    assert len(cands) <= 3 * 3


def test_custom_deltas_reversed_still_ok():
    cat = [P(i, r) for i, r in enumerate(range(800, 2000, 100), 1)]
    picks, _ = recommend(cat, set(), 1200, [], DailyCfg(warmup_delta=500, target_delta=0, stretch_delta=-500), D)
    assert len({p.problem.id for p in picks}) == len(picks)


# --- focus / weak ---

def test_focus_reason_lists_only_matching_focus_tags_sorted():
    cat = [P(1, 1000, ("graphs", "dp", "math"))]
    picks, _ = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=["dp", "graphs", "greedy"])
    assert "fokus: dp, graphs" in picks[0].reason


def test_focus_empty_list_equals_no_focus():
    cat = [P(i, 1000) for i in range(1, 8)]
    a = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=[])
    b = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=None)
    assert [p.problem.id for p in a[0]] == [p.problem.id for p in b[0]]


def test_focus_unknown_match_value_acts_like_any():
    cat = [P(1, 1000, ("dp",)), P(2, 1000, ("graphs",))]
    picks, _ = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=["dp", "graphs"], match="xyz")
    assert picks


def test_focus_all_with_single_tag_equals_any():
    cat = [P(i, 1000, ("dp",)) for i in range(1, 5)] + [P(9, 1000, ("math",))]
    a = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=["dp"], match="all")
    b = recommend(cat, set(), 1000, [], DailyCfg(), D, focus_tags=["dp"], match="any")
    assert [p.problem.id for p in a[0]] == [p.problem.id for p in b[0]]


def test_weak_tag_not_in_catalog_ignored():
    picks, _ = recommend([P(1, 1000)], set(), 1000, ["nonexistent"], DailyCfg(), D)
    assert "tag lemah" not in picks[0].reason


def test_weak_tags_only_affect_target_reason():
    cat = [P(1, 900, ("dp",)), P(2, 1000, ("dp",)), P(3, 1200, ("dp",))]
    picks, _ = recommend(cat, set(), 1000, ["dp"], DailyCfg(), D)
    for p in picks:
        assert ("tag lemah" in p.reason) == (p.role == "target")


# --- check_tags ---

CAT = [P(1, 900, ("dp", "two pointers", "Graphs")), P(2, 1000, ("math", "constructive algorithms"))]


@pytest.mark.parametrize("req", [[], [""], ",,".split(","), ["  "], ["", " ", "\t"]])
def test_check_tags_blank_input_returns_empty(req):
    assert check_tags(req, CAT) == []


def test_check_tags_comma_inside_item_is_unknown_with_suggestion_keyed_by_raw():
    with pytest.raises(UnknownTags) as e:
        check_tags(["dp,math"], CAT)
    assert "dp,math" in e.value.unknown


def test_check_tags_split_commas_like_cli():
    assert check_tags("dp,,  Two Pointers , GRAPHS,".split(","), CAT) == ["dp", "two pointers", "Graphs"]


def test_check_tags_catalog_spelling_preserved():
    assert check_tags(["graphs"], CAT) == ["Graphs"]


def test_check_tags_internal_whitespace_not_collapsed():
    with pytest.raises(UnknownTags):
        check_tags(["two   pointers"], CAT)


def test_check_tags_empty_catalog_everything_unknown_without_suggestion():
    with pytest.raises(UnknownTags) as e:
        check_tags(["dp"], [])
    assert e.value.unknown == {"dp": []}


def test_check_tags_all_bad_tags_reported_together_even_after_good_one():
    with pytest.raises(UnknownTags) as e:
        check_tags(["dp", "xx1", "yy2"], CAT)
    assert set(e.value.unknown) == {"xx1", "yy2"}


def test_check_tags_suggestions_at_most_three_and_correct_spelling():
    cat = [P(1, 900, ("dp1", "dp2", "dp3", "dp4", "dp5"))]
    with pytest.raises(UnknownTags) as e:
        check_tags(["dp"], cat)
    assert len(e.value.unknown["dp"]) <= 3 and all(s.startswith("dp") for s in e.value.unknown["dp"])


def test_check_tags_duplicates_in_request():
    out = check_tags(["dp", "DP", " dp "], CAT)
    assert set(out) == {"dp"}  # nilai unik; duplikat boleh tetap ada tapi tidak merusak
    assert out == ["dp"] or len(out) == 3


def test_check_tags_case_conflict_in_catalog_deterministic():
    cat = [P(1, 900, ("DP",)), P(2, 900, ("dp",))]
    assert check_tags(["dp"], cat) in (["DP"], ["dp"])


def test_unknown_tags_str_lists_bad_tags():
    with pytest.raises(UnknownTags, match="zzz"):
        check_tags(["zzz"], CAT)


# --- ai_pool ---

def test_ai_pool_empty_catalog_and_all_solved():
    assert ai_pool([], set(), 1000) == []
    assert ai_pool([P(1, 1000)], {"1A"}, 1000) == []


def test_ai_pool_level_none_uses_default_band():
    cat = [P(1, 500), P(2, 600), P(3, 1100), P(4, 1200), P(5, None)]
    assert {p.id for p in ai_pool(cat, set(), None)} == {"2A", "3A"}  # DEFAULT_LEVEL 800 -> 600..1100


@pytest.mark.parametrize("level,lo,hi", [(1000, 800, 1300), (2000, 1800, 2300)])
def test_ai_pool_band_inclusive(level, lo, hi):
    cat = [P(1, lo - 100), P(2, lo), P(3, hi), P(4, hi + 100)]
    assert {p.id for p in ai_pool(cat, set(), level)} == {"2A", "3A"}


def test_ai_pool_limit_zero_and_small():
    cat = [P(i, 1000, ("a",)) for i in range(1, 5)]
    assert ai_pool(cat, set(), 1000, limit=0) == []
    assert len(ai_pool(cat, set(), 1000, limit=1)) == 1


def test_ai_pool_problem_without_tags_included():
    assert [p.id for p in ai_pool([P(1, 1000, ())], set(), 1000)] == ["1A"]


def test_ai_pool_sorted_by_popularity_then_id_and_deterministic():
    cat = [P(2, 1000, ("a",), cnt=5), P(1, 1000, ("b",), cnt=5), P(3, 1000, ("a",), cnt=9)]
    assert [p.id for p in ai_pool(cat, set(), 1000)] == ["3A", "1A", "2A"]
    assert [p.id for p in ai_pool(list(reversed(cat)), set(), 1000)] == ["3A", "1A", "2A"]
