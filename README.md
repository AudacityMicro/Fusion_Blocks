# Fusion Blocks

A Fusion add-in for building CAM workflows by stacking blocks like Legos:
Stock and Setup blocks, toolpath blocks, and add-on blocks (tool, heights,
geometry...) that snap into toolpath slots. Saved stacks become templates that
can be nested in other templates and applied to a part in one go.

Base Fusion license only, and everything stays on your computer.

- Full design: [`docs/SPEC.md`](docs/SPEC.md)
- Status: **Milestone 1, bridge and introspection.** The add-in runs a local
  server, opens a page in your browser, and dumps every parameter Fusion
  exposes for a strategy, a setup, or an existing operation. The block editor
  comes in Milestone 2.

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

## Using the Milestone 1 page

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

What we want to learn from M1 (see the open questions in the spec): whether
every dialog field shows up as a parameter, whether grouping/tab info is
exposed, and which WCS and stock settings are settable on a setup.

## Layout

```
FusionBlocks/                 the add-in folder you point Fusion at
  FusionBlocks.manifest
  FusionBlocks.py             run() / stop()
  fusion_blocks/
    server.py                 local HTTP server, token + Host checks (no Fusion imports)
    api.py                    method table: editor call -> bridge function
    main_thread.py            runs calls on Fusion's main thread via a custom event
    cam_bridge.py             the only code that touches the CAM API
    serialize.py              CAM parameters -> JSON (no Fusion imports)
    commands.py               the toolbar button
    config.py
  web/                        the page the browser loads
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

The spec describes a WebSocket link. M1 uses plain HTTP request/response,
which is all introspection needs; push events (selection changed etc.) get
added when the editor needs them.
