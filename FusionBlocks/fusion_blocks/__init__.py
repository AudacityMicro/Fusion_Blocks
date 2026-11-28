"""Fusion Blocks add-in package.

Modules that import ``adsk`` (main_thread, cam_bridge, commands) only work
inside Fusion. Everything else (server, serialize, api) is plain Python and is
unit tested outside Fusion.
"""

__version__ = "0.1.0"
