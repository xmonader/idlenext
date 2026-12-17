"""A user's own site.py or sysconfig.py next to the script must not break the debugger."""

import threading

from idlenext.services.debugger.debugger import IdleNextDebugger


def _run(tmp_path, shadows):
    for name in shadows:
        (tmp_path / f"{name}.py").write_text(f"raise RuntimeError('user {name} was imported')\n")
    script = tmp_path / "prog.py"
    script.write_text("print('hello from the script')\n")
    dbg = IdleNextDebugger()
    events = []
    done = threading.Event()

    def on_event(ev):
        events.append(ev)
        if ev.type == "finished":
            done.set()
    dbg.set_event_callback(on_event)
    dbg.start_file(str(script))
    assert done.wait(20), "debuggee never finished"
    out = "".join(e.text for e in events if e.type == "output" and e.stream == "stdout")
    err = "".join(e.text for e in events if e.type == "output" and e.stream == "stderr")
    return out, err, events[-1].exit_code


def test_user_site_and_sysconfig_files_do_not_break_the_child(tmp_path):
    out, err, code = _run(tmp_path, ["site", "sysconfig"])
    assert "hello from the script" in out, err
    assert code == 0, err


def test_user_time_file_does_not_break_the_child(tmp_path):
    out, err, code = _run(tmp_path, ["time"])
    assert "hello from the script" in out, err
    assert code == 0, err
