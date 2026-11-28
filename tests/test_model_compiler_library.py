import json
import os

import pytest

from fusion_blocks import addons, compiler, library, model


# ---------------------------------------------------------------- builders

def stock(bid="s1", **settings):
    return {"kind": "stock", "id": bid, "settings": settings, "defaults": {}}


def setup(bid="u1", name="Op1", stack=None, addons_=None, defaults=None, **kw):
    b = {"kind": "setup", "id": bid, "name": name, "defaults": defaults or {},
         "addons": addons_ or [], "stack": stack or []}
    b.update(kw)
    return b


def toolpath(bid="t1", strategy="adaptive2d", addons_=None, defaults=None, **kw):
    b = {"kind": "toolpath", "id": bid, "strategy": strategy, "name": "",
         "defaults": defaults or {}, "addons": addons_ or []}
    b.update(kw)
    return b


def addon(aid, type_, **settings):
    return {"id": aid, "type": type_, "settings": settings}


def tool_addon(aid="a-tool"):
    return addon(aid, "tool", tool={"library": "lib://local/mine", "description": "1/2 3FL",
                                    "number": 3, "preset": "Alu rough"})


def template(stack, **kw):
    t = model.new_template("Test")
    t["stack"] = stack
    t.update(kw)
    return t


# ---------------------------------------------------------------- addons

def test_quote():
    assert addons.quote("top 1") == "'top 1'"
    assert addons.quote("'already'") == "'already'"
    assert addons.quote("it's") == "'it\\'s'"


def test_patterns():
    assert addons.pattern_matches("tool_*", "tool_diameter")
    assert not addons.pattern_matches("tool_*", "toolpath")
    assert addons.patterns_overlap("tool_*", "tool_diameter")
    assert addons.patterns_overlap("wcs_*", "wcs_origin_*")
    assert not addons.patterns_overlap("bottomHeight_mode", "topHeight_mode")


def test_heights_only_owns_enabled_heights():
    out = addons.compile_addon(addon("h", "heights", bottom_on=True, bottom_mode="from model bottom",
                                     bottom_offset="-0.02 in", top_on=False))
    assert out["owns"] == ["bottomHeight_mode", "bottomHeight_offset"]
    assert out["writes"] == [["bottomHeight_mode", "'from model bottom'"],
                             ["bottomHeight_offset", "-0.02 in"]]


def test_heights_default_is_bottom_only():
    out = addons.compile_addon(addon("h", "heights"))
    assert out["owns"] == ["bottomHeight_mode", "bottomHeight_offset"]


def test_override_owns_its_param():
    out = addons.compile_addon(addon("o", "override", param="tolerance", expression="0.0004 in"))
    assert out == {"owns": ["tolerance"], "writes": [["tolerance", "0.0004 in"]], "extra": {}}


def test_tool_owns_tool_params_and_carries_pick():
    out = addons.compile_addon(tool_addon())
    assert "tool_*" in out["owns"] and "@tool" in out["owns"]
    assert out["extra"]["tool"]["preset"] == "Alu rough"


def test_stock_writes():
    writes = addons.compile_stock({"mode": "default", "offsetSides": "0.05 in", "offsetTop": "0.06 in"})
    assert writes == [["job_stockMode", "'default'"], ["job_stockOffsetMode", "'simple'"],
                      ["job_stockOffsetSides", "0.05 in"], ["job_stockOffsetTop", "0.06 in"]]


def test_unknown_addon_type():
    with pytest.raises(addons.AddonError):
        addons.compile_addon({"id": "x", "type": "laser"})


# ---------------------------------------------------------------- ownership

def test_addon_clears_block_default_with_notice():
    tp = toolpath(defaults={"bottomHeight_offset": "0 in", "tolerance": "0.001 in"},
                  addons_=[addon("h", "heights", bottom_on=True)])
    r = model.normalize(template([tp], setupType="MillingOperation"))
    assert r["conflicts"] == []
    cleaned = r["template"]["stack"][0]["defaults"]
    assert cleaned == {"tolerance": "0.001 in"}
    assert any("bottomHeight_offset" in n for n in r["notices"])


