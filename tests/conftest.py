import pytest


@pytest.fixture(autouse=True)
def _isolate_cpt_home(monkeypatch):
    """CPT_HOME milik user tidak boleh bocor ke test."""
    monkeypatch.delenv("CPT_HOME", raising=False)
