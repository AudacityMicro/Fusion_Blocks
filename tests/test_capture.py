from fusion_blocks import capture, model


def p(name, expr, kind="float", **flags):
    d = {"name": name, "expression": expr, "kind": kind}
    d.update(flags)
    return d


DEFAULTS = [p("tolerance", "0.001 in"), p("bottomHeight_offset", "0 in"),
            p("bottomHeight_mode", "'from contour'", "choice"), p("tool_spindleSpeed", "10000 rpm"),
            p("contours", None, "geometry"), p("hidden", "1")]


def test_diff_keeps_only_changed_editable_values():
    current = [
        p("tolerance", "0.0004 in"),                     # changed -> kept
        p("bottomHeight_offset", "0 in"),                # same -> dropped
        p("bottomHeight_mode", "'from surface bottom'", "choice"),
        p("tool_spindleSpeed", "8000 rpm"),              # tool -> excluded by caller
        p("contours", None, "geometry"),                 # geometry -> skipped
        p("hidden", "2", isVisible=False),               # hidden -> skipped
        p("computed", "5", isEditable=False),            # read-only -> skipped
        p("notOnInput", "3"),                            # not on a fresh input -> skipped
    ]
    out = capture.diff_defaults(current, DEFAULTS, exclude=lambda n: n.startswith("tool_"))
    assert out == {"bottomHeight_mode": "'from surface bottom'", "tolerance": "0.0004 in"}


def test_whitespace_only_difference_is_not_a_change():
    assert capture.diff_defaults([p("tolerance", "0.001in")], DEFAULTS) == {}


def test_toolpath_block_with_tool():
    op = {"name": "Contour finish", "strategy": "contour2d",
          "parameters": [p("tolerance", "0.0004 in"), p("tool_spindleSpeed", "8000 rpm")]}
    pick = {"library": "document://", "index": 3, "description": "1/4 6FL", "number": 57,
            "diameter": "0.25 in", "preset": "Stainless Finishing"}
    b = capture.toolpath_block(op, {"parameters": DEFAULTS}, pick)
    assert b["kind"] == "toolpath" and b["strategy"] == "contour2d" and b["name"] == "Contour finish"
    assert b["defaults"] == {"tolerance": "0.0004 in"}
    assert b["addons"][0]["type"] == "tool" and b["addons"][0]["settings"]["tool"]["index"] == 3


def test_setup_blocks_split_stock_params_and_validate():
    setup_dump = {"name": "Op1", "parameters": [
        p("job_stockMode", "'default'", "choice"), p("job_stockOffsetSides", "0.05 in"),
        p("wcs_origin_boxPoint", "'top 1'", "choice"), p("job_programName", "'1001'", "string")]}
    defaults = {"parameters": [
        p("job_stockMode", "'fixedbox'", "choice"), p("job_stockOffsetSides", "0 in"),
        p("wcs_origin_boxPoint", "'top center'", "choice"), p("job_programName", "''", "string")]}
    tp = capture.toolpath_block({"name": "Face", "strategy": "face", "parameters": []},
                                {"parameters": []})
    stock, setup = capture.setup_blocks(setup_dump, defaults, "MillingOperation", [tp])
    assert stock["defaults"] == {"job_stockMode": "'default'", "job_stockOffsetSides": "0.05 in"}
    assert setup["defaults"] == {"job_programName": "'1001'"}
    assert setup["stack"] == [tp] and setup["addons"][0]["type"] == "model"
    wcs = setup["addons"][1]
    assert wcs["type"] == "wcs" and wcs["settings"]["boxPoint"] == "top 1"

    t = model.new_template("Imported")
    t["stack"] = [stock, setup]
    r = model.normalize(t)
    assert r["conflicts"] == [] and r["errors"] == []
    # Stock-owned values survived normalize (they're on the stock block, not the setup)
    assert r["template"]["stack"][0]["defaults"]["job_stockOffsetSides"] == "0.05 in"


def test_ids_are_unique():
    ids = {capture.new_id("tp") for _ in range(200)}
    assert len(ids) == 200


def test_formula_choices_and_booleans_become_values():
    current = [p("defineStockBy", "(true) ? 'rest' : 'model'", "choice", value="rest"),
               p("flag", "(false) ? true : false", "boolean", value=False),
               p("includeSetupModel", "false", "boolean")]
    defaults = [p("defineStockBy", "'model'", "choice"), p("flag", "true", "boolean"),
                p("includeSetupModel", "true", "boolean")]
    assert capture.diff_defaults(current, defaults) == {"defineStockBy": "'rest'", "flag": "false"}


