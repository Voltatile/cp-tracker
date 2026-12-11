"""Level & statistik per tag (aturan: README, bagian Analisis Kemampuan)."""
from __future__ import annotations

from statistics import mean, median

from .config import AnalysisCfg
from .models import Attempt, Problem, Solved


def compute_level(solved: list[Solved], recent_window: int) -> int | None:
    rated = [s for s in solved if s.verified and s.rating is not None]
    rated.sort(key=lambda s: (s.solved_at, s.id))
    recent = rated[-recent_window:]
    if not recent:
        return None
    return round(median(s.rating for s in recent))  # type: ignore[arg-type]


def analyze(
    attempts: list[Attempt],
    solved: list[Solved],
    meta: dict[str, Problem],
    cfg: AnalysisCfg,
) -> dict:
    ok_ids = {s.id: s for s in solved if s.verified}
    attempted_ids = {a.id for a in attempts}
    tags: dict[str, dict] = {}
    for pid in attempted_ids:
        m = meta.get(pid)
        if not m:
            continue
        for t in m.tags:
            e = tags.setdefault(t, {"attempted": 0, "solved": 0, "_att": []})
            e["attempted"] += 1
            if pid in ok_ids:
                e["solved"] += 1
                e["_att"].append(ok_ids[pid].attempts)
    out_tags: dict[str, dict] = {}
    for t, e in tags.items():
        enough = e["attempted"] >= cfg.min_attempts
        entry = {
            "attempted": e["attempted"],
            "solved": e["solved"],
            "ac_rate": round(e["solved"] / e["attempted"], 3) if enough else None,
            "avg_attempts": round(mean(e["_att"]), 2) if e["_att"] else None,
        }
        if not enough:
            entry["note"] = "data belum cukup"
        out_tags[t] = entry
    weak = sorted(
        (t for t, e in out_tags.items() if e["ac_rate"] is not None and e["ac_rate"] < 1.0),
        key=lambda t: (out_tags[t]["ac_rate"], -out_tags[t]["attempted"], t),
    )[:3]
    return {
        "level": compute_level(solved, cfg.recent_window),
        "solved_count": len(ok_ids),
        "tags": dict(sorted(out_tags.items())),
        "weak_tags": weak,
    }


DIFF_VALUE = {"Easy": 1, "Medium": 2, "Hard": 3}
DIFF_NAME = {v: k for k, v in DIFF_VALUE.items()}
MIN_TAG_PROBLEMS = 50  # tag LeetCode yang terlalu langka tidak dijadikan "paling jarang dilatih"


def analyze_lc(solved: list[Solved], catalog: list[Problem], cfg: AnalysisCfg) -> dict:
    """Level LeetCode = median difficulty soal selesai terbaru (Easy=1, Medium=2, Hard=3).

    LeetCode hanya memberi AC terbaru, jadi soal yang punya file di leetcode/ ikut dihitung.
    Tidak ada data percobaan, maka tidak ada AC rate: tag lemah = tag populer yang paling jarang
    kamu selesaikan.
    """
    known = [s for s in solved if s.difficulty in DIFF_VALUE]
    known.sort(key=lambda s: (s.solved_at, int(s.id[3:]) if s.id[3:].isdigit() else 0))  # file tanpa waktu: urut nomor
    recent = known[-cfg.recent_window:]
    level = None
    if recent:
        med = median(DIFF_VALUE[s.difficulty] for s in recent)  # type: ignore[index]
        level = int(med + 0.5)
    done_tags: dict[str, int] = {}
    for s in solved:
        for t in s.tags:
            done_tags[t] = done_tags.get(t, 0) + 1
    size: dict[str, int] = {}
    for p in catalog:
        for t in p.tags:
            size[t] = size.get(t, 0) + 1
    popular = [t for t, n in size.items() if n >= MIN_TAG_PROBLEMS]
    weak = sorted(popular, key=lambda t: (done_tags.get(t, 0) / size[t], t))[:3]
    return {
        "level": level,
        "level_name": DIFF_NAME.get(level) if level else None,
        "solved_count": len(solved),
        "verified_count": sum(s.verified for s in solved),
        "tags": {t: {"solved": n, "of": size.get(t)} for t, n in sorted(done_tags.items())},
        "weak_tags": weak,
    }
