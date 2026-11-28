"""Template structure checks and the one-owner-per-setting rule.

Pure Python. ``normalize(template)`` is the single source of truth for
ownership; the editor calls it after every change.

Template shape (schema 1)::

    {
      "schema": 1, "id": "...", "name": "...", "version": 0,
      "setupType": "MillingOperation",       # used by toolpath-only templates
      "stack": [ block, ... ]
    }

Blocks::

    {"kind": "stock", "id", "name", "enabled", "settings": {...}, "defaults": {...}}
    {"kind": "setup", "id", "name", "enabled", "setupType", "defaults": {...},
     "addons": [addon, ...], "stack": [toolpath, ...]}
    {"kind": "toolpath", "id", "name", "enabled", "strategy", "defaults": {...},
     "addons": [addon, ...]}
    {"kind": "template", "id", "name", "enabled", "ref": "<template id>",
     "version": null | N}        # null = latest; expanded at compile time

Add-ons::

    {"id", "type", "enabled", "settings": {...}}

``defaults`` maps a Fusion parameter name to an expression string.
"""

import copy

from . import addons as addon_mod

SCHEMA = 1
DEFAULT_SETUP_TYPE = "MillingOperation"
TOP_LEVEL_KINDS = ("stock", "setup", "toolpath", "template")


def new_template(name="Untitled", setup_type=DEFAULT_SETUP_TYPE):
    return {"schema": SCHEMA, "id": "", "name": name, "version": 0,
            "setupType": setup_type, "stack": []}


def block_label(block):
    name = (block.get("name") or "").strip()
    if name:
        return name
    if block.get("kind") == "toolpath":
        return block.get("strategy") or "toolpath"
    if block.get("kind") == "template":
        return block.get("ref") or "template"
    return block.get("kind", "block").capitalize()


def addon_label(addon):
    entry = addon_mod.CATALOG_BY_TYPE.get(addon.get("type"))
    label = entry["label"] if entry else addon.get("type", "add-on")
    if addon.get("type") == "override":
        param = (addon.get("settings") or {}).get("param")
        if param:
            label = "Override {}".format(param)
    return label


def is_enabled(obj):
    return obj.get("enabled", True) is not False


class _Result:
    def __init__(self):
        self.owners = {}
        self.conflicts = []
        self.notices = []
        self.errors = []
        self.warnings = []

    def error(self, block, message):
        self.errors.append({"blockId": block.get("id") if block else None, "message": message})

    def warn(self, block, message):
        self.warnings.append({"blockId": block.get("id") if block else None, "message": message})


def iter_blocks(template):
    """Yield (block, parent_setup_or_None) for every block, in stack order."""
    for block in template.get("stack", []):
        yield block, None
        if block.get("kind") == "setup":
            for child in block.get("stack", []):
                yield child, block


def template_mode(template, resolver=None):
    """"newSetups" if the template creates setups, else "intoSetup".

    Nested template blocks count when a resolver is given: one that creates
    setups makes the parent create setups too.
    """
    kinds = {b.get("kind") for b in template.get("stack", [])}
    if kinds & {"setup", "stock"}:
        return "newSetups"
    if resolver is not None and "template" in kinds:
        expanded, _errors = expand(template, resolver)
        if {b.get("kind") for b in expanded.get("stack", [])} & {"setup", "stock"}:
            return "newSetups"
    return "intoSetup"


# ---------------------------------------------------------------- nesting

class _Expander:
    def __init__(self, resolver):
        self.resolver = resolver
        self.errors = []

    def error(self, owner_id, message):
        self.errors.append({"blockId": owner_id, "message": message})

    def load(self, block, seen, owner_id):
        ref = block.get("ref")
        label = block.get("name") or ref
        if not ref:
            self.error(owner_id, "Template block '{}' has no template picked.".format(label))
            return None
        if ref in seen:
            self.error(owner_id, "Template '{}' would contain itself ({}).".format(
                label, " > ".join(list(seen) + [ref])))
            return None
        try:
            return self.resolver(ref, block.get("version"))
        except Exception as e:  # noqa: BLE001 - LibraryError or anything else
            self.error(owner_id, "Template '{}': {}".format(label, e))
            return None

    def expand_list(self, blocks, seen, prefix, inside_setup, owner_id):
        """Expand template blocks in a list. Returns the new list."""
        items = []  # (original block, expanded blocks, child mode or None)
        for b in blocks:
            owner = owner_id or b.get("id")
            if b.get("kind") != "template":
                nb = copy.deepcopy(b)
                nb["id"] = prefix + str(b.get("id"))
                for a in nb.get("addons", []) or []:
                    a["id"] = prefix + str(a.get("id"))
                if nb.get("kind") == "setup":
                    nb["stack"] = self.expand_list(b.get("stack", []), seen, prefix, True, owner_id)
                items.append((b, [nb], None))
                continue
            if not is_enabled(b):
                continue
            child = self.load(b, seen, owner)
            if child is None:
                continue
            ref = b["ref"]
            child_blocks = self.expand_list(child.get("stack", []), seen + (ref,),
                                            prefix + str(b.get("id")) + "/", inside_setup, owner)
            creates = any(c.get("kind") in ("stock", "setup") for c in child_blocks)
            items.append((b, child_blocks, "newSetups" if creates else "intoSetup"))

        list_creates = any(orig.get("kind") in ("stock", "setup") or mode == "newSetups"
                           for orig, _exp, mode in items)
        out = []
        for orig, expanded, mode in items:
            label = orig.get("name") or orig.get("ref")
            owner = owner_id or orig.get("id")
            if mode == "newSetups" and inside_setup:
                self.error(owner, "Template '{}' creates setups, so it can't go inside a setup."
                           .format(label))
                continue
            if mode == "intoSetup" and not inside_setup and list_creates:
                self.error(owner, "Template '{}' has only toolpaths; put it inside a setup."
                           .format(label))
                continue
            out.extend(expanded)
        return out


