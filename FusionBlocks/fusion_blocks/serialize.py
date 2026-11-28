"""Turn Fusion CAM parameters into plain JSON-able dicts.

Duck-typed on purpose: it reads attributes and the ``objectType`` string
instead of using isinstance on adsk classes, so it is testable without Fusion.

Note: numeric ``value`` fields are in Fusion's internal units (lengths in cm,
angles in radians). ``expression`` keeps the user's units and is what we store
in templates.
"""

SCALAR_KINDS = {
    "BooleanParameterValue": "boolean",
    "FloatParameterValue": "float",
    "IntegerParameterValue": "integer",
    "StringParameterValue": "string",
}
CHOICE_KIND = {"ChoiceParameterValue": "choice"}
GEOMETRY_KINDS = {
    "CadObjectParameterValue": "geometry",
    "CadContours2dParameterValue": "geometry",
    "CadMachineAvoidGroupsParameterValue": "geometry",
}
FLAG_ATTRS = ("isEditable", "isEnabled", "isVisible")

import math  # noqa: E402


def safe_get(obj, attr, default=None):
    """getattr that also swallows errors raised by Fusion property getters."""
    try:
        return getattr(obj, attr)
    except Exception:  # noqa: BLE001
        return default


def short_type(object_type):
    """'adsk::cam::FloatParameterValue' -> 'FloatParameterValue'."""
    if not object_type:
        return ""
    return str(object_type).split("::")[-1]


def to_jsonable(value):
    """Keep primitives, turn lists into lists, anything else into str.

    NaN and infinity become None: browsers reject them in JSON.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    return str(value)


def iter_collection(collection):
    """Iterate a Fusion collection (count/item) or any Python iterable."""
    if collection is None:
        return
    count = safe_get(collection, "count")
    if isinstance(count, int) and hasattr(collection, "item"):
        for i in range(count):
            yield collection.item(i)
    else:
        for item in collection:
            yield item


def choices_of(value_obj, debug=None):
    """Return [{'name', 'value'}] for a ChoiceParameterValue, or None.

    Fusion's Python API returns out-parameters as a tuple after the return
    value: (success, names, values). Some builds drop the success flag, so
    accept (names, values) too. ``debug``, if given, receives what happened.
    """
    try:
        res = value_obj.getChoices()
    except Exception as e:  # noqa: BLE001
        if debug is not None:
            debug["choicesError"] = "{}: {}".format(type(e).__name__, e)
        return None
    names = values = None
    if isinstance(res, (tuple, list)):
        if len(res) == 3:
            ok, names, values = res
            if ok is False:
                names = values = None
        elif len(res) == 2:
            names, values = res
    if names is None or values is None:
        if debug is not None:
            debug["choicesError"] = "unexpected getChoices() result: {!r}".format(res)[:300]
        return None
    return [{"name": to_jsonable(n), "value": unquote(to_jsonable(v))}
            for n, v in zip(list(names), list(values))]


def unquote(value):
    """Fusion lists choice values as expressions ("'from top'"); store them bare."""
    if isinstance(value, str) and len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("\\'", "'")
    return value


def classify(value_obj):
    vtype = short_type(safe_get(value_obj, "objectType", ""))
    for table in (SCALAR_KINDS, CHOICE_KIND, GEOMETRY_KINDS):
        if vtype in table:
            return vtype, table[vtype]
    return vtype, "other"


def serialize_parameter(param):
    out = {
        "name": to_jsonable(safe_get(param, "name")),
        "title": to_jsonable(safe_get(param, "title")),
        "expression": to_jsonable(safe_get(param, "expression")),
    }
    for flag in FLAG_ATTRS:
        flag_value = safe_get(param, flag)
        if isinstance(flag_value, bool):
            out[flag] = flag_value

    value_obj = safe_get(param, "value")
    if value_obj is None:
        out["valueType"] = ""
        out["kind"] = "unknown"
        return out

    vtype, kind = classify(value_obj)
    out["valueType"] = vtype
    out["kind"] = kind
    if kind in ("boolean", "float", "integer", "string", "choice"):
        out["value"] = to_jsonable(safe_get(value_obj, "value"))
    if kind == "choice":
        out["choices"] = choices_of(value_obj, out)
    return out


def serialize_parameters(params):
    """Serialize a CAMParameters collection, sorted by name."""
    items = [serialize_parameter(p) for p in iter_collection(params)]
    items.sort(key=lambda d: (d.get("name") or ""))
    return items
