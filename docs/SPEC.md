# Toolpath Blocks — Fusion Add-in Spec

Nov 27, 2026. Source of truth while the design is moving:
[the live spec doc](https://claude.ai/artifact/TQZXrnSG75mytjLXcgN25a). This file is a snapshot of it.

## Overview

Toolpath Blocks is a Fusion add-in for building CAM workflows by stacking blocks like Legos, then applying them in one click. Each toolpath is a block, add-on blocks snap into its slots (tool, heights, geometry and so on), and saved stacks become templates that can be dropped into other templates.

**Goals**

- Build a repeatable machining sequence once, visually, and reuse it across parts.
- Templates can create whole setups: WCS, stock, model selection, then the toolpaths.
- Full parity with Fusion: any value settable in a setup or toolpath dialog can be set as a block default.
- No ambiguity: every setting has exactly one owner in the app, so nothing silently overrides anything else.
- Applying a template creates every setup and toolpath in order, with tools, presets, selections and add-ons already applied.
- Templates compose: a "Vise op1" template can contain a "Face + rough" template plus more toolpaths.
- Runs entirely on the base Fusion license and stays local: no extensions, no cloud services.

**Non-goals for v1**

- New toolpath strategies. Blocks only drive Fusion's built-in strategies.
- Quoting, cloud execution or unattended runs. This is for in-house part production at the desk.
- Posting and NC program management (a later add-on block, see Milestones).

**Terms**

- **Block**: the general name for a Lego.
- **Stock block**: the raw material, its own block in the stack. Setups below it use it.
- **Setup block**: one Fusion setup (WCS, model, fixtures). Toolpath blocks stack inside it.
- **Toolpath block**: one Fusion operation (adaptive, contour, drill...).
- **Add-on block**: snaps into a slot on a setup or toolpath block and takes ownership of some of its settings.
- **Stack**: a vertical sequence of blocks. The top block runs first.
- **Template**: a saved, named stack that can be reused as a single block.
- **Owner**: the one place in the app where a given setting is set.

## Core concepts

A stack holds stock blocks, setup blocks, toolpath blocks and template blocks. Add-on blocks snap into slots on setup and toolpath blocks. Every setting has exactly one owner.

**Stacks and order**

- Blocks are added top-down. The top block is chronologically first and becomes the first operation in the Fusion setup.
- Dragging a block within a stack reorders it. Dragging it out of the stack removes it (to the canvas or the trash).

**Stock blocks**

- A Stock block is its own Lego in the stack. It defines the raw material: mode (relative box, fixed box, cylinder/tube, from a solid body, or carried over from the previous setup), sizes, offsets and material.
- Every Setup block uses the nearest Stock block above it. One Stock block can feed several setups (e.g. Op1 and Op2), or Op2 can start with its own Stock block set to "from previous setup".
- A stack that creates a setup must have a Stock block above that setup; the editor flags it otherwise.

**Setup blocks**

- A Setup block is its own C-shaped Lego: toolpath blocks and toolpath-only templates stack inside it, top first.
- It holds every setup default (type, orientation, model, fixtures, program defaults) with the same parity as toolpaths. Stock settings are not on the Setup block; the Stock block owns them.
- It has slots for WCS, Model, Fixture and Program add-ons.
- A template that contains Stock and Setup blocks creates new setups when applied. A template with only toolpath blocks is applied into an existing setup.

Example stack, top to bottom: Stock (6061, relative box +0.05in) → Setup "Op1" containing Face, Adaptive, Contour → Stock (from previous setup) → Setup "Op2" containing Face, Chamfer.

**Toolpath blocks**

- One toolpath block = one Fusion operation of one strategy (e.g. 2D Adaptive, 2D Contour, Drill, Face, Parallel).
- Each holds a full set of default values for that strategy, with parity to the Fusion dialog (see Editor UI).
- Each exposes typed slots along its side. Which slots appear depends on the strategy: Drill has a Holes slot, Face does not have a Pocket slot.

**Add-on blocks and slots**

- An add-on block has a slot type (Tool, Heights, Geometry, Passes, Linking, Override...) and only snaps into a matching slot.
- Most slot types take one add-on. Override slots take many, but each one must target a different parameter.
- Each add-on has its own settings and toggles. A disabled add-on stays in place but does nothing.
- Add-ons can be saved on their own (e.g. "1/2in 3FL Alu tool + HSM preset") and reused from the palette.

**Templates**

- A template is a saved stack. In another stack it shows as one collapsed block that can be expanded.
- Templates are referenced, not copied: editing "Face + rough" updates every template that uses it (version pinning under Templates).
- A template can expose inputs (e.g. Tool, Stock to leave) that the parent stack can set.

**Ownership: one setting, one owner**

There is no precedence order, because no setting can be set in two places. Each setting on a setup or toolpath is owned by exactly one of these, and only the owner can change it.

| Owner | How it takes ownership | What happens elsewhere |
| --- | --- | --- |
| Fusion default | Nothing else has claimed the setting | Editable as a block default |
| Block default | The user types a value in the setup or toolpath editor | Field shows the value; editable only there |
| Add-on block | The add-on is snapped into a slot | Block defaults for those settings are cleared; fields lock and show "Owned by: Heights" with a link to the add-on |
| Template input | A setting is promoted to an input | Field locks inside the template; only the parent (or the apply dialog) sets it |

- Removing or disabling an add-on releases its settings back to Fusion defaults (cleared block defaults can be restored with undo).
- An add-on cannot be dropped where another add-on or a template input already owns one of its settings. The drop is refused and names the current owner.
- The apply dialog only shows template inputs and "ask me" picks belonging to their owning add-on. It never offers a second way to set anything.

## Block catalog

The toolpath block list is generated from Fusion, not hard-coded.

**Toolpath blocks**

- One block type per strategy that Fusion reports as compatible with the setup type. Read at startup from the Operations object's compatible strategies, so new Fusion strategies appear automatically.
- Palette groups: 2D, 3D, Drilling, Turning, Other.
- Each block shows its strategy icon, a user-editable name (becomes the operation name in Fusion), and a summary line.

**Stock blocks**

| Setting | Options |
| --- | --- |
| Mode | Relative box, fixed box, fixed cylinder, fixed tube, from solid body, from previous setup |
| Size / offsets | Per side or per mode, as numbers or expressions (e.g. model_height + 0.1 in) |
| Position | Model-centered, or offset from a model box point |
| Material | Free text or a pick from a local material list; available to toolpaths as a variable |
| Round up | Toggle: round box sizes up to standard stock from a local size list |

A Stock block has no slots in v1.

**Setup blocks**

- One block type per setup type Fusion supports (milling, turning, cutting). Same full-parity editor as toolpaths.

| Add-on | Slot | Settings and toggles |
| --- | --- | --- |
| WCS | WCS | Orientation: model orientation, select Z axis/plane by rule, or ask me. Origin: stock box point, model box point, selected point, or ask me. Toggle: flip X/Z. |
| Model | Model | Which bodies are the part: all visible bodies, by name pattern, or ask me. |
| Fixture | Fixture | Bodies to treat as fixtures (vise, jaws, plate): by name pattern or ask me. |
| Program defaults | Program | Program name/number pattern, work offset (G54...), machine to associate. |

**Toolpath add-on blocks (v1)**

| Add-on | Slot | Settings and toggles |
| --- | --- | --- |
| Tool | Tool | A specific tool from a library, or a rule (type, diameter range, flutes, material). Feeds and speeds preset: dropdown of the tool's presets. |
| Heights | Heights | Clearance, retract, feed, top, bottom: reference + offset. Toggle per height to leave Fusion's default. |
| Pocket detection | Geometry | Pockets by rule: all closed pockets, depth range, flat floor only, min corner radius vs tool. Fallback: ask me. |
| Contour selection | Geometry | Silhouette, outer profile, selected edges at apply time. Toggles: tabs, side. |
| Hole detection | Holes | Diameter range, through/blind, depth range, grouping. Matches cylindrical faces (base license; no hole recognition extension). |
| Passes | Passes | Stepdown, stepover, finishing passes, spring pass, as numbers or expressions. |
| Stock to leave | Stock | Radial and axial. |
| Linking and leads | Linking | Lead-in/out, ramp type and angle, keep tool down. |
| Coolant | Misc | Coolant mode. |
| Condition | Condition | Only create if: geometry found, a template input equals a value, or tool diameter in range. |
| Parameter override | Override (many) | Any Fusion parameter by name, value or expression. |

**Rules shared by all add-ons**

- Every add-on declares the exact list of Fusion parameters it owns, fixed per add-on type and settings.
- Every add-on compiles down to writes to the parameters it owns (plus a tool, selection or body pick). A Parameter override owns only the one parameter it names.
- Toggling a setting off inside an add-on releases that parameter.

## Editor UI

Three panes: palette, canvas, Inspector. Opens outside Fusion and stays live-connected.

- **Palette**: tabs Stock, Setups, Toolpaths, Add-ons, Templates, Saved add-ons; search; toolpath list follows the setup type.
- **Canvas**: drag to stack; drop indicators; step numbers (1, 2, 3.1...); add-ons snap into side slots, incompatible slots dim; template blocks collapse/expand; loose stacks as scratch space; multi-select, copy/paste, undo/redo, zoom, disable.
- **Inspector**: selected block's settings; for toolpaths, a summary and a button for the full editor.

**Full setup/toolpath editor (parity with Fusion)**

- Parameter list read live from Fusion (name, title, type, value, expression, choices). Nothing hand-coded per strategy.
- Grouped by Fusion's dialog tabs where exposed; otherwise "Other".
- Each row shows its owner. Only Fusion-default and block-default rows are editable; rows owned by an add-on or input are locked and link to their owner.
- Reset to Fusion default per row and per block.
- **Capture from Fusion**: pull all values from a selected operation. **Edit in Fusion's dialog**: open the real dialog on a scratch operation, read values back, delete the scratch.

## Templates

- Save as template / Unpack / Open template (saving bumps the version).
- **Inputs**: any setting can be promoted (right-click > Expose as input). Promoting moves ownership to the input. A setting owned by an add-on is promoted via that add-on's setting. Inputs have name, type, default, optional range or choices, and can be passed through.
- **Nesting**: anywhere, any depth; cycles refused with the chain named.
- **Versioning**: every save is a new version; template blocks use "latest" or "pinned to vN"; changed children show a badge; deleting a used template is blocked.
- **Library**: one local folder on this computer (configurable), one JSON file per template, optionally a git repo. Nothing in the cloud.

## Apply flow

1. **Pick target.** Templates with Stock/Setup blocks create new setups; toolpath-only templates go into an existing setup.
2. **Set inputs.** The only values settable at apply time.
3. **Flatten** nested templates depth-first; drop disabled blocks.
4. **Resolve values** from each setting's single owner. Nothing to merge.
5. **Resolve model, fixtures and WCS**; "ask me" or no match pauses for a viewport pick.
6. **Resolve tools** against the local tool library; no match or a tie pauses for a pick.
7. **Resolve geometry** (pocket, contour, hole detection).
8. **Check conditions**; skipped toolpaths are listed.
9. **Preview** everything; confirm or cancel.
10. **Create** setups (stock from the nearest Stock block above, WCS), then their toolpaths in order.
11. **Group** toolpaths applied into an existing setup in a folder (toggle).
12. **Generate** (optional).
13. **Report** with "select in Fusion" links.

Failure: stop at the first operation that fails to create and report; option to delete everything from the run. A failed parameter write is a warning unless marked required. "Undo this apply" deletes exactly the setups, operations and folder that run created.

## Architecture

One Fusion add-in (Python). It serves the editor as a local web page and does all Fusion work itself.

- **Editor window**: web app in the system browser. Canvas: a small custom drag-and-drop editor styled as Legos (chosen over Blockly during M2; see README).
- **Local server**: 127.0.0.1, free port, random token in the URL.
- **Main-thread queue**: requests run on Fusion's main thread via a custom event.
- **Compiler**: pure Python; flattens, resolves owners, checks conditions, plans operations. Unit tested outside Fusion.
- **CAM bridge**: the only code that calls the CAM API.
- **Library**: JSON files on disk.
- Fusion entry points: a "Toolpath Blocks" panel in Manufacture (Open editor, Apply template, Capture selected operation); right-click a setup > Apply template here.

## Data model

```
library/
  templates/
    face-and-rough.v3.json
    vise-op1-alu.v1.json
  addons/
    tool-half-inch-3fl-alu.json
  toolpath-presets/
    adaptive-alu-default.json
  library.json        (index, schema version)
```

```json
{
  "schema": 1,
  "id": "vise-op1-alu",
  "version": 1,
  "name": "Vise op1 - aluminum",
  "fusionVersion": "captured with Fusion build X",
  "inputs": [
    {"name": "stock_to_leave", "type": "length", "default": "0.01 in",
     "owns": ["b7.slots.stock.radial"]}
  ],
  "stack": [
    {"kind": "stock", "id": "s1", "mode": "relativeBox",
     "offsets": {"sides": "0.05 in", "top": "0.06 in", "bottom": "0 in"},
     "material": "6061", "roundUp": true},
    {"kind": "setup", "id": "u1", "type": "milling", "name": "Op1",
     "defaults": {},
     "slots": {
       "wcs": {"type": "wcs", "orientation": "modelOrientation",
               "origin": {"ref": "stockBox", "point": "topCenter"}},
       "model": {"type": "model", "mode": "visibleBodies"},
       "fixture": {"type": "fixture", "namePattern": "Vise*"}
     },
     "stack": [
       {"kind": "template", "ref": "face-and-rough", "version": "latest"},
       {"kind": "toolpath", "id": "b7", "strategy": "contour2d", "name": "Finish profile",
        "enabled": true,
        "defaults": {"tolerance": "0.0004 in"},
        "slots": {
          "tool": {"type": "tool", "mode": "rule",
                   "rule": {"toolType": "flat end mill", "diameter": ["0.25 in", "0.5 in"]},
                   "preset": "Aluminum - finish"},
          "geometry": {"type": "contour", "mode": "silhouette", "fallback": "ask"},
          "heights": {"type": "heights", "bottom": {"ref": "modelBottom", "offset": "-0.02 in"}},
          "stock": {"type": "stockToLeave", "radial": "=stock_to_leave", "axial": "0 in"}
        }}
     ]}
  ]
}
```

- `defaults` holds only values that differ from Fusion's defaults, keyed by parameter name, stored as expressions. The loader rejects a file where a parameter is in defaults and also owned by an add-on or input.
- Parameter names here are illustrative; real names come from Fusion at capture time.
- `fusionVersion` lets renamed/removed parameters be flagged after a Fusion update.
- `=name` means "use template input `name`". Block ids are stable and never reused.

## Validation and edge cases

| Case | When caught | Behavior |
| --- | --- | --- |
| Add-on dropped on wrong slot type | Editor, dragging | Drop refused |
| Add-on would own a setting already owned | Editor, on drop | Drop refused; names the owner |
| Add-on dropped where block defaults exist for its settings | Editor, on drop | Defaults cleared, listed, undoable |
| Promoting a setting an add-on owns | Editor | Only the add-on's setting can be promoted |
| Setup with no Stock block above it | Editor | Flagged; apply blocked |
| Template cycle | Editor, on drop | Refused with chain named |
| Strategy not valid for setup type | Editor | Drop refused |
| Toolpath-only template with no setup selected | Apply step 1 | Asks for a setup |
| Expression error | Editor and preview | Red row; apply blocked |
| Tool rule matches nothing / several | Apply step 6 | Pause for pick / tie-break, changeable in preview |
| Model, fixture, WCS or geometry rule finds nothing | Apply steps 5, 7 | Ask if fallback on; else skip with warning |
| Parameter missing after a Fusion update | Load and preview | Warning; offer remap/remove |
| Parameter read-only or disabled | Apply step 10 | Warning; continue |
| Referenced template missing | Load | Block broken; apply blocked |
| Fusion closed / connection lost | Anytime | Disconnected; offline editing; apply disabled |

## Milestones

1. **Bridge and introspection.** Local server, window, setup types and strategies, full parameter dumps. *(Built.)*
2. **Single stack, apply.** *(Built; verified in Fusion.)* Stock, Setup and toolpath blocks; WCS, Tool, Heights, Parameter override add-ons; ownership locking; full editors; save and apply one template.
3. **Nesting and geometry.** Nested templates, versioning, cycles; Model, Fixture, pocket, contour, hole detection; Capture from Fusion and Edit in Fusion's dialog. *(Built and verified: nested templates, version pinning, cycles, import setup / capture operation with exact tools, cutting data and WCS axes. Still to do: geometry detection add-ons, Fixture, Edit in Fusion's dialog.)*
4. **Inputs and conditions.** Inputs, pass-through, Condition add-on, tool tie-breaks, stock carried between setups, preview polish, Undo this apply.
5. **Extras.** Post/NC program add-on, setup sheets, optional local Fusion MCP access.

## Open questions

- [ ] Does Fusion's API expose dialog grouping (tab and group) per parameter, or do we need a mapping file?
- [ ] Can the add-in open Fusion's native setup/operation dialog for a scratch object and wait for it to close?
- [ ] How complete is API support for each geometry selection type in the current build?
- [ ] Which WCS origin/orientation modes and stock modes can be fully set through setup parameters on the base license?
- [ ] How reliable is cylindrical-face matching for counterbored, tapped and chamfered holes?
