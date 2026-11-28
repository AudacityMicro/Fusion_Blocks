"""The only module that talks to Fusion's CAM API.

Milestone 1: read-only introspection. Nothing here changes the document.
Every function runs on Fusion's main thread (see main_thread.py) and returns
plain JSON-able data.
"""

import contextlib
import fnmatch

import adsk.cam
import adsk.core
import adsk.fusion

from . import serialize


class BridgeError(Exception):
    """A problem the user can fix (no document, no setup, bad index...)."""


# -- helpers -------------------------------------------------------------

def _app():
    return adsk.core.Application.get()


def _cam():
    doc = _app().activeDocument
    if doc is None:
        raise BridgeError("No document is open in Fusion.")
    product = doc.products.itemByProductType("CAMProductType")
    if product is None:
        raise BridgeError(
            "The active document has no Manufacture data yet. "
            "Switch to the Manufacture workspace once, then try again.")
    return adsk.cam.CAM.cast(product)


def _operation_type_names():
    """{int value: name} for adsk.cam.OperationTypes, read at runtime."""
    names = {}
    enum = adsk.cam.OperationTypes
    for attr in dir(enum):
        if attr.startswith("_"):
            continue
        value = getattr(enum, attr)
        if isinstance(value, int):
            names[value] = attr
    return names


def _setup(setup_index):
    setups = _cam().setups
    if not isinstance(setup_index, int) or not 0 <= setup_index < setups.count:
        raise BridgeError("Setup index {} is out of range (0..{}).".format(
            setup_index, setups.count - 1))
    return setups.item(setup_index)


def _strategy_info(strategy):
    if isinstance(strategy, str):
        return {"name": strategy, "title": strategy}
    name = serialize.safe_get(strategy, "name")
    title = serialize.safe_get(strategy, "title") or name
    return {"name": serialize.to_jsonable(name), "title": serialize.to_jsonable(title)}


def _operation_strategy_name(op):
    strategy = serialize.safe_get(op, "strategy")
    if isinstance(strategy, str) or strategy is None:
        return strategy
    return serialize.safe_get(strategy, "name")


# -- API functions ---------------------------------------------------------

def status():
    app = _app()
    doc = app.activeDocument
    info = {
        "fusionVersion": serialize.safe_get(app, "version"),
        "document": serialize.safe_get(doc, "name") if doc else None,
        "hasCam": False,
        "setupCount": 0,
    }
    if doc is not None:
        product = doc.products.itemByProductType("CAMProductType")
        if product is not None:
            cam = adsk.cam.CAM.cast(product)
            info["hasCam"] = True
            info["setupCount"] = cam.setups.count
    return info


def list_setup_types():
    names = _operation_type_names()
    return [{"value": v, "name": n} for v, n in sorted(names.items())]


def list_setups():
    type_names = _operation_type_names()
    out = []
    for i, setup in enumerate(serialize.iter_collection(_cam().setups)):
        op_type = serialize.safe_get(setup, "operationType")
        out.append({
            "index": i,
            "name": serialize.safe_get(setup, "name"),
            "operationType": type_names.get(op_type, op_type),
            "operationCount": serialize.safe_get(setup.allOperations, "count", 0),
        })
    return out


def list_strategies(setup_index):
    setup = _setup(setup_index)
    strategies = setup.operations.compatibleStrategies
    out = [_strategy_info(s) for s in serialize.iter_collection(strategies)]
    out.sort(key=lambda s: (s["title"] or "").lower())
    return out


def strategy_parameters(setup_index, strategy):
    """Every parameter of a strategy, at the user's defaults.

    Uses an OperationInput, which is never added, so the document is not changed.
    """
    setup = _setup(setup_index)
    try:
        op_input = setup.operations.createInput(strategy)
    except Exception as e:  # noqa: BLE001
        raise BridgeError("Fusion refused strategy '{}': {}".format(strategy, e))
    params = serialize.serialize_parameters(op_input.parameters)
    return {"setupIndex": setup_index, "strategy": strategy,
            "count": len(params), "parameters": params}


