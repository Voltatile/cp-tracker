from __future__ import annotations

from pydantic import BaseModel, Field


class Problem(BaseModel):
    platform: str = "cf"
    id: str  # contohnya "1873E"
    contest_id: int
    index: str
    name: str
    rating: int | None = None
    tags: list[str] = Field(default_factory=list)
    solved_count: int = 0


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
    solved_at: str
    attempts: int = 1
    verified: bool = True
    file: str | None = None
