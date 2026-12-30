"""A private X server for one pytest-xdist worker.

Keyboard focus and the clipboard belong to the X server, so workers that share
one take them from each other in the middle of a test.
"""
import ctypes
import os
import shutil
import signal
import subprocess
import sys

_SCREEN = "1280x1024x24"  # what xvfb-run gives the serial run


def _die_with_parent():
    """Stop the server even if the worker is killed (Linux only)."""
    if sys.platform.startswith("linux"):
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


def start_private_display():
    """Start Xvfb and point DISPLAY at it. Returns it, or None without Xvfb."""
    server = shutil.which("Xvfb")
    if server is None:
        return None
    read_end, write_end = os.pipe()
    with os.fdopen(read_end) as ready:
        try:
            process = subprocess.Popen(
                [server, "-displayfd", str(write_end), "-screen", "0", _SCREEN,
                 "-nolisten", "tcp"],
                pass_fds=[write_end], preexec_fn=_die_with_parent,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finally:
            os.close(write_end)
        number = ready.readline().strip()  # written once it accepts clients
    if not number:
        raise RuntimeError(f"Xvfb exited with code {process.wait()}")
    os.environ["DISPLAY"] = f":{number}"
    os.environ.pop("XAUTHORITY", None)  # it belongs to the outer server
    return process


def stop_display(process):
    process.terminate()
    process.wait(timeout=30)
