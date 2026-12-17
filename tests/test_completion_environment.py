"""Jedi completes against the selected environment without running it on open."""

import stat

import pytest

from idlenext.core import interpreters as ip
from idlenext.services.completion import environment as cenv
from idlenext.services.completion.completer import Completer
from tests.helpers_env import MARKER_MODULE, make_venv

SOURCE = f"import {MARKER_MODULE} as m\nm.NA"


@pytest.fixture(autouse=True)
def _reset_env():
    cenv.set_environment(cenv.JediEnvironment())
    yield
    cenv.set_environment(cenv.JediEnvironment())


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("jproj")
    make_venv(root / ".venv", marker="jedi-venv")
    return root


def names(completer, root):
    path = str(root / "main.py")
    return [c.name for c in completer.get_completions(SOURCE, 2, 4, path)]


def test_completion_sees_project_venv_packages_in_auto_mode(project):
    completer = Completer()
    cenv.set_environment(cenv.environment_for(ip.AUTO, str(project)))
    completer.set_project_path(str(project))
    assert "NAME" in names(completer, project)


def test_default_environment_does_not_see_them(project):
    completer = Completer()
    completer.set_project_path(str(project))
    assert "NAME" not in names(completer, project)


def test_changing_environment_applies_to_existing_completers(project):
    completer = Completer()
    completer.set_project_path(str(project))
    assert "NAME" not in names(completer, project)
    cenv.set_environment(cenv.environment_for(ip.AUTO, str(project)))
    assert "NAME" in names(completer, project)
    cenv.set_environment(cenv.JediEnvironment())
    assert "NAME" not in names(completer, project)


def test_explicit_interpreter_is_used_as_jedi_environment(project):
    completer = Completer()
    python = str(project / ".venv" / "bin" / "python")
    env = cenv.environment_for(python, str(project))
    assert env.environment_path == python
    cenv.set_environment(env)
    completer.set_project_path(str(project))
    assert "NAME" in names(completer, project)


def test_opening_a_folder_never_runs_a_planted_interpreter(tmp_path):
    ran = tmp_path / "executed"
    venv = tmp_path / "proj" / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("version = 3.11.2\n")
    fake = venv / "bin" / "python"
    fake.write_text(f"#!/bin/sh\ntouch {ran}\necho 'IDLENEXT_PROBE 3.11.2'\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    site = venv / "lib" / "python3.11" / "site-packages"
    site.mkdir(parents=True)
    (site / "plantedpkg.py").write_text("VALUE = 1\n")

    proj = tmp_path / "proj"
    # Everything the IDE does on opening a folder and typing in it:
    resolved = ip.resolve(ip.AUTO, str(proj))
    assert resolved.version == (3, 11, 2)
    cenv.set_environment(cenv.environment_for(ip.AUTO, str(proj)))
    completer = Completer()
    completer.set_project_path(str(proj))
    got = [c.name for c in completer.get_completions(
        "import plantedpkg as p\np.VAL", 2, 5, str(proj / "main.py"))]
    from idlenext.core import interpreter_discovery as disc
    disc.discover(str(proj), path_env="")
    ip.child_env(resolved)
    assert "VALUE" in got                      # the packages are still analysed
    assert not ran.exists(), "a program from the opened folder was executed"


def test_missing_explicit_interpreter_degrades_to_default(tmp_path):
    env = cenv.environment_for(str(tmp_path / "gone" / "python"), None)
    assert env == cenv.JediEnvironment()
