"""Turn existing Fusion setups/operations into blocks.

Pure Python: works on serialized parameter dumps (see serialize.py), so it is
testable without Fusion. A captured block keeps only the values that differ
from Fusion's defaults for that strategy or setup type; everything else stays
at Fusion defaults.
"""

import re
import uuid

from . import addons as addon_mod

SKIP_KINDS = {"geometry", "unknown", "other"}
TOOL_PREFIX = "tool_"
# Parameters Fusion lists but refuses to set through the API.
API_UNAVAILABLE = {"includeSetupModel", "overrideModel"}
# Per-toolpath cutting data that lives in tool_* parameters.
CUTTING_RE = re.compile(r"^tool_(spindleSpeed|rampSpindleSpeed|surfaceSpeed|feed\w*|coolant|"
                        r"stepdown|stepover)$")


def _literal(p):
    """The expression to store for a captured parameter.

    Choice and boolean parameters sometimes hold Fusion's own formulas
    ("(true) ? 'rest' : ..."), which Fusion then refuses to take back. Store
    their current value instead.
    """
    expr = p.get("expression")
    if p.get("kind") == "choice" and addon_mod.is_formula(expr) and p.get("value") is not None:
        return addon_mod.quote(p["value"])
    if p.get("kind") == "boolean" and addon_mod.is_formula(expr) and isinstance(p.get("value"), bool):
        return "true" if p["value"] else "false"
    return expr


def new_id(prefix):
    return "{}-{}".format(prefix, uuid.uuid4().hex[:6])


def _same(a, b):
    return (a or "").replace(" ", "") == (b or "").replace(" ", "")


def diff_defaults(current, defaults, include=None, exclude=None):
    """{name: expression} for editable parameters whose expression differs.

    current / defaults: lists of serialized parameters.
    include(name) / exclude(name): optional filters.
    Parameters that are read-only, disabled or hidden in ``current`` are
    skipped: they are either computed or switched off by another setting.
    """
    default_expr = {p["name"]: p.get("expression") for p in defaults}
    out = {}
    for p in current:
        name = p.get("name")
        if not name or p.get("kind") in SKIP_KINDS:
            continue
        if p.get("isEditable") is False or p.get("isEnabled") is False or p.get("isVisible") is False:
            continue
        if name in API_UNAVAILABLE:
            continue
        if include and not include(name):
            continue
        if exclude and exclude(name):
            continue
        if name not in default_expr:
            continue  # not settable on a fresh input; leave it to Fusion
        expr = p.get("expression")
        if expr is None or _same(expr, default_expr[name]):
            continue
        out[name] = _literal(p)
    return dict(sorted(out.items()))


def cutting_data(params):
    """The operation's feeds, speeds, coolant and stepdown, as expressions.

    Kept as Fusion's own formulas (feed = chip load x rpm x flutes) so the
    relationships survive; the Tool add-on writes plain values first.
    """
    out = {}
    for p in params:
        name = p.get("name") or ""
        if not CUTTING_RE.match(name) or p.get("expression") is None:
            continue
        if p.get("isEditable") is False or p.get("isEnabled") is False:
            continue
        out[name] = _literal(p)
    return dict(sorted(out.items()))


_IDENT_RE = re.compile(r"^\s*(tool_\w+)\s*$")


def _pin_readonly_tool_refs(defaults, params):
    """Replace "tool_x" with tool_x's own plain value when tool_x is read-only.

    Some toolpath values are just a reference to a tool value
    (maximumStepdown = tool_stepdown). When that tool value is read-only on the
    operation (it comes from the preset stored with the operation), a rebuilt
    operation may not get the same value, so pin the number instead.
    """
    by_name = {p.get("name"): p for p in params}
    for name, expr in list(defaults.items()):
        m = _IDENT_RE.match(str(expr or ""))
        if not m:
            continue
        ref = by_name.get(m.group(1))
        if not ref or ref.get("isEditable") is not False:
            continue
        ref_expr = ref.get("expression")
        if ref_expr and not addon_mod.is_formula(ref_expr):
            defaults[name] = ref_expr
    return defaults


