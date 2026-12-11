from __future__ import annotations

from typing import Protocol

from ..models import Attempt, Problem


class PlatformAdapter(Protocol):
    name: str

    def fetch_problems(self) -> list[Problem]: ...

    def fetch_attempts(self, handle: str) -> tuple[list[Attempt], list[Problem]]: ...
