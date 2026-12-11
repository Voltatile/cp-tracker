from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import httpx
import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .adapters.codeforces import CodeforcesAdapter, CodeforcesError
from .adapters.leetcode import LeetCodeAdapter, LeetCodeError
from .config import CptError, load_workspace
from .scaffold import init_workspace
from .models import Problem
from .ai import AIError, ask_ai, subprocess_runner
from .ai import clean_text
from .recommender import LC_NAMES, ROLES, UnknownTags, ai_pool, ai_pool_lc, check_tags, recommend, recommend_lc
from .tags import equivalents, make_focus_pred
from .store import read_json, read_jsonl, write_json
from .sync import _load_previous, run_sync
from .today import create_files, process as process_today, load_shown, remember_shown, remove_untouched_today, shown_today

for _stream in (sys.stdout, sys.stderr):  # Windows cp1252 tidak bisa menulis emoji
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

app = typer.Typer(help="cpt — CP Tracker", no_args_is_help=True)
console = Console()


@app.callback()
def main() -> None:
    """cpt — CP Tracker."""


@app.command()
def init(path: Path = typer.Argument(Path("."), help="Folder kerja")) -> None:
    """Buat cpt.toml, AGENTS.md, CLAUDE.md, dan folder dasar (tanpa menimpa)."""
    created, skipped = init_workspace(path.resolve())
    for c in created:
        console.print(f"[green]dibuat[/green]   {c}")
    for s in skipped:
        console.print(f"[yellow]dilewati[/yellow] {s} (sudah ada)")


def _do_sync(ws):
    with httpx.Client(headers={"User-Agent": "cpt"}) as client:
        adapter = CodeforcesAdapter(client, ws.track, ws.config.analysis.cache_days)
        lc = LeetCodeAdapter(client, ws.track, ws.config.analysis.cache_days)
        return run_sync(ws, adapter, lc)


sync_runner = _do_sync  # dapat diganti di test
AUTO_SYNC = True  # test mematikannya agar tidak menyentuh jaringan
SYNC_ERRORS = (CptError, CodeforcesError, LeetCodeError, OSError, httpx.HTTPError)


def _interactive() -> bool:
    return sys.stdin.isatty()


def _print_report(rep) -> None:
    if rep.accounts:
        console.print(f"[green]{rep.verified}[/green] soal AC terverifikasi, "
                      f"[yellow]{rep.local_only}[/yellow] file lokal tanpa AC, {rep.attempts} submission dari {rep.accounts} akun.")
    if rep.lc_verified or rep.lc_local_only or rep.lc_accounts:
        console.print(f"LeetCode: [green]{rep.lc_verified}[/green] AC terverifikasi, "
                      f"[yellow]{rep.lc_local_only}[/yellow] dihitung dari file di leetcode/ (tanpa bukti AC).")
    for label, items in (("dipindah", rep.today.moved), ("dihapus (masih template)", rep.today.removed),
                         ("diarsipkan ke scratch/belum-selesai", rep.today.archived)):
        for it in items:
            console.print(f"[cyan]today/ {label}:[/cyan] {escape(it)}")
    for w in rep.warnings:
        console.print(f"[yellow]{escape(w)}[/yellow]")
    for u in rep.unparsed:
        console.print(f"[yellow]nama file tidak terbaca:[/yellow] {escape(u)}")


@app.command()
def sync() -> None:
    """Ambil data Codeforces/LeetCode, proses file di today/, perbarui solved.jsonl & attempts.jsonl."""
    try:
        ws = load_workspace()
        rep = sync_runner(ws)
    except (CptError, CodeforcesError, LeetCodeError, OSError) as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    _print_report(rep)


