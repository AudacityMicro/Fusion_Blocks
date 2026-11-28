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
    """Keep primitives, turn lists into lists, anything else into str."""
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


def choices_of(value_obj):
    """Return [{'name', 'value'}] for a ChoiceParameterValue, or None."""
    try:
        res = value_obj.getChoices()
    except Exception:  # noqa: BLE001
        return None
    # Python API returns (success, names, values)
    if isinstance(res, tuple) and len(res) == 3:
        ok, names, values = res
        if not ok:
            return None
        return [{"name": to_jsonable(n), "value": to_jsonable(v)}
                for n, v in zip(names, values)]
    return None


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
        out["choices"] = choices_of(value_obj)
    return out


def serialize_parameters(params):
    """Serialize a CAMParameters collection, sorted by name."""
    items = [serialize_parameter(p) for p in iter_collection(params)]
    items.sort(key=lambda d: (d.get("name") or ""))
    return items