def test_two_addons_cannot_own_same_param():
    tp = toolpath(addons_=[addon("h", "heights", bottom_on=True),
                           addon("o", "override", param="bottomHeight_offset", expression="1 in")])
    r = model.normalize(template([tp]))
    assert len(r["conflicts"]) == 1
    assert "Heights" in r["conflicts"][0]


def test_two_overrides_same_param_conflict():
    tp = toolpath(addons_=[addon("o1", "override", param="tolerance", expression="1"),
                           addon("o2", "override", param="tolerance", expression="2")])
    assert model.normalize(template([tp]))["conflicts"]


def test_override_on_tool_param_conflicts_with_tool():
    tp = toolpath(addons_=[tool_addon(), addon("o", "override", param="tool_spindleSpeed",
                                              expression="10000 rpm")])
    r = model.normalize(template([tp]))
    assert r["conflicts"] and "Tool" in r["conflicts"][0]


def test_disabled_addon_releases_ownership():
    h = addon("h", "heights", bottom_on=True)
    h["enabled"] = False
    tp = toolpath(defaults={"bottomHeight_offset": "0 in"}, addons_=[h])
    r = model.normalize(template([tp]))
    assert r["template"]["stack"][0]["defaults"] == {"bottomHeight_offset": "0 in"}
    assert r["owners"]["t1"] == []


def test_one_addon_per_slot():
    tp = toolpath(addons_=[addon("h1", "heights"), addon("h2", "heights")])
    r = model.normalize(template([tp]))
    assert any("already has a Heights" in c for c in r["conflicts"])


def test_addon_wrong_block_kind():
    tp = toolpath(addons_=[addon("w", "wcs")])
    r = model.normalize(template([tp]))
    assert any("can't go on a toolpath" in c for c in r["conflicts"])


def test_stock_owns_setup_stock_params():
    u = setup(defaults={"job_stockOffsetSides": "1 in", "job_programName": "1001"},
              stack=[toolpath()])
    r = model.normalize(template([stock(mode="default"), u]))
    assert r["template"]["stack"][1]["defaults"] == {"job_programName": "1001"}
    owners = r["owners"]["u1"]
    assert owners[0] == {"pattern": "job_stock*", "ownerId": "s1", "ownerLabel": "Stock"}


def test_override_cannot_take_stock_param():
    u = setup(addons_=[addon("o", "override", param="job_stockMode", expression="'x'")],
              stack=[toolpath()])
    r = model.normalize(template([stock(), u]))
    assert r["conflicts"] and "Stock" in r["conflicts"][0]


def test_stock_defaults_must_be_stock_params():
    s = stock()
    s["defaults"] = {"tolerance": "1"}
    r = model.normalize(template([s, setup(stack=[toolpath()])]))
    assert any("not one" in e["message"] for e in r["errors"])


def test_setup_needs_stock_above():
    r = model.normalize(template([setup(stack=[toolpath()]), stock()]))
    assert any("needs a Stock block" in e["message"] for e in r["errors"])


def test_loose_toolpath_in_setup_template_is_error():
    r = model.normalize(template([stock(), setup(stack=[toolpath()]), toolpath("t2")]))
    assert any("must be inside a setup" in e["message"] for e in r["errors"])


def test_non_toolpath_inside_setup_is_conflict():
    r = model.normalize(template([stock(), setup(stack=[stock("s2")])]))
    assert any("Only toolpaths" in c for c in r["conflicts"])


def test_duplicate_ids_conflict():
    r = model.normalize(template([toolpath("x"), toolpath("x")]))
    assert any("Duplicate" in c for c in r["conflicts"])


def test_tool_addon_without_pick_is_error():
    tp = toolpath(addons_=[addon("a", "tool")])
    r = model.normalize(template([tp]))
    assert any("no tool picked" in e["message"] for e in r["errors"])


def test_mode_detection():
    assert model.template_mode(template([toolpath()])) == "intoSetup"
    assert model.template_mode(template([stock(), setup()])) == "newSetups"


def test_normalize_does_not_mutate_input():
    tp = toolpath(defaults={"bottomHeight_offset": "0 in"}, addons_=[addon("h", "heights")])
    t = template([tp])
    before = json.dumps(t, sort_keys=True)
    model.normalize(t)
    assert json.dumps(t, sort_keys=True) == before


