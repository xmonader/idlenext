"""IdleNextApp.run must release Tk garbage on the main thread."""
import gc
import threading
from unittest import mock

from idlenext.app import IdleNextApp


def test_run_collects_garbage_on_main_thread():
    app = IdleNextApp.__new__(IdleNextApp)
    app.root = mock.Mock()
    seen = []
    with mock.patch.object(gc, "collect",
                           side_effect=lambda: seen.append(threading.current_thread())):
        app.run()
    app.root.mainloop.assert_called_once()
    assert seen == [threading.main_thread()]