def test_cutting_data_goes_on_tool_addon():
    op = {"name": "Adaptive", "strategy": "adaptive", "parameters": [
        p("tool_feedPerTooth", "0.0003 in"),
        p("tool_feedCutting", "tool_feedPerTooth * tool_spindleSpeed * tool_numberOfFlutes"),
        p("tool_surfaceSpeed", "225 fpm"), p("tool_coolant", "'flood'", "choice", value="flood"),
        p("tool_diameter", "0.25 in"), p("tool_stepdown", "0.25 in")]}
    b = capture.toolpath_block(op, {"parameters": []}, {"library": "document://", "number": 57})
    cutting = b["addons"][0]["settings"]["tool"]["cutting"]
    assert set(cutting) == {"tool_feedPerTooth", "tool_feedCutting", "tool_surfaceSpeed",
                            "tool_coolant", "tool_stepdown"}
    assert "tool_diameter" not in cutting


def test_tool_addon_writes_plain_values_before_formulas():
    from fusion_blocks import addons
    out = addons.compile_addon({"id": "a", "type": "tool", "settings": {"tool": {
        "library": "document://", "description": "x", "cutting": {
            "tool_feedCutting": "tool_feedPerTooth * tool_spindleSpeed",
            "tool_spindleSpeed": "tool_surfaceSpeed / (tool_diameter * Math.PI)",
            "tool_feedPerTooth": "0.0003 in", "tool_surfaceSpeed": "225 fpm"}}}})
    names = [w[0] for w in out["writes"]]
    assert names[:2] == ["tool_feedPerTooth", "tool_surfaceSpeed"]
    assert "cutting" not in out["extra"]["tool"]


def test_reference_to_readonly_tool_value_is_pinned():
    op = {"name": "Adaptive3", "strategy": "adaptive", "parameters": [
        p("maximumStepdown", "tool_stepdown"), p("tool_stepdown", ".25 in", isEditable=False),
        p("fineStepdown", "tool_stepover")]}
    defaults = [p("maximumStepdown", "Math.min(tool_fluteLength * 0.75; tool_diameter * 2.5)"),
                p("fineStepdown", "0.01 in")]
    b = capture.toolpath_block(op, {"parameters": defaults})
    # tool_stepdown is read-only -> pinned; tool_stepover isn't in the dump -> left as is
    assert b["defaults"] == {"fineStepdown": "tool_stepover", "maximumStepdown": ".25 in"}


def test_model_accepts_embedded_tool():
    t = model.new_template("x")
    t["stack"] = [{"kind": "toolpath", "id": "t", "strategy": "adaptive", "defaults": {}, "addons": [
        {"id": "a", "type": "tool", "settings": {"tool": {"json": "{...}", "description": "x"}}}]}]
    assert not any("no tool" in e["message"] for e in model.normalize(t)["errors"])



def test_wcs_addon_from_axis_picks_and_flips():
    current = [p("wcs_orientation_mode", "'axesZX'", "choice"),
               p("wcs_orientation_flipZ", "true", "boolean", value=True),
               p("wcs_orientation_flipX", "false", "boolean", value=False),
               p("wcs_stock_point", "'top 2'", "choice")]
    wcs = capture.wcs_addon(current, {"wcs_orientation_mode": "'axesZX'",
                                      "wcs_stock_point": "'top 2'"},
                            {"zAxis": "+Y", "xAxis": "-X"})
    st = wcs["settings"]
    assert st["orientation"] == "axesZX" and st["zAxis"] == "+Y" and st["xAxis"] == "-X"
    assert st["flipZ"] is True and st["flipX"] is False
    assert st["params"] == {"wcs_stock_point": "'top 2'"}


def test_wcs_compile_axes_go_to_bridge_flips_combined_later():
    from fusion_blocks import addons
    out = addons.compile_addon({"id": "w", "type": "wcs", "settings": {
        "orientation": "axesZX", "zAxis": "+Y", "xAxis": "-X", "flipZ": True,
        "params": {"wcs_stock_point": "'top 2'"}}})
    assert ["wcs_orientation_mode", "'axesZX'"] in out["writes"]
    assert ["wcs_stock_point", "'top 2'"] in out["writes"]
    assert out["extra"]["wcs"]["axes"] == {"wcs_orientation_axisZ": "+Y", "wcs_orientation_axisX": "-X"}
    assert out["extra"]["wcs"]["flips"] == {"wcs_orientation_flipZ": True, "wcs_orientation_flipX": False}
    # Y has no axis pick, so its flip is written as a plain parameter
    assert ["wcs_orientation_flipY", "false"] in out["writes"]
    names = [w[0] for w in out["writes"]]
    assert "wcs_orientation_flipZ" not in names


def test_wcs_without_axes_writes_flips():
    from fusion_blocks import addons
    out = addons.compile_addon({"id": "w", "type": "wcs", "settings": {"flipZ": True}})
    assert ["wcs_orientation_flipZ", "true"] in out["writes"] and out["extra"] == {}
