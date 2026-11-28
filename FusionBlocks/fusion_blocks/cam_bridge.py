"""The only module that talks to Fusion's CAM API.

Milestone 1: read-only introspection. Nothing here changes the document.
Every function runs on Fusion's main thread (see main_thread.py) and returns
plain JSON-able data.
"""

import adsk.cam
import adsk.core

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
