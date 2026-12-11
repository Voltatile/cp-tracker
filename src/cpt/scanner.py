"""Memindai folder solusi dan memetakan nama file ke ID soal."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

CF_NAME = re.compile(r"^(\d+)([A-Z]\d?)(?:_\w+)?\.(cpp|py)$")


@dataclass(frozen=True)
class SolutionFile:
    platform: str
    id: str  # "1873E"
    path: str  # relatif terhadap root, pakai "/"
    is_copy: bool  # True untuk salinan seperti 1017B_2.cpp


@dataclass
class ScanResult:
    files: list[SolutionFile]
    unparsed: list[str]

    def primary_by_id(self) -> dict[str, SolutionFile]:
        """Satu file per soal; file tanpa akhiran _x diutamakan."""
        out: dict[str, SolutionFile] = {}
        for f in sorted(self.files, key=lambda x: (x.is_copy, x.path)):
            out.setdefault(f.id, f)
        return out


def parse_cf_name(name: str) -> tuple[str, bool] | None:
    m = CF_NAME.match(name)
    if not m:
        return None
    is_copy = "_" in name.rsplit(".", 1)[0]
    return f"{m.group(1)}{m.group(2)}", is_copy


def scan(root: Path) -> ScanResult:
    files: list[SolutionFile] = []
    unparsed: list[str] = []
    cf = root / "cf"
    if cf.is_dir():
        for p in sorted(cf.iterdir()):
            if not p.is_file() or p.name.startswith("."):
                continue
            parsed = parse_cf_name(p.name)
            rel = p.relative_to(root).as_posix()
            if parsed is None:
                unparsed.append(rel)
            else:
                pid, copy = parsed
                files.append(SolutionFile("cf", pid, rel, copy))
    return ScanResult(files, unparsed)
