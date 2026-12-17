"""Go to definition, references and call tips use the selected environment."""

import time

import pytest

from idlenext.core import interpreters as ip
from idlenext.services.completion import environment as cenv
from idlenext.services.completion.completer import JEDI_AVAILABLE, Completer
from tests.helpers_env import make_venv

pytestmark = pytest.mark.skipif(not JEDI_AVAILABLE, reason="jedi not installed")

SOURCE = "import venv_only_pkg\nvenv_only_pkg.compute(1, 2)\n"


@pytest.fixture(autouse=True)
def _reset_env():
    cenv.set_environment(cenv.JediEnvironment())
    yield
    cenv.set_environment(cenv.JediEnvironment())


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("navproj")
    make_venv(root / ".venv")
    site = cenv.site_packages_of(str(root / ".venv"))[0]
    from pathlib import Path
    (Path(site) / "venv_only_pkg.py").write_text("def compute(left, right):\n    return left + right\n")
    return root


def select_project_venv(project):
    cenv.set_environment(cenv.environment_for(ip.AUTO, str(project)))


def test_definition_resolves_a_module_installed_only_in_the_selected_venv(project):
    c = Completer()
    c.set_project_path(str(project))
    main = str(project / "main.py")
    assert c.get_definition(SOURCE, 2, 16, main) is None  # not selected: not importable
    select_project_venv(project)
    found = c.get_definition(SOURCE, 2, 16, main)
    assert found is not None and found[0].endswith("venv_only_pkg.py")
    assert found[1:] == (1, 4)
    c.shutdown()


def test_references_and_call_tips_see_the_selected_venv(project):
    c = Completer()
    c.set_project_path(str(project))
    select_project_venv(project)
    main = str(project / "main.py")
    sigs = c.get_signatures(SOURCE, 2, 24, main)
    assert sigs and sigs[0].name == "compute" and sigs[0].params == ["left", "right"]
    refs = c.get_references(SOURCE, 2, 16, main)
    assert any(path.endswith("venv_only_pkg.py") for path, _l, _c in refs)
    c.shutdown()


def test_background_call_tip_uses_the_selected_venv(project):
    c = Completer()
    c.set_project_path(str(project))
    select_project_venv(project)
    c.submit_signatures(7, SOURCE, 2, 24, str(project / "main.py"))
    end = time.monotonic() + 20
    got = []
    while not got and time.monotonic() < end:
        got = c.poll_signature_results()
        time.sleep(0.01)
    assert got and got[0][0] == 7 and got[0][1] and got[0][1][0].name == "compute"
    c.shutdown()


def test_changing_the_environment_changes_background_answers(project):
    c = Completer()
    c.set_project_path(str(project))
    main = str(project / "main.py")
    select_project_venv(project)
    assert c.get_signatures(SOURCE, 2, 24, main)
    cenv.set_environment(cenv.JediEnvironment())
    assert c.get_signatures(SOURCE, 2, 24, main) == []
    c.shutdown()
