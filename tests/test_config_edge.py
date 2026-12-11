"""Validasi config -> ConfigError ramah, find_root, cf_handles."""
import pytest

from cpt.config import (AccountsCfg, Config, ConfigError, CONFIG_NAME, WorkspaceNotFound, cf_handles, find_root,
                        load_config, load_workspace)


def write(root, text):
    (root / CONFIG_NAME).write_text(text, encoding="utf-8")
    return root


def test_empty_toml_gives_defaults(tmp_path):
    cfg = load_config(write(tmp_path, ""))
    assert cfg.daily.candidate_pool == 15 and cfg.analysis.cache_days == 7 and cfg.accounts.cf == []
    assert cfg.ai.agent == "claude" and cfg.ai.timeout == 180


def test_comments_only_toml(tmp_path):
    assert load_config(write(tmp_path, "# hanya komentar\n")).user.cf_handle == ""


@pytest.mark.parametrize("section,key,bad", [
    ("analysis", "recent_window", 0), ("analysis", "recent_window", -1),
    ("analysis", "min_attempts", 0), ("analysis", "min_attempts", -5),
    ("analysis", "cache_days", -1),
    ("daily", "candidate_pool", 2), ("daily", "candidate_pool", 0), ("daily", "candidate_pool", -3),
    ("ai", "timeout", 9), ("ai", "timeout", 0), ("ai", "timeout", -1),
])
def test_ge_violations_are_friendly_config_error(tmp_path, section, key, bad):
    with pytest.raises(ConfigError) as e:
        load_config(write(tmp_path, f"[{section}]\n{key} = {bad}\n"))
    assert f"{section}.{key}" in str(e.value) and "cpt.toml" in str(e.value)


@pytest.mark.parametrize("section,key,ok", [
    ("analysis", "recent_window", 1), ("analysis", "min_attempts", 1), ("analysis", "cache_days", 0),
    ("daily", "candidate_pool", 3), ("ai", "timeout", 10),
])
def test_ge_boundaries_accepted(tmp_path, section, key, ok):
    cfg = load_config(write(tmp_path, f"[{section}]\n{key} = {ok}\n"))
    assert getattr(getattr(cfg, section), key) == ok


@pytest.mark.parametrize("text", [
    '[analysis]\nrecent_window = "tiga"\n',
    '[analysis]\nrecent_window = 1.5\n',
    '[daily]\ncandidate_pool = true\n',
    '[daily]\nwarmup_delta = "x"\n',
    '[user]\ncf_handle = 5\n',
    '[user]\ncf_handle = ["a"]\n',
    '[user]\nlanguages = "cpp"\n',
    '[accounts]\ncf = "satu"\n',
    '[accounts]\ncf = [1, 2]\n',
    '[accounts]\ncf = [["a"]]\n',
    '[ai]\nagent = 3\n',
    'user = 3\n',
    'daily = []\n',
])
def test_wrong_types_are_config_error_not_traceback(tmp_path, text):
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, text))


@pytest.mark.parametrize("text", ["[user\n", "x = \n", "[a]\n[a]\n", "cf_handle = 'a\n", "= 1\n"])
def test_invalid_toml_syntax_is_config_error(tmp_path, text):
    with pytest.raises(ConfigError, match="tidak valid"):
        load_config(write(tmp_path, text))


def test_invalid_utf8_toml_is_config_error(tmp_path):
    (tmp_path / CONFIG_NAME).write_bytes(b'[user]\ncf_handle = "\xff\xfe"\n')
    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_unknown_keys_and_sections_are_ignored(tmp_path):
    cfg = load_config(write(tmp_path, '[zzz]\nq = 1\n[user]\nfoo = "bar"\ncf_handle = "x"\n'))
    assert cfg.user.cf_handle == "x"


def test_utf8_bom_toml_is_config_error_or_ok(tmp_path):
    (tmp_path / CONFIG_NAME).write_bytes(b'\xef\xbb\xbf[user]\ncf_handle = "x"\n')
    try:
        load_config(tmp_path)
    except ConfigError:
        pass


def test_multiple_errors_all_listed(tmp_path):
    with pytest.raises(ConfigError) as e:
        load_config(write(tmp_path, "[analysis]\nrecent_window = 0\nmin_attempts = 0\n"))
    assert "recent_window" in str(e.value) and "min_attempts" in str(e.value)


def test_daily_count_and_deltas_accept_any_int(tmp_path):
    cfg = load_config(write(tmp_path, "[daily]\ncount = 0\nwarmup_delta = -5000\nstretch_delta = 99999\n"))
    assert cfg.daily.count == 0 and cfg.daily.warmup_delta == -5000


# --- find_root / CPT_HOME ---

def test_explicit_start_beats_cpt_home(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        write(d, "")
    monkeypatch.setenv("CPT_HOME", str(a))
    assert find_root(b) == b.resolve() or find_root(b) == b
    assert find_root() == a


def test_explicit_start_ignores_broken_cpt_home(tmp_path, monkeypatch):
    write(tmp_path, "")
    monkeypatch.setenv("CPT_HOME", str(tmp_path / "tidak-ada"))
    assert find_root(tmp_path).samefile(tmp_path)


def test_cpt_home_without_config_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("CPT_HOME", str(tmp_path))
    with pytest.raises(WorkspaceNotFound, match="CPT_HOME"):
        find_root()


def test_cpt_home_empty_string_falls_back_to_cwd(tmp_path, monkeypatch):
    write(tmp_path, "")
    monkeypatch.setenv("CPT_HOME", "")
    monkeypatch.chdir(tmp_path)
    assert find_root().samefile(tmp_path)


def test_find_root_walks_up_from_nested(tmp_path):
    write(tmp_path, "")
    deep = tmp_path / "x" / "y" / "z"
    deep.mkdir(parents=True)
    assert find_root(deep).samefile(tmp_path)


def test_find_root_config_is_directory_not_file(tmp_path):
    (tmp_path / CONFIG_NAME).mkdir()
    with pytest.raises(WorkspaceNotFound):
        find_root(tmp_path)


def test_load_workspace_with_explicit_start_and_invalid_config(tmp_path):
    write(tmp_path, "[daily]\ncandidate_pool = 1\n")
    with pytest.raises(ConfigError):
        load_workspace(tmp_path)


# --- cf_handles ---

def test_cf_handles_case_insensitive_dedupe_keeps_first_spelling():
    cfg = Config(accounts=AccountsCfg(cf=["Tourist", "tourist", "TOURIST", "other"]))
    assert cf_handles(cfg) == ["Tourist", "other"]


def test_cf_handles_legacy_only_and_blank_entries():
    cfg = Config(accounts=AccountsCfg(cf=["", "  ", "\t"]))
    cfg.user.cf_handle = "  legacy "
    assert cf_handles(cfg) == ["legacy"]


def test_cf_handles_order_accounts_first_then_legacy():
    cfg = Config(accounts=AccountsCfg(cf=["b", "a"]))
    cfg.user.cf_handle = "c"
    assert cf_handles(cfg) == ["b", "a", "c"]


def test_cf_handles_unicode_case_fold():
    cfg = Config(accounts=AccountsCfg(cf=["Ünal", "ünal"]))
    assert cf_handles(cfg) == ["Ünal"]
