"""Add-on catalog: what each add-on looks like and which parameters it owns.

Pure Python. The catalog is sent to the editor (fields drive the Inspector
form) and ``compile_addon`` turns one add-on's settings into:

- ``owns``: parameter names it owns. A name ending in ``*`` is a prefix
  (``tool_*``). Names starting with ``@`` are pseudo-parameters for things that
  are not CAM parameters (the tool object, the model bodies).
- ``writes``: ordered ``[name, expression]`` pairs to set on the Fusion object.
- ``extra``: non-parameter instructions (tool to pick, bodies to use).

Parameter names come from Fusion's own parameter lists. Where a choice list is
needed the field is ``paramChoice``: the editor reads the real choices from the
live parameter dump, so we never hard-code Fusion's choice values. Names marked
"verify" below should be checked against a Milestone 1 dump; a wrong name only
produces a warning at apply time, never a crash.
"""

HEIGHTS = (
    ("clearance", "Clearance"),
    ("retract", "Retract"),
    ("feed", "Feed"),
    ("top", "Top"),
    ("bottom", "Bottom"),
)


def quote(value):
    """Fusion string/choice expressions are single-quoted."""
    text = str(value)
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text
    return "'" + text.replace("'", "\\'") + "'"


def _bool_expr(value):
    return "true" if value else "false"


def _set(value):
    return value is not None and value != ""


# ---------------------------------------------------------------- catalog

def _heights_fields():
    fields = []
    for key, label in HEIGHTS:
        fields.append({"key": key + "_on", "label": "Set " + label.lower() + " height",
                       "kind": "bool", "default": key == "bottom"})
        fields.append({"key": key + "_mode", "label": label + " from", "kind": "paramChoice",
                       "param": key + "Height_mode", "showIf": key + "_on"})
        fields.append({"key": key + "_offset", "label": label + " offset", "kind": "expr",
                       "default": "0 in", "showIf": key + "_on"})
    return fields


CATALOG = [
    {
        "type": "tool",
        "label": "Tool",
        "slot": "tool",
        "appliesTo": ["toolpath"],
        "multiple": False,
        "description": "Pick a tool from a library and a feeds/speeds preset.",
        "fields": [
            {"key": "tool", "label": "Tool", "kind": "tool"},
        ],
    },
    {
        "type": "heights",
        "label": "Heights",
        "slot": "heights",
        "appliesTo": ["toolpath"],
        "multiple": False,
        "description": "Clearance, retract, feed, top and bottom heights.",
        "fields": _heights_fields(),
    },
    {
        "type": "wcs",
        "label": "WCS",
        "slot": "wcs",
        "appliesTo": ["setup"],
        "multiple": False,
        "description": "Work coordinate system orientation and origin.",
        "fields": [
            # verify: wcs_* names against a setup dump
            {"key": "orientation", "label": "Orientation", "kind": "paramChoice",
             "param": "wcs_orientation_mode"},
            {"key": "origin", "label": "Origin", "kind": "paramChoice", "param": "wcs_origin_mode"},
            {"key": "boxPoint", "label": "Box point", "kind": "paramChoice",
             "param": "wcs_origin_boxPoint"},
            {"key": "flipZ", "label": "Flip Z", "kind": "bool", "default": False},
            {"key": "flipX", "label": "Flip X", "kind": "bool", "default": False},
        ],
    },
    {
        "type": "model",
        "label": "Model",
        "slot": "model",
        "appliesTo": ["setup"],
        "multiple": False,
        "description": "Which bodies are the part.",
        "fields": [
            {"key": "mode", "label": "Bodies", "kind": "choice", "default": "visible",
             "choices": [{"value": "visible", "name": "All visible bodies"},
                         {"value": "pattern", "name": "Bodies matching a name pattern"}]},
            {"key": "pattern", "label": "Name pattern", "kind": "text", "default": "*",
             "showIf": "mode=pattern"},
        ],
    },
    {
        "type": "override",
        "label": "Parameter override",
        "slot": "override",
        "appliesTo": ["toolpath", "setup"],
        "multiple": True,
        "description": "Own one Fusion parameter by name.",
        "fields": [
            {"key": "param", "label": "Parameter", "kind": "paramName"},
            {"key": "expression", "label": "Value", "kind": "paramValue", "for": "param"},
        ],
    },
]

CATALOG_BY_TYPE = {entry["type"]: entry for entry in CATALOG}

