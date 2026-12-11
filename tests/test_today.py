"""File harian di today/: pembuatan, status, pemindahan, pembersihan (semua di tmp)."""
from datetime import date, timedelta

import pytest

from cpt import today as T
from cpt.models import Problem

D0 = date(2026, 12, 11)
CF = Problem(id="510A", contest_id=510, index="A", name="Fox", rating=800, tags=["implementation"])
LC = Problem(platform="lc", id="lc:1", name="Two Sum", slug="two-sum", difficulty="Easy", tags=["Array"])


def stage(root, p, day=D0):
    return root / T.DIR / T.final_rel(p, "cpp")


def test_create_files_content_and_no_overwrite(tmp_path):
    out = T.create_files(tmp_path, [CF, LC], D0)
    assert out == ["today/cf/510A.cpp", "today/leetcode/1.two_sum.cpp"]
    txt = (tmp_path / out[0]).read_text(encoding="utf-8")
    assert "https://codeforces.com/problemset/problem/510/A" in txt and "// status: belum" in txt
    assert "int main" in txt and "class Solution" in (tmp_path / out[1]).read_text(encoding="utf-8")
    (tmp_path / out[0]).write_text(txt + "// kodeku\n", encoding="utf-8")
    T.create_files(tmp_path, [CF], D0)
    assert "// kodeku" in (tmp_path / out[0]).read_text(encoding="utf-8")  # tidak ditimpa


def test_skip_when_final_exists_and_refresh_date_when_reused(tmp_path):
    (tmp_path / "cf").mkdir()
    (tmp_path / "cf" / "510A.cpp").write_text("x")
    assert T.create_files(tmp_path, [CF], D0) == []
    other = tmp_path / "x"
    other.mkdir()
    T.create_files(other, [LC], D0 - timedelta(days=1))
    T.create_files(other, [LC], D0)  # dipilih lagi hari ini -> tanggal diperbarui
    assert T.parse(stage(other, LC).read_text(encoding="utf-8"))["date"] == D0.isoformat()


def test_verified_moves_and_updates_status(tmp_path):
    T.create_files(tmp_path, [CF], D0)
    rep = T.process(tmp_path, {"510A"}, D0)
    assert rep.moved == ["today/cf/510A.cpp -> cf/510A.cpp"]
    txt = (tmp_path / "cf" / "510A.cpp").read_text(encoding="utf-8")
    assert f"// status: AC {D0.isoformat()}" in txt and "// cpt:begin" in txt
    assert not list((tmp_path / "today").rglob("*"))  # subfolder kosong dibersihkan; today/ sendiri tetap ada


def test_manual_done_moves_and_marks_manual(tmp_path):
    T.create_files(tmp_path, [LC], D0)
    f = stage(tmp_path, LC)
    f.write_text(f.read_text(encoding="utf-8").replace("status: belum", "status: Done"), encoding="utf-8")
    rep = T.process(tmp_path, set(), D0)
    assert rep.moved and (tmp_path / "leetcode" / "1.two_sum.cpp").is_file()
    assert "status: done (manual)" in (tmp_path / "leetcode" / "1.two_sum.cpp").read_text(encoding="utf-8")


def test_move_does_not_overwrite_existing_destination(tmp_path):
    (tmp_path / "cf").mkdir()
    (tmp_path / "cf" / "510A.cpp").write_text("lama")
    T.create_files(tmp_path / "w", [CF], D0)
    import shutil
    shutil.copytree(tmp_path / "w" / "today", tmp_path / "today")
    f = tmp_path / "today" / "cf" / "510A.cpp"
    f.write_text(f.read_text(encoding="utf-8") + "// versiku\n", encoding="utf-8")  # sudah diubah user -> tidak boleh hilang
    T.process(tmp_path, {"510A"}, D0)
    assert (tmp_path / "cf" / "510A.cpp").read_text() == "lama"
    assert "versiku" in (tmp_path / "cf" / "510A_2.cpp").read_text(encoding="utf-8")


def test_pristine_template_not_copied_when_final_exists(tmp_path):
    (tmp_path / "cf").mkdir()
    (tmp_path / "cf" / "510A.cpp").write_text("solusiku")
    T.create_files(tmp_path / "w", [CF], D0)
    import shutil
    shutil.copytree(tmp_path / "w" / "today", tmp_path / "today")
    rep = T.process(tmp_path, {"510A"}, D0)
    assert rep.removed and not rep.moved and not (tmp_path / "cf" / "510A_2.cpp").exists()
    assert (tmp_path / "cf" / "510A.cpp").read_text() == "solusiku"


