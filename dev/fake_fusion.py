"""Run the editor against a fake Fusion, for UI work without Fusion.

    python dev/fake_fusion.py            # prints the URL to open
    python dev/fake_fusion.py --port 8765

The fake bridge returns a small, made-up set of strategies, parameters and
tools. Parameter names mirror the ones the add-ons use, but the real lists
come from Fusion: check them with the Inspector page inside Fusion.
"""

import argparse
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "FusionBlocks"))

from fusion_blocks import api, capture  # noqa: E402
from fusion_blocks.library import Library  # noqa: E402
from fusion_blocks.server import BlocksServer  # noqa: E402


def p(name, title, kind, value=None, expression=None, choices=None):
    out = {"name": name, "title": title, "kind": kind, "isEditable": True,
           "valueType": {"float": "FloatParameterValue", "boolean": "BooleanParameterValue",
                         "integer": "IntegerParameterValue", "string": "StringParameterValue",
                         "choice": "ChoiceParameterValue",
                         "geometry": "CadContours2dParameterValue"}.get(kind, ""),
           "expression": expression if expression is not None else str(value)}
    if kind != "geometry":
        out["value"] = value
    if choices:
        out["choices"] = [{"name": n, "value": v} for n, v in choices]
    return out


HEIGHT_CHOICES = [("Retract height", "from retract"), ("Clearance height", "from clearance"),
                  ("Feed height", "from feed"), ("Top height", "from top"),
                  ("Stock top", "from stock top"), ("Model top", "from model top"),
                  ("Model bottom", "from model bottom"), ("Stock bottom", "from stock bottom"),
                  ("Selection", "from selection"), ("Origin", "from origin")]


def heights():
    out = []
    for key, default in (("clearance", "from retract"), ("retract", "from stock top"),
                         ("feed", "from top"), ("top", "from model top"), ("bottom", "from model bottom")):
        out.append(p(key + "Height_mode", key.capitalize() + " height from", "choice", default,
                     "'{}'".format(default), HEIGHT_CHOICES))
        out.append(p(key + "Height_offset", key.capitalize() + " height offset", "float", 0.0, "0 in"))
    return out


TOOL_PARAMS = [p("tool_diameter", "Diameter", "float", 1.27, "0.5 in"),
               p("tool_spindleSpeed", "Spindle speed", "float", 10000, "10000 rpm"),
               p("tool_feedCutting", "Cutting feedrate", "float", 100, "100 in/min")]

STRATEGIES = {
    "MillingOperation": [
        ("face", "Face"), ("adaptive2d", "2D Adaptive Clearing"), ("pocket2d", "2D Pocket"),
        ("contour2d", "2D Contour"), ("chamfer2d", "2D Chamfer"), ("drill", "Drill"),
        ("adaptive", "Adaptive Clearing"), ("parallel", "Parallel"), ("scallop", "Scallop"),
    ],
    "TurningOperation": [("turningFace", "Turning Face"), ("turningProfileRoughing", "Turning Profile Roughing")],
}


def strategy_params(strategy):
    common = [
        p("tolerance", "Tolerance", "float", 0.00254, "0.001 in"),
        p("stockToLeave", "Radial stock to leave", "float", 0.0, "0 in"),
        p("axialStockToLeave", "Axial stock to leave", "float", 0.0, "0 in"),
        p("useCoolant", "Coolant", "choice", "flood", "'flood'",
          [("Disabled", "disabled"), ("Flood", "flood"), ("Mist", "mist")]),
        p("machineShallowAreas", "Machine shallow areas", "boolean", False, "false"),
        p("contours", "Contour selection", "geometry"),
    ]
    if strategy in ("adaptive2d", "adaptive", "pocket2d"):
        common += [p("optimalLoad", "Optimal load", "float", 0.1, "0.04 in"),
                   p("maximumStepdown", "Maximum roughing stepdown", "float", 0.5, "0.2 in")]
    if strategy in ("contour2d", "chamfer2d"):
        common += [p("doMultipleFinishingPasses", "Multiple finishing passes", "boolean", False, "false"),
                   p("finishingPasses", "Number of finishing passes", "integer", 1, "1")]
    return common + heights() + TOOL_PARAMS