# Stock is a block, not an add-on, but it owns setup parameters the same way.
STOCK_OWNS = ["job_stock*"]  # verify against a setup dump
STOCK_FIELDS = [
    {"key": "mode", "label": "Stock mode", "kind": "paramChoice", "param": "job_stockMode"},
    {"key": "offsetSides", "label": "Side offset", "kind": "expr", "default": ""},
    {"key": "offsetTop", "label": "Top offset", "kind": "expr", "default": ""},
    {"key": "offsetBottom", "label": "Bottom offset", "kind": "expr", "default": ""},
]


def catalog():
    return {"addons": CATALOG, "stockFields": STOCK_FIELDS, "stockOwns": STOCK_OWNS}


def defaults_for(addon_type):
    entry = CATALOG_BY_TYPE[addon_type]
    return {f["key"]: f["default"] for f in entry["fields"] if "default" in f}


# ---------------------------------------------------------------- compile

class AddonError(ValueError):
    pass


def compile_addon(addon):
    """Return {"owns": [...], "writes": [[name, expr], ...], "extra": {...}}."""
    addon_type = addon.get("type")
    settings = dict(defaults_for(addon_type)) if addon_type in CATALOG_BY_TYPE else {}
    settings.update(addon.get("settings") or {})
    fn = _COMPILERS.get(addon_type)
    if fn is None:
        raise AddonError("Unknown add-on type: {}".format(addon_type))
    return fn(settings)


def _compile_tool(s):
    tool = s.get("tool") or {}
    return {"owns": ["@tool", "tool_*"], "writes": [], "extra": {"tool": tool}}


def _compile_heights(s):
    owns, writes = [], []
    for key, _label in HEIGHTS:
        if not s.get(key + "_on"):
            continue
        mode_param, offset_param = key + "Height_mode", key + "Height_offset"
        owns += [mode_param, offset_param]
        if _set(s.get(key + "_mode")):
            writes.append([mode_param, quote(s[key + "_mode"])])
        if _set(s.get(key + "_offset")):
            writes.append([offset_param, str(s[key + "_offset"])])
    return {"owns": owns, "writes": writes, "extra": {}}


def _compile_wcs(s):
    writes = []
    if _set(s.get("orientation")):
        writes.append(["wcs_orientation_mode", quote(s["orientation"])])
    if _set(s.get("origin")):
        writes.append(["wcs_origin_mode", quote(s["origin"])])
    if _set(s.get("boxPoint")):
        writes.append(["wcs_origin_boxPoint", quote(s["boxPoint"])])
    writes.append(["wcs_orientation_flipZ", _bool_expr(s.get("flipZ"))])
    writes.append(["wcs_orientation_flipX", _bool_expr(s.get("flipX"))])
    return {"owns": ["wcs_*"], "writes": writes, "extra": {}}


def _compile_model(s):
    mode = s.get("mode") or "visible"
    models = {"mode": mode}
    if mode == "pattern":
        models["pattern"] = s.get("pattern") or "*"
    return {"owns": ["@models"], "writes": [], "extra": {"models": models}}


def _compile_override(s):
    param = (s.get("param") or "").strip()
    if not param:
        return {"owns": [], "writes": [], "extra": {}}
    writes = [[param, str(s["expression"])]] if _set(s.get("expression")) else []
    return {"owns": [param], "writes": writes, "extra": {}}


_COMPILERS = {
    "tool": _compile_tool,
    "heights": _compile_heights,
    "wcs": _compile_wcs,
    "model": _compile_model,
    "override": _compile_override,
}


def compile_stock(settings):
    """Stock block settings -> setup parameter writes."""
    s = settings or {}
    writes = []
    if _set(s.get("mode")):
        writes.append(["job_stockMode", quote(s["mode"])])
    offsets = [("offsetSides", "job_stockOffsetSides"), ("offsetTop", "job_stockOffsetTop"),
               ("offsetBottom", "job_stockOffsetBottom")]
    if any(_set(s.get(k)) for k, _ in offsets):
        writes.append(["job_stockOffsetMode", quote("simple")])
        for key, param in offsets:
            if _set(s.get(key)):
                writes.append([param, str(s[key])])
    return writes


# ---------------------------------------------------------------- patterns

def pattern_matches(pattern, name):
    if pattern.endswith("*"):
        return name.startswith(pattern[:-1])
    return pattern == name


def patterns_overlap(a, b):
    if a.endswith("*") and b.endswith("*"):
        pa, pb = a[:-1], b[:-1]
        return pa.startswith(pb) or pb.startswith(pa)
    if a.endswith("*"):
        return pattern_matches(a, b)
    if b.endswith("*"):
        return pattern_matches(b, a)
    return a == b
