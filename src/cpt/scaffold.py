"""Pembuatan kerangka folder kerja (`cpt init`). Tidak pernah menimpa file yang ada."""
from __future__ import annotations

from pathlib import Path

CPT_TOML = '''# Akun yang disinkronkan. Soal dianggap AC bila AC di akun mana pun.
[accounts]
cf = []          # contoh: ["handle_utama", "handle_lain"]

[analysis]
recent_window = 30
min_attempts  = 5
cache_days    = 7

[ai]               # dipakai oleh `cpt daily --ask "..."`
agent   = "claude"   # claude | agy
model   = ""         # kosong = bawaan CLI
timeout = 180

[daily]
warmup_delta   = -100
target_delta   = 0
stretch_delta  = 200
candidate_pool = 15
'''

AGENTS_MD = """# AGENTS.md — instruksi untuk agent AI

Folder kerja CP untuk `cpt`.

- Solusi Codeforces: `cf/<contestId><index>.<ext>` (contoh `cf/1950A.cpp`)
- Solusi TLX: `tlx/`
- Data internal ada di `.cptrack/`; jangan diedit manual.
"""

FILES = {"cpt.toml": CPT_TOML, "AGENTS.md": AGENTS_MD, "CLAUDE.md": "@AGENTS.md\n"}
DIRS = [".cptrack", "cf", "tlx", "templates"]


def init_workspace(root: Path) -> tuple[list[str], list[str]]:
    """Return (dibuat, dilewati)."""
    created: list[str] = []
    skipped: list[str] = []
    root.mkdir(parents=True, exist_ok=True)
    for d in DIRS:
        p = root / d
        if p.exists():
            skipped.append(d + "/")
        else:
            p.mkdir(parents=True)
            created.append(d + "/")
    for name, content in FILES.items():
        p = root / name
        if p.exists():
            skipped.append(name)
        else:
            p.write_text(content, encoding="utf-8")
            created.append(name)
    return created, skipped
