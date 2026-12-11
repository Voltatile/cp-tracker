"""File kerja harian di folder `today/`.

`cpt daily` membuat satu file per soal rekomendasi dengan blok komentar berpenanda `cpt:begin`/`cpt:end`.
`cpt sync` lalu memperbarui status di blok itu dan:
  * selesai (AC dari API atau `status: done` yang kamu ketik) -> dipindah ke folder platform (cf/, leetcode/);
  * belum selesai dan dari hari sebelumnya -> dihapus bila isinya masih template, kalau sudah kamu ubah
    dipindah ke `scratch/belum-selesai/<tanggal>/` (tidak pernah dihapus).
Hanya file ber-blok cpt yang disentuh; hanya baris di dalam blok yang ditulis ulang.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .models import Problem

DIR = "today"
ARCHIVE = Path("scratch") / "belum-selesai"
BEGIN, END = "cpt:begin", "cpt:end"
LANGS = {"cpp": ("cpp", "//"), "py": ("py", "#")}
LC_STUB = "class Solution {\npublic:\n};\n"
CF_STUB = "#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n    return 0;\n}\n"
LC_STUB_PY = "class Solution:\n    pass\n"
CF_STUB_PY = "def main():\n    pass\n\n\nif __name__ == \"__main__\":\n    main()\n"
_META = re.compile(r"(?m)^[ \t]*(?://|#)[ \t]*cpt: (\{.*\})[ \t]*\r?$")  # terikat awal baris
_FINAL_OK = re.compile(r"^(?:cf/(\d+[A-Z]\d?)\.(?:cpp|py)|leetcode/(\d+)(?:\.[\w-]+)?\.(?:cpp|py))$")
_STATUS = re.compile(r"(?im)^([ \t]*(?://|#)[ \t]*status:)([^\r\n]*)")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DONE = re.compile(r"(?i)^\s*(done|selesai)\b")


def final_rel(p: Problem, ext: str) -> str:
    """Lokasi akhir (relatif ke root) setelah soal selesai; mengikuti aturan penamaan scanner."""
    if p.platform == "lc":
        slug = (p.slug or "soal").replace("-", "_")
        return f"leetcode/{p.id[3:]}.{slug}.{ext}"
    return f"cf/{p.id}.{ext}"


def _one_line(text: str) -> str:
    """Satu baris tanpa karakter kontrol: judul dari situs tidak boleh menyisipkan baris/penanda baru."""
    return re.sub(r"[\x00-\x1f\x7f\u2028\u2029]+", " ", str(text)).strip()


def _body_hash(body: str) -> str:
    return hashlib.sha1(body.replace("\r\n", "\n").rstrip().encode("utf-8")).hexdigest()[:12]


def _block_span(text: str) -> tuple[int, int] | None:
    b = re.search(rf"(?m)^[ \t]*(?://|#)[ \t]*{BEGIN}[^\r\n]*\r?\n", text)
    e = re.search(rf"(?m)^[ \t]*(?://|#)[ \t]*{END}[^\r\n]*(?:\r?\n|$)", text)
    if not b or not e or e.start() < b.end():
        return None
    return b.start(), e.end()


def parse(text: str) -> dict | None:
    """Metadata blok cpt (id, date, final, body) + isi status; None bila bukan file buatan cpt."""
    span = _block_span(text)
    if span is None:
        return None
    block = text[span[0]:span[1]]
    m = _META.search(block)
    if not m:
        return None
    try:
        meta = json.loads(m.group(1))
        if not isinstance(meta, dict) or not all(isinstance(meta.get(k), str) for k in ("id", "date", "final", "body")):
            return None
        if not _DATE.match(meta["date"]):
            return None  # tanggal harus YYYY-MM-DD (juga mencegah path aneh di nama arsip)
    except ValueError:
        return None
    st = _STATUS.search(block)
    meta["status"] = st.group(2).strip() if st else ""
    meta["_span"] = span
    return meta


def render(p: Problem, today: date, final: str, lang: str = "cpp", body: str | None = None) -> str:
    _, c = LANGS[lang]
    if body is None:
        body = (LC_STUB if p.platform == "lc" else CF_STUB) if lang == "cpp" else (
            LC_STUB_PY if p.platform == "lc" else CF_STUB_PY)
    grade = p.difficulty if p.platform == "lc" else p.rating
    shown = p.id[3:] if p.platform == "lc" else p.id
    meta = json.dumps({"id": p.id, "date": today.isoformat(), "final": final, "body": _body_hash(body)}, ensure_ascii=False)
    lines = [f"{c} {BEGIN}", f"{c} {_one_line(shown)}  {_one_line(p.name)} ({grade}) — "
             f"{_one_line(', '.join(p.tags)) or '-'}"]
    if p.url:
        lines.append(f"{c} {_one_line(p.url)}")
    lines += [f"{c} status: belum", f"{c} cpt: {meta}", f"{c} {END}"]
    return "\n".join(lines) + "\n" + body


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    os.replace(tmp, path)


def create_files(root: Path, problems: list[Problem], today: date, lang: str = "cpp",
                 template: str | None = None) -> list[str]:
    """Buat file harian (tidak pernah menimpa). Mengembalikan path relatif yang tersedia di today/."""
    ext = LANGS[lang][0]
    out: list[str] = []
    for p in problems:
        final = final_rel(p, ext)
        stage = Path(DIR) / final
        target = root / stage
        if _safe_final(root, final, p.id) is None or _safe_final(root, stage.as_posix(), p.id, DIR) is None:
            continue  # nama/slug aneh dari katalog: jangan menulis apa pun
        if (root / final).exists():
            continue  # sudah punya solusi di folder asli
        if target.exists():
            try:
                text = target.read_bytes().decode("utf-8")  # bytes: akhir baris (CRLF) milik user tetap utuh
            except (OSError, UnicodeDecodeError):
                text = ""
            info = parse(text) if text else None
            if info:  # dipakai lagi hari ini: perbarui tanggal agar tidak dianggap basi
                meta = {k: info[k] for k in ("id", "date", "final", "body")}
                meta["date"] = today.isoformat()
                a, b = info["_span"]
                blk = _META.sub(lambda m: m.group(0).replace(m.group(1), json.dumps(meta, ensure_ascii=False)),
                                text[a:b], count=1)
                _write(target, text[:a] + blk + text[b:])
            out.append(stage.as_posix())
            continue
        body = template if (template is not None and p.platform != "lc") else None
        _write(target, render(p, today, final, lang, body))
        out.append(stage.as_posix())
    return out


@dataclass
class TodayReport:
    moved: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    archived: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.moved or self.removed or self.archived or self.warnings)


def _free(path: Path) -> Path:
    if not path.exists():
        return path
    n = 2
    while True:
        cand = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not cand.exists():
            return cand
        n += 1


def _safe_final(root: Path, rel: str, pid: str, under: str = "") -> Path | None:
    """Tujuan akhir dihitung ulang dari id: hanya `cf/<id>.<ext>` atau `leetcode/<no>[.slug].<ext>` yang sah.

    Isi `final` di file tidak dipercaya, supaya blok yang dimanipulasi tidak bisa memindahkan file ke
    tempat lain (mis. .git/hooks atau .vscode)."""
    check = rel[len(under) + 1:] if under and rel.startswith(under + "/") else rel
    m = _FINAL_OK.match(check)
    if not m or (m.group(1) is not None and m.group(1) != pid) or (m.group(2) is not None and f"lc:{int(m.group(2))}" != pid):
        return None
    try:
        dest = (root / rel).resolve()
        dest.relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return dest


def _pristine(text: str, info: dict) -> bool:
    """True bila file persis template buatan cpt: tak ada tambahan di atas, di dalam blok, maupun di kode.

    Blok yang sah: begin, nama, [url], status "belum", meta, end. Baris lain (catatan user, status
    yang diedit) membuat file dianggap sudah disentuh; ragu = jangan hapus.
    """
    a, b = info["_span"]
    lines = [ln for ln in text[a:b].splitlines() if ln.strip()]
    if len(lines) not in (5, 6):
        return False
    if len(lines) == 6 and not re.match(r"^\W*https?://\S+$", lines[2].strip()):
        return False
    if info["status"].strip().lower() != "belum":
        return False
    return text[:a].strip() == "" and _body_hash(text[b:]) == info["body"]


def process(root: Path, verified_ids: set[str], today: date, dry_run: bool = False) -> TodayReport:
    """Proses today/. dry_run=True hanya melaporkan apa yang AKAN terjadi, tanpa mengubah file."""
    rep = TodayReport()
    base = root / DIR
    if not base.is_dir():
        return rep
    for f in sorted(p for p in base.rglob("*") if p.is_file() and not p.name.endswith(".tmp")):
        rel = f.relative_to(root).as_posix()
        try:
            text = f.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            rep.warnings.append(f"{rel}: tidak terbaca, dilewati")
            continue
        info = parse(text)
        if info is None:
            continue  # bukan buatan cpt: jangan disentuh
        manual = bool(_DONE.match(info["status"]))
        verified = info["id"] in verified_ids
        try:
            if verified or manual:
                dest = _safe_final(root, info["final"], info["id"])
                if dest is None:
                    rep.warnings.append(f"{rel}: tujuan tidak valid, dilewati")
                    continue
                if dest.exists() and _pristine(text, info):  # solusimu sudah ada di sana; template kosong tak perlu disalin
                    if not dry_run:
                        f.unlink()
                    rep.removed.append(f"{rel} (solusimu sudah ada di {info['final']})")
                    continue
                new = "AC " + today.isoformat() if verified else "done (manual)"
                a, b = info["_span"]
                blk = _STATUS.sub(lambda m: f"{m.group(1)} {new}", text[a:b], count=1)
                dest = _free(dest)
                if dry_run:
                    rep.moved.append(f"{rel} -> {dest.relative_to(root).as_posix()}")
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                _write(f, text[:a] + blk + text[b:])
                os.rename(f, dest)  # tidak menimpa; gagal (terkunci/ada) -> peringatan, bukan salinan diam-diam
                rep.moved.append(f"{rel} -> {dest.relative_to(root).as_posix()}")
            elif info["date"] < today.isoformat():
                if _pristine(text, info):
                    if not dry_run:
                        f.unlink()  # masih template: tidak ada yang hilang
                    rep.removed.append(rel)
                else:
                    dest = _free(root / ARCHIVE / info["date"] / f.relative_to(base))
                    if not dry_run:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        os.rename(f, dest)
                    rep.archived.append(f"{rel} -> {dest.relative_to(root).as_posix()}")
        except OSError as e:
            rep.warnings.append(f"{rel}: gagal diproses ({e})")
    for d in ([] if dry_run else sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts))):
        try:
            d.rmdir()  # hanya folder kosong
        except OSError:
            pass
    return rep


def _staged(root: Path):
    base = root / DIR
    if not base.is_dir():
        return
    for f in sorted(p for p in base.rglob("*") if p.is_file() and not p.name.endswith(".tmp")):
        try:
            text = f.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        info = parse(text)
        if info:
            yield f, text, info


def shown_today(root: Path, today: date) -> set[str]:
    """ID soal yang sudah tampil hari ini (dari file bertanggal hari ini di today/)."""
    return {info["id"] for _, _, info in _staged(root) if info["date"] == today.isoformat()}


def remove_untouched_today(root: Path, today: date, platforms: set[str] | None = None) -> list[str]:
    """Hapus file hari ini yang masih template dan belum ditandai selesai (untuk `daily --replace`)."""
    gone: list[str] = []
    for f, text, info in _staged(root):
        if info["date"] != today.isoformat() or _DONE.match(info["status"]) or not _pristine(text, info):
            continue
        if platforms is not None and ("lc" if info["id"].startswith("lc:") else "cf") not in platforms:
            continue  # hanya platform yang sedang diganti
        try:
            f.unlink()
            gone.append(f.relative_to(root).as_posix())
        except OSError:
            pass
    return gone


def _shown_file(track: Path) -> Path:
    return track / "shown_today.json"


def load_shown(track: Path, today: date) -> set[str]:
    """ID yang sudah pernah ditampilkan hari ini (bertahan walau file kerjanya sudah diganti/dihapus)."""
    try:
        data = json.loads(_shown_file(track).read_text(encoding="utf-8"))
        if data.get("date") == today.isoformat() and isinstance(data.get("ids"), list):
            return {str(i) for i in data["ids"]}
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return set()


def remember_shown(track: Path, today: date, ids) -> None:
    """Tambahkan ID ke daftar 'sudah tampil hari ini' (daftar hari lain otomatis dibuang)."""
    allids = sorted(load_shown(track, today) | {str(i) for i in ids})
    tmp = _shown_file(track).with_suffix(".tmp")
    tmp.write_text(json.dumps({"date": today.isoformat(), "ids": allids}), encoding="utf-8")
    os.replace(tmp, _shown_file(track))
