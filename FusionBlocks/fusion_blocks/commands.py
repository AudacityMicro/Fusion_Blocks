"""Fusion UI: the "Open Toolpath Blocks" button in the Manufacture workspace."""

import adsk.core

from . import config

# Fusion drops event handlers that nothing references, so keep them here.
_handlers = []
_added = {"control": None, "panel": None, "panel_created": False}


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


def _find_panel(ui):
    """Our panel in the Manufacture workspace, or the add-ins panel as fallback."""
    try:
        workspace = ui.workspaces.itemById(config.MANUFACTURE_WORKSPACE_ID)
        if workspace is not None:
            panel = workspace.toolbarPanels.itemById(config.PANEL_ID)
            if panel is None:
                panel = workspace.toolbarPanels.add(config.PANEL_ID, config.PANEL_NAME)
                _added["panel_created"] = True
            return panel
    except Exception:  # noqa: BLE001
        pass
    return ui.allToolbarPanels.itemById(config.FALLBACK_PANEL_ID)


def register(ui, on_open):
    cmd_def = ui.commandDefinitions.itemById(config.CMD_OPEN_EDITOR_ID)
    if cmd_def is None:
        cmd_def = ui.commandDefinitions.addButtonDefinition(
            config.CMD_OPEN_EDITOR_ID, "Open Toolpath Blocks",
            "Open the Toolpath Blocks editor in your browser.")
    created = _CreatedHandler(on_open)
    cmd_def.commandCreated.add(created)
    _handlers.append(created)

    panel = _find_panel(ui)
    if panel is not None:
        control = panel.controls.itemById(config.CMD_OPEN_EDITOR_ID)
        if control is None:
            control = panel.controls.addCommand(cmd_def)
        control.isPromotedByDefault = True
        _added["control"] = control
        _added["panel"] = panel


def unregister(ui):
    control = _added.get("control")
    if control is not None and control.isValid:
        control.deleteMe()
    panel = _added.get("panel")
    if _added.get("panel_created") and panel is not None and panel.isValid:
        panel.deleteMe()
    cmd_def = ui.commandDefinitions.itemById(config.CMD_OPEN_EDITOR_ID)
    if cmd_def is not None:
        cmd_def.deleteMe()
    _handlers.clear()
    _added.update({"control": None, "panel": None, "panel_created": False})
