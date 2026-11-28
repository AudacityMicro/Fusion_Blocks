import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "FusionBlocks"))


def _install_fake_adsk():
    """Minimal stand-in for Fusion's adsk module so adsk-importing modules load."""
    if "adsk" in sys.modules:
        return
    adsk = types.ModuleType("adsk")
    core = types.ModuleType("adsk.core")

    class CustomEventHandler:
        def __init__(self):
            pass

    core.CustomEventHandler = CustomEventHandler
    adsk.core = core
    sys.modules["adsk"] = adsk
    sys.modules["adsk.core"] = core


_install_fake_adsk()