SETUP_PARAMS = [
    p("job_stockMode", "Stock mode", "choice", "default", "'default'",
      [("Relative size box", "default"), ("Fixed size box", "fixedbox"), ("Relative size cylinder", "cylinder"),
       ("From solid", "solid"), ("From preceding setup", "previoussetup")]),
    p("job_stockOffsetMode", "Stock offset mode", "choice", "simple", "'simple'",
      [("No additional stock", "none"), ("Add stock to sides and top-bottom", "simple"), ("Add stock to all sides", "keep")]),
    p("job_stockOffsetSides", "Stock side offset", "float", 0.0, "0 in"),
    p("job_stockOffsetTop", "Stock top offset", "float", 0.0, "0 in"),
    p("job_stockOffsetBottom", "Stock bottom offset", "float", 0.0, "0 in"),
    p("wcs_orientation_mode", "WCS orientation", "choice", "modelOrientation", "'modelOrientation'",
      [("Model orientation", "modelOrientation"), ("Select Z axis/plane & X axis", "axesZX")]),
    p("wcs_origin_mode", "WCS origin", "choice", "modelOrigin", "'modelOrigin'",
      [("Model origin", "modelOrigin"), ("Stock box point", "stockPoint"), ("Model box point", "modelPoint"),
       ("Selected point", "point")]),
    p("wcs_origin_boxPoint", "WCS box point", "choice", "top 1", "'top 1'",
      [("Top center", "top center"), ("Top front left", "top 1"), ("Bottom center", "bottom center")]),
    p("wcs_orientation_flipZ", "Flip Z axis", "boolean", False, "false"),
    p("wcs_orientation_flipX", "Flip X axis", "boolean", False, "false"),
    p("job_programName", "Program name", "string", "1001", "'1001'"),
    p("job_workOffset", "Work offset", "integer", 1, "1"),
]

TOOLS = {
    "local://Shop tools": [
        {"index": 0, "description": "1/2in 3FL Alu", "number": 1, "type": "flat end mill", "flutes": 3,
         "diameter": "0.5 in", "presets": ["Alu rough", "Alu finish"]},
        {"index": 1, "description": "1/4in 3FL Alu", "number": 2, "type": "flat end mill", "flutes": 3,
         "diameter": "0.25 in", "presets": ["Alu rough", "Alu finish"]},
        {"index": 2, "description": "90deg spot drill", "number": 5, "type": "spot drill", "flutes": 2,
         "diameter": "0.375 in", "presets": []},
        {"index": 3, "description": "2in face mill", "number": 10, "type": "face mill", "flutes": 5,
         "diameter": "2 in", "presets": ["Alu face"]},
    ],
}