def test_unfinished_same_day_is_kept(tmp_path):
    T.create_files(tmp_path, [CF], D0)
    rep = T.process(tmp_path, set(), D0)
    assert not rep and stage(tmp_path, CF).is_file()


def test_stale_untouched_template_is_deleted(tmp_path):
    T.create_files(tmp_path, [CF], D0 - timedelta(days=1))
    rep = T.process(tmp_path, set(), D0)
    assert rep.removed == ["today/cf/510A.cpp"] and not stage(tmp_path, CF).exists()


def test_stale_modified_is_archived_never_deleted(tmp_path):
    day = D0 - timedelta(days=2)
    T.create_files(tmp_path, [CF], day)
    f = stage(tmp_path, CF)
    f.write_text(f.read_text(encoding="utf-8") + "// setengah jadi\n", encoding="utf-8")
    rep = T.process(tmp_path, set(), D0)
    dest = tmp_path / "scratch" / "belum-selesai" / day.isoformat() / "cf" / "510A.cpp"
    assert rep.archived and dest.is_file() and "setengah jadi" in dest.read_text(encoding="utf-8")


def test_crlf_and_user_code_preserved_on_status_update(tmp_path):
    T.create_files(tmp_path, [CF], D0)
    f = stage(tmp_path, CF)
    raw = f.read_bytes().replace(b"\n", b"\r\n") + b"// kode\r\n"
    f.write_bytes(raw)
    T.process(tmp_path, {"510A"}, D0)
    out = (tmp_path / "cf" / "510A.cpp").read_bytes()
    assert out.endswith(b"// kode\r\n") and b"\n" not in out.replace(b"\r\n", b"")  # CRLF utuh


def test_foreign_and_broken_files_untouched(tmp_path):
    d = tmp_path / "today"
    d.mkdir()
    (d / "milikku.cpp").write_text("int main(){}", encoding="utf-8")
    (d / "rusak.cpp").write_text("// cpt:begin\n// cpt: {tidak json}\n// cpt:end\n", encoding="utf-8")
    (d / "biner.cpp").write_bytes(b"\xff\xfe\x00")
    rep = T.process(tmp_path, {"510A"}, D0 + timedelta(days=9))
    assert not rep.moved and not rep.removed and not rep.archived
    assert (d / "milikku.cpp").is_file() and (d / "rusak.cpp").is_file()
    assert any("biner" in w for w in rep.warnings)


def test_final_path_outside_root_is_refused(tmp_path):
    T.create_files(tmp_path / "r", [CF], D0)
    f = stage(tmp_path / "r", CF)
    f.write_text(f.read_text(encoding="utf-8").replace('"cf/510A.cpp"', '"../../keluar.cpp"'), encoding="utf-8")
    rep = T.process(tmp_path / "r", {"510A"}, D0)
    assert any("tujuan tidak valid" in w for w in rep.warnings) and not (tmp_path / "keluar.cpp").exists()


@pytest.mark.parametrize("lang,mark", [("py", "#"), ("cpp", "//")])
def test_language_comment_prefix(tmp_path, lang, mark):
    out = T.create_files(tmp_path, [CF], D0, lang)
    first = (tmp_path / out[0]).read_text(encoding="utf-8").splitlines()[0]
    assert out[0].endswith("." + lang) and first == f"{mark} cpt:begin"


def test_dry_run_changes_nothing_but_reports(tmp_path):
    y = D0 - timedelta(days=1)
    T.create_files(tmp_path, [CF, LC], y)
    f = stage(tmp_path, LC)
    f.write_text(f.read_text(encoding="utf-8") + "// kodeku\n", encoding="utf-8")
    before = {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    rep = T.process(tmp_path, set(), D0, dry_run=True)
    assert rep.removed == ["today/cf/510A.cpp"] and len(rep.archived) == 1 and "leetcode/1.two_sum.cpp" in rep.archived[0]
    after = {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert before == after
    assert {p for p in tmp_path.rglob("*") if p.is_dir()}  # folder pun tidak dibersihkan


def test_shown_today_and_remove_untouched(tmp_path):
    T.create_files(tmp_path, [CF], D0 - timedelta(days=1))
    T.create_files(tmp_path, [LC], D0)
    assert T.shown_today(tmp_path, D0) == {"lc:1"}
    assert T.remove_untouched_today(tmp_path, D0) == ["today/leetcode/1.two_sum.cpp"]
    assert stage(tmp_path, CF).is_file()  # file kemarin tidak disentuh
    T.create_files(tmp_path, [LC], D0)
    f = stage(tmp_path, LC)
    f.write_text(f.read_text(encoding="utf-8") + "// kodeku\n", encoding="utf-8")
    assert T.remove_untouched_today(tmp_path, D0) == [] and f.is_file()  # yang diubah tak dihapus