def toolpath_block(op_dump, default_dump, tool_pick=None):
    """A toolpath block from an operation dump and its strategy's default dump."""
    defaults = diff_defaults(op_dump["parameters"], default_dump["parameters"],
                             exclude=lambda n: n.startswith(TOOL_PREFIX))
    defaults = _pin_readonly_tool_refs(defaults, op_dump["parameters"])
    block = {
        "kind": "toolpath",
        "id": new_id("tp"),
        "name": op_dump.get("name") or op_dump.get("strategy"),
        "enabled": True,
        "strategy": op_dump["strategy"],
        "defaults": defaults,
        "addons": [],
    }
    if tool_pick:
        pick = dict(tool_pick)
        cutting = cutting_data(op_dump["parameters"])
        if cutting:
            pick["cutting"] = cutting
        block["addons"].append({"id": new_id("tool"), "type": "tool", "enabled": True,
                                "settings": {"tool": pick}})
    return block


def _is_stock_param(name):
    return any(addon_mod.pattern_matches(p, name) for p in addon_mod.STOCK_OWNS)


def _bare(expr):
    text = str(expr or "")
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] == "'" else text


def wcs_addon(current, wcs_defaults, axes=None):
    """A WCS add-on from a setup's wcs_* values.

    wcs_defaults: the wcs_* values that differ from Fusion's defaults.
    axes: {"zAxis": "+Y", ...} model directions read from the axis picks.
    """
    by_name = {p.get("name"): p for p in current}
    remaining = dict(wcs_defaults)
    settings = {}
    for key, param in (("orientation", "wcs_orientation_mode"), ("origin", "wcs_origin_mode"),
                       ("boxPoint", "wcs_origin_boxPoint")):
        if param in remaining:
            settings[key] = _bare(remaining.pop(param))
    if axes:
        settings.update(axes)
        if "orientation" not in settings and "wcs_orientation_mode" in by_name:
            settings["orientation"] = _bare(by_name["wcs_orientation_mode"].get("expression"))
    for letter in "XYZ":
        param = "wcs_orientation_flip" + letter
        flip = by_name.get(param, {}).get("value")
        remaining.pop(param, None)
        settings["flip" + letter] = bool(flip) if isinstance(flip, bool) else False
    if remaining:
        settings["params"] = remaining
    return {"id": new_id("wcs"), "type": "wcs", "enabled": True, "settings": settings}


def setup_blocks(setup_dump, default_dump, setup_type, toolpaths, axes=None):
    """[stock block, setup block] from a setup dump and SetupInput defaults.

    axes: optional {"zAxis": "+Y", ...} read from the setup's axis picks.
    """
    current, defaults = setup_dump["parameters"], default_dump["parameters"]
    stock_defaults = diff_defaults(current, defaults, include=_is_stock_param)
    setup_defaults = diff_defaults(current, defaults, exclude=_is_stock_param)
    wcs_defaults = {k: v for k, v in setup_defaults.items() if k.startswith("wcs_")}
    setup_defaults = {k: v for k, v in setup_defaults.items() if not k.startswith("wcs_")}
    stock = {"kind": "stock", "id": new_id("stock"), "name": "Stock", "enabled": True,
             "settings": {}, "defaults": stock_defaults}
    setup = {
        "kind": "setup",
        "id": new_id("setup"),
        "name": setup_dump.get("name") or "Setup",
        "enabled": True,
        "setupType": setup_type,
        "defaults": setup_defaults,
        "addons": [{"id": new_id("model"), "type": "model", "enabled": True,
                    "settings": {"mode": "visible"}}]
                  + ([wcs_addon(current, wcs_defaults, axes)] if (wcs_defaults or axes) else []),
        "stack": list(toolpaths),
    }
    return [stock, setup]
