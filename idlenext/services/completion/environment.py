"""Which Python environment Jedi analyses code against.

Jedi starts a subprocess with an environment's interpreter as soon as it needs
the environment (``create_environment`` and ``Project(environment_path=...)``
both run it; the latter passes ``safe=False``). So the rule here is:

* The user picked an interpreter: pass it as ``environment_path``.
* Automatic with a project venv: do not run the venv's python, because opening
  a folder must not execute a program from it. Add the venv's site-packages
  directories (found by listing files) to Jedi's search path instead, and let
  Jedi use IdleNext's own interpreter for the rest.

The setting is shared by every Completer; ``set_environment`` bumps a
generation number so each one rebuilds its Jedi project on next use.
"""

import glob
import os
import threading
from dataclasses import dataclass
from typing import Optional, Tuple

from idlenext.core import interpreters as ip


@dataclass(frozen=True)
class JediEnvironment:
    environment_path: Optional[str] = None
    added_sys_path: Tuple[str, ...] = ()


_lock = threading.Lock()
_current = JediEnvironment()
_generation = 0


def site_packages_of(env_root: str) -> Tuple[str, ...]:
    """site-packages folders of a venv, found without running it."""
    found = []
    for pattern in (os.path.join("lib", "python*", "site-packages"),
                    os.path.join("lib64", "python*", "site-packages"),
                    os.path.join("Lib", "site-packages")):
        found.extend(p for p in sorted(glob.glob(os.path.join(glob.escape(env_root), pattern)))
                     if os.path.isdir(p))
    return tuple(found)


def environment_for(choice: Optional[str], project_root: Optional[str]) -> JediEnvironment:
    """Jedi settings for a stored interpreter choice. Runs nothing."""
    if not choice or choice == ip.AUTO:
        venv = ip.project_venv(project_root)
        return JediEnvironment(None, site_packages_of(venv)) if venv else JediEnvironment()
    path = os.path.abspath(os.path.expanduser(choice))
    if not (os.path.isfile(path) and os.access(path, os.X_OK)):
        return JediEnvironment()       # gone: running reports it, completion degrades
    return JediEnvironment(path, ())


def set_environment(env: JediEnvironment) -> None:
    global _current, _generation
    with _lock:
        if env != _current:
            _current = env
            _generation += 1


def current() -> Tuple[int, JediEnvironment]:
    with _lock:
        return _generation, _current
