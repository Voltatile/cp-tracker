"""Membaca cpt.toml dan menemukan folder kerja."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

CONFIG_NAME = "cpt.toml"
TRACK_DIR = ".cptrack"


class UserCfg(BaseModel):
    cf_handle: str = ""
    tlx_handle: str = ""
    languages: list[str] = Field(default_factory=lambda: ["cpp", "py"])


class AnalysisCfg(BaseModel):
    recent_window: int = Field(30, ge=1)
    min_attempts: int = Field(5, ge=1)
    cache_days: int = Field(7, ge=0)


class DailyCfg(BaseModel):
    count: int = 3
    warmup_delta: int = -100
    target_delta: int = 0
    stretch_delta: int = 200
    candidate_pool: int = Field(15, ge=3)
    platform: Literal["cf", "lc"] = "cf"
    create_files: bool = True  # buat file kerja di today/ untuk tiap soal rekomendasi
    language: Literal["cpp", "py"] = "cpp"


class AccountsCfg(BaseModel):
    cf: list[str] = Field(default_factory=list)
    leetcode: list[str] = Field(default_factory=list)
    tlx: list[str] = Field(default_factory=list)


class AiCfg(BaseModel):
    agent: Literal["claude", "agy"] = "claude"
    model: str = Field("", pattern=r"^([A-Za-z0-9][A-Za-z0-9._:/-]*)?$")  # tidak boleh diawali "-"
    timeout: int = Field(180, ge=10)


class Config(BaseModel):
    user: UserCfg = Field(default_factory=UserCfg)
    accounts: AccountsCfg = Field(default_factory=AccountsCfg)
    analysis: AnalysisCfg = Field(default_factory=AnalysisCfg)
    daily: DailyCfg = Field(default_factory=DailyCfg)
    ai: AiCfg = Field(default_factory=AiCfg)


def cf_handles(cfg: Config) -> list[str]:
    """Semua handle Codeforces: [accounts].cf ditambah user.cf_handle lama, tanpa duplikat."""
    out: list[str] = []
    for h in [*cfg.accounts.cf, cfg.user.cf_handle]:
        h = h.strip()
        if h and h.lower() not in {x.lower() for x in out}:
            out.append(h)
    return out


class Workspace(BaseModel):
    root: Path
    config: Config

    @property
    def track(self) -> Path:
        return self.root / TRACK_DIR


class CptError(Exception):
    """Kesalahan yang ditampilkan sebagai pesan ramah, bukan traceback."""


class WorkspaceNotFound(CptError):
    pass


class ConfigError(CptError):
    pass


def find_root(start: Path | None = None) -> Path:
    """Cari cpt.toml dari `start` ke atas; env CPT_HOME dipakai bila ada."""
    env = None if start is not None else os.environ.get("CPT_HOME")  # start eksplisit > CPT_HOME
    if env:
        root = Path(env)
        if (root / CONFIG_NAME).is_file():
            return root
        raise WorkspaceNotFound(f"CPT_HOME={env} tidak berisi {CONFIG_NAME}")
    cur = (start or Path.cwd()).resolve()
    for d in [cur, *cur.parents]:
        if (d / CONFIG_NAME).is_file():
            return d
    raise WorkspaceNotFound(f"{CONFIG_NAME} tidak ditemukan. Jalankan `cpt init` dulu.")


def load_config(root: Path) -> Config:
    try:
        with open(root / CONFIG_NAME, "rb") as f:
            return Config.model_validate(tomllib.load(f))
    except OSError as e:
        raise ConfigError(f"{CONFIG_NAME} tidak bisa dibaca: {e}") from e
    except UnicodeDecodeError as e:
        raise ConfigError(f"{CONFIG_NAME} bukan teks UTF-8 yang valid") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{CONFIG_NAME} tidak valid: {e}") from e
    except ValidationError as e:
        detail = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
        raise ConfigError(f"{CONFIG_NAME} berisi nilai salah: {detail}") from e


def load_workspace(start: Path | None = None) -> Workspace:
    root = find_root(start)
    return Workspace(root=root, config=load_config(root))
