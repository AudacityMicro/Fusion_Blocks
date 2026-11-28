# Fusion Blocks

A Fusion add-in for building CAM workflows by stacking blocks like Legos:
Stock and Setup blocks, toolpath blocks, and add-on blocks (tool, heights,
geometry...) that snap into toolpath slots. Saved stacks become templates that
can be nested in other templates and applied to a part in one go.

Base Fusion license only, and everything stays on your computer.

- Full design: [`docs/SPEC.md`](docs/SPEC.md)
- Status: **Milestone 2, block editor and apply.** Stack Stock, Setup and
  toolpath blocks; snap Tool, Heights, WCS, Model and Parameter override
  add-ons into their slots; edit every parameter of a setup or toolpath; save
  versioned templates; apply them to Fusion. Not yet run inside Fusion: see
  "First run in Fusion" below.

## Install in Fusion

1. Clone or download this repo.
2. In Fusion: **Utilities > Add-Ins > Scripts and Add-Ins** (or Shift+S).
3. On the **Add-Ins** tab, click the **+** next to "My Add-Ins" and pick the
   `FusionBlocks` folder (the one containing `FusionBlocks.manifest`).
4. Select **FusionBlocks** and click **Run**. Tick **Run on Startup** if you
   want it every session.
5. Switch to the **Manufacture** workspace. There is a **Toolpath Blocks**
   panel with an **Open Toolpath Blocks** button. (If the panel can't be
   created on your Fusion build, the button goes in the Scripts and Add-Ins
   panel instead.)

The button opens `http://127.0.0.1:<port>/?token=...` in your default browser.

## Using the block editor

- **Palette (left):** drag Stock, a Setup, toolpaths and add-ons onto the
  canvas. Double-click a palette item to add it to the selected block or the
  end of the stack. The toolpath list comes from Fusion for the chosen setup
  type.
- **Canvas (middle):** the top block runs first. Toolpaths go inside a Setup.
  Add-ons snap into the slots on a block (click an empty slot to add one).
  Drag blocks to reorder; drag to the trash or press Delete to remove.
- **Inspector (right):** settings for the selected block or add-on.
  **Edit all parameters** opens every Fusion parameter for that setup or
  toolpath. Values you set become the block's defaults.
- **One owner per setting.** When an add-on owns a parameter, it is locked
  everywhere else and shows who owns it. Dropping an add-on clears any block
  defaults it now owns (Undo brings them back). An add-on that would take a
  parameter someone else owns is refused.
- **Two kinds of template:**
  - Stock + Setup blocks: applying creates new setups with their toolpaths.
  - Toolpaths only: applying adds them to a setup you pick.
- **Save** writes a new version to the library folder
  (`~/Documents/FusionBlocks/library/templates`, or `$FUSION_BLOCKS_LIBRARY`).
  **Open** lists templates and versions.
- **Apply to Fusion** shows what will be created, then creates it and reports
  any parameter that could not be set.

## First run in Fusion

The editor and all its rules are tested, but the code that talks to Fusion
(`cam_bridge.py`) has not been run inside Fusion yet. Things to check first:

1. The palette lists your toolpaths (milling and turning).
2. In **Edit all parameters**, the heights show up as `bottomHeight_mode` etc.,
   the setup shows `job_stock*` and `wcs_*` parameters. If Fusion uses
   different names, tell us: the add-ons map to names in `addons.py`.
3. The Tool add-on lists your tool libraries, tools and presets.
4. Apply a small template and read the report for "Unknown parameter" or
   "Could not set" warnings.

If something fails, the error and its Python traceback appear in the editor.

## Using the Inspector page (Milestone 1)

1. Open a document with at least one setup.
2. Pick a setup, then one of:
   - **Strategy defaults**: every parameter of a strategy at your Fusion user
     defaults. Nothing is added to the document.
   - **Setup parameters**: every parameter on the setup (WCS, stock...).
   - **Existing operation**: every parameter on an operation in that setup.
   - **Selected in Fusion**: the operation selected in Fusion's browser.
