"""Fusion Blocks add-in entry point (run/stop are called by Fusion)."""

import os
import traceback
import webbrowser

import adsk.core

from .fusion_blocks import api, cam_bridge, commands, config
from .fusion_blocks.library import Library
from .fusion_blocks.main_thread import MainThreadDispatcher
from .fusion_blocks.server import BlocksServer

_HERE = os.path.dirname(os.path.abspath(__file__))
_state = {"server": None, "main": None}


def _log(message):
    app = adsk.core.Application.get()
    try:
        app.log("[{}] {}".format(config.ADDIN_NAME, message))
    except Exception:  # noqa: BLE001 - app.log is missing on old builds
        pass


def _open_editor():
    server = _state["server"]
    if server is not None:
        webbrowser.open(server.url)


def run(context):
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        main = MainThreadDispatcher(app)
        _state["main"] = main
        server = BlocksServer(
            dispatch=api.make_dispatch(main.call, cam_bridge, Library()),
            static_dir=os.path.join(_HERE, "web"))
        server.start()
        _state["server"] = server
        commands.register(ui, on_open=_open_editor)
        _log("Editor available at {}".format(server.base_url))
    except Exception:  # noqa: BLE001
        stop(context)
        ui.messageBox("{} failed to start:\n{}".format(
            config.ADDIN_NAME, traceback.format_exc()))


def stop(context):
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        commands.unregister(ui)
    except Exception:  # noqa: BLE001
        _log("Error removing UI: " + traceback.format_exc())
    server = _state.pop("server", None)
    if server is not None:
        server.stop()
    main = _state.pop("main", None)
    if main is not None:
        main.stop()
    _state.update({"server": None, "main": None})
