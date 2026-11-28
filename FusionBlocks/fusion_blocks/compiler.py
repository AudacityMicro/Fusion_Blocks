"""Turn a template into an apply plan.

Pure Python. The plan is what the CAM bridge executes, in order. Each setting
comes from its single owner, so there is nothing to merge: block defaults
first, then add-on writes (they never touch the same parameter, model.normalize
guarantees it).

Plan shape::

    {
      "mode": "newSetups" | "intoSetup",
      "setupType": "MillingOperation",       # intoSetup only
      "setups": [ {"blockId", "name", "setupType", "params": [[name, expr]],
                   "models": {...} | None, "operations": [op, ...]} ],
      "operations": [op, ...]                # intoSetup only
    }
    op = {"blockId", "name", "strategy", "params": [[name, expr]], "tool": {...} | None}
"""

from . import addons as addon_mod
from . import model


class CompileError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(e["message"] for e in errors))
        self.errors = errors


def compile_template(template, resolver=None):
    """Return {"ok": True, "plan", "warnings", "notices"} or
    {"ok": False, "errors": [...], "warnings": [...]}.

    Nested template blocks are expanded first (needs ``resolver``)."""
    has_nested = any(b.get("kind") == "template" for b, _p in model.iter_blocks(template))
    if has_nested:
        if resolver is None:
            return {"ok": False, "warnings": [], "errors": [
                {"blockId": None, "message": "Nested templates need the template library."}]}
        template, errors = model.expand(template, resolver)
        if errors:
            return {"ok": False, "errors": errors, "warnings": []}
    norm = model.normalize(template)
    problems = [{"blockId": None, "message": c} for c in norm["conflicts"]] + norm["errors"]
    if problems:
        return {"ok": False, "errors": problems, "warnings": norm["warnings"]}
    t = norm["template"]
    plan = build_plan(t)
    if not plan["setups"] and not plan["operations"]:
        return {"ok": False, "errors": [{"blockId": None, "message": "Nothing to create."}],
                "warnings": norm["warnings"]}
    return {"ok": True, "plan": plan, "warnings": norm["warnings"], "notices": norm["notices"]}


def build_plan(t):
    mode = model.template_mode(t)
    plan = {"mode": mode, "setupType": t.get("setupType", model.DEFAULT_SETUP_TYPE),
            "setups": [], "operations": []}
    stock = None
    for block in t.get("stack", []):
        if not model.is_enabled(block):
            continue
        kind = block.get("kind")
        if kind == "stock":
            stock = block
        elif kind == "setup":
            plan["setups"].append(_setup_step(block, stock))
        elif kind == "toolpath" and mode == "intoSetup":
            plan["operations"].append(_operation_step(block))
    return plan


def _addon_parts(block):
    writes, extra = [], {}
    for addon in block.get("addons", []) or []:
        if not model.is_enabled(addon):
            continue
        compiled = addon_mod.compile_addon(addon)
        writes += compiled["writes"]
        extra.update(compiled["extra"])
    return writes, extra


def _defaults(block):
    return [[name, str(expr)] for name, expr in (block.get("defaults") or {}).items()]


def _setup_step(block, stock):
    params = []
    if stock is not None:
        params += addon_mod.compile_stock(stock.get("settings"))
        params += _defaults(stock)
    params += _defaults(block)
    writes, extra = _addon_parts(block)
    params += writes
    return {
        "blockId": block["id"],
        "name": model.block_label(block),
        "setupType": block.get("setupType", model.DEFAULT_SETUP_TYPE),
        "params": addon_mod.order_writes(params),
        "models": extra.get("models"),
        "wcs": extra.get("wcs"),
        "operations": [_operation_step(c) for c in block.get("stack", [])
                       if c.get("kind") == "toolpath" and model.is_enabled(c)],
    }


def _operation_step(block):
    writes, extra = _addon_parts(block)
    return {
        "blockId": block["id"],
        "name": model.block_label(block),
        "strategy": block["strategy"],
        "params": addon_mod.order_writes(_defaults(block) + writes),
        "tool": extra.get("tool"),
    }