class FakeBridge:
    setups = [{"index": 0, "name": "Setup1", "operationType": "MillingOperation", "operationCount": 0}]

    @staticmethod
    def status():
        return {"fusionVersion": "fake", "document": "Fake part", "hasCam": True,
                "setupCount": len(FakeBridge.setups)}

    @staticmethod
    def list_setup_types():
        return [{"value": 0, "name": "MillingOperation"}, {"value": 1, "name": "TurningOperation"},
                {"value": 2, "name": "JetOperation"}, {"value": 3, "name": "AdditiveOperation"}]

    @staticmethod
    def list_setups():
        return FakeBridge.setups

    @staticmethod
    def strategies_for_type(setup_type):
        return [{"name": n, "title": t} for n, t in STRATEGIES.get(setup_type, [])]

    @staticmethod
    def strategy_parameters_for_type(setup_type, strategy):
        params = strategy_params(strategy)
        return {"setupType": setup_type, "strategy": strategy, "count": len(params), "parameters": params}

    @staticmethod
    def setup_type_parameters(setup_type):
        return {"setupType": setup_type, "count": len(SETUP_PARAMS), "parameters": SETUP_PARAMS}

    @staticmethod
    def list_tool_libraries():
        return [{"url": "document://", "name": "Tools in this document", "location": "document"}] + \
               [{"url": u, "name": u.split("//")[1], "location": "Local"} for u in TOOLS]

    @staticmethod
    def list_tools(library_url):
        return TOOLS.get(library_url, [])

    OPS = [{"index": 0, "name": "Face1", "strategy": "face"},
           {"index": 1, "name": "Adaptive rough", "strategy": "adaptive2d"},
           {"index": 2, "name": "Finish contour", "strategy": "contour2d"}]

    @staticmethod
    def list_operations(setup_index):
        return FakeBridge.OPS

    @staticmethod
    def _op_dump(op):
        params = strategy_params(op["strategy"])
        changed = []
        for prm in params:
            prm = dict(prm)
            if prm["name"] == "tolerance":
                prm["expression"] = "0.0004 in"
            if prm["name"] == "bottomHeight_mode":
                prm["expression"] = "'from model bottom'"
            changed.append(prm)
        return {"name": op["name"], "strategy": op["strategy"], "parameters": changed}

    @staticmethod
    def capture_operation(setup_index, operation_index):
        op = FakeBridge.OPS[operation_index]
        pick = {"library": "local://Shop tools", "index": 0, "description": "1/2in 3FL Alu",
                "number": 1, "diameter": "0.5 in", "preset": "Alu rough"}
        return {"block": capture.toolpath_block(FakeBridge._op_dump(op),
                                                {"parameters": strategy_params(op["strategy"])}, pick)}

    @staticmethod
    def capture_selected_operation():
        return FakeBridge.capture_operation(0, 2)

    @staticmethod
    def capture_setup(setup_index):
        tps = [FakeBridge.capture_operation(0, i)["block"] for i in range(len(FakeBridge.OPS))]
        current = [dict(x) for x in SETUP_PARAMS]
        for prm in current:
            if prm["name"] == "job_stockOffsetSides":
                prm["expression"] = "0.05 in"
            if prm["name"] == "wcs_origin_boxPoint":
                prm["expression"] = "'top center'"
        blocks = capture.setup_blocks({"name": "Setup1", "parameters": current},
                                      {"parameters": SETUP_PARAMS}, "MillingOperation", tps)
        return {"blocks": blocks, "warnings": []}

    @staticmethod
    def apply_plan(plan, setup_index=None, generate=False):
        time.sleep(0.3)
        created = []
        if plan["mode"] == "intoSetup":
            for op in plan["operations"]:
                created.append({"kind": "operation", "blockId": op["blockId"], "name": op["name"], "warnings": []})
        else:
            for s in plan["setups"]:
                created.append({"kind": "setup", "blockId": s["blockId"], "name": s["name"], "warnings": []})
                for op in s["operations"]:
                    created.append({"kind": "operation", "blockId": op["blockId"], "name": op["name"],
                                    "warnings": ["(fake) parameters not really written"]})
        return {"created": created, "failed": None}


def direct(fn, _timeout=None, **kwargs):
    return fn(**kwargs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--token", default=None)
    ap.add_argument("--library", default=None, help="library folder (default: a temp folder)")
    args = ap.parse_args()
    lib = Library(args.library or tempfile.mkdtemp(prefix="fusion-blocks-lib-"))
    server = BlocksServer(api.make_dispatch(direct, FakeBridge, lib),
                          static_dir=os.path.join(ROOT, "FusionBlocks", "web"),
                          port=args.port, token=args.token)
    server.start()
    print(server.url, flush=True)
    print("library:", lib.root, flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        server.stop()


if __name__ == "__main__":
    main()
