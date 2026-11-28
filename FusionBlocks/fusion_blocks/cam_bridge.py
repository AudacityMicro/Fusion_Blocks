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

from . import capture, serialize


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


def _tool_identity(tool):
    desc, _ = _tool_param(tool, "tool_description")
    num, _ = _tool_param(tool, "tool_number")
    _dia, dia_expr = _tool_param(tool, "tool_diameter")
    flutes, _ = _tool_param(tool, "tool_numberOfFlutes")
    return desc, num, dia_expr, flutes


def _preset_names(tool):
    return [serialize.safe_get(p, "name") for p in serialize.iter_collection(tool.presets)]


def _resolve_tool(spec):
    """Find the tool and preset for a Tool add-on pick. Returns (tool, preset, warnings).

    A library can hold several tools with the same number and description
    (e.g. one per preset set), so the pick stores the tool's index too. The
    index is used when the tool there still matches; otherwise the best match
    by description, number, diameter and preset is used.
    """
    want_desc, want_num = spec.get("description"), spec.get("number")
    want_dia, want_preset = spec.get("diameter"), spec.get("preset")
    want_flutes = spec.get("flutes")
    match, warnings = None, []

    if spec.get("json"):
        # An exact copy of the tool, captured from an operation.
        try:
            match = adsk.cam.Tool.createFromJson(spec["json"])
        except Exception as e:  # noqa: BLE001
            warnings.append("Could not rebuild the embedded tool ({}); looking it up instead."
                            .format(e))
    if match is not None:
        return match, _find_preset(match, want_preset, want_desc, warnings), warnings

    lib = _library_at(spec.get("library") or DOCUMENT_LIBRARY_URL)
    tools = list(serialize.iter_collection(lib))

    def matches(tool):
        desc, num, dia, flutes = _tool_identity(tool)
        return (desc == want_desc and (want_num is None or num == want_num)
                and (not want_dia or dia == want_dia)
                and (want_flutes is None or flutes == want_flutes))

    index = spec.get("index")
    if isinstance(index, int) and 0 <= index < len(tools) and matches(tools[index]):
        match = tools[index]
    else:
        candidates = [t for t in tools if matches(t)]
        if want_preset:
            with_preset = [t for t in candidates if want_preset in _preset_names(t)]
            candidates = with_preset or candidates
        if candidates:
            match = candidates[0]
            if len(candidates) > 1:
                warnings.append("Several tools match '{}' (#{}); used the first.".format(
                    want_desc, want_num))
    if match is None:
        raise BridgeError("Tool '{}' (#{}) not found in {}.".format(
            want_desc, want_num, spec.get("library")))
    return match, _find_preset(match, want_preset, want_desc, warnings), warnings


def _find_preset(tool, want_preset, want_desc, warnings):
    if not want_preset:
        return None
    for p in serialize.iter_collection(tool.presets):
        if serialize.safe_get(p, "name") == want_preset:
            return p
    warnings.append("Preset '{}' not found on tool '{}'; using tool defaults.".format(
        want_preset, want_desc))
    return None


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
            warnings = finish()
            if s.get("wcs"):
                warnings += _apply_wcs_axes(holder["setup"], s["wcs"])
            return warnings

        if not run("setup", setup_step, make_setup):
            return report
        for step in setup_step["operations"]:
            if not run("operation", step,
                       lambda s=step: _create_operation(holder["setup"], s, generate)[1]):
                return report
    return report


# ======================================================================
# Milestone 3: import existing setups and operations as blocks
# ======================================================================

_type_names_cache = {}


def _setup_type_name(setup):
    if not _type_names_cache:
        _type_names_cache.update(_operation_type_names())
    return _type_names_cache.get(setup.operationType, "MillingOperation")


def _tool_pick_for(op):
    """Describe an operation's tool as a Tool add-on pick (document library)."""
    tool = serialize.safe_get(op, "tool")
    if tool is None:
        return None
    identity = _tool_identity(tool)
    desc, num, dia, flutes = identity
    if not desc and num is None:
        return None
    preset = serialize.safe_get(serialize.safe_get(op, "toolPreset"), "name")
    index = None
    try:
        for i, t in enumerate(serialize.iter_collection(_cam().documentToolLibrary)):
            if _tool_identity(t) == identity and (not preset or preset in _preset_names(t)):
                index = i
                break
    except Exception:  # noqa: BLE001
        pass
    pick = {"library": DOCUMENT_LIBRARY_URL, "index": index, "description": desc,
            "number": num, "diameter": dia, "flutes": flutes, "preset": preset}
    try:
        pick["json"] = tool.toJson()  # exact copy, including local edits
    except Exception:  # noqa: BLE001
        pass
    return pick


def _capture_op(setup, op):
    strategy = _operation_strategy_name(op)
    op_dump = {"name": op.name, "strategy": strategy,
               "parameters": serialize.serialize_parameters(op.parameters)}
    try:
        default_input = setup.operations.createInput(strategy)
    except Exception as e:  # noqa: BLE001
        raise BridgeError("Can't read defaults for '{}' ({}): {}".format(op.name, strategy, e))
    default_dump = {"parameters": serialize.serialize_parameters(default_input.parameters)}
    return capture.toolpath_block(op_dump, default_dump, _tool_pick_for(op))


