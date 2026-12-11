"""Memindai folder solusi dan memetakan nama file ke ID soal."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

CF_NAME = re.compile(r"^(\d+)([A-Z]\d?)(?:_\w+)?\.(cpp|py)$")
LC_NAME = re.compile(r"^(\d+)(?:\.[\w-]+?)?(?:_\d+)?\.(cpp|py|java|c|js|ts|go|rs|kt|cs)$")
NON_SOLUTION = {".md", ".txt", ".json", ".gitignore"}  # file pendamping di leetcode/, bukan solusi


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


def parse_lc_name(name: str) -> tuple[str, bool] | None:
    """`1.two_sum.cpp` / `21.cpp` -> ("lc:1", False). Akhiran `_2` menandai salinan."""
    m = LC_NAME.match(name)
    if not m:
        return None
    return f"lc:{int(m.group(1))}", bool(re.search(r"_\d+\.\w+$", name))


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
    lc = root / "leetcode"
    if lc.is_dir():
        for p in sorted(lc.iterdir()):
            if not p.is_file() or p.name.startswith(".") or p.suffix.lower() in NON_SOLUTION:
                continue
            rel = p.relative_to(root).as_posix()
            parsed = parse_lc_name(p.name)
            if parsed is None:
                unparsed.append(rel)
            else:
                files.append(SolutionFile("lc", parsed[0], rel, parsed[1]))
    return ScanResult(files, unparsed)