def _pre_sync(ws, yes: bool) -> None:
    """Sync sebelum meminta soal baru. Peringatkan dulu bila file yang sudah diubah user akan dipindah."""
    try:
        prev, _ = _load_previous(ws)
    except CodeforcesError:
        prev = []
    pv = process_today(ws.root, {x.id for x in prev if x.verified}, date.today(), dry_run=True)
    if pv.archived:
        console.print("[yellow]Sync akan memindahkan file hari sebelumnya yang sudah kamu ubah tapi belum selesai "
                      "(tidak dihapus, disimpan di scratch/belum-selesai/):[/yellow]")
        for it in pv.archived:
            console.print(f"  {escape(it)}")
        if not yes:
            if not _interactive():
                console.print("[red]Dibatalkan. Pakai --yes untuk lanjut, atau --no-sync untuk melewati sync.[/red]")
                raise typer.Exit(1)
            if not typer.confirm("Lanjut sync?", default=False):
                console.print("[red]Dibatalkan. Pakai --no-sync untuk meminta soal tanpa sync.[/red]")
                raise typer.Exit(1)
    try:
        rep = sync_runner(ws)
    except SYNC_ERRORS as e:  # offline/situs menolak: lanjut dengan data lama
        console.print(f"[yellow]Sync gagal ({escape(str(e))}); memakai data terakhir.[/yellow]")
        return
    _print_report(rep)


@app.command()
def stats(platform: str = typer.Option("cf", "--platform", help="cf atau lc")) -> None:
    """Tampilkan level, statistik per tag, dan tag terlemah (dari hasil `cpt sync`)."""
    if platform not in ("cf", "lc"):
        console.print("[red]--platform harus cf atau lc[/red]")
        raise typer.Exit(1)
    try:
        ws = load_workspace()
    except CptError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    try:
        data = _read_state(ws.track / ("stats_lc.json" if platform == "lc" else "stats.json"))
    except CptError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    if not data:
        console.print("[red]Belum ada stats.json. Jalankan `cpt sync` dulu.[/red]")
        raise typer.Exit(1)
    if not isinstance(data, dict) or not isinstance(data.get("tags", {}), dict):
        console.print("[red]stats.json rusak. Jalankan `cpt sync` lagi.[/red]")
        raise typer.Exit(1)
    if platform == "lc":
        name = data.get("level_name") or "belum ada soal"
        console.print(f"Level LeetCode: [bold]{escape(str(name))}[/bold]   Soal selesai: {data.get('solved_count', 0)} "
                      f"({data.get('verified_count', 0)} terverifikasi)")
        if data.get("weak_tags"):
            console.print("Tag paling jarang dilatih: " + escape(", ".join(map(str, data["weak_tags"]))))
        try:
            table = Table("Tag", "Selesai", "Dari")
            for t, e in data.get("tags", {}).items():
                table.add_row(escape(t), str(e["solved"]), str(e.get("of") or "-"))
        except (KeyError, TypeError, AttributeError):
            console.print("[red]stats_lc.json rusak. Jalankan `cpt sync` lagi.[/red]")
            raise typer.Exit(1)
        console.print(table)
        return
    level = data.get("level")
    level = level if level is not None else "belum ada soal ber-rating"
    console.print(f"Level: [bold]{level}[/bold]   Soal AC: {data.get('solved_count', 0)}")
    if data.get("weak_tags"):
        console.print("Tag terlemah: " + ", ".join(map(str, data["weak_tags"])))
    table = Table("Tag", "Dicoba", "AC", "AC rate", "Rata² percobaan")
    try:
        for t, e in data.get("tags", {}).items():
            rate = f"{e['ac_rate']:.0%}" if e["ac_rate"] is not None else "[dim]data belum cukup[/dim]"
            avg = "-" if e["avg_attempts"] is None else str(e["avg_attempts"])
            table.add_row(escape(t), str(e["attempted"]), str(e["solved"]), rate, avg)
    except (KeyError, TypeError, AttributeError, ValueError):
        console.print("[red]stats.json rusak. Jalankan `cpt sync` lagi.[/red]")
        raise typer.Exit(1)
    console.print(table)


def _read_state(path, jsonl: bool = False):
    """Baca file data turunan; rusak → pesan ramah (bisa dibuat ulang dengan `cpt sync`)."""
    try:
        return read_jsonl(path) if jsonl else read_json(path)
    except (ValueError, OSError) as e:
        raise CptError(f"{path.name} rusak ({e}). Jalankan `cpt sync` lagi.") from e


