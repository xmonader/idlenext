"""freedesktop.org trash: layout, .trashinfo format, collisions, per-mount trash."""

import os
import stat
import sys
from urllib.parse import unquote

import pytest

from idlenext.core import trash

pytestmark = pytest.mark.skipif(not trash.supported(), reason="freedesktop trash only")


def read_info(path):
    lines = open(path, encoding="utf-8").read().splitlines()
    assert lines[0] == "[Trash Info]"
    return dict(line.split("=", 1) for line in lines[1:])


def test_trash_location_is_isolated_under_the_temporary_home(tmp_path):
    """Guards every test here: the real trash must never be touched."""
    home = os.path.realpath(os.environ["HOME"])
    assert os.path.realpath(trash.home_trash_dir()).startswith(home + os.sep)
    assert "XDG_DATA_HOME" in os.environ
    assert os.path.realpath(os.environ["XDG_DATA_HOME"]).startswith(home + os.sep)


def test_relative_xdg_data_home_is_ignored(monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", "relative/dir")
    assert trash.home_trash_dir() == os.path.join(os.environ["HOME"], ".local", "share", "Trash")


def test_file_goes_to_home_trash_with_info_written(tmp_path):
    f = tmp_path / "my file#1 ü.py"
    f.write_text("data")
    result = trash.trash(str(f))
    assert not f.exists()
    base = trash.home_trash_dir()
    assert result.stored_path == os.path.join(base, "files", "my file#1 ü.py")
    assert open(result.stored_path).read() == "data"
    info = read_info(result.info_path)
    assert result.info_path == os.path.join(base, "info", "my file#1 ü.py.trashinfo")
    assert "%20" in info["Path"] and "%23" in info["Path"] and " " not in info["Path"]
    assert unquote(info["Path"], errors="surrogateescape") == os.path.realpath(f.parent) + "/my file#1 ü.py"
    assert len(info["DeletionDate"]) == 19 and info["DeletionDate"][10] == "T"
    assert stat.S_IMODE(os.stat(base).st_mode) == 0o700


def test_same_name_twice_gets_distinct_entries(tmp_path):
    names = []
    for text in ("one", "two", "three"):
        f = tmp_path / "a.py"
        f.write_text(text)
        names.append(trash.trash(str(f)))
    stored = {r.stored_path for r in names}
    assert len(stored) == 3
    assert sorted(open(p).read() for p in stored) == ["one", "three", "two"]
    for r in names:
        assert os.path.exists(r.info_path)


def test_existing_info_file_is_never_overwritten(tmp_path):
    base = trash.home_trash_dir()
    os.makedirs(os.path.join(base, "info"))
    os.makedirs(os.path.join(base, "files"))
    old = os.path.join(base, "info", "a.py.trashinfo")
    open(old, "w").write("OLD")
    f = tmp_path / "a.py"
    f.write_text("x")
    result = trash.trash(str(f))
    assert open(old).read() == "OLD"
    assert result.info_path != old


def test_orphan_file_in_files_dir_is_not_replaced(tmp_path):
    base = trash.home_trash_dir()
    os.makedirs(os.path.join(base, "files"))
    os.makedirs(os.path.join(base, "info"))
    open(os.path.join(base, "files", "a.py"), "w").write("ORPHAN")
    f = tmp_path / "a.py"
    f.write_text("x")
    result = trash.trash(str(f))
    assert open(os.path.join(base, "files", "a.py")).read() == "ORPHAN"
    assert open(result.stored_path).read() == "x"


def test_folder_moves_with_contents(tmp_path):
    d = tmp_path / "pkg"
    (d / "sub").mkdir(parents=True)
    (d / "sub" / "m.py").write_text("m")
    result = trash.trash(str(d))
    assert not d.exists()
    assert open(os.path.join(result.stored_path, "sub", "m.py")).read() == "m"


def test_symlink_moves_as_link_and_target_survives(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "keep.py").write_text("keep")
    os.symlink(tmp_path / "real", tmp_path / "link")
    result = trash.trash(str(tmp_path / "link"))
    assert os.path.islink(result.stored_path)
    assert (tmp_path / "real" / "keep.py").read_text() == "keep"
    assert not os.path.lexists(tmp_path / "link")


def test_symlinked_parent_is_resolved_in_the_record(tmp_path):
    (tmp_path / "real").mkdir()
    os.symlink(tmp_path / "real", tmp_path / "via")
    (tmp_path / "real" / "a.py").write_text("")
    result = trash.trash(str(tmp_path / "via" / "a.py"))
    info = read_info(result.info_path)
    assert unquote(info["Path"]) == os.path.realpath(tmp_path / "real") + "/a.py"


def test_missing_item_is_refused_without_creating_records(tmp_path):
    with pytest.raises(trash.TrashError, match="no longer exists"):
        trash.trash(str(tmp_path / "gone.py"))


def test_unsupported_platform_refuses_and_deletes_nothing(tmp_path, monkeypatch):
    f = tmp_path / "a.py"
    f.write_text("x")
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(trash.TrashError, match="not supported"):
        trash.trash(str(f))
    assert f.read_text() == "x"


def test_failed_move_removes_the_info_record_and_keeps_the_file(tmp_path, monkeypatch):
    f = tmp_path / "a.py"
    f.write_text("x")
    def boom(a, b):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(os, "rename", boom)
    with pytest.raises(trash.TrashError, match="Permission denied"):
        trash.trash(str(f))
    assert f.read_text() == "x"
    assert os.listdir(os.path.join(trash.home_trash_dir(), "info")) == []


def test_cross_device_refusal_does_not_copy_or_delete(tmp_path, monkeypatch):
    import errno
    f = tmp_path / "a.py"
    f.write_text("x")
    def exdev(a, b):
        raise OSError(errno.EXDEV, "Invalid cross-device link")
    monkeypatch.setattr(os, "rename", exdev)
    with pytest.raises(trash.TrashError, match="different file system"):
        trash.trash(str(f))
    assert f.read_text() == "x"


def other_fs(monkeypatch, topdir):
    """Pretend ``topdir`` is a separate mount: the home trash is on another device."""
    monkeypatch.setattr(trash, "_home_device", lambda t: -1)
    monkeypatch.setattr(trash, "find_topdir", lambda p: str(topdir))


def test_other_mount_uses_per_user_dir_with_relative_path(tmp_path, monkeypatch):
    mount = tmp_path / "mnt"
    (mount / "proj").mkdir(parents=True)
    other_fs(monkeypatch, mount)
    f = mount / "proj" / "a b.py"
    f.write_text("x")
    result = trash.trash(str(f))
    expected = mount / f".Trash-{os.getuid()}"
    assert result.trash_dir == str(expected)
    assert stat.S_IMODE(expected.stat().st_mode) == 0o700
    info = read_info(result.info_path)
    assert info["Path"] == "proj/a%20b.py"
    assert not f.exists() and os.path.exists(result.stored_path)


def test_other_mount_uses_shared_dot_trash_when_sticky(tmp_path, monkeypatch):
    mount = tmp_path / "mnt"
    shared = mount / ".Trash"
    shared.mkdir(parents=True)
    shared.chmod(0o1777)
    other_fs(monkeypatch, mount)
    f = mount / "a.py"
    f.write_text("x")
    result = trash.trash(str(f))
    assert result.trash_dir == str(shared / str(os.getuid()))


def test_other_mount_ignores_non_sticky_or_symlinked_dot_trash(tmp_path, monkeypatch):
    mount = tmp_path / "mnt"
    mount.mkdir()
    (tmp_path / "elsewhere").mkdir()
    os.symlink(tmp_path / "elsewhere", mount / ".Trash")
    other_fs(monkeypatch, mount)
    f = mount / "a.py"
    f.write_text("x")
    result = trash.trash(str(f))
    assert result.trash_dir == str(mount / f".Trash-{os.getuid()}")
    assert os.listdir(tmp_path / "elsewhere") == []


def test_other_mount_unwritable_refuses(tmp_path, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root ignores permissions")
    mount = tmp_path / "mnt"
    mount.mkdir()
    f = mount / "a.py"
    f.write_text("x")
    mount.chmod(0o555)
    other_fs(monkeypatch, mount)
    try:
        with pytest.raises(trash.TrashError, match="Cannot create a trash folder"):
            trash.trash(str(f))
    finally:
        mount.chmod(0o755)
    assert f.read_text() == "x"


def test_find_topdir_stops_at_a_mount_point(tmp_path, monkeypatch):
    (tmp_path / "a" / "b").mkdir(parents=True)
    f = tmp_path / "a" / "b" / "c.py"
    f.write_text("")
    real_ismount = os.path.ismount
    monkeypatch.setattr(os.path, "ismount",
                        lambda p: str(p) == os.path.realpath(tmp_path / "a") or real_ismount(p))
    assert trash.find_topdir(str(f)) == os.path.realpath(tmp_path / "a")


def test_count_items(tmp_path):
    (tmp_path / "d" / "e").mkdir(parents=True)
    (tmp_path / "d" / "a.py").write_text("")
    (tmp_path / "d" / "e" / "b.py").write_text("")
    os.symlink(tmp_path, tmp_path / "d" / "loop")
    assert trash.count_items(str(tmp_path / "d")) == 4
    assert trash.count_items(str(tmp_path / "d"), limit=2) is None
