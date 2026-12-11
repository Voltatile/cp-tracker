"""Adapter LeetCode (GraphQL publik, tidak resmi). Tanpa login/cookie.

Yang diambil: katalog soal (id, judul, slug, difficulty, tag, paidOnly) dan AC terbaru milik
sebuah username publik (LeetCode hanya memberi sekitar 20 terakhir).
"""
from __future__ import annotations

import re
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx
from pydantic import ValidationError

from ..models import Attempt, Problem
from ..store import read_json, write_json

URL = "https://leetcode.com/graphql"
PAGE = 100  # LeetCode membatasi 100 soal per permintaan
MAX_PAGES = 200  # batas pengaman (4.000+ soal = ±42 halaman)
DIFFICULTIES = ("Easy", "Medium", "Hard")

Q_PROBLEMS = (
    "query($c:String!,$l:Int,$s:Int,$f:QuestionListFilterInput){"
    "problemsetQuestionList:questionList(categorySlug:$c,limit:$l,skip:$s,filters:$f){"
    "total:totalNum questions:data{frontendQuestionId:questionFrontendId title titleSlug "
    "difficulty paidOnly:isPaidOnly topicTags{name slug}}}}"
)
Q_RECENT = "query($u:String!,$l:Int){recentAcSubmissionList(username:$u,limit:$l){id title titleSlug timestamp}}"


class LeetCodeError(Exception):
    pass


def _problem(q: dict) -> Problem | None:
    fid = str(q.get("frontendQuestionId", "")).strip()
    if not (fid.isascii() and fid.isdigit()) or q.get("difficulty") not in DIFFICULTIES:
        return None  # soal non-numerik (LCP, dll.) tidak dipakai
    slug = q.get("titleSlug") or None
    if slug is not None and not re.fullmatch(r"[A-Za-z0-9_-]+", str(slug)):
        slug = None  # slug aneh tidak dipakai di link maupun nama file
    return Problem(
        platform="lc",
        id=f"lc:{int(fid)}",
        name=q.get("title", ""),
        slug=slug,
        difficulty=q["difficulty"],
        paid_only=bool(q.get("paidOnly")),
        tags=[t["name"] for t in q.get("topicTags") or []],
    )


class LeetCodeAdapter:
    name = "lc"

    def __init__(
        self,
        client: httpx.Client,
        cache_dir: Path,
        cache_days: int = 7,
        min_interval: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.client = client
        self.cache_file = cache_dir / "lc_problems.json"
        self.cache_days = cache_days
        self.min_interval = min_interval
        self._sleep = sleep
        self._clock = clock
        self._last_call: float | None = None

    def _post(self, query: str, variables: dict) -> dict:
        if self._last_call is not None:
            wait = self.min_interval - (self._clock() - self._last_call)
            if wait > 0:
                self._sleep(wait)
        self._last_call = self._clock()
        try:
            r = self.client.post(
                URL, json={"query": query, "variables": variables}, timeout=30,
                headers={"Referer": "https://leetcode.com", "Content-Type": "application/json"})
            if r.status_code != 200:
                raise LeetCodeError(f"LeetCode membalas HTTP {r.status_code} (mungkin diblokir sementara)")
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise LeetCodeError(f"gagal memanggil LeetCode: {e}") from e
        if not isinstance(data, dict) or not isinstance(data.get("data"), dict):
            msg = data.get("errors") if isinstance(data, dict) else None
            raise LeetCodeError(f"respons LeetCode tidak sesuai{': ' + str(msg)[:120] if msg else ''}")
        return data["data"]

    def _load_cache(self) -> tuple[float, list[Problem]] | None:
        try:
            raw = read_json(self.cache_file)
            if not raw or not raw["problems"]:
                return None  # cache kosong tidak berguna: ambil ulang
            return float(raw["fetched_at"]), [Problem.model_validate(p) for p in raw["problems"]]
        except (ValueError, KeyError, TypeError, ValidationError):
            return None

    def fetch_problems(self, force: bool = False) -> list[Problem]:
        cached = self._load_cache()
        if cached and not force and (self._clock() - cached[0]) / 86400 < self.cache_days:
            return cached[1]
        try:
            problems = self._download()
        except LeetCodeError as e:
            if cached:
                warnings.warn(f"{e}; memakai cache LeetCode lama", stacklevel=2)
                return cached[1]
            raise
        write_json(self.cache_file, {"fetched_at": self._clock(), "problems": [p.model_dump() for p in problems]})
        return problems

    def _download(self) -> list[Problem]:
        out: dict[str, Problem] = {}
        skip, total, pages = 0, None, 0
        while total is None or skip < total:
            res = self._post(Q_PROBLEMS, {"c": "", "l": PAGE, "s": skip, "f": {}})
            try:
                lst = res["problemsetQuestionList"]
                total = int(lst["total"])
                page = lst["questions"]
                got = [pr for q in page if (pr := _problem(q)) is not None]
            except (KeyError, TypeError, ValueError, AttributeError, ValidationError) as e:
                raise LeetCodeError(f"bentuk daftar soal LeetCode tidak sesuai ({type(e).__name__})") from e
            new = [p for p in got if p.id not in out]
            out.update({p.id: p for p in got})
            pages += 1
            if not page or (not new and got) or pages > MAX_PAGES:
                break  # halaman kosong/berulang atau total tidak masuk akal: jangan memanggil tanpa akhir
            skip += PAGE
        if not out:
            raise LeetCodeError("daftar soal LeetCode kosong")
        return sorted(out.values(), key=lambda p: int(p.id[3:]))

    def fetch_recent_ac(self, username: str, problems: list[Problem]) -> list[Attempt]:
        """AC terbaru sebuah username publik. Soal yang tidak ada di katalog dilewati."""
        if not username:
            raise LeetCodeError("username LeetCode kosong")
        by_slug = {p.slug: p for p in problems if p.slug}
        res = self._post(Q_RECENT, {"u": username, "l": 50})
        try:
            rows = res["recentAcSubmissionList"] or []
            out: list[Attempt] = []
            for r in rows:
                pr = by_slug.get(r["titleSlug"])
                if pr is None:
                    continue
                out.append(Attempt(
                    platform="lc", id=pr.id, verdict="OK",
                    time=datetime.fromtimestamp(int(r["timestamp"]), tz=timezone.utc).isoformat(),
                    submission_id=int(r["id"]), account=username))
        except (KeyError, TypeError, ValueError, AttributeError, OSError, OverflowError) as e:
            raise LeetCodeError(f"bentuk riwayat AC LeetCode tidak sesuai ({type(e).__name__})") from e
        return out
