"""Gabungkan data API + hasil scan folder menjadi solved.jsonl & attempts.jsonl."""
from __future__ import annotations

import json
import shutil
import warnings
from dataclasses import dataclass, field
from datetime import date

from .adapters.base import PlatformAdapter
from .adapters.codeforces import CodeforcesError
from .adapters.leetcode import LeetCodeAdapter, LeetCodeError
from .analyzer import analyze, analyze_lc
from .config import Workspace, cf_handles
from .models import Attempt, Problem, Solved
from .scanner import ScanResult, scan
from .store import write_json, write_jsonl
from .today import TodayReport, process as process_today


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


def build_solved_lc(
    attempts: list[Attempt],
    meta: dict[str, Problem],
    scanned: ScanResult,
    previous: list[Solved],
) -> list[Solved]:
    """LeetCode: AC dari API (hanya yang terbaru) digabung dengan AC lama yang sudah tercatat dan file lokal.

    Riwayat yang pernah terlihat tidak hilang walau sudah lewat dari batas API; file lokal tanpa
    bukti AC dihitung selesai tapi `verified=False`.
    """
    files = ScanResult([f for f in scanned.files if f.platform == "lc"], []).primary_by_id()

    old = {s.id: s for s in previous}

    def make(pid: str, solved_at: str, verified: bool) -> Solved:
        m = meta.get(pid)
        o = old.get(pid)  # soal yang hilang dari katalog baru: pertahankan data lama
        return Solved(
            platform="lc", id=pid, name=m.name if m else (o.name if o else ""),
            difficulty=m.difficulty if m else (o.difficulty if o else None),
            tags=m.tags if m else (o.tags if o else []), solved_at=solved_at, attempts=1 if verified else 0,
            verified=verified, file=files[pid].path if pid in files else None)

    out: dict[str, Solved] = {}
    for s in previous:  # AC terverifikasi dari sync sebelumnya
        if s.verified:
            out[s.id] = make(s.id, s.solved_at, True)
    for a in attempts:
        if a.verdict == "OK" and (a.id not in out or not out[a.id].solved_at or a.time < out[a.id].solved_at):
            out[a.id] = make(a.id, a.time, True)
    for pid in files:
        if pid not in out:
            out[pid] = make(pid, "", False)
    return sorted(out.values(), key=lambda s: (s.solved_at, s.id))


@dataclass
class SyncReport:
    verified: int
    local_only: int
    attempts: int
    accounts: int
    unparsed: list[str]
    lc_verified: int = 0
    lc_local_only: int = 0
    lc_accounts: int = 0
    warnings: list[str] = field(default_factory=list)
    today: TodayReport = field(default_factory=TodayReport)


def _load_previous(ws: Workspace) -> tuple[list[Solved], int]:
    """Baris solved.jsonl lama + jumlah baris rusak yang dilewati. File tak terbaca -> sync dibatalkan."""
    path = ws.track / "solved.jsonl"
    if not path.is_file():
        return [], 0
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise CodeforcesError(f"solved.jsonl tidak terbaca ({e}); sync dibatalkan agar riwayat tidak hilang. "
                              "Perbaiki file itu atau salin dari solved.jsonl.bak") from e
    out: list[Solved] = []
    skipped = 0
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError
            out.append(Solved.model_validate(row))
        except (ValueError, TypeError):
            skipped += 1
    return out, skipped


def _previous(ws: Workspace, platform: str) -> list[Solved]:
    try:
        return [s for s in _load_previous(ws)[0] if s.platform == platform]
    except CodeforcesError:
        return []


def _fetch_cf(adapter: PlatformAdapter, handles: list[str]) -> tuple[list[Attempt], dict[str, Problem]]:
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
    meta = dict(seen)
    meta.update({p.id: p for p in adapter.fetch_problems()})  # katalog resmi menimpa
    return deduped, meta


def _fetch_lc(lc: LeetCodeAdapter, users: list[str]) -> tuple[list[Attempt], list[Problem], list[str]]:
    with warnings.catch_warnings(record=True) as caught:  # peringatan "pakai cache lama" ikut dilaporkan
        warnings.simplefilter("always")
        problems = lc.fetch_problems()
    notes = [str(w.message) for w in caught]
    attempts: list[Attempt] = []
    for u in users:
        try:
            attempts.extend(lc.fetch_recent_ac(u, problems))
        except LeetCodeError as e:
            raise LeetCodeError(f"akun LeetCode {u}: {e}") from e
    return attempts, problems, notes


