"""Pemilihan soal harian berbasis aturan (tanpa AI)."""
from __future__ import annotations

import difflib
import math
import random
from dataclasses import dataclass
from datetime import date

from .config import DailyCfg
from .models import Problem

DEFAULT_LEVEL = 800
MIN_RATING = 800
ROLES = ("warmup", "target", "stretch")


@dataclass
class Pick:
    role: str
    problem: Problem
    reason: str


def _round100(x: int) -> int:
    return max(MIN_RATING, math.floor(x / 100.0 + 0.5) * 100)


def _pool_for(
    rating: int, catalog: list[Problem], weak: set[str], prefer_weak: bool, up_first: bool = False
) -> tuple[list[Problem], int]:
    """Soal pada rating itu; melebar ±100 sampai ketemu (maks ±400). up_first: lebarkan ke atas dulu."""
    for step in range(0, 5):
        both = [rating + 100 * step, rating - 100 * step] if up_first else [rating - 100 * step, rating + 100 * step]
        for r in ([rating] if step == 0 else both):
            cand = [p for p in catalog if p.rating == r]
            if cand:
                cand.sort(key=lambda p: (
                    not (prefer_weak and weak.intersection(p.tags)), -p.solved_count, p.id))
                return cand, r
    return [], rating


def matches_focus(p: Problem, focus: list[str] | set[str] | None, match: str = "any") -> bool:
    """True bila soal sesuai fokus tag (kosong = semua soal cocok)."""
    if not focus:
        return True
    f = set(focus)
    return f.issubset(p.tags) if match == "all" else bool(f & set(p.tags))


class UnknownTags(ValueError):
    def __init__(self, unknown: dict[str, list[str]]):
        self.unknown = unknown  # tag salah -> saran terdekat
        super().__init__(", ".join(unknown))


def check_tags(requested: list[str], catalog: list[Problem]) -> list[str]:
    """Normalisasi tag fokus ke ejaan katalog; tag tak dikenal → UnknownTags dengan saran."""
    known = {t.lower(): t for p in catalog for t in p.tags}
    out: list[str] = []
    bad: dict[str, list[str]] = {}
    for raw in requested:
        key = raw.strip().lower()
        if not key:
            continue
        if key in known:
            if known[key] not in out:
                out.append(known[key])
        else:
            bad[raw.strip()] = [known[k] for k in difflib.get_close_matches(key, known, n=3, cutoff=0.5)]
    if bad:
        raise UnknownTags(bad)
    return out


def recommend(
    catalog: list[Problem],
    solved_ids: set[str],
    level: int | None,
    weak_tags: list[str],
    cfg: DailyCfg,
    today: date,
    focus_tags: list[str] | None = None,
    match: str = "any",
) -> tuple[list[Pick], list[Problem]]:
    base = level if level is not None else DEFAULT_LEVEL
    deltas = {"warmup": cfg.warmup_delta, "target": cfg.target_delta, "stretch": cfg.stretch_delta}
    open_ = [p for p in catalog if p.rating is not None and p.id not in solved_ids]
    focus = set(focus_tags or [])
    if focus:
        open_ = [p for p in open_ if matches_focus(p, focus, match)]
    weak = set(weak_tags)
    per_role = max(1, cfg.candidate_pool // len(ROLES))
    picks: list[Pick] = []
    candidates: list[Problem] = []
    used: set[str] = set()
    for role in ROLES:
        want = _round100(base + deltas[role])
        if role == "stretch":  # tantangan harus lebih sulit dari target bila memungkinkan
            tgt = next((k.problem for k in picks if k.role == "target"), None)
            if tgt is not None and tgt.rating is not None:
                want = max(want, tgt.rating + 100)
        pool, got = _pool_for(
            want, [p for p in open_ if p.id not in used], weak, role == "target", up_first=(role == "stretch"))
        top = pool[:per_role]
        candidates.extend(top)
        if not top:
            continue
        chosen = random.Random(f"{today.isoformat()}:{role}").choice(top)
        used.add(chosen.id)
        why = f"rating {got}"
        if focus:
            why += f", fokus: {', '.join(sorted(focus.intersection(chosen.tags)))}"
        hit = weak.intersection(chosen.tags)
        if role == "target" and hit:
            why += f", tag lemah: {', '.join(sorted(hit))}"
        picks.append(Pick(role, chosen, why))
    seen: set[str] = set()
    unique = [c for c in candidates if not (c.id in seen or seen.add(c.id))]
    return picks, unique


def ai_pool(
    catalog: list[Problem],
    solved_ids: set[str],
    level: int | None,
    limit: int = 80,
    focus_tags: list[str] | None = None,
    match: str = "any",
) -> list[Problem]:
    """Kandidat lebar untuk AI: belum dikerjakan, rating level-200..level+300.

    Dipilih bergilir per tag (paling populer di tiap tag) supaya tag langka seperti graphs
    tetap terwakili; kalau hanya mengambil yang paling populer, permintaan campuran tak bisa dipenuhi.
    """
    base = level if level is not None else DEFAULT_LEVEL
    lo, hi = base - 200, base + 300
    open_ = [p for p in catalog if p.rating is not None and lo <= p.rating <= hi and p.id not in solved_ids
             and matches_focus(p, focus_tags, match)]  # fokus disaring SEBELUM dipotong ke `limit`
    open_.sort(key=lambda p: (-p.solved_count, p.id))
    by_tag: dict[str, list[Problem]] = {}
    for p in open_:
        for t in p.tags or ["-"]:
            by_tag.setdefault(t, []).append(p)
    queues = [by_tag[t] for t in sorted(by_tag, key=lambda t: (len(by_tag[t]), t))]  # tag langka duluan
    chosen: dict[str, Problem] = {}
    depth = 0
    while len(chosen) < limit and any(depth < len(q) for q in queues):
        for q in queues:
            if depth < len(q) and q[depth].id not in chosen:
                chosen[q[depth].id] = q[depth]
                if len(chosen) >= limit:
                    break
        depth += 1
    return sorted(chosen.values(), key=lambda p: (-p.solved_count, p.id))
