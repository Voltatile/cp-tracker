"""Scanner LeetCode: leetcode/<no>[.slug].<ext> -> lc:<no>."""
from cpt.scanner import parse_lc_name, scan


def test_parse_names():
    assert parse_lc_name("1.two_sum.cpp") == ("lc:1", False)
    assert parse_lc_name("21.cpp") == ("lc:21", False)
    assert parse_lc_name("15.3sum.cpp") == ("lc:15", False)
    assert parse_lc_name("033.x.py") == ("lc:33", False)
    assert parse_lc_name("3.longest_substring_2.cpp") == ("lc:3", True)
    assert parse_lc_name("two_sum.cpp") is None
    assert parse_lc_name("1.two_sum.exe") is None


def test_scan_leetcode_folder(tmp_path):
    d = tmp_path / "leetcode"
    d.mkdir()
    for n in ["1.two_sum.cpp", "21.cpp", "README.md", ".gitignore", "aneh.cpp"]:
        (d / n).write_text("x")
    (d / ".git").mkdir()
    r = scan(tmp_path)
    assert sorted(f.id for f in r.files if f.platform == "lc") == ["lc:1", "lc:21"]
    assert r.unparsed == ["leetcode/aneh.cpp"]  # README/.git/.gitignore diabaikan


def test_cf_primary_unaffected_by_lc_files(tmp_path):
    (tmp_path / "cf").mkdir()
    (tmp_path / "cf" / "1A.cpp").write_text("x")
    (tmp_path / "leetcode").mkdir()
    (tmp_path / "leetcode" / "1.two_sum.cpp").write_text("x")
    assert sorted(scan(tmp_path).primary_by_id()) == ["1A", "lc:1"]
