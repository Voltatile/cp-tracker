from typer.testing import CliRunner

from cpt.cli import app
from cpt.config import WorkspaceNotFound, find_root, load_workspace
import pytest

runner = CliRunner()


def test_init_creates_skeleton(tmp_path):
    r = runner.invoke(app, ["init", str(tmp_path)])
    assert r.exit_code == 0
    for n in ["cpt.toml", "AGENTS.md", "CLAUDE.md", ".cptrack", "cf", "tlx"]:
        assert (tmp_path / n).exists()
    ws = load_workspace(tmp_path)
    assert ws.config.daily.count == 3 and ws.config.analysis.recent_window == 30


def test_init_does_not_overwrite(tmp_path):
    (tmp_path / "cpt.toml").write_text('[user]\ncf_handle = "abc"\n')
    (tmp_path / "AGENTS.md").write_text("punyaku")
    runner.invoke(app, ["init", str(tmp_path)])
    assert load_workspace(tmp_path).config.user.cf_handle == "abc"
    assert (tmp_path / "AGENTS.md").read_text() == "punyaku"


def test_find_root_walks_up(tmp_path, monkeypatch):
    monkeypatch.delenv("CPT_HOME", raising=False)
    runner.invoke(app, ["init", str(tmp_path)])
    sub = tmp_path / "cf"
    assert find_root(sub) == tmp_path.resolve()


def test_find_root_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("CPT_HOME", raising=False)
    with pytest.raises(WorkspaceNotFound):
        find_root(tmp_path)


def test_explicit_start_beats_cpt_home(tmp_path, monkeypatch):
    other = tmp_path / "other"
    mine = tmp_path / "mine"
    runner.invoke(app, ["init", str(other)])
    runner.invoke(app, ["init", str(mine)])
    monkeypatch.setenv("CPT_HOME", str(other))
    assert find_root(mine) == mine.resolve()
    assert find_root() == other


def test_config_errors_are_friendly(tmp_path):
    from cpt.config import ConfigError
    runner.invoke(app, ["init", str(tmp_path)])
    (tmp_path / "cpt.toml").write_text("[analysis]\nrecent_window = 0\n")
    with pytest.raises(ConfigError, match="recent_window"):
        load_workspace(tmp_path)
    (tmp_path / "cpt.toml").write_text("[analysis\n")
    with pytest.raises(ConfigError, match="tidak valid"):
        load_workspace(tmp_path)


def test_cli_bad_config_no_traceback(tmp_path, monkeypatch):
    runner.invoke(app, ["init", str(tmp_path)])
    (tmp_path / "cpt.toml").write_text("[analysis]\nrecent_window = 0\n")
    monkeypatch.setenv("CPT_HOME", str(tmp_path))
    r = runner.invoke(app, ["stats"])
    assert r.exit_code == 1 and "recent_window" in r.output and "Traceback" not in r.output


def test_cli_filename_with_brackets_survives(tmp_path, monkeypatch):
    runner.invoke(app, ["init", str(tmp_path)])
    (tmp_path / "cf" / "[old] x.txt").write_text("x")
    from cpt.config import load_workspace as lw
    from cpt.scanner import scan
    assert scan(lw(tmp_path).root).unparsed == ["cf/[old] x.txt"]
    from rich.markup import escape
    from rich.console import Console
    import io
    buf = io.StringIO()
    Console(file=buf).print(f"[yellow]x[/yellow] {escape('cf/[old] x.txt')}")
    assert "[old] x.txt" in buf.getvalue()
