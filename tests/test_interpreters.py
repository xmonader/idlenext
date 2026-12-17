"""Tests for interpreter resolution, environment setup and validation."""

import os
import stat
import subprocess
import sys

import pytest

from idlenext.core import interpreters as ip
from tests.helpers_env import MARKER_MODULE, make_venv


@pytest.fixture(scope="module")
def venv_project(tmp_path_factory):
    """A project folder with a real .venv holding a marker module."""
    root = tmp_path_factory.mktemp("proj")
    python = make_venv(root / ".venv", marker="project-venv")
    return root, python


def write_script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_pyvenv_version_is_read_from_the_file(venv_project):
    root, _ = venv_project
    v = ip.read_pyvenv_version(str(root / ".venv"))
    assert v[:2] == sys.version_info[:2]


def test_pyvenv_version_handles_virtualenv_style_and_garbage(tmp_path):
    (tmp_path / "pyvenv.cfg").write_text("version_info = 3.9.1.final.0\n")
    assert ip.read_pyvenv_version(str(tmp_path)) == (3, 9, 1)
    (tmp_path / "pyvenv.cfg").write_text("version = banana\n")
    assert ip.read_pyvenv_version(str(tmp_path)) is None
    (tmp_path / "pyvenv.cfg").write_bytes(b"\xff\xfe\x00junk")
    assert ip.read_pyvenv_version(str(tmp_path)) is None


def test_auto_picks_project_venv_and_keeps_symlink(venv_project):
    root, python = venv_project
    got = ip.resolve(ip.AUTO, str(root))
    assert got.path == str(python)          # not resolved to the base interpreter
    assert got.env_root == str(root / ".venv")
    assert got.version[:2] == sys.version_info[:2]


def test_auto_without_venv_uses_current(tmp_path):
    got = ip.resolve(ip.AUTO, str(tmp_path))
    assert got.path == sys.executable
    assert got.env_root == ip.env_root_of(sys.executable)


def test_auto_ignores_dir_without_pyvenv_cfg(tmp_path):
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    write_script(tmp_path / ".venv" / "bin" / "python", "#!/bin/sh\nexit 0\n")
    assert ip.resolve(ip.AUTO, str(tmp_path)).path == sys.executable


def test_auto_with_broken_venv_raises_instead_of_falling_back(tmp_path):
    (tmp_path / "venv").mkdir()
    (tmp_path / "venv" / "pyvenv.cfg").write_text("version = 3.11.2\n")
    with pytest.raises(ip.InterpreterMissing) as e:
        ip.resolve(ip.AUTO, str(tmp_path))
    assert str(tmp_path / "venv") in str(e.value)


def test_explicit_missing_interpreter_raises(tmp_path):
    gone = tmp_path / "gone" / "bin" / "python"
    with pytest.raises(ip.InterpreterMissing) as e:
        ip.resolve(str(gone), None)
    assert str(gone) in str(e.value)


def test_explicit_interpreter_resolves_without_running_it(tmp_path):
    marker = tmp_path / "ran"
    fake = write_script(tmp_path / "bin" / "python3.9", f"#!/bin/sh\ntouch {marker}\n")
    got = ip.resolve(str(fake), None)
    assert got.path == str(fake) and got.version[:2] == (3, 9)
    assert not marker.exists()


def test_child_env_activates_venv_and_drops_ide_settings(venv_project, monkeypatch):
    root, python = venv_project
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere/idlenext-own")
    monkeypatch.setenv("PYTHONHOME", "/nonsense")
    monkeypatch.setenv("__PYVENV_LAUNCHER__", "/x")
    monkeypatch.setenv("PATH", "/somewhere/idlenext-own/bin" + os.pathsep + "/usr/bin")
    env = ip.child_env(ip.resolve(ip.AUTO, str(root)))
    assert env["VIRTUAL_ENV"] == str(root / ".venv")
    assert env["PATH"].split(os.pathsep)[0] == str(python.parent)
    assert "/somewhere/idlenext-own/bin" not in env["PATH"].split(os.pathsep)
    assert "PYTHONHOME" not in env and "__PYVENV_LAUNCHER__" not in env


def test_child_env_for_plain_interpreter_has_no_virtual_env(tmp_path, monkeypatch):
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere/idlenext-own")
    fake = write_script(tmp_path / "usr" / "bin" / "python3.11", "#!/bin/sh\n")
    env = ip.child_env(ip.resolve(str(fake), None))
    assert "VIRTUAL_ENV" not in env


def run_marker(interp):
    return subprocess.run(
        [interp.path, "-c", f"import {MARKER_MODULE} as m;print(m.NAME)"],
        env=ip.child_env(interp), capture_output=True, text=True, timeout=60)


