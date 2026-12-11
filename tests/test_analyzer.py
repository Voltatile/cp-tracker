from cpt.analyzer import analyze, compute_level
from cpt.config import AnalysisCfg
from cpt.models import Attempt, Problem, Solved


def S(pid, rating, t, att=1, verified=True):
    return Solved(id=pid, rating=rating, solved_at=t, attempts=att, verified=verified)


def test_level_median_of_recent_window():
    solved = [S("1A", 800, "2026-01-01"), S("2A", 2000, "2026-01-02"), S("3A", 1000, "2026-01-03"),
              S("4A", 1200, "2026-01-04")]
    assert compute_level(solved, 3) == 1200  # median(2000,1000,1200)
    assert compute_level(solved, 30) == 1100  # median(800,2000,1000,1200)


def test_level_ignores_unverified_and_unrated():
    solved = [S("1A", None, "2026-01-01"), S("2A", 1500, "", verified=False)]
    assert compute_level(solved, 30) is None


def P(pid, tags):
    return Problem(id=pid, contest_id=int(pid[:-1]), index=pid[-1], name="n", tags=tags)


def test_tag_stats_threshold_and_weak():
    meta = {f"{i}A": P(f"{i}A", ["dp"]) for i in range(1, 6)}
    meta["9A"] = P("9A", ["graphs"])
    attempts = [Attempt(id=f"{i}A", verdict="OK" if i <= 2 else "WRONG_ANSWER", time=f"t{i}") for i in range(1, 6)]
    attempts.append(Attempt(id="9A", verdict="OK", time="t9"))
    solved = [S("1A", 1000, "t1", 2), S("2A", 1000, "t2", 4), S("9A", 1000, "t9")]
    st = analyze(attempts, solved, meta, AnalysisCfg(min_attempts=5))
    assert st["tags"]["dp"] == {"attempted": 5, "solved": 2, "ac_rate": 0.4, "avg_attempts": 3.0}
    assert st["tags"]["graphs"]["ac_rate"] is None and st["tags"]["graphs"]["note"] == "data belum cukup"
    assert st["weak_tags"] == ["dp"] and st["solved_count"] == 3
