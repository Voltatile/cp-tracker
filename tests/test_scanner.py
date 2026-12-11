import pytest

from cpt.scanner import parse_cf_name, scan


@pytest.mark.parametrize("name,expected", [
    ("1A.cpp", ("1A", False)),
    ("14A.cpp", ("14A", False)),
    ("1951B1.py", ("1951B1", False)),
    ("1017B_2.cpp", ("1017B", True)),
])
def test_parse_valid(name, expected):
    assert parse_cf_name(name) == expected


@pytest.mark.parametrize("name", ["1154.cpp", "test.cpp", "A.cpp", "1A.exe", "1a.cpp"])
def test_parse_invalid(name):
    assert parse_cf_name(name) is None


def test_scan(tmp_path):
    cf = tmp_path / "cf"
    cf.mkdir()
    for n in ["1017B.cpp", "1017B_2.cpp", "2218A.cpp", "1154.cpp", ".hidden"]:
        (cf / n).write_text("x")
    r = scan(tmp_path)
    assert sorted(f.id for f in r.files) == ["1017B", "1017B", "2218A"]
    assert r.unparsed == ["cf/1154.cpp"]
    assert r.primary_by_id()["1017B"].path == "cf/1017B.cpp"


def test_scan_real_data_if_present():
    """Opt-in: set CPT_REAL_DATA=<folder data> untuk menjalankan."""
    import os
    from pathlib import Path
    env = os.environ.get("CPT_REAL_DATA")
    root = Path(env) if env else None
    if root is None or not (root / "cf").is_dir():
        pytest.skip("set CPT_REAL_DATA untuk memakai data asli")
    r = scan(root)
    assert len(r.files) > 0
