"""Gabungkan data API + hasil scan folder menjadi solved.jsonl & attempts.jsonl."""
from __future__ import annotations

from dataclasses import dataclass

from .adapters.base import PlatformAdapter
from .analyzer import analyze
from .adapters.codeforces import CodeforcesError
from .config import Workspace, cf_handles
from .models import Attempt, Problem, Solved
from .scanner import ScanResult, scan
from .store import write_json, write_jsonl


def build_solved(
    attempts: list[Attempt],
    meta: dict[str, Problem],
    scanned: ScanResult,
) -> list[Solved]:
    files = ScanResult([f for f in scanned.files if f.platform == "cf"], []).primary_by_id()
    by_problem: dict[str, list[Attempt]] = {}
    for a in sorted(attempts, key=lambda x: (x.time, x.submission_id or 0)):
        by_problem.setdefault(a.id, []).append(a)

    out: dict[str, Solved] = {}
    for pid, subs in by_problem.items():
        idx = next((i for i, a in enumerate(subs) if a.verdict == "OK"), None)
        if idx is None:
            continue
        m = meta.get(pid)
        out[pid] = Solved(
            id=pid,
            name=m.name if m else "",
            rating=m.rating if m else None,
            tags=m.tags if m else [],
            solved_at=subs[idx].time,
            attempts=sum(1 for a in subs[: idx + 1] if a.account == subs[idx].account),  # percobaan akun yang AC
            verified=True,
            file=files[pid].path if pid in files else None,
        )
    for pid, f in files.items():  # file tanpa AC → tidak dihitung selesai
        if pid not in out:
            m = meta.get(pid)
            out[pid] = Solved(
                id=pid, name=m.name if m else "", rating=m.rating if m else None,
                tags=m.tags if m else [], solved_at="", attempts=0, verified=False, file=f.path,
            )
    return sorted(out.values(), key=lambda s: (s.solved_at, s.id))


@dataclass
class SyncReport:
    verified: int
    local_only: int
    attempts: int
    accounts: int
    unparsed: list[str]


def run_sync(ws: Workspace, adapter: PlatformAdapter) -> SyncReport:
    handles = cf_handles(ws.config)
    if not handles:
        raise CodeforcesError("belum ada akun Codeforces: isi [accounts] cf = [...] di cpt.toml")
    attempts: list[Attempt] = []
    seen: dict[str, Problem] = {}
    for h in handles:  # satu akun gagal → seluruh sync dibatalkan agar data tidak setengah-setengah
        try:
            got, probs = adapter.fetch_attempts(h)
        except CodeforcesError as e:
            raise CodeforcesError(f"akun {h}: {e}") from e
        attempts.extend(a.model_copy(update={"account": h}) for a in got)
        seen.update({p.id: p for p in probs})
    attempts.sort(key=lambda a: (a.time, a.submission_id or 0, a.account))
    seen_sub: set[int] = set()  # submission tim muncul di tiap anggota: hitung sekali
    deduped: list[Attempt] = []
    for a in attempts:
        if a.submission_id is not None:
            if a.submission_id in seen_sub:
                continue
            seen_sub.add(a.submission_id)
        deduped.append(a)
    attempts = deduped
    meta = dict(seen)
    meta.update({p.id: p for p in adapter.fetch_problems()})  # katalog resmi menimpa
    scanned = scan(ws.root)
    solved = build_solved(attempts, meta, scanned)
    write_jsonl(ws.track / "attempts.jsonl", (a.model_dump() for a in attempts))
    write_jsonl(ws.track / "solved.jsonl", (s.model_dump() for s in solved))
    write_json(ws.track / "stats.json", analyze(attempts, solved, meta, ws.config.analysis))
    return SyncReport(
        verified=sum(s.verified for s in solved),
        local_only=sum(not s.verified for s in solved),
        attempts=len(attempts),
        accounts=len(handles),
        unparsed=scanned.unparsed,
    )
