"""Padanan tag lintas platform (Codeforces <-> LeetCode) untuk `--platform all`."""
from __future__ import annotations

from typing import Callable

from .models import Problem

# Satu baris = satu konsep (huruf kecil). Tidak lengkap: hanya yang umum dan jelas setara.
GROUPS: list[tuple[str, ...]] = [
    ("dp", "dynamic programming"),
    ("graphs", "graph"),
    ("trees", "tree", "binary tree"),
    ("dfs and similar", "depth-first search"),
    ("shortest paths", "shortest path"),
    ("two pointers", "sliding window"),
    ("binary search", "binary search"),
    ("bitmasks", "bit manipulation", "bitmask"),
    ("strings", "string"),
    ("math", "math"),
    ("number theory", "number theory"),
    ("greedy", "greedy"),
    ("sortings", "sorting"),
    ("dsu", "union find"),
    ("brute force", "enumeration"),
    ("combinatorics", "combinatorics"),
    ("geometry", "geometry"),
    ("games", "game theory"),
    ("divide and conquer", "divide and conquer"),
    ("implementation", "simulation"),
    ("matrices", "matrix"),
    ("probabilities", "probability and statistics"),
    ("string suffix structures", "suffix array"),
    ("flows", "network flow"),
]


def equivalents(tag: str) -> frozenset[str]:
    """Semua nama setara (huruf kecil) untuk sebuah tag, termasuk dirinya sendiri."""
    t = tag.strip().lower()
    out = {t}
    for g in GROUPS:
        if t in g:
            out.update(g)
    return frozenset(out)


def make_focus_pred(focus: list[str], match: str = "any") -> Callable[[Problem], bool]:
    """Predikat fokus yang memahami padanan tag: 'dp' juga cocok dengan 'Dynamic Programming'."""
    groups = [equivalents(f) for f in focus]

    def pred(p: Problem) -> bool:
        have = {t.lower() for t in p.tags}
        hits = [bool(g & have) for g in groups]
        return all(hits) if match == "all" else any(hits)

    return pred


def alias_note() -> str:
    """Satu baris ringkas untuk prompt AI: tag mana yang setara antar platform."""
    return "; ".join(f"{g[0]} = {', '.join(g[1:])}" for g in GROUPS if len(g) > 1 and g[0] != g[1])
