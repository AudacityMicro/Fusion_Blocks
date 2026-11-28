import threading
import types

import pytest

from fusion_blocks import api
from fusion_blocks.main_thread import MainThreadDispatcher
from fusion_blocks.server import MethodNotFound, RemoteCallError


# ---------------------------------------------------------------- api

def test_ping_skips_main_thread():
    def never(fn, **kw):
        raise AssertionError("ping must not touch Fusion")
    dispatch = api.make_dispatch(never, bridge=types.SimpleNamespace())
    assert dispatch("ping", {}) == {"pong": True}


def test_dispatch_routes_to_bridge_with_kwargs():
    bridge = types.SimpleNamespace(list_strategies=lambda setup_index: ["adaptive2d", setup_index])
    dispatch = api.make_dispatch(lambda fn, **kw: fn(**kw), bridge)
    assert dispatch("listStrategies", {"setup_index": 2}) == ["adaptive2d", 2]


def test_unknown_method_raises():
    dispatch = api.make_dispatch(lambda fn, **kw: fn(**kw), types.SimpleNamespace())
    with pytest.raises(MethodNotFound):
        dispatch("deleteEverything", {})


def test_every_bridge_method_exists_in_cam_bridge_source():
    # cam_bridge imports adsk.cam, so check names in its source instead.
    import os
    path = os.path.join(os.path.dirname(api.__file__), "cam_bridge.py")
    with open(path) as f:
        source = f.read()
    for fn_name in api.BRIDGE_METHODS.values():
        assert "def {}(".format(fn_name) in source, fn_name


# ---------------------------------------------------------------- main thread

class FakeEvent:
    def __init__(self):
        self.handlers = []

    def add(self, h):
        self.handlers.append(h)

    def remove(self, h):
        self.handlers.remove(h)


class FakeApp:
    """Fires custom events on a separate 'Fusion main' thread."""

    def __init__(self, respond=True):
        self.event = FakeEvent()
        self.respond = respond
        self.unregistered = []

    def registerCustomEvent(self, event_id):
        return self.event

    def unregisterCustomEvent(self, event_id):
        self.unregistered.append(event_id)

    def fireCustomEvent(self, event_id, data):
        if not self.respond:
            return
        def run():
            for h in list(self.event.handlers):
                h.notify(None)
        threading.Thread(target=run).start()


def call_from_other_thread(fn):
    box = {}
    def run():
        try:
            box["result"] = fn()
        except Exception as e:  # noqa: BLE001
            box["error"] = e
    t = threading.Thread(target=run)
    t.start()
    t.join(5)
    return box


def test_call_runs_and_returns():
    d = MainThreadDispatcher(FakeApp())
    box = call_from_other_thread(lambda: d.call(lambda a, b: a + b, a=2, b=3))
    assert box == {"result": 5}


def test_errors_are_wrapped_with_trace():
    def fails():
        raise ValueError("bad setup")
    d = MainThreadDispatcher(FakeApp())
    box = call_from_other_thread(lambda: d.call(fails))
    err = box["error"]
    assert isinstance(err, RemoteCallError)
    assert err.error_type == "ValueError" and "bad setup" in str(err)
    assert "Traceback" in err.trace


def test_type_error_passes_through():
    d = MainThreadDispatcher(FakeApp())
    box = call_from_other_thread(lambda: d.call(lambda setup_index: setup_index))
    assert isinstance(box["error"], TypeError)


def test_timeout_when_fusion_is_busy():
    d = MainThreadDispatcher(FakeApp(respond=False), timeout=0.2)
    box = call_from_other_thread(lambda: d.call(lambda: 1))
    assert isinstance(box["error"], RemoteCallError)
    assert box["error"].error_type == "Timeout"


def test_call_on_main_thread_runs_directly():
    d = MainThreadDispatcher(FakeApp(respond=False))
    assert d.call(lambda: "direct") == "direct"


def test_stop_unregisters_and_releases_waiters():
    app = FakeApp(respond=False)
    d = MainThreadDispatcher(app, timeout=5)
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("r", _safe(d)))
    t.start()
    # give the waiter time to enqueue
    for _ in range(100):
        if not d._queue.empty():
            break
        threading.Event().wait(0.01)
    d.stop()
    t.join(5)
    assert "FusionBlocks_MainThreadCall" in app.unregistered
    assert isinstance(result["r"], RemoteCallError)


def _safe(d):
    try:
        return d.call(lambda: 1)
    except Exception as e:  # noqa: BLE001
        return e


# ---------------------------------------------------------------- M2 local api

def _template_into_setup():
    return {"schema": 1, "name": "T", "setupType": "MillingOperation", "stack": [
        {"kind": "toolpath", "id": "t1", "strategy": "adaptive2d", "defaults": {}, "addons": []}]}


def _main(fn, _timeout=None, **kw):
    return fn(**kw)


def test_local_methods_do_not_touch_fusion():
    def never(fn, **kw):
        raise AssertionError("local method went to Fusion")
    d = api.make_dispatch(never, types.SimpleNamespace())
    assert d("catalog", {})["addons"]
    assert d("normalize", {"template": _template_into_setup()})["conflicts"] == []
    assert d("compile", {"template": _template_into_setup()})["ok"] is True
    assert d("newTemplate", {"name": "X"})["name"] == "X"


def test_apply_template_compiles_then_runs_on_main():
    seen = {}

    def apply_plan(plan, setup_index=None, generate=False):
        seen.update(plan=plan, setup_index=setup_index, generate=generate)
        return {"created": [{"kind": "operation", "blockId": "t1"}], "failed": None}

    calls = {}

    def main(fn, _timeout=None, **kw):
        calls["timeout"] = _timeout
        return fn(**kw)

    d = api.make_dispatch(main, types.SimpleNamespace(apply_plan=apply_plan))
    out = d("applyTemplate", {"template": _template_into_setup(), "setup_index": 0,
                              "generate": True})
    assert out["ok"] is True
    assert seen["setup_index"] == 0 and seen["generate"] is True
    assert seen["plan"]["operations"][0]["strategy"] == "adaptive2d"
    assert calls["timeout"] == api.APPLY_TIMEOUT_S


def test_apply_template_refuses_bad_template_without_fusion():
    def never(fn, **kw):
        raise AssertionError("should not apply")
    bad = {"stack": [{"kind": "setup", "id": "u", "stack": []}]}
    out = api.make_dispatch(never, types.SimpleNamespace())("applyTemplate", {"template": bad})
    assert out["ok"] is False and out["errors"]


def test_library_methods(tmp_path):
    from fusion_blocks.library import Library
    d = api.make_dispatch(_main, types.SimpleNamespace(), Library(str(tmp_path)))
    saved = d("saveTemplate", {"template": _template_into_setup()})
    assert saved["version"] == 1
    assert d("listTemplates", {})[0]["id"] == saved["id"]
    assert d("loadTemplate", {"id": saved["id"]})["version"] == 1
    assert d("libraryInfo", {})["root"] == str(tmp_path)


def test_library_methods_without_library():
    d = api.make_dispatch(_main, types.SimpleNamespace())
    with pytest.raises(MethodNotFound):
        d("listTemplates", {})


def test_apply_plan_exists_in_bridge():
    import os
    path = os.path.join(os.path.dirname(api.__file__), "cam_bridge.py")
    assert "def apply_plan(" in open(path).read()


def test_call_accepts_timeout_override():
    d = MainThreadDispatcher(FakeApp(respond=False), timeout=5)
    box = call_from_other_thread(lambda: d.call(lambda: 1, _timeout=0.1))
    assert box["error"].error_type == "Timeout"
