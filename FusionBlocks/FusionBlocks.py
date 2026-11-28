"""Fusion Blocks add-in entry point (run/stop are called by Fusion)."""

import os
import sys
import traceback
import webbrowser

import adsk.core

# Fusion keeps imported submodules between Stop and Run; drop ours so a
# restart always loads the current code.
for _name in [n for n in list(sys.modules) if n.startswith(__name__ + ".fusion_blocks")]:
    del sys.modules[_name]

from .fusion_blocks import api, cam_bridge, commands, config
from .fusion_blocks.library import Library
from .fusion_blocks.main_thread import MainThreadDispatcher
from .fusion_blocks.server import BlocksServer

_HERE = os.path.dirname(os.path.abspath(__file__))
URL_FILE = os.path.join(_HERE, "editor-url.txt")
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


def _write_url_file(url):
    """Save the editor URL (with token) so it can be opened without the button."""
    try:
        with open(URL_FILE, "w", encoding="utf-8") as f:
            f.write(url + "\n")
    except OSError:
        pass


def _remove_url_file():
    try:
        os.remove(URL_FILE)
    except OSError:
        pass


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
        placed = commands.register(ui, on_open=_open_editor)
        _write_url_file(server.url)
        _log("Editor available at {} (button in: {})".format(
            server.base_url, ", ".join(placed) or "nowhere"))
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
    _remove_url_file()
    main = _state.pop("main", None)
    if main is not None:
        main.stop()
    _state.update({"server": None, "main": None})
