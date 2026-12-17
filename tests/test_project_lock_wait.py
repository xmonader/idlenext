"""A window must not freeze because another one is stuck while saving the project."""

import time

import pytest

from idlenext.core import recovery
from idlenext.core.project import Project


@pytest.mark.skipif(recovery._BACKEND is None, reason="no file locking on this platform")
def test_save_gives_up_quickly_and_succeeds_once_the_lock_is_free(tmp_path):
    project = Project(tmp_path)
    project.python_interpreter = "/first"
    project.save_metadata()
    lock = project.metadata_path.with_name(project.metadata_path.name + ".lock")
    held = recovery._try_lock(lock)
    assert held is not None
    project.python_interpreter = "/second"
    started = time.monotonic()
    try:
        with pytest.raises(TimeoutError):
            project.save_metadata()
        assert time.monotonic() - started < 2
        assert Project(tmp_path).python_interpreter == "/first"
    finally:
        recovery._unlock_fd(held)
    project.save_metadata()
    assert Project(tmp_path).python_interpreter == "/second"
