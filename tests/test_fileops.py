"""Creating and renaming files safely: names, exclusivity, no replacement."""

import os

import pytest

from idlenext.core import fileops
from idlenext.core.fileops import FileOpError, validate_name


@pytest.mark.parametrize("name", ["", "   ", ".", "..", "a/b", "a\0b", "x" * 256])
def test_invalid_names_are_errors(tmp_path, name):
    assert validate_name(name, str(tmp_path)).error


def test_existing_name_is_error_even_for_dangling_symlink(tmp_path):
    (tmp_path / "a.py").write_text("")
    os.symlink(tmp_path / "missing", tmp_path / "dangling")
    assert "already exists" in validate_name("a.py", str(tmp_path)).error
    assert "already exists" in validate_name("dangling", str(tmp_path)).error


@pytest.mark.parametrize("name", ["a.", "a ", "a. "])
def test_trailing_space_or_dot_warns(tmp_path, name):
    check = validate_name(name, str(tmp_path))
    assert check.error is None and check.warning


def test_plain_name_is_clean_and_unicode_ok(tmp_path):
    assert validate_name("héllo.py", str(tmp_path)) == fileops.NameCheck()


def test_renaming_to_own_name_is_not_a_clash(tmp_path):
    p = tmp_path / "a.py"
    p.write_text("")
    assert validate_name("a.py", str(tmp_path), current=str(p)).error is None


def test_create_file_is_exclusive_and_keeps_existing_content(tmp_path):
    (tmp_path / "a.py").write_text("keep")
    with pytest.raises(FileOpError, match="already exists"):
        fileops.create_file(str(tmp_path), "a.py")
    assert (tmp_path / "a.py").read_text() == "keep"
    path = fileops.create_file(str(tmp_path), "b.py")
    assert os.path.getsize(path) == 0


def test_create_file_does_not_follow_a_dangling_symlink(tmp_path):
    os.symlink(tmp_path / "victim", tmp_path / "link.py")
    with pytest.raises(FileOpError):
        fileops.create_file(str(tmp_path), "link.py")
    assert not (tmp_path / "victim").exists()


def test_create_folder_refuses_existing(tmp_path):
    fileops.create_folder(str(tmp_path), "d")
    with pytest.raises(FileOpError, match="already exists"):
        fileops.create_folder(str(tmp_path), "d")


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_create_in_readonly_folder_gives_clear_message(tmp_path):
    d = tmp_path / "ro"
    d.mkdir()
    d.chmod(0o555)
    try:
        with pytest.raises(FileOpError, match="Permission denied"):
            fileops.create_file(str(d), "a.py")
    finally:
        d.chmod(0o755)


def test_rename_file_moves_content(tmp_path):
    (tmp_path / "a.py").write_text("x")
    new = fileops.rename_path(str(tmp_path / "a.py"), "b.py")
    assert new == str(tmp_path / "b.py")
    assert (tmp_path / "b.py").read_text() == "x" and not (tmp_path / "a.py").exists()


def test_rename_refuses_existing_file_and_keeps_both(tmp_path):
    (tmp_path / "a.py").write_text("A")
    (tmp_path / "b.py").write_text("B")
    with pytest.raises(FileOpError, match="already exists"):
        fileops.rename_path(str(tmp_path / "a.py"), "b.py")
    assert (tmp_path / "a.py").read_text() == "A"
    assert (tmp_path / "b.py").read_text() == "B"


def test_rename_folder_onto_empty_folder_is_refused(tmp_path):
    """os.rename would silently replace an empty directory on POSIX."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "f.py").write_text("")
    (tmp_path / "dst").mkdir()
    with pytest.raises(FileOpError, match="already exists"):
        fileops.rename_path(str(tmp_path / "src"), "dst")
    assert (tmp_path / "src" / "f.py").exists()


def test_rename_refuses_when_target_appears_after_the_check(tmp_path, monkeypatch):
    """The atomic path must catch a file created between check and rename."""
    if fileops._renameat2 is None:
        pytest.skip("no renameat2 on this platform")
    (tmp_path / "a.py").write_text("A")
    (tmp_path / "b.py").write_text("B")
    real = os.path.lexists
    monkeypatch.setattr(os.path, "lexists",
                        lambda p: False if str(p).endswith("b.py") else real(p))
    with pytest.raises(FileOpError, match="already exists"):
        fileops.rename_path(str(tmp_path / "a.py"), "b.py")
    assert (tmp_path / "b.py").read_text() == "B"


def test_case_only_rename_on_case_insensitive_fs(tmp_path, monkeypatch):
    """Simulate a case-insensitive file system: the new spelling 'exists'."""
    (tmp_path / "readme.md").write_text("x")
    real_lexists, real_lstat, real_rename = os.path.lexists, os.lstat, os.rename
    fold = lambda p: str(p).replace("README.md", "readme.md")  # noqa: E731
    monkeypatch.setattr(os.path, "lexists", lambda p: real_lexists(fold(p)))
    monkeypatch.setattr(os, "lstat", lambda p, **k: real_lstat(fold(p), **k))
    renames = []
    monkeypatch.setattr(os, "rename", lambda a, b: renames.append((a, b)) or real_rename(a, fold(b)))
    new = fileops.rename_path(str(tmp_path / "readme.md"), "README.md")
    assert new == str(tmp_path / "README.md")
    assert renames == [(str(tmp_path / "readme.md"), str(tmp_path / "README.md"))]


def test_rename_missing_source(tmp_path):
    with pytest.raises(FileOpError, match="no longer exists"):
        fileops.rename_path(str(tmp_path / "gone.py"), "x.py")


def test_rename_symlink_renames_the_link_not_the_target(tmp_path):
    (tmp_path / "real.py").write_text("x")
    os.symlink("real.py", tmp_path / "link.py")
    fileops.rename_path(str(tmp_path / "link.py"), "link2.py")
    assert (tmp_path / "real.py").exists()
    assert os.path.islink(tmp_path / "link2.py")
