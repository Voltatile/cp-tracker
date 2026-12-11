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
from .config import CptError, load_workspace
from .scaffold import init_workspace
from .models import Problem
from .ai import AIError, ask_ai, subprocess_runner
from .ai import clean_text
from .recommender import ROLES, UnknownTags, ai_pool, check_tags, recommend
from .store import read_json, read_jsonl, write_json
from .sync import run_sync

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


@app.command()
def sync() -> None:
    """Ambil data Codeforces, pindai folder, perbarui solved.jsonl & attempts.jsonl."""
    try:
        ws = load_workspace()
        with httpx.Client(headers={"User-Agent": "cpt"}) as client:
            adapter = CodeforcesAdapter(client, ws.track, ws.config.analysis.cache_days)
            rep = run_sync(ws, adapter)
    except (CptError, CodeforcesError, OSError) as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]{rep.verified}[/green] soal AC terverifikasi, "
                  f"[yellow]{rep.local_only}[/yellow] file lokal tanpa AC, {rep.attempts} submission dari {rep.accounts} akun.")
    for u in rep.unparsed:
        console.print(f"[yellow]nama file tidak terbaca:[/yellow] {escape(u)}")


@app.command()
def stats() -> None:
    """Tampilkan level, statistik per tag, dan tag terlemah (dari hasil `cpt sync`)."""
    try:
        ws = load_workspace()
    except CptError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    try:
        data = _read_state(ws.track / "stats.json")
    except CptError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    if not data:
        console.print("[red]Belum ada stats.json. Jalankan `cpt sync` dulu.[/red]")
        raise typer.Exit(1)
    if not isinstance(data, dict) or not isinstance(data.get("tags", {}), dict):
        console.print("[red]stats.json rusak. Jalankan `cpt sync` lagi.[/red]")
        raise typer.Exit(1)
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


@app.command()
def daily(
    focus: str = typer.Option("", "--focus", help="Tag Codeforces dipisah koma, mis. dp,greedy"),
    match: str = typer.Option("any", "--match", help="any = salah satu tag, all = semua tag"),
    ask: str = typer.Option("", "--ask", help="Permintaan bebas untuk AI, mis. \"sliding window campur graph\""),
) -> None:
    """Tampilkan soal harian: pemanasan, target, tantangan."""
    if match not in ("any", "all"):
        console.print("[red]--match harus any atau all[/red]")
        raise typer.Exit(1)
    try:
        ws = load_workspace()
    except CptError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    try:
        cache = _read_state(ws.track / "problems.json")
        stats = _read_state(ws.track / "stats.json")
        solved_rows = _read_state(ws.track / "solved.jsonl", jsonl=True)
        if not cache or not stats:
            console.print("[red]Data belum ada. Jalankan `cpt sync` dulu.[/red]")
            raise typer.Exit(1)
        catalog = [Problem.model_validate(p) for p in cache["problems"]]
        solved_ids = {r["id"] for r in solved_rows}  # AC atau sudah ada file lokal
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
    picks: list = []
    candidates: list[Problem] = []
    if ask.strip():
        pool = ai_pool(catalog, solved_ids, level, focus_tags=focus_tags, match=match)
        candidates = pool
        ai_cfg = ws.config.ai
        console.print(f"[dim]Meminta {escape(ai_cfg.agent)} memilihkan soal dari {len(pool)} kandidat...[/dim]")
        try:
            res = ask_ai(ask.strip(), level, weak_tags, pool, ai_cfg.agent, ai_cfg.model,
                         ai_cfg.timeout, runner=ai_runner)
            picks = res.picks
            if len(picks) < len(ROLES):  # peran yang tidak diisi AI dilengkapi pilihan otomatis
                have = {pk.role for pk in picks}
                extra, _ = recommend(catalog, solved_ids | {pk.problem.id for pk in picks}, level, weak_tags,
                                     ws.config.daily, today, focus_tags, match)
                picks = sorted(picks + [x for x in extra if x.role not in have], key=lambda x: ROLES.index(x.role))
            if res.interpretation:
                console.print(f"Tafsiran AI: {res.interpretation}", markup=False)
        except (AIError, OSError) as e:
            console.print(f"[yellow]AI tidak dipakai ({escape(str(e))}); memakai pilihan otomatis.[/yellow]")
    if not picks:
        picks, candidates = recommend(
            catalog, solved_ids, level, weak_tags, ws.config.daily, today, focus_tags, match)
    try:
        write_json(ws.track / "candidates.json", [c.model_dump() for c in candidates])
    except OSError as e:
        console.print(f"[red]Gagal menulis candidates.json: {escape(str(e))}[/red]")
        raise typer.Exit(1)
    lines = [f"# Soal harian {today.isoformat()}", ""]
    for pk in picks:
        p = pk.problem
        row = clean_text(f"{ICONS[pk.role]}: {p.id}  {p.name} ({p.rating}; {', '.join(p.tags) or '-'}) — {pk.reason}")
        console.print(row, markup=False)
        lines.append(f"- {row}")
        if p.url:  # baris sendiri supaya bisa diklik di terminal
            console.print(f"   {p.url}", markup=False, highlight=False, soft_wrap=True)
            lines.append(f"  {p.url}")
    if not picks:
        console.print("[yellow]Tidak ada kandidat yang cocok.[/yellow]")
    try:
        daily_dir = ws.track / "daily"
        daily_dir.mkdir(exist_ok=True)
        (daily_dir / f"{today.isoformat()}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as e:
        console.print(f"[red]Gagal menulis catatan harian: {escape(str(e))}[/red]")
        raise typer.Exit(1)
