"""Helpers that build real virtual environments for interpreter tests."""

import os
import subprocess
import sys
from pathlib import Path

MARKER_MODULE = "idlenext_env_marker"


def make_venv(root: Path, marker: str = "") -> Path:
    """Create a real venv (no pip) at ``root``; optionally plant a marker module.

    The marker module is importable only from this environment and holds
    ``NAME = marker`` so a test can tell which environment ran the code.
    Returns the venv's python path (unresolved, as the venv lays it out).
    """
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(root)],
                   check=True, capture_output=True, timeout=120)
    python = root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if marker:
        out = subprocess.run(
            [str(python), "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"],
            check=True, capture_output=True, text=True, timeout=60)
        site = Path(out.stdout.strip())
        site.mkdir(parents=True, exist_ok=True)
        (site / f"{MARKER_MODULE}.py").write_text(f"NAME = {marker!r}\n")
    return python


_INSTALLED: dict = {}


def installed_pythons() -> dict:
    """Map "3.X" to an interpreter path: python3.X on PATH, else uv-managed ones.

    Computed once at collection time, before tests redirect HOME.
    """
    import glob
    import shutil
    if _INSTALLED:
        return _INSTALLED
    found = _INSTALLED
    for minor in range(8, 16):
        version = f"3.{minor}"
        path = shutil.which("python" + version)
        if not path:
            hits = sorted(glob.glob(os.path.expanduser(
                f"~/.local/share/uv/python/cpython-{version}.*/bin/python{version}")))
            path = hits[-1] if hits else None
        if path:
            found[version] = path
    return found