def test_marker_proves_which_environment_runs(venv_project):
    root, _ = venv_project
    assert run_marker(ip.resolve(ip.AUTO, str(root))).stdout.strip() == "project-venv"
    assert run_marker(ip.resolve(ip.AUTO, None)).returncode != 0


def test_validate_reports_version_of_real_interpreter(venv_project):
    _, python = venv_project
    assert ip.validate_interpreter(str(python))[:2] == sys.version_info[:2]


def test_validate_refuses_non_python_with_clear_message(tmp_path):
    fake = write_script(tmp_path / "notpython", "#!/bin/sh\necho hello\n")
    with pytest.raises(ip.InterpreterError, match="not a Python interpreter"):
        ip.validate_interpreter(str(fake))
    text = tmp_path / "text"
    text.write_text("print(1)\n")
    with pytest.raises(ip.InterpreterError, match="not a Python interpreter"):
        ip.validate_interpreter(str(text))
    with pytest.raises(ip.InterpreterError, match="does not exist"):
        ip.validate_interpreter(str(tmp_path / "nope"))


def test_validate_refuses_old_python(tmp_path):
    old = write_script(tmp_path / "python3.7",
                       "#!/bin/sh\necho 'IDLENEXT_PROBE 3.7.9'\n")
    with pytest.raises(ip.InterpreterError, match=r"3\.7\.9.*3\.8"):
        ip.validate_interpreter(str(old))


def test_validate_times_out_on_hanging_interpreter(tmp_path):
    hang = write_script(tmp_path / "hang", "#!/bin/sh\nsleep 30\n")
    with pytest.raises(ip.InterpreterError, match="did not answer"):
        ip.validate_interpreter(str(hang), timeout=0.5)


# -- discovery ---------------------------------------------------------------

from idlenext.core import interpreter_discovery as disc  # noqa: E402


def _real_python():
    return os.path.realpath(sys._base_executable)


def test_discovery_lists_project_venv_without_running_it(tmp_path):
    ran = tmp_path / "ran"
    proj = tmp_path / "proj"
    (proj / ".venv").mkdir(parents=True)
    (proj / ".venv" / "pyvenv.cfg").write_text("version = 3.11.4\n")
    write_script(proj / ".venv" / "bin" / "python", f"#!/bin/sh\ntouch {ran}\n")
    found = disc.discover(str(proj), path_env="")
    venv = [i for i in found if i.kind == "venv"]
    assert [(i.name, i.version) for i in venv] == [(".venv", (3, 11, 4))]
    assert not ran.exists()


def test_discovery_path_scan_resolves_nothing_twice(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    real = _real_python()
    for name in ("python3", "python", "python%d.%d" % sys.version_info[:2]):
        (bin_dir / name).symlink_to(real)
    found = disc.discover(None, path_env=str(bin_dir))
    same = [i for i in found if not i.env_root and os.path.realpath(i.path) == real]
    assert len(same) == 1
    if same[0].kind == "path":
        assert os.path.basename(same[0].path) == "python%d.%d" % sys.version_info[:2]


def test_discovery_skips_hanging_and_non_python_and_old(tmp_path):
    d = tmp_path / "bin"
    write_script(d / "python3.9", "#!/bin/sh\nsleep 30\n")
    write_script(d / "python3.8", "#!/bin/sh\necho junk\n")
    write_script(d / "python3.7", "#!/bin/sh\necho 'IDLENEXT_PROBE 3.7.1'\n")
    import time
    start = time.monotonic()
    found = disc.discover(None, path_env=str(d), timeout=0.5)
    assert time.monotonic() - start < 8
    assert not [i for i in found if i.path.startswith(str(d))]


def test_discovery_finds_every_python3_on_this_machine():
    wanted = {}
    for v in ("3.8", "3.9", "3.10", "3.11", "3.12", "3.13", "3.14"):
        import shutil
        p = shutil.which("python" + v)
        if p:
            wanted[os.path.realpath(p)] = v
    found = disc.discover(None)
    got = {os.path.realpath(i.path) for i in found if not i.env_root}
    got |= {os.path.realpath(i.path) for i in found}
    for real, v in wanted.items():
        assert real in got, v
    versions = [i.version for i in found if i.kind == "path"]
    assert versions == sorted(versions, reverse=True)


def test_discovery_ignores_relative_path_entries(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_script(tmp_path / "python3", "#!/bin/sh\necho 'IDLENEXT_PROBE 3.12.0'\n")
    assert disc.scan_path(".") == []