# ---------------------------------------------------------------- compiler

def test_compile_into_setup():
    tp = toolpath(defaults={"tolerance": "0.001 in"},
                  addons_=[tool_addon(), addon("h", "heights", bottom_on=True,
                                               bottom_mode="from model bottom")])
    out = compiler.compile_template(template([tp]))
    assert out["ok"]
    plan = out["plan"]
    assert plan["mode"] == "intoSetup" and plan["setups"] == []
    op = plan["operations"][0]
    assert op["strategy"] == "adaptive2d"
    assert op["params"][0] == ["tolerance", "0.001 in"]
    assert ["bottomHeight_mode", "'from model bottom'"] in op["params"]
    assert op["tool"]["number"] == 3


def test_compile_new_setups_with_shared_and_new_stock():
    t = template([
        stock("s1", mode="default", offsetSides="0.05 in"),
        setup("u1", "Op1", stack=[toolpath("t1"), toolpath("t2", "contour2d")],
              addons_=[addon("w", "wcs", boxPoint="top 1"), addon("m", "model", mode="pattern",
                                                                 pattern="Part*")]),
        stock("s2", mode="previous setup"),
        setup("u2", "Op2", stack=[toolpath("t3", "face")]),
    ])
    out = compiler.compile_template(t)
    assert out["ok"], out
    s1, s2 = out["plan"]["setups"]
    assert s1["name"] == "Op1" and [o["strategy"] for o in s1["operations"]] == ["adaptive2d", "contour2d"]
    assert ["job_stockOffsetSides", "0.05 in"] in s1["params"]
    assert ["wcs_origin_boxPoint", "'top 1'"] in s1["params"]
    assert s1["models"] == {"mode": "pattern", "pattern": "Part*"}
    assert ["job_stockMode", "'previous setup'"] in s2["params"]
    assert s2["models"] is None


def test_compile_skips_disabled():
    t2 = toolpath("t2")
    t2["enabled"] = False
    out = compiler.compile_template(template([toolpath("t1"), t2]))
    assert [o["blockId"] for o in out["plan"]["operations"]] == ["t1"]


def test_compile_refuses_errors():
    out = compiler.compile_template(template([setup(stack=[toolpath()])]))
    assert not out["ok"] and "Stock" in out["errors"][0]["message"]


def test_compile_empty():
    out = compiler.compile_template(template([]))
    assert not out["ok"]


# ---------------------------------------------------------------- library

def test_library_save_versions_and_load(tmp_path):
    lib = library.Library(str(tmp_path))
    t = template([toolpath()], name="Face + Rough")
    saved = lib.save(t)
    assert saved["id"] == "face-rough" and saved["version"] == 1
    saved2 = lib.save(saved)
    assert saved2["version"] == 2
    listing = lib.list_templates()
    assert listing[0]["id"] == "face-rough" and listing[0]["versions"] == [1, 2]
    assert lib.load("face-rough")["version"] == 2
    assert lib.load("face-rough", 1)["version"] == 1
    assert os.path.isfile(os.path.join(str(tmp_path), "templates", "face-rough.v1.json"))


def test_library_refuses_conflicts(tmp_path):
    lib = library.Library(str(tmp_path))
    tp = toolpath(addons_=[addon("o1", "override", param="x", expression="1"),
                           addon("o2", "override", param="x", expression="2")])
    with pytest.raises(library.LibraryError):
        lib.save(template([tp]))


def test_library_missing(tmp_path):
    with pytest.raises(library.LibraryError):
        library.Library(str(tmp_path)).load("nope")


def test_library_ignores_bad_files(tmp_path):
    lib = library.Library(str(tmp_path))
    os.makedirs(lib.templates_dir)
    with open(os.path.join(lib.templates_dir, "broken.v1.json"), "w") as f:
        f.write("{nope")
    with open(os.path.join(lib.templates_dir, "notes.txt"), "w") as f:
        f.write("hi")
    assert lib.list_templates() == []


def test_slugify():
    assert library.slugify("Vise Op1 - Alu!") == "vise-op1-alu"
    assert library.slugify("") == "template"