ai_runner = subprocess_runner  # dapat diganti di test

ICONS = {"warmup": "🍪 Pemanasan", "target": "🎯 Target    ", "stretch": "🔥 Tantangan "}


def _all_picks(ws, ask: str, focus: str, match: str, shown: set[str], today):
    """`--platform all`: kandidat Codeforces + LeetCode digabung, AI yang memilih. Tanpa AI tidak ada pilihan."""
    parts = []  # (platform, katalog, id terselesaikan, tag lemah, level)
    try:
        rows = _read_state(ws.track / "solved.jsonl", jsonl=True) or []
        for plat, cfile, sfile in (("cf", "problems.json", "stats.json"), ("lc", "lc_problems.json", "stats_lc.json")):
            cache, stats = _read_state(ws.track / cfile), _read_state(ws.track / sfile)
            if not cache or not stats:
                continue
            lvl = stats.get("level")
            if lvl is not None and not isinstance(lvl, int):
                raise ValueError("level bukan angka")
            parts.append((plat, [Problem.model_validate(p) for p in cache["problems"]],
                          {r["id"] for r in rows if r.get("platform", "cf") == plat} | shown,
                          [str(t) for t in stats.get("weak_tags", [])], lvl))
    except CptError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    except (KeyError, TypeError, AttributeError, ValueError):
        console.print("[red]Data cache rusak atau skemanya lama. Jalankan `cpt sync` lagi.[/red]")
        raise typer.Exit(1)
    if not parts:
        console.print("[red]Data belum ada. Jalankan `cpt sync` dulu.[/red]")
        raise typer.Exit(1)
    merged = [p for _, cat, _, _, _ in parts for p in cat]
    pred = None
    if focus.strip():
        try:
            known = {t.lower() for p in merged for t in p.tags}
            toks = [f.strip() for f in focus.split(",") if f.strip()]
            check_tags([f for f in toks if not (equivalents(f) & known)], merged)  # alias lintas platform dianggap dikenal
            pred = make_focus_pred(toks, match)
        except UnknownTags as e:
            for bad, near in e.unknown.items():
                hint = f" — maksud kamu: {', '.join(near)}?" if near else ""
                console.print(f"[red]Tag tidak dikenal:[/red] {escape(bad)}{escape(hint)}")
            raise typer.Exit(1)
    pool: list[Problem] = []
    notes: list[str] = []
    for plat, cat, solved, _, lvl in parts:
        if plat == "lc":
            pool += ai_pool_lc(cat, solved, lvl, limit=40, focus_pred=pred)
            notes.append(f"LeetCode level {LC_NAMES.get(lvl, 'belum diketahui')}")
        else:
            pool += ai_pool(cat, solved, lvl, limit=40, focus_pred=pred)
            notes.append(f"Codeforces rating {lvl if lvl is not None else 'belum diketahui'}")
    ai_cfg = ws.config.ai
    console.print(f"[dim]Meminta {escape(ai_cfg.agent)} memilihkan soal dari {len(pool)} kandidat "
                  f"({', '.join(p for p, *_ in parts)})...[/dim]")
    try:
        res = ask_ai(ask, None, sorted({t for *_, w, _ in parts for t in w}), pool, ai_cfg.agent, ai_cfg.model,
                     ai_cfg.timeout, runner=ai_runner, level_note="; ".join(notes))
    except (AIError, OSError) as e:
        console.print(f"[red]AI gagal ({escape(str(e))}). --platform all butuh AI; coba lagi atau pakai --platform cf / lc.[/red]")
        raise typer.Exit(1)
    if res.interpretation:
        console.print(f"Tafsiran AI: {res.interpretation}", markup=False)
    return res.picks, pool