3. Filter, inspect, and **Download JSON**.

Numeric values are in Fusion's internal units (cm, radians). Expressions keep
your units, and expressions are what templates will store.

Open it from the **Inspector** link in the editor. What we want to learn from M1 (see the open questions in the spec): whether
every dialog field shows up as a parameter, whether grouping/tab info is
exposed, and which WCS and stock settings are settable on a setup.

## Layout

```
FusionBlocks/                 the add-in folder you point Fusion at
  FusionBlocks.manifest
  FusionBlocks.py             run() / stop()
  fusion_blocks/
    server.py                 local HTTP server, token + Host checks
    api.py                    method table: local logic or Fusion bridge
    model.py                  template structure + one-owner-per-setting rule
    addons.py                 add-on catalog: fields and owned parameters
    compiler.py               template -> apply plan
    library.py                versioned template files
    serialize.py              CAM parameters -> JSON
    main_thread.py            runs calls on Fusion's main thread (Fusion only)
    cam_bridge.py             the only code that touches the CAM API (Fusion only)
    commands.py               the toolbar button (Fusion only)
    config.py
  web/
    index.html, editor.*      block editor
    inspect.html, inspect.*   raw parameter dumps
dev/fake_fusion.py            run the editor without Fusion
tests/                        pytest, runs without Fusion
docs/SPEC.md
```

## Development

```
python -m pytest
```

Tests cover the server, serialization, dispatch and the main-thread queue
using a stub `adsk` module. Anything that calls the real CAM API has to be
tested inside Fusion.

After editing add-in code, **Stop** and **Run** the add-in in the Scripts and
Add-Ins dialog to reload it.

To work on the editor without Fusion:

```
python dev/fake_fusion.py
```

It prints a URL to open. The fake bridge has a few made-up strategies, tools
and parameters, and pretends to apply.

### Local server API

`POST /api/<method>` with a JSON object body and the `X-Blocks-Token` header.
Replies are `{"ok": true, "result": ...}` or
`{"ok": false, "error": {"type", "message", "trace"?}}`.

| Method | Params | Returns |
| --- | --- | --- |
| `ping` | | `{pong: true}` |
| `status` | | Fusion version, document, setup count |
| `listSetupTypes` | | `adsk.cam.OperationTypes` names and values |
| `listSetups` | | setups with type and operation count |
| `listStrategies` | `setup_index` | compatible strategies `{name, title}` |
| `strategyParameters` | `setup_index`, `strategy` | parameter dump at user defaults |
| `setupParameters` | `setup_index` | parameter dump of the setup |
| `listOperations` | `setup_index` | operations in the setup |
| `operationParameters` | `setup_index`, `operation_index` | parameter dump |
| `selectedOperationParameters` | | dump of the operation selected in Fusion |
| `strategiesForType` | `setup_type` | strategies, using a scratch setup if the document has none |
| `strategyParametersForType` | `setup_type`, `strategy` | parameter dump at user defaults |
| `setupTypeParameters` | `setup_type` | setup parameter dump (from a SetupInput, nothing added) |
| `listToolLibraries` / `listTools` | `library_url` | tool libraries; tools with presets |
| `catalog` | | add-on catalog (local) |
| `normalize` | `template` | ownership, conflicts, errors (local) |
| `compile` | `template` | apply plan or errors (local) |
| `applyTemplate` | `template`, `setup_index`, `generate` | compile, then create in Fusion |
| `listTemplates` / `loadTemplate` / `saveTemplate` | | library (local) |

Differences from the spec so far:

- Plain HTTP request/response instead of a WebSocket. Push events (selection
  changed etc.) get added when something needs them.
- The canvas is a small custom drag-and-drop editor instead of Google Blockly.
  It needs no download and fits slots and ownership locks directly.
- Add-ons are stored as a list on each block (`addons: [...]`) rather than a
  `slots` object; one per slot type is enforced by `model.normalize`.