def capture_operation(setup_index, operation_index):
    setup = _setup(setup_index)
    ops = setup.allOperations
    if not isinstance(operation_index, int) or not 0 <= operation_index < ops.count:
        raise BridgeError("Operation index {} is out of range.".format(operation_index))
    return {"block": _capture_op(setup, ops.item(operation_index))}


def capture_selected_operation():
    selections = _app().userInterface.activeSelections
    for sel in serialize.iter_collection(selections):
        op = adsk.cam.Operation.cast(sel.entity)
        if op is not None:
            return {"block": _capture_op(op.parentSetup, op)}
    raise BridgeError("Select one operation in the Fusion browser first.")


def capture_setup(setup_index):
    """Stock + Setup blocks (with all its toolpaths) from an existing setup."""
    setup = _setup(setup_index)
    setup_type = _setup_type_name(setup)
    warnings, toolpaths = [], []
    for op in serialize.iter_collection(setup.allOperations):
        try:
            toolpaths.append(_capture_op(setup, op))
        except BridgeError as e:
            warnings.append(str(e))
    setup_dump = {"name": setup.name, "parameters": serialize.serialize_parameters(setup.parameters)}
    default_dump = setup_type_parameters(setup_type)
    axes = {}
    for key, letter in addon_axes():
        param = setup.parameters.itemByName("wcs_orientation_axis" + letter)
        if param is None or not serialize.safe_get(param, "isEnabled", True):
            continue
        entities = _selection_entities(param)
        if not entities:
            continue
        direction = _principal_direction(entities[0])
        if direction:
            axes[key] = direction
        else:
            warnings.append("WCS {} axis is picked on geometry that isn't along a model axis; "
                            "set it in the WCS add-on.".format(letter))
    blocks = capture.setup_blocks(setup_dump, default_dump, setup_type, toolpaths, axes)
    return {"blocks": blocks, "warnings": warnings}


def addon_axes():
    from . import addons as addon_mod
    return addon_mod.WCS_AXES


def _selection_entities(param):
    """Entities picked in a selection parameter (CadObjectParameterValue)."""
    value = serialize.safe_get(param, "value")
    items = serialize.safe_get(value, "value")
    if items is None:
        return []
    try:
        return [e for e in items if e is not None]
    except TypeError:
        return [items]


def _principal_direction(entity):
    """"+X"/"-Y"/... for an axis, a straight edge or a planar face along a model axis."""
    vec = None
    axis = adsk.fusion.ConstructionAxis.cast(entity)
    edge = adsk.fusion.BRepEdge.cast(entity)
    face = adsk.fusion.BRepFace.cast(entity)
    try:
        if axis is not None:
            vec = axis.geometry.direction
        elif edge is not None:
            line = adsk.core.Line3D.cast(edge.geometry)
            if line is not None:
                vec = line.startPoint.vectorTo(line.endPoint)
        elif face is not None:
            ok, normal = face.evaluator.getNormalAtPoint(face.pointOnFace)
            if ok:
                vec = normal
    except Exception:  # noqa: BLE001
        vec = None
    if vec is None:
        return None
    comps = [vec.x, vec.y, vec.z]
    length = sum(c * c for c in comps) ** 0.5
    if length == 0:
        return None
    comps = [c / length for c in comps]
    i = max(range(3), key=lambda k: abs(comps[k]))
    if abs(comps[i]) < 0.999:
        return None
    return ("+" if comps[i] > 0 else "-") + "XYZ"[i]


def _apply_wcs_axes(setup, wcs):
    """Select origin axes for the WCS axis parameters and set the flips."""
    warnings = []
    design = adsk.fusion.Design.cast(
        _app().activeDocument.products.itemByProductType("DesignProductType"))
    root = design.rootComponent if design else None
    if root is None:
        return ["No design found for WCS axes."]
    origin_axes = {"X": root.xConstructionAxis, "Y": root.yConstructionAxis,
                   "Z": root.zConstructionAxis}
    for axis_param, direction in (wcs.get("axes") or {}).items():
        letter = axis_param[-1]
        param = setup.parameters.itemByName(axis_param)
        flip_param = setup.parameters.itemByName("wcs_orientation_flip" + letter)
        if param is None:
            warnings.append("Unknown parameter '{}' (skipped).".format(axis_param))
            continue
        try:
            param.value.value = [origin_axes[direction[-1]]]
        except Exception as e:  # noqa: BLE001
            warnings.append("Could not pick the {} axis ({}): {}".format(letter, direction, e))
            continue
        want_flip = bool((wcs.get("flips") or {}).get("wcs_orientation_flip" + letter))
        flip = want_flip != (direction[0] == "-")
        if flip_param is not None:
            try:
                flip_param.expression = "true" if flip else "false"
            except Exception as e:  # noqa: BLE001
                warnings.append("Could not set {} flip: {}".format(letter, e))
    return warnings