def run_sync(
    ws: Workspace,
    adapter: PlatformAdapter,
    lc_adapter: LeetCodeAdapter | None = None,
    today: date | None = None,
) -> SyncReport:
    today = today or date.today()
    handles = cf_handles(ws.config)
    lc_users = list(dict.fromkeys(u.strip() for u in ws.config.accounts.leetcode if u.strip()))
    scanned = scan(ws.root)
    has_lc_files = any(f.platform == "lc" for f in scanned.files)
    do_lc = lc_adapter is not None and bool(lc_users or has_lc_files)
    if not handles and not do_lc:
        raise CodeforcesError("belum ada akun: isi [accounts] cf = [...] (atau leetcode = [...]) di cpt.toml")

    # 1) ambil data dari situs (CF gagal = batal; LeetCode gagal = dilewati dengan peringatan)
    prev_all, skipped = _load_previous(ws)
    old_cf = [s for s in prev_all if s.platform == "cf"]
    old_lc = [s for s in prev_all if s.platform == "lc"]
    rep = SyncReport(0, 0, 0, 0, scanned.unparsed)
    if skipped:
        rep.warnings.append(f"{skipped} baris solved.jsonl rusak dilewati (cadangan solved.jsonl.bak tidak diperbarui)")
    cf_att: list[Attempt] = []
    cf_meta: dict[str, Problem] = {}
    if handles:
        cf_att, cf_meta = _fetch_cf(adapter, handles)
    lc_att: list[Attempt] = []
    lc_problems: list[Problem] = []
    lc_ok = False
    if do_lc:
        try:
            lc_att, lc_problems, notes = _fetch_lc(lc_adapter, lc_users)  # type: ignore[arg-type]
            rep.warnings += notes
            lc_ok = True
        except LeetCodeError as e:  # LeetCode bermasalah tidak boleh menggagalkan Codeforces
            rep.warnings.append(f"LeetCode dilewati: {e}")

    if handles and any(s.verified for s in old_cf) and not any(a.verdict == "OK" for a in cf_att):
        raise CodeforcesError("API Codeforces mengembalikan 0 AC padahal sebelumnya ada; sync dibatalkan agar data aman")

    # 2) file harian di today/: status diperbarui, yang selesai dipindah (sebelum scan ulang)
    verified_ids = {a.id for a in cf_att + lc_att if a.verdict == "OK"} | {s.id for s in old_cf + old_lc if s.verified}
    rep.today = process_today(ws.root, verified_ids, today)
    rep.warnings += rep.today.warnings
    if rep.today.moved:
        scanned = scan(ws.root)
        rep.unparsed = scanned.unparsed

    # 3) bangun hasil
    solved_rows: list[Solved] = []
    if handles:
        solved = build_solved(cf_att, cf_meta, scanned)
        solved_rows += solved
        write_json(ws.track / "stats.json", analyze(cf_att, solved, cf_meta, ws.config.analysis))
        rep.verified = sum(s.verified for s in solved)
        rep.local_only = sum(not s.verified for s in solved)
        rep.attempts = len(cf_att)
        rep.accounts = len(handles)
    else:
        solved_rows += old_cf  # tidak ada akun CF: data lama dibiarkan
    if lc_ok:
        lc_solved = build_solved_lc(lc_att, {p.id: p for p in lc_problems}, scanned, old_lc)
        solved_rows += lc_solved
        write_json(ws.track / "stats_lc.json", analyze_lc(lc_solved, lc_problems, ws.config.analysis))
        rep.lc_verified = sum(s.verified for s in lc_solved)
        rep.lc_local_only = sum(not s.verified for s in lc_solved)
        rep.lc_accounts = len(lc_users)
    else:
        solved_rows += old_lc
    target = ws.track / "solved.jsonl"
    if target.is_file() and not skipped:  # ada baris rusak: pertahankan .bak lama (mungkin satu-satunya salinan utuh)
        shutil.copyfile(target, target.with_name("solved.jsonl.bak"))  # cadangan sebelum ditimpa
    write_jsonl(ws.track / "attempts.jsonl", (a.model_dump() for a in cf_att + lc_att))
    write_jsonl(target, (s.model_dump() for s in solved_rows))
    return rep
