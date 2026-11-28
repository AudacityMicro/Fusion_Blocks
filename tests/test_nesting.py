import pytest

from fusion_blocks import compiler, library, model


def tp(bid, strategy="adaptive2d", **defaults):
    return {"kind": "toolpath", "id": bid, "strategy": strategy, "defaults": defaults, "addons": []}


def ref(bid, target, version=None, **kw):
    b = {"kind": "template", "id": bid, "ref": target, "version": version, "name": target}
    b.update(kw)
    return b


def stock(bid="s1"):
    return {"kind": "stock", "id": bid, "settings": {"mode": "default"}, "defaults": {}}


def setup(bid, stack, name="Op1"):
    return {"kind": "setup", "id": bid, "name": name, "defaults": {}, "addons": [], "stack": stack}


def tpl(tid, stack):
    t = model.new_template(tid)
    t["id"] = tid
    t["stack"] = stack
    return t


class Lib:
    def __init__(self, *templates):
        self.t = {x["id"]: x for x in templates}

    def __call__(self, template_id, version=None):
        if template_id not in self.t:
            raise library.LibraryError("Template '{}' not found.".format(template_id))
        return self.t[template_id]


FACE_ROUGH = tpl("face-rough", [tp("f", "face"), tp("r", "adaptive2d")])
VISE_OP = tpl("vise-op", [stock(), setup("u", [tp("c", "contour2d")])])


def test_toolpath_template_inside_setup_expands_with_prefixed_ids():
    lib = Lib(FACE_ROUGH)
    t = tpl("parent", [stock(), setup("u1", [ref("tb", "face-rough"), tp("c", "contour2d")])])
    out = compiler.compile_template(t, lib)
    assert out["ok"], out
    ops = out["plan"]["setups"][0]["operations"]
    assert [o["strategy"] for o in ops] == ["face", "adaptive2d", "contour2d"]
    assert [o["blockId"] for o in ops] == ["tb/f", "tb/r", "c"]


def test_same_template_twice_stays_unique():
    lib = Lib(FACE_ROUGH)
    t = tpl("parent", [ref("a", "face-rough"), ref("b", "face-rough")])
    out = compiler.compile_template(t, lib)
    assert out["ok"]
    assert [o["blockId"] for o in out["plan"]["operations"]] == ["a/f", "a/r", "b/f", "b/r"]


def test_setup_template_at_top_level_and_mode():
    lib = Lib(VISE_OP)
    t = tpl("parent", [ref("tb", "vise-op")])
    assert model.template_mode(t, lib) == "newSetups"
    out = compiler.compile_template(t, lib)
    assert out["ok"] and out["plan"]["mode"] == "newSetups"
    assert out["plan"]["setups"][0]["operations"][0]["blockId"] == "tb/c"


def test_setup_template_inside_setup_is_error():
    lib = Lib(VISE_OP)
    t = tpl("parent", [stock(), setup("u1", [ref("tb", "vise-op")])])
    r = model.normalize(t, lib)
    assert any("can't go inside a setup" in e["message"] and e["blockId"] == "tb" for e in r["errors"])
    assert not compiler.compile_template(t, lib)["ok"]


def test_toolpath_template_loose_in_setup_template_is_error():
    lib = Lib(FACE_ROUGH)
    t = tpl("parent", [stock(), setup("u1", [tp("x")]), ref("tb", "face-rough")])
    r = model.normalize(t, lib)
    assert any("put it inside a setup" in e["message"] for e in r["errors"])


def test_cycle_detected():
    a = tpl("a", [ref("tb", "b")])
    b = tpl("b", [ref("tb2", "a")])
    lib = Lib(a, b)
    r = model.normalize(a, lib)
    assert any("contain itself" in e["message"] for e in r["errors"])
    assert not compiler.compile_template(a, lib)["ok"]


def test_self_reference_detected():
    a = tpl("a", [ref("tb", "a")])
    assert any("contain itself" in e["message"] for e in model.normalize(a, Lib(a))["errors"])


def test_missing_template():
    t = tpl("parent", [ref("tb", "nope")])
    r = model.normalize(t, Lib())
    assert any("not found" in e["message"] and e["blockId"] == "tb" for e in r["errors"])


def test_disabled_template_block_skipped():
    lib = Lib(FACE_ROUGH)
    t = tpl("parent", [ref("tb", "face-rough", enabled=False), tp("x")])
    out = compiler.compile_template(t, lib)
    assert [o["blockId"] for o in out["plan"]["operations"]] == ["x"]


def test_nested_template_stock_counts_for_later_setups():
    lib = Lib(VISE_OP)
    t = tpl("parent", [ref("tb", "vise-op"), setup("u2", [tp("x")], name="Op2")])
    r = model.normalize(t, lib)
    assert not any("needs a Stock" in e["message"] for e in r["errors"])
    out = compiler.compile_template(t, lib)
    assert out["ok"] and [s["name"] for s in out["plan"]["setups"]] == ["Op1", "Op2"]


def test_template_block_without_ref():
    t = tpl("parent", [ref("tb", "")])
    assert any("no template picked" in e["message"] for e in model.normalize(t)["errors"])


def test_compile_nested_without_library_fails_cleanly():
    out = compiler.compile_template(tpl("p", [ref("tb", "face-rough")]))
    assert not out["ok"] and "library" in out["errors"][0]["message"]


def test_library_resolves_versions(tmp_path):
    lib = library.Library(str(tmp_path))
    v1 = lib.save(tpl("face-rough", [tp("f", "face")]))
    lib.save(dict(v1, stack=[tp("f", "face"), tp("r", "adaptive2d")]))
    pinned = tpl("parent", [ref("tb", "face-rough", version=1)])
    latest = tpl("parent", [ref("tb", "face-rough")])
    assert len(compiler.compile_template(pinned, lib.resolve)["plan"]["operations"]) == 1
    assert len(compiler.compile_template(latest, lib.resolve)["plan"]["operations"]) == 2
    listing = lib.list_templates()
    assert listing[0]["blockCount"] == 2