def expand(template, resolver, seen=None):
    """Replace template blocks with the blocks they reference, recursively.

    Returns (expanded copy, errors). Expanded block ids are prefixed with the
    template block's id ("tb1/tp-3"), so a template used twice stays unique.
    Errors point at the outermost template block that holds the problem.
    """
    t = copy.deepcopy(template)
    start = tuple(seen or ())
    if not start and t.get("id"):
        start = (t["id"],)
    ex = _Expander(resolver)
    t["stack"] = ex.expand_list(template.get("stack", []), start, "", False, None)
    return t, ex.errors


def normalize(template, resolver=None):
    """Check a template and enforce one owner per setting.

    ``resolver(ref, version)`` loads nested templates; without it, template
    blocks are only checked for having a ref.

    Returns a dict:
      template   cleaned copy (block defaults now owned elsewhere are removed)
      owners     {blockId: [{"pattern", "ownerId", "ownerLabel"}]}
      conflicts  edits that must be refused (two owners, wrong slot, bad nesting)
      notices    what was cleaned up automatically
      errors     problems that block apply but not editing
      warnings   things worth a look
      mode       "newSetups" or "intoSetup"
    """
    t = copy.deepcopy(template)
    t.setdefault("schema", SCHEMA)
    t.setdefault("setupType", DEFAULT_SETUP_TYPE)
    t.setdefault("stack", [])
    r = _Result()
    mode = template_mode(t, resolver)

    _check_ids(t, r)
    _check_structure(t, r, mode)
    child_stock = {}
    if resolver is not None:
        _expanded, nest_errors = expand(t, resolver)
        r.errors += nest_errors
        for block in t["stack"]:
            if block.get("kind") == "template" and is_enabled(block):
                sub, _e = expand({"id": t.get("id"), "stack": [block]}, resolver)
                child_stock[block["id"]] = any(
                    b.get("kind") == "stock" and is_enabled(b) for b in sub["stack"])
    else:
        for block, _parent in iter_blocks(t):
            if block.get("kind") == "template" and not block.get("ref"):
                r.error(block, "Template block has no template picked.")

    stock = None
    for block in t["stack"]:
        kind = block.get("kind")
        if kind == "template":
            if child_stock.get(block.get("id")):
                stock = block  # the nested template brings its own stock
            continue
        if kind == "stock":
            _normalize_stock(block, r)
            stock = block if is_enabled(block) else stock
        elif kind == "setup":
            if stock is None and is_enabled(block):
                r.error(block, "Setup '{}' needs a Stock block above it.".format(block_label(block)))
            block.setdefault("setupType", t["setupType"])
            entries = []
            if stock is not None:
                label = "Stock" if stock.get("kind") == "stock" else "Stock (from {})".format(
                    block_label(stock))
                entries += [{"pattern": p, "ownerId": stock["id"], "ownerLabel": label}
                            for p in addon_mod.STOCK_OWNS]
            _normalize_owned_block(block, r, entries, "setup")
            enabled_children = [c for c in block.get("stack", []) if is_enabled(c)]
            if is_enabled(block) and not enabled_children:
                r.warn(block, "Setup '{}' has no toolpaths.".format(block_label(block)))
            for child in block.get("stack", []):
                if child.get("kind") == "toolpath":
                    _normalize_owned_block(child, r, [], "toolpath")
        elif kind == "toolpath":
            _normalize_owned_block(block, r, [], "toolpath")

    return {"template": t, "owners": r.owners, "conflicts": r.conflicts,
            "notices": r.notices, "errors": r.errors, "warnings": r.warnings,
            "mode": mode}


