"""Constants shared by the add-in."""

ADDIN_NAME = "Fusion Blocks"

# Fusion UI ids
CMD_OPEN_EDITOR_ID = "FusionBlocks_OpenEditor"
PANEL_ID = "FusionBlocks_Panel"
PANEL_NAME = "Toolpath Blocks"
MANUFACTURE_WORKSPACE_ID = "CAMEnvironment"
FALLBACK_PANEL_ID = "SolidScriptsAddinsPanel"

# Custom event used to marshal calls onto Fusion's main thread
MAIN_THREAD_EVENT_ID = "FusionBlocks_MainThreadCall"

# Local server
SERVER_HOST = "127.0.0.1"
SERVER_PORT = 0  # 0 = pick a free port
TOKEN_HEADER = "X-Blocks-Token"
MAX_REQUEST_BYTES = 1_000_000
MAIN_THREAD_TIMEOUT_S = 60