@app.command()
def daily(
    focus: str = typer.Option("", "--focus", help="Tag dipisah koma, ejaan sesuai platform (CF: dp,greedy; LeetCode: \"Dynamic Programming\")"),
    match: str = typer.Option("any", "--match", help="any = salah satu tag, all = semua tag"),
    ask: str = typer.Option("", "--ask", help="Permintaan bebas untuk AI, mis. \"sliding window campur graph\""),
    platform: str = typer.Option("", "--platform", help="cf atau lc (bawaan: [daily] platform di cpt.toml)"),
    more: bool = typer.Option(False, "--more", help="Soal baru: tambahan, tidak mengulang yang sudah tampil hari ini"),
    replace: bool = typer.Option(False, "--replace", help="Seperti --more, tapi file hari ini yang belum disentuh dihapus"),
    yes: bool = typer.Option(False, "--yes", help="Lanjut sync tanpa bertanya bila ada file yang akan dipindah"),
    no_sync: bool = typer.Option(False, "--no-sync", help="Jangan sync dulu sebelum --ask/--more"),
) -> None:
    """Tampilkan soal harian: pemanasan, target, tantangan."""
    if match not in ("any", "all"):
        console.print("[red]--match harus any atau all[/red]")
        raise typer.Exit(1)
    if platform not in ("", "cf", "lc", "all"):
        console.print("[red]--platform harus cf, lc, atau all[/red]")
        raise typer.Exit(1)
    try:
        ws = load_workspace()
    except CptError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    platform = platform or ws.config.daily.platform
    if platform == "all" and not ask.strip():
        console.print("[red]--platform all butuh --ask (AI memilih dari soal semua platform).[/red]")
        raise typer.Exit(1)
    today = date.today()
    more = more or replace
    if (ask.strip() or more) and not no_sync and AUTO_SYNC:
        _pre_sync(ws, yes)  # data terbaru dulu: soal yang baru selesai tidak ikut ditawarkan
    shown = (shown_today(ws.root, today) | load_shown(ws.track, today)) if more else set()
    lc = platform == "lc"
    picks: list = []
    candidates: list[Problem] = []
    if platform == "all":
        picks, candidates = _all_picks(ws, ask.strip(), focus, match, shown, today)
    else:
        rec = recommend_lc if lc else recommend
        pool_fn = ai_pool_lc if lc else ai_pool
        try:
            cache = _read_state(ws.track / ("lc_problems.json" if lc else "problems.json"))
            stats = _read_state(ws.track / ("stats_lc.json" if lc else "stats.json"))
            solved_rows = [r for r in _read_state(ws.track / "solved.jsonl", jsonl=True)
                           if r.get("platform", "cf") == platform]
            if not cache or not stats:
                console.print("[red]Data belum ada. Jalankan `cpt sync` dulu"
                              + (" (isi [accounts] leetcode atau taruh solusi di leetcode/).[/red]" if lc else ".[/red]"))
                raise typer.Exit(1)
            catalog = [Problem.model_validate(p) for p in cache["problems"]]
            solved_ids = {r["id"] for r in solved_rows} | shown  # AC, file lokal, dan (--more) yang sudah tampil hari ini
            weak_tags = [str(t) for t in stats.get("weak_tags", [])]
            level = stats.get("level")
            if level is not None and not isinstance(level, int):
                raise ValueError("level bukan angka")
        except CptError as e:
            console.print(f"[red]{escape(str(e))}[/red]")
            raise typer.Exit(1)
        except (KeyError, TypeError, AttributeError, ValueError):  # termasuk pydantic ValidationError
            console.print("[red]Data cache rusak atau skemanya lama. Jalankan `cpt sync` lagi.[/red]")
            raise typer.Exit(1)
        today = date.today()
        focus_tags: list[str] = []
        if focus.strip():
            try:
                focus_tags = check_tags(focus.split(","), catalog)
            except UnknownTags as e:
                for bad, near in e.unknown.items():
                    hint = f" — maksud kamu: {', '.join(near)}?" if near else ""
                    console.print(f"[red]Tag tidak dikenal:[/red] {escape(bad)}{escape(hint)}")
                raise typer.Exit(1)
        if ask.strip():
            pool = pool_fn(catalog, solved_ids, level, focus_tags=focus_tags, match=match)
            candidates = pool
            ai_cfg = ws.config.ai
            console.print(f"[dim]Meminta {escape(ai_cfg.agent)} memilihkan soal dari {len(pool)} kandidat...[/dim]")
            try:
                res = ask_ai(ask.strip(), level, weak_tags, pool, ai_cfg.agent, ai_cfg.model,
                             ai_cfg.timeout, runner=ai_runner)
                picks = res.picks
                if len(picks) < len(ROLES):  # peran yang tidak diisi AI dilengkapi pilihan otomatis
                    have = {pk.role for pk in picks}
                    extra, _ = rec(catalog, solved_ids | {pk.problem.id for pk in picks}, level, weak_tags,
                                         ws.config.daily, today, focus_tags, match)
                    picks = sorted(picks + [x for x in extra if x.role not in have], key=lambda x: ROLES.index(x.role))
                if res.interpretation:
                    console.print(f"Tafsiran AI: {res.interpretation}", markup=False)
            except (AIError, OSError) as e:
                console.print(f"[yellow]AI tidak dipakai ({escape(str(e))}); memakai pilihan otomatis.[/yellow]")
        if not picks:
            picks, candidates = rec(
                catalog, solved_ids, level, weak_tags, ws.config.daily, today, focus_tags, match)
    try:
        write_json(ws.track / "candidates.json", [c.model_dump() for c in candidates])
    except OSError as e:
        console.print(f"[red]Gagal menulis candidates.json: {escape(str(e))}[/red]")
        raise typer.Exit(1)
    lines = [f"# Soal harian {today.isoformat()}", ""]
    for pk in picks:
        p = pk.problem
        grade = p.difficulty if p.platform == "lc" else p.rating
        shown_id = p.id[3:] if p.platform == "lc" else p.id
        tag = f"[{p.platform.upper()}] " if platform == "all" else ""
        row = clean_text(f"{ICONS[pk.role]}: {tag}{shown_id}  {p.name} ({grade}; {', '.join(p.tags) or '-'}) — {pk.reason}")
        console.print(row, markup=False)
        lines.append(f"- {row}")
        if p.url:  # baris sendiri supaya bisa diklik di terminal
            console.print(f"   {p.url}", markup=False, highlight=False, soft_wrap=True)
            lines.append(f"  {p.url}")
    if picks and replace:  # soal pengganti sudah pasti ada: baru sekarang file lama yang belum disentuh dihapus
        plats = {"cf", "lc"} if platform == "all" else {platform}
        for gone in remove_untouched_today(ws.root, today, plats):
            console.print(f"[dim]diganti: {escape(gone)}[/dim]")
    if picks:
        try:
            remember_shown(ws.track, today, [pk.problem.id for pk in picks])
        except OSError:
            pass  # hanya mencegah pengulangan di --more/--replace; tidak fatal
    if not picks:
        console.print("[yellow]Tidak ada kandidat yang cocok.[/yellow]")
    elif ws.config.daily.create_files:
        try:
            tpl = ws.root / "templates" / "main.cpp"
            made = create_files(ws.root, [pk.problem for pk in picks], today, ws.config.daily.language,
                                tpl.read_text(encoding="utf-8") if tpl.is_file() and ws.config.daily.language == "cpp" else None)
            for m in made:
                console.print(f"[dim]file kerja: {escape(m)}[/dim]")
        except (OSError, UnicodeDecodeError) as e:
            console.print(f"[yellow]File kerja tidak dibuat: {escape(str(e))}[/yellow]")
    try:
        daily_dir = ws.track / "daily"
        daily_dir.mkdir(exist_ok=True)
        note = daily_dir / (f"{today.isoformat()}.md" if platform == "cf" else f"{today.isoformat()}-{platform}.md")
        if more and note.is_file():  # --more/--replace: tambah di bawah, jangan hapus catatan set sebelumnya
            lines[0] = "## Tambahan"
            with note.open("a", encoding="utf-8") as fh:
                fh.write("\n" + "\n".join(lines) + "\n")
        else:
            note.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as e:
        console.print(f"[red]Gagal menulis catatan harian: {escape(str(e))}[/red]")
        raise typer.Exit(1)
