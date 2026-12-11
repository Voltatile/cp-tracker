"""Adapter API Codeforces: cache, jeda antar panggilan, fallback ke cache lama."""
from __future__ import annotations

import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx
from pydantic import ValidationError

from ..models import Attempt, Problem
from ..store import read_json, write_json

BASE = "https://codeforces.com/api/"


class CodeforcesError(Exception):
    pass


def _problem(p: dict, solved_count: int = 0) -> Problem | None:
    if "contestId" not in p or "index" not in p:
        return None
    return Problem(
        id=f"{p['contestId']}{p['index']}",
        contest_id=p["contestId"],
        index=p["index"],
        name=p.get("name", ""),
        rating=p.get("rating"),
        tags=p.get("tags", []),
        solved_count=solved_count,
    )


class CodeforcesAdapter:
    name = "cf"

    def __init__(
        self,
        client: httpx.Client,
        cache_dir: Path,
        cache_days: int = 7,
        min_interval: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.client = client
        self.cache_file = cache_dir / "problems.json"
        self.cache_days = cache_days
        self.min_interval = min_interval
        self._sleep = sleep
        self._clock = clock
        self._last_call: float | None = None

    def _get(self, method: str, **params) -> object:
        if self._last_call is not None:
            wait = self.min_interval - (self._clock() - self._last_call)
            if wait > 0:
                self._sleep(wait)
        self._last_call = self._clock()
        try:
            r = self.client.get(BASE + method, params=params, timeout=30)
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise CodeforcesError(f"gagal memanggil {method}: {e}") from e
        if not isinstance(data, dict):
            raise CodeforcesError(f"{method}: respons bukan objek JSON")
        if data.get("status") != "OK":
            raise CodeforcesError(f"{method}: {data.get('comment', 'status bukan OK')}")
        return data["result"]

    def _load_cache(self) -> tuple[float, list[Problem]] | None:
        """Baca cache; file rusak/skema lama dianggap tidak ada (hanya cache, bisa diambil ulang)."""
        try:
            raw = read_json(self.cache_file)
            if not raw:
                return None
            return float(raw["fetched_at"]), [Problem.model_validate(p) for p in raw["problems"]]
        except (ValueError, KeyError, TypeError, ValidationError):
            return None

    def fetch_problems(self, force: bool = False) -> list[Problem]:
        cached = self._load_cache()
        if cached and not force:
            fetched_at, problems = cached
            if (self._clock() - fetched_at) / 86400 < self.cache_days:
                return problems
        try:
            res = self._get("problemset.problems")
        except CodeforcesError as e:
            if cached:
                warnings.warn(f"{e}; memakai cache lama", stacklevel=2)
                return cached[1]
            raise
        try:
            counts = {f"{s['contestId']}{s['index']}": s.get("solvedCount", 0)
                      for s in res["problemStatistics"] if "contestId" in s and "index" in s}
            problems = [pr for p in res["problems"] if (pr := _problem(p)) is not None]
        except (KeyError, TypeError, AttributeError, ValidationError) as e:
            raise CodeforcesError(f"problemset.problems: bentuk respons tidak sesuai ({type(e).__name__})") from e
        for pr in problems:
            pr.solved_count = counts.get(pr.id, 0)
        write_json(self.cache_file, {"fetched_at": self._clock(), "problems": [p.model_dump() for p in problems]})
        return problems

    def fetch_attempts(self, handle: str) -> tuple[list[Attempt], list[Problem]]:
        if not handle:
            raise CodeforcesError("cf_handle kosong di cpt.toml")
        res = self._get("user.status", handle=handle)
        attempts: list[Attempt] = []
        seen: dict[str, Problem] = {}
        try:
            for s in res:  # type: ignore[union-attr]
                pr = _problem(s.get("problem", {}))
                if pr is None or "verdict" not in s:
                    continue  # submission belum dinilai / bukan soal bernomor
                seen.setdefault(pr.id, pr)
                attempts.append(Attempt(
                    id=pr.id,
                    verdict=s["verdict"],
                    time=datetime.fromtimestamp(s["creationTimeSeconds"], tz=timezone.utc).isoformat(),
                    language=s.get("programmingLanguage", ""),
                    submission_id=s.get("id"),
                ))
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError, OSError, ValidationError) as e:
            raise CodeforcesError(f"user.status: bentuk respons tidak sesuai ({type(e).__name__})") from e
        attempts.sort(key=lambda a: (a.time, a.submission_id or 0))
        return attempts, list(seen.values())