def setup_parameters(setup_index):
    setup = _setup(setup_index)
    params = serialize.serialize_parameters(setup.parameters)
    return {"setupIndex": setup_index, "name": setup.name,
            "count": len(params), "parameters": params}


def list_operations(setup_index):
    setup = _setup(setup_index)
    out = []
    for i, op in enumerate(serialize.iter_collection(setup.allOperations)):
        out.append({
            "index": i,
            "name": serialize.safe_get(op, "name"),
            "strategy": serialize.to_jsonable(_operation_strategy_name(op)),
        })
    return out


def operation_parameters(setup_index, operation_index):
    ops = _setup(setup_index).allOperations
    if not isinstance(operation_index, int) or not 0 <= operation_index < ops.count:
        raise BridgeError("Operation index {} is out of range.".format(operation_index))
    return _operation_dump(ops.item(operation_index))


def selected_operation_parameters():
    """Dump the operation currently selected in Fusion's browser."""
    selections = _app().userInterface.activeSelections
    for sel in serialize.iter_collection(selections):
        op = adsk.cam.Operation.cast(sel.entity)
        if op is not None:
            return _operation_dump(op)
    raise BridgeError("Select one operation in the Fusion browser first.")


def _operation_dump(op):
    params = serialize.serialize_parameters(op.parameters)
    return {"name": op.name, "strategy": serialize.to_jsonable(_operation_strategy_name(op)),
            "count": len(params), "parameters": params}


# ======================================================================
# Milestone 2: type-level introspection, tools, apply
# ======================================================================

def _op_type(setup_type):
    value = getattr(adsk.cam.OperationTypes, setup_type, None)
    if not isinstance(value, int):
        raise BridgeError("Unknown setup type '{}'.".format(setup_type))
    return value


@contextlib.contextmanager
def _setup_of_type(setup_type):
    """An existing setup of this type, or a scratch one deleted afterwards.

    Strategies can only be listed from a setup, so a document without one
    gets a temporary setup for the duration of the call.
    """
    cam = _cam()
    op_type = _op_type(setup_type)
    for setup in serialize.iter_collection(cam.setups):
        if setup.operationType == op_type:
            yield setup
            return
    setup_input = cam.setups.createInput(op_type)
    try:
        setup_input.models = _resolve_models({"mode": "visible"})
    except BridgeError:
        raise BridgeError(
            "This document has no setup and no visible bodies, so Fusion can't list "
            "toolpaths. Open a part (or add a setup) and press Reload in the editor.")
    try:
        scratch = cam.setups.add(setup_input)
    except Exception as e:  # noqa: BLE001
        raise BridgeError("Fusion couldn't create a temporary setup to list toolpaths "
                          "({}). Add a setup to this document and try again.".format(e))
    try:
        yield scratch
    finally:
        try:
            scratch.deleteMe()
        except Exception:  # noqa: BLE001
            pass


NOT_TOOLPATHS = {"folder"}


def strategies_for_type(setup_type):
    with _setup_of_type(setup_type) as setup:
        strategies = setup.operations.compatibleStrategies
        out = [_strategy_info(s) for s in serialize.iter_collection(strategies)]
    out = [s for s in out if s["name"] not in NOT_TOOLPATHS]
    out.sort(key=lambda s: (s["title"] or "").lower())
    return out


def strategy_parameters_for_type(setup_type, strategy):
    with _setup_of_type(setup_type) as setup:
        try:
            op_input = setup.operations.createInput(strategy)
        except Exception as e:  # noqa: BLE001
            raise BridgeError("Fusion refused strategy '{}': {}".format(strategy, e))
        params = serialize.serialize_parameters(op_input.parameters)
    return {"setupType": setup_type, "strategy": strategy, "count": len(params),
            "parameters": params}


def setup_type_parameters(setup_type):
    """Every setup parameter at defaults, from a SetupInput (nothing is added)."""
    setup_input = _cam().setups.createInput(_op_type(setup_type))
    params = serialize.serialize_parameters(setup_input.parameters)
    # A SetupInput reports every parameter as not editable and its value as
    # "<UNSPECIFIED>" because the setup doesn't exist yet. The expressions are
    # the real defaults, so drop the misleading flags and values.
    for p in params:
        for flag in serialize.FLAG_ATTRS:
            p.pop(flag, None)
        if p.get("value") == "<UNSPECIFIED>":
            p["value"] = serialize.unquote(p.get("expression"))
    return {"setupType": setup_type, "count": len(params), "parameters": params}


