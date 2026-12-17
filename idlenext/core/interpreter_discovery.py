"""Find the Python interpreters a user can pick from.

Project virtual environments are described from their files and never run.
Interpreters on PATH are run once each (in parallel, with a timeout) to read
their version. Call ``discover`` from a worker thread, never the Tk thread.
"""

import logging
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

from idlenext.core import interpreters as ip

logger = logging.getLogger(__name__)

_PATH_NAME = re.compile(r"^python(3(\.\d+)?)?(\.exe)?$", re.IGNORECASE)
_MAX_PROBES = 4


def _is_inside(path: str, folder: Optional[str]) -> bool:
    if not folder:
        return False
    folder = os.path.join(os.path.realpath(folder), "")
    return os.path.realpath(path).startswith(folder)


def _dedupe_key(interp: ip.Interpreter) -> str:
    # A venv's python is a symlink to its base interpreter; resolving it would
    # merge the venv into the base. Only plain interpreters are compared by
    # real path.
    return interp.path if interp.env_root else os.path.realpath(interp.path)


def _specificity(interp: ip.Interpreter) -> int:
    """Prefer ``python3.11`` over ``python3`` over ``python`` for one file."""
    return 2 if ip.version_from_name(interp.path) else (
        1 if os.path.basename(interp.path).startswith("python3") else 0)


def scan_path(path_env: Optional[str] = None) -> List[ip.Interpreter]:
    """Executables named python, python3 or python3.N in each PATH folder.

    Looks at file names only; nothing is executed. Relative PATH entries are
    ignored because they would depend on the working directory.
    """
    found: List[ip.Interpreter] = []
    value = os.environ.get("PATH", "") if path_env is None else path_env
    for folder in value.split(os.pathsep):
        if not folder or not os.path.isabs(folder):
            continue
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            full = os.path.join(folder, name)
            if (_PATH_NAME.match(name) and os.path.isfile(full)
                    and os.access(full, os.X_OK)):
                found.append(ip.describe(full, "path", name))
    return found


def project_candidates(project_root: Optional[str]) -> List[ip.Interpreter]:
    """The project's own venvs (file checks only)."""
    found = []
    for name in ip.VENV_DIRS:
        folder = os.path.join(project_root, name) if project_root else None
        if folder and os.path.isfile(os.path.join(folder, "pyvenv.cfg")):
            python = ip._venv_python(folder)
            if python:
                found.append(ip.describe(python, "venv", name))
    return found


def _probe(interp: ip.Interpreter, timeout: float) -> Optional[ip.Interpreter]:
    try:
        version = ip.validate_interpreter(interp.path, timeout)
    except ip.InterpreterError as e:
        logger.debug("Skipping %s: %s", interp.path, e)
        return None
    return ip.Interpreter(interp.path, version, interp.env_root, interp.kind,
                          interp.name)


def discover(project_root: Optional[str] = None, path_env: Optional[str] = None,
             timeout: float = 5.0) -> List[ip.Interpreter]:
    """Project venvs first, then IdleNext's own Python, then PATH, newest first.

    Entries are unique by real file (venvs by their own path). A PATH
    interpreter that hangs, is not Python or is older than 3.8 is left out.
    Interpreters inside the project folder are never run, only described.
    """
    chosen: Dict[str, ip.Interpreter] = {}
    ordered: List[ip.Interpreter] = []

    def add(interp: ip.Interpreter) -> None:
        key = _dedupe_key(interp)
        old = chosen.get(key)
        if old is None:
            chosen[key] = interp
            ordered.append(interp)
        elif old.kind == "path" and _specificity(interp) > _specificity(old):
            ordered[ordered.index(old)] = interp
            chosen[key] = interp

    for interp in project_candidates(project_root):
        add(interp)
    if sys.executable:
        add(ip.describe(sys.executable, "current", "IdleNext's Python"))

    to_probe = []
    for interp in scan_path(path_env):
        if interp.env_root or _is_inside(interp.path, project_root):
            add(interp)                 # described from files, not run
        else:
            to_probe.append(interp)
    # One probe per real file: python3 and python3.11 are the same program.
    unique: Dict[str, ip.Interpreter] = {}
    for interp in to_probe:
        key = _dedupe_key(interp)
        if key in chosen:
            continue
        if key not in unique or _specificity(interp) > _specificity(unique[key]):
            unique[key] = interp
    with ThreadPoolExecutor(max_workers=_MAX_PROBES) as pool:
        for result in pool.map(lambda i: _probe(i, timeout), unique.values()):
            if result is not None:
                add(result)

    head = [i for i in ordered if i.kind in ("venv", "current")]
    rest = [i for i in ordered if i.kind not in ("venv", "current")]
    rest.sort(key=lambda i: i.version or (), reverse=True)
    return head + rest
