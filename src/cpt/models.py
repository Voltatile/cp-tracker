from __future__ import annotations

from pydantic import BaseModel, Field


class Problem(BaseModel):
    platform: str = "cf"
    id: str  # contohnya "1873E"
    contest_id: int = 0  # khusus Codeforces
    index: str = ""  # khusus Codeforces
    name: str
    rating: int | None = None
    tags: list[str] = Field(default_factory=list)
    solved_count: int = 0
    difficulty: str | None = None  # LeetCode: Easy / Medium / Hard
    slug: str | None = None  # LeetCode: titleSlug untuk tautan
    paid_only: bool = False

    @property
    def hardness(self) -> int:
        """Ukuran kesulitan untuk mengurutkan: rating (CF) atau 1/2/3 (LeetCode Easy/Medium/Hard)."""
        if self.rating is not None:
            return self.rating
        return {"Easy": 1, "Medium": 2, "Hard": 3}.get(self.difficulty or "", 0)

    @property
    def tier(self) -> int:
        """Tingkat kasar 1/2/3 yang bisa dibandingkan antar platform (CF: <1000, <1500, selebihnya)."""
        if self.rating is not None:
            return 1 if self.rating < 1000 else 2 if self.rating < 1500 else 3
        return self.hardness

    @property
    def url(self) -> str | None:
        """Tautan ke halaman soal (None bila datanya belum cukup)."""
        if self.platform == "lc":
            return f"https://leetcode.com/problems/{self.slug}/" if self.slug else None
        if self.platform == "cf" and self.contest_id and self.index:
            return f"https://codeforces.com/problemset/problem/{self.contest_id}/{self.index}"
        return None


class Attempt(BaseModel):
    platform: str = "cf"
    id: str
    verdict: str
    time: str  # ISO-8601
    language: str = ""
    submission_id: int | None = None
    account: str = ""


class Solved(BaseModel):
    platform: str = "cf"
    id: str
    name: str = ""
    rating: int | None = None
    tags: list[str] = Field(default_factory=list)
    difficulty: str | None = None
    solved_at: str
    attempts: int = 1
    verified: bool = True
    file: str | None = None
