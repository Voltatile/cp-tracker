import pytest


@pytest.fixture(autouse=True)
def _isolate_cpt_home(monkeypatch):
    """CPT_HOME milik user tidak boleh bocor ke test."""
    monkeypatch.delenv("CPT_HOME", raising=False)


@pytest.fixture(autouse=True)
def _no_autosync(monkeypatch):
    """Test lama tidak boleh menyentuh jaringan lewat sync otomatis; test yang butuh mengaktifkannya sendiri."""
    from cpt import cli
    monkeypatch.setattr(cli, "AUTO_SYNC", False)