# -- tools -----------------------------------------------------------------

DOCUMENT_LIBRARY_URL = "document://"
_LIBRARY_LOCATIONS = ("LocalLibraryLocation", "Fusion360LibraryLocation",
                      "CloudLibraryLocation", "NetworkLibraryLocation")


def _tool_libraries():
    return adsk.cam.CAMManager.get().libraryManager.toolLibraries


def list_tool_libraries():
    out = [{"url": DOCUMENT_LIBRARY_URL, "name": "Tools in this document", "location": "document"}]
    libs = _tool_libraries()
    for loc_name in _LIBRARY_LOCATIONS:
        loc = getattr(adsk.cam.LibraryLocations, loc_name, None)
        if loc is None:
            continue
        try:
            root = libs.urlByLocation(loc)
            pending = [root]
            depth = 0
            while pending and depth < 3:
                next_level = []
                for folder in pending:
                    for url in libs.childAssetURLs(folder):
                        out.append({"url": url.toString(), "name": url.leafName,
                                    "location": loc_name.replace("LibraryLocation", "")})
                    next_level += list(libs.childFolderURLs(folder))
                pending, depth = next_level, depth + 1
        except Exception:  # noqa: BLE001 - a location may be unavailable
            continue
    return out


def _library_at(url):
    if url == DOCUMENT_LIBRARY_URL:
        return _cam().documentToolLibrary
    lib = _tool_libraries().toolLibraryAtURL(adsk.core.URL.create(url))
    if lib is None:
        raise BridgeError("Tool library not found: {}".format(url))
    return lib


def _tool_param(tool, name):
    p = tool.parameters.itemByName(name)
    if p is None:
        return None, None
    value = serialize.safe_get(serialize.safe_get(p, "value"), "value")
    return serialize.to_jsonable(value), serialize.safe_get(p, "expression")


def list_tools(library_url):
    out = []
    for i, tool in enumerate(serialize.iter_collection(_library_at(library_url))):
        description, _ = _tool_param(tool, "tool_description")
        number, _ = _tool_param(tool, "tool_number")
        tool_type, _ = _tool_param(tool, "tool_type")
        flutes, _ = _tool_param(tool, "tool_numberOfFlutes")
        _diameter, diameter_expr = _tool_param(tool, "tool_diameter")
        presets = [serialize.safe_get(p, "name") for p in serialize.iter_collection(tool.presets)]
        out.append({"index": i, "description": description, "number": number,
                    "type": tool_type, "flutes": flutes, "diameter": diameter_expr,
                    "presets": presets})
    return out


def _resolve_tool(spec):
    """Find the tool and preset for a Tool add-on pick. Returns (tool, preset, warnings)."""
    lib = _library_at(spec.get("library"))
    want_desc, want_num = spec.get("description"), spec.get("number")
    match = None
    for tool in serialize.iter_collection(lib):
        desc, _ = _tool_param(tool, "tool_description")
        num, _ = _tool_param(tool, "tool_number")
        if desc == want_desc and (want_num is None or num == want_num):
            match = tool
            break
        if match is None and want_desc and desc == want_desc:
            match = tool
    if match is None:
        raise BridgeError("Tool '{}' (#{}) not found in {}.".format(
            want_desc, want_num, spec.get("library")))
    warnings, preset = [], None
    want_preset = spec.get("preset")
    if want_preset:
        for p in serialize.iter_collection(match.presets):
            if serialize.safe_get(p, "name") == want_preset:
                preset = p
                break
        if preset is None:
            warnings.append("Preset '{}' not found on tool '{}'; using tool defaults.".format(
                want_preset, want_desc))
    return match, preset, warnings


# -- apply -------------------------------------------------------------------

