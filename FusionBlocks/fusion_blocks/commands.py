"""Fusion UI: the "Open Toolpath Blocks" button in the Manufacture workspace.

Fusion's toolbar is tabbed (Milling, Turning, Utilities...), and a panel only
shows when it is added to a tab. We add a "Toolpath Blocks" panel to the
Milling and Utilities tabs of the Manufacture workspace, and fall back to the
add-ins panel if no tab can be found.
"""

import os

import adsk.core

from . import config

RESOURCES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "resources", "open_editor")

# Fusion drops event handlers that nothing references, so keep them here.
_handlers = []
_controls = []          # controls we added
_created_panels = []    # panels we created (deleted on stop)

TAB_NAMES = ("milling", "utilities")


class _CreatedHandler(adsk.core.CommandCreatedEventHandler):
    def __init__(self, on_open):
        super().__init__()
        self._on_open = on_open

    def notify(self, args):
        cmd = adsk.core.CommandCreatedEventArgs.cast(args).command
        cmd.isAutoExecute = True  # no dialog; run execute immediately
        execute = _ExecuteHandler(self._on_open)
        cmd.execute.add(execute)
        _handlers.append(execute)


class _ExecuteHandler(adsk.core.CommandEventHandler):
    def __init__(self, on_open):
        super().__init__()
        self._on_open = on_open

    def notify(self, args):
        self._on_open()


def _iter(collection):
    for i in range(collection.count):
        yield collection.item(i)


def _target_panels(ui):
    """Panels to put the button in: ours on chosen Manufacture tabs, else fallback."""
    panels = []
    try:
        workspace = ui.workspaces.itemById(config.MANUFACTURE_WORKSPACE_ID)
        if workspace is not None:
            for tab in _iter(workspace.toolbarTabs):
                name = (tab.name or "").strip().lower()
                if name not in TAB_NAMES:
                    continue
                panel_id = "{}_{}".format(config.PANEL_ID, tab.id)
                panel = tab.toolbarPanels.itemById(panel_id)
                if panel is None:
                    panel = tab.toolbarPanels.add(panel_id, config.PANEL_NAME)
                    _created_panels.append(panel)
                panels.append(panel)
    except Exception:  # noqa: BLE001
        pass
    if not panels:
        fallback = ui.allToolbarPanels.itemById(config.FALLBACK_PANEL_ID)
        if fallback is not None:
            panels.append(fallback)
    return panels


def register(ui, on_open):
    """Add the command and its buttons. Returns where the button was placed."""
    cmd_def = ui.commandDefinitions.itemById(config.CMD_OPEN_EDITOR_ID)
    if cmd_def is None:
        cmd_def = ui.commandDefinitions.addButtonDefinition(
            config.CMD_OPEN_EDITOR_ID, "Toolpath Blocks",
            "Open the Toolpath Blocks editor in your browser.",
            RESOURCES if os.path.isdir(RESOURCES) else "")
    created = _CreatedHandler(on_open)
    cmd_def.commandCreated.add(created)
    _handlers.append(created)

    placed = []
    for panel in _target_panels(ui):
        control = panel.controls.itemById(config.CMD_OPEN_EDITOR_ID)
        if control is None:
            control = panel.controls.addCommand(cmd_def)
        try:
            control.isPromotedByDefault = True
            control.isPromoted = True
        except Exception:  # noqa: BLE001
            pass
        _controls.append(control)
        placed.append(panel.id)
    return placed


def unregister(ui):
    for control in _controls:
        try:
            if control.isValid:
                control.deleteMe()
        except Exception:  # noqa: BLE001
            pass
    for panel in _created_panels:
        try:
            if panel.isValid:
                panel.deleteMe()
        except Exception:  # noqa: BLE001
            pass
    # Remove a panel left by older versions (added to the workspace, not a tab).
    try:
        workspace = ui.workspaces.itemById(config.MANUFACTURE_WORKSPACE_ID)
        old = workspace.toolbarPanels.itemById(config.PANEL_ID) if workspace else None
        if old is not None:
            old.deleteMe()
    except Exception:  # noqa: BLE001
        pass
    cmd_def = ui.commandDefinitions.itemById(config.CMD_OPEN_EDITOR_ID)
    if cmd_def is not None:
        cmd_def.deleteMe()
    _handlers.clear()
    _controls.clear()
    _created_panels.clear()