# ---------------------------------------------------------------- pieces

def _check_ids(t, r):
    seen = set()
    for block, _parent in iter_blocks(t):
        bid = block.get("id")
        if not bid:
            r.conflicts.append("A block has no id.")
        elif bid in seen:
            r.conflicts.append("Duplicate block id '{}'.".format(bid))
        seen.add(bid)
        for addon in block.get("addons", []) or []:
            aid = addon.get("id")
            if not aid:
                r.conflicts.append("An add-on on '{}' has no id.".format(block_label(block)))
            elif aid in seen:
                r.conflicts.append("Duplicate add-on id '{}'.".format(aid))
            seen.add(aid)


def _check_structure(t, r, mode):
    for block in t["stack"]:
        kind = block.get("kind")
        if kind not in TOP_LEVEL_KINDS:
            r.conflicts.append("Unknown block kind '{}'.".format(kind))
        elif kind == "toolpath" and mode == "newSetups":
            r.error(block, "Toolpath '{}' must be inside a setup.".format(block_label(block)))
        if kind == "setup":
            for child in block.get("stack", []):
                if child.get("kind") not in ("toolpath", "template"):
                    r.conflicts.append("Only toolpaths can go inside a setup ('{}' is a {}).".format(
                        block_label(child), child.get("kind")))
        if kind == "toolpath" and not (block.get("strategy") or "").strip():
            r.error(block, "Toolpath has no strategy.")
    for block, parent in iter_blocks(t):
        if parent is not None and block.get("kind") == "toolpath" \
                and not (block.get("strategy") or "").strip():
            r.error(block, "Toolpath has no strategy.")


def _normalize_stock(block, r):
    settings = block.get("settings") or {}
    defaults = block.setdefault("defaults", {})
    written = {name for name, _ in addon_mod.compile_stock(settings)}
    for name in list(defaults):
        if not any(addon_mod.pattern_matches(p, name) for p in addon_mod.STOCK_OWNS):
            r.error(block, "Stock can only set stock parameters; '{}' is not one.".format(name))
        elif name in written:
            del defaults[name]
            r.notices.append("Cleared {} on Stock: now set by the stock settings.".format(name))


def _normalize_owned_block(block, r, entries, kind):
    """Collect owners for a setup/toolpath, refuse overlaps, clear owned defaults."""
    entries = list(entries)
    seen_slots = {}
    for addon in block.get("addons", []) or []:
        entry = addon_mod.CATALOG_BY_TYPE.get(addon.get("type"))
        if entry is None:
            r.conflicts.append("Unknown add-on type '{}'.".format(addon.get("type")))
            continue
        if kind not in entry["appliesTo"]:
            r.conflicts.append("{} can't go on a {}.".format(entry["label"], kind))
            continue
        if not entry["multiple"]:
            if entry["slot"] in seen_slots:
                r.conflicts.append("'{}' already has a {} add-on.".format(
                    block_label(block), entry["label"]))
                continue
            seen_slots[entry["slot"]] = addon
        if not is_enabled(addon):
            continue
        try:
            compiled = addon_mod.compile_addon(addon)
        except addon_mod.AddonError as e:
            r.conflicts.append(str(e))
            continue
        label = addon_label(addon)
        for pattern in compiled["owns"]:
            clash = next((e for e in entries
                          if addon_mod.patterns_overlap(e["pattern"], pattern)), None)
            if clash is not None:
                r.conflicts.append("{} on '{}' would set {}, which {} already owns.".format(
                    label, block_label(block), pattern, clash["ownerLabel"]))
                continue
            entries.append({"pattern": pattern, "ownerId": addon["id"], "ownerLabel": label})
        _check_addon_ready(addon, block, r)

    defaults = block.setdefault("defaults", {})
    for name in list(defaults):
        owner = next((e for e in entries if addon_mod.pattern_matches(e["pattern"], name)), None)
        if owner is not None:
            del defaults[name]
            r.notices.append("Cleared {} on '{}': now owned by {}.".format(
                name, block_label(block), owner["ownerLabel"]))
    r.owners[block["id"]] = entries


def _check_addon_ready(addon, block, r):
    settings = addon.get("settings") or {}
    if addon.get("type") == "tool":
        tool = settings.get("tool") or {}
        picked = tool.get("json") or (
            tool.get("library") and (tool.get("description") or tool.get("number") is not None))
        if not picked:
            r.error(block, "Tool add-on on '{}' has no tool picked.".format(block_label(block)))
    if addon.get("type") == "override" and not (settings.get("param") or "").strip():
        r.warn(block, "A parameter override on '{}' has no parameter.".format(block_label(block)))