def _write_params(params, pairs):
    """Set expressions. Returns {name: problem} for each parameter not set."""
    failed = {}
    for name, expr in pairs:
        p = params.itemByName(name)
        if p is None:
            failed[name] = "Unknown parameter '{}' (skipped).".format(name)
            continue
        try:
            p.expression = expr
        except Exception as e:  # noqa: BLE001
            failed[name] = "Could not set {} = {}: {}".format(name, expr, e)
    return failed


def _write_with_retry(first_params, get_final_params, pairs):
    """Write on the input; retry failures on the created object.

    Some parameters only become settable once the setup/operation exists.
    ``get_final_params`` is called after the object is created.
    Returns a callable that does the retry and returns warning strings.
    """
    failed = _write_params(first_params, pairs)

    def finish():
        if not failed:
            return []
        retry = [pair for pair in pairs if pair[0] in failed]
        still = _write_params(get_final_params(), retry)
        return list(still.values())

    return finish


def _resolve_models(spec):
    design = adsk.fusion.Design.cast(
        _app().activeDocument.products.itemByProductType("DesignProductType"))
    if design is None:
        raise BridgeError("No design data found for picking model bodies.")
    root = design.rootComponent
    bodies = [b for b in serialize.iter_collection(root.bRepBodies)]
    for occ in serialize.iter_collection(root.allOccurrences):
        bodies += [b for b in serialize.iter_collection(occ.bRepBodies)]
    bodies = [b for b in bodies if serialize.safe_get(b, "isVisible", True)]
    if spec.get("mode") == "pattern":
        pattern = spec.get("pattern") or "*"
        bodies = [b for b in bodies if fnmatch.fnmatch(b.name, pattern)]
    if not bodies:
        raise BridgeError("No bodies matched the Model add-on ({}).".format(spec))
    return bodies


def _create_operation(setup, step, generate):
    warnings = []
    op_input = setup.operations.createInput(step["strategy"])
    if step.get("tool"):
        tool, preset, tool_warnings = _resolve_tool(step["tool"])
        warnings += tool_warnings
        op_input.tool = tool
        if preset is not None:
            op_input.toolPreset = preset
    op_input.displayName = step["name"]
    holder = {}
    finish = _write_with_retry(op_input.parameters, lambda: holder["op"].parameters,
                               step["params"])
    holder["op"] = setup.operations.add(op_input)
    warnings += finish()
    if generate:
        _cam().generateToolpath(holder["op"])
    return holder["op"], warnings


def apply_plan(plan, setup_index=None, generate=False):
    """Create setups and operations from a compiled plan.

    Stops at the first setup or operation that fails to be created. Parameter
    problems are warnings. Returns a report for the editor.
    """
    cam = _cam()
    report = {"created": [], "failed": None}

    def run(kind, step, fn):
        try:
            warnings = fn()
        except Exception as e:  # noqa: BLE001
            report["failed"] = {"kind": kind, "blockId": step["blockId"], "name": step["name"],
                                "error": str(e)}
            return False
        report["created"].append({"kind": kind, "blockId": step["blockId"],
                                  "name": step["name"], "warnings": warnings})
        return True

    if plan["mode"] == "intoSetup":
        setup = _setup(setup_index)
        expected = _op_type(plan.get("setupType", "MillingOperation"))
        if setup.operationType != expected:
            report["warning"] = "Target setup type differs from the template's setup type."
        for step in plan["operations"]:
            if not run("operation", step, lambda s=step: _create_operation(setup, s, generate)[1]):
                break
        return report

    for setup_step in plan["setups"]:
        holder = {}

        def make_setup(s=setup_step):
            setup_input = cam.setups.createInput(_op_type(s["setupType"]))
            if s.get("models"):
                setup_input.models = _resolve_models(s["models"])
            finish = _write_with_retry(setup_input.parameters,
                                       lambda: holder["setup"].parameters, s["params"])
            holder["setup"] = cam.setups.add(setup_input)
            holder["setup"].name = s["name"]
            return finish()

        if not run("setup", setup_step, make_setup):
            return report
        for step in setup_step["operations"]:
            if not run("operation", step,
                       lambda s=step: _create_operation(holder["setup"], s, generate)[1]):
                return report
    return report
