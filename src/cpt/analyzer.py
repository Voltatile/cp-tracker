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
