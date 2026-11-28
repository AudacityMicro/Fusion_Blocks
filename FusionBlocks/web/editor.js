// Toolpath Blocks - block editor (Milestone 2).
// All ownership rules live in Python (model.normalize); this file asks the
// add-in after every change and refuses the change if it creates a conflict.
"use strict";

// ================================================================ transport
const TOKEN_KEY = "fusionBlocksToken";
const token = (() => {
  const fromUrl = new URLSearchParams(location.search).get("token");
  if (fromUrl) {
    sessionStorage.setItem(TOKEN_KEY, fromUrl);
    history.replaceState(null, "", location.pathname);
    return fromUrl;
  }
  return sessionStorage.getItem(TOKEN_KEY);
})();

async function call(method, params = {}) {
  let res;
  try {
    res = await fetch(`/api/${method}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Blocks-Token": token || "" },
      body: JSON.stringify(params),
    });
  } catch (e) {
    setConnected(false);
    throw new Error("Lost connection to Fusion. Is the add-in still running?");
  }
  const data = await res.json();
  if (!data.ok) {
    const err = new Error(data.error.message);
    err.info = data.error;
    throw err;
  }
  return data.result;
}

// ================================================================ state
const S = {
  template: null,
  norm: { owners: {}, errors: [], warnings: [], mode: "intoSetup" },
  selected: null,           // block id or add-on id
  catalog: null,
  setupTypes: [],
  paletteType: "MillingOperation",
  strategies: {},           // setupType -> [{name, title}]
  dumps: {},                // key -> parameter dump
  toolLibs: null,
  tools: {},                // library url -> tools
  undo: [],
  redo: [],
  dirty: false,
  drag: null,
  connected: false,
  library: [],              // saved templates (listTemplates)
};

const SETUP_TYPE_LABELS = {
  MillingOperation: "Milling",
  TurningOperation: "Turning",
  JetOperation: "Cutting",
  AdditiveOperation: "Additive",
};

const $ = (sel, root = document) => root.querySelector(sel);
const clone = (x) => JSON.parse(JSON.stringify(x));
const uid = (p) => `${p}-${Math.random().toString(36).slice(2, 8)}`;

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return el;
}

function appendAll(el, ...children) {
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) el.append(c);
  return el;
}

function toast(msg, kind = "") {
  const el = h("div", { class: `toast ${kind}` }, msg);
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), kind === "error" ? 6000 : 3500);
}

function setConnected(ok, text) {
  S.connected = ok;
  const pill = $("#conn");
  pill.textContent = text || (ok ? "Connected to Fusion" : "Not connected");
  pill.className = "pill " + (ok ? "pill-on" : "pill-off");
}

// ================================================================ template helpers
function findBlock(id, t = S.template) {
  for (let i = 0; i < t.stack.length; i++) {
    const b = t.stack[i];
    if (b.id === id) return { block: b, list: t.stack, index: i, parent: null };
    if (b.kind === "setup") {
      for (let j = 0; j < (b.stack || []).length; j++) {
        if (b.stack[j].id === id) return { block: b.stack[j], list: b.stack, index: j, parent: b };
      }
    }
  }
  return null;
}

function findAddon(id, t = S.template) {
  for (const b of allBlocks(t)) {
    const i = (b.addons || []).findIndex((a) => a.id === id);
    if (i >= 0) return { addon: b.addons[i], block: b, index: i };
  }
  return null;
}

function allBlocks(t = S.template) {
  const out = [];
  for (const b of t.stack) {
    out.push(b);
    if (b.kind === "setup") out.push(...(b.stack || []));
  }
  return out;
}

function blockLabel(b) {
  if (b.name && b.name.trim()) return b.name.trim();
  if (b.kind === "toolpath") return b.strategy || "Toolpath";
  if (b.kind === "template") return b.ref || "Template";
  return b.kind[0].toUpperCase() + b.kind.slice(1);
}

function catalogEntry(type) {
  return S.catalog.addons.find((a) => a.type === type);
}

function addonLabel(a) {
  const entry = catalogEntry(a.type);
  let label = entry ? entry.label : a.type;
  if (a.type === "override" && a.settings && a.settings.param) label = a.settings.param;
  return label;
}

function setupTypeOf(block, t = S.template) {
  if (block.kind === "setup") return block.setupType || t.setupType;
  if (block.kind === "toolpath") {
    const loc = findBlock(block.id, t);
    return loc && loc.parent ? loc.parent.setupType || t.setupType : t.setupType;
  }
  if (block.kind === "stock") {
    const i = t.stack.indexOf(block);
    const next = t.stack.slice(i + 1).find((b) => b.kind === "setup");
    return next ? next.setupType || t.setupType : t.setupType;
  }
  return t.setupType;
}

function ownersOf(blockId) {
  return S.norm.owners[blockId] || [];
}

function patternMatches(pattern, name) {
  return pattern.endsWith("*") ? name.startsWith(pattern.slice(0, -1)) : pattern === name;
}

function ownerOfParam(blockId, name) {
  return ownersOf(blockId).find((o) => patternMatches(o.pattern, name)) || null;
}

function quote(v) {
  const s = String(v);
  if (s.length >= 2 && s[0] === "'" && s[s.length - 1] === "'") return s;
  return `'${s.replace(/'/g, "\\'")}'`;
}

function unquote(s) {
  if (typeof s === "string" && s.length >= 2 && s[0] === "'" && s[s.length - 1] === "'") {
    return s.slice(1, -1).replace(/\\'/g, "'");
  }
  return s;
}

// ================================================================ commits
async function commit(mutate, { quiet = false } = {}) {
  const draft = clone(S.template);
  mutate(draft);
  let r;
  try {
    r = await call("normalize", { template: draft });
  } catch (e) {
    toast(e.message, "error");
    return false;
  }
  if (r.conflicts.length) {
    toast(r.conflicts[0], "error");
    render();
    return false;
  }
  S.undo.push(clone(S.template));
  if (S.undo.length > 100) S.undo.shift();
  S.redo = [];
  adopt(r);
  S.dirty = true;
  if (!quiet) r.notices.forEach((n) => toast(n));
  render();
  return true;
}

function adopt(r) {
  S.template = r.template;
  S.norm = { owners: r.owners, errors: r.errors, warnings: r.warnings, mode: r.mode };
}

async function renormalize() {
  const r = await call("normalize", { template: S.template });
  adopt(r);
}

async function undo() {
  if (!S.undo.length) return;
  S.redo.push(clone(S.template));
  S.template = S.undo.pop();
  await renormalize();
  S.dirty = true;
  render();
}

async function redo() {
  if (!S.redo.length) return;
  S.undo.push(clone(S.template));
  S.template = S.redo.pop();
  await renormalize();
  S.dirty = true;
  render();
}

// ================================================================ factories
function newBlock(item) {
  if (item.kind === "stock") {
    return { kind: "stock", id: uid("stock"), name: "Stock", enabled: true, settings: {}, defaults: {} };
  }
  if (item.kind === "setup") {
    const n = S.template.stack.filter((b) => b.kind === "setup").length + 1;
    return {
      kind: "setup", id: uid("setup"), name: `Op${n}`, enabled: true,
      setupType: item.setupType, defaults: {}, addons: [], stack: [],
    };
  }
  if (item.kind === "template") {
    return {
      kind: "template", id: uid("tpl"), name: item.name, enabled: true, ref: item.ref,
      version: null, mode: item.mode, blockCount: item.blockCount,
    };
  }
  return {
    kind: "toolpath", id: uid("tp"), name: item.title || item.strategy, enabled: true,
    strategy: item.strategy, defaults: {}, addons: [],
  };
}

function libraryEntry(ref) {
  return S.library.find((x) => x.id === ref) || null;
}

function templateMode(b) {
  const e = libraryEntry(b.ref);
  return (e && e.mode) || b.mode || "intoSetup";
}

async function refreshLibrary() {
  try { S.library = await call("listTemplates"); } catch (e) { S.library = []; }
}

function newAddon(type) {
  const entry = catalogEntry(type);
  const settings = {};
  for (const f of entry.fields) if ("default" in f) settings[f.key] = f.default;
  return { id: uid(type), type, enabled: true, settings };
}

// ================================================================ data loading
function dumpKey(block) {
  const st = setupTypeOf(block);
  return block.kind === "toolpath" ? `S:${st}:${block.strategy}` : `U:${st}`;
}

async function loadDump(block) {
  const key = dumpKey(block);
  if (S.dumps[key]) return S.dumps[key];
  const st = setupTypeOf(block);
  const dump = block.kind === "toolpath"
    ? await call("strategyParametersForType", { setup_type: st, strategy: block.strategy })
    : await call("setupTypeParameters", { setup_type: st });
  dump.byName = Object.fromEntries(dump.parameters.map((p) => [p.name, p]));
  S.dumps[key] = dump;
  return dump;
}

async function loadStrategies(setupType) {
  if (!S.strategies[setupType]) {
    S.strategies[setupType] = await call("strategiesForType", { setup_type: setupType });
  }
  return S.strategies[setupType];
}

async function loadToolLibs() {
  if (!S.toolLibs) S.toolLibs = await call("listToolLibraries");
  return S.toolLibs;
}

async function loadTools(url) {
  if (!S.tools[url]) S.tools[url] = await call("listTools", { library_url: url });
  return S.tools[url];
}

// ================================================================ rendering
function render() {
  $("#tpl-name").value = S.template.name || "";
  $("#tpl-version").textContent = S.template.version
    ? `v${S.template.version}${S.dirty ? " · edited" : ""}`
    : S.dirty ? "unsaved" : "";
  $("#btn-undo").disabled = !S.undo.length;
  $("#btn-redo").disabled = !S.redo.length;
  renderPalette();
  renderCanvas();
  renderInspector();
  renderStatus();
}

// ---------------------------------------------------------------- palette
function renderPalette() {
  const body = $("#palette-body");
  const q = $("#palette-search").value.trim().toLowerCase();
  const match = (...texts) => !q || texts.some((t) => (t || "").toLowerCase().includes(q));
  body.innerHTML = "";

  const section = (title, extra) => {
    const sec = h("div", { class: "pal-section" }, h("h3", {}, title, extra || null));
    body.appendChild(sec);
    return sec;
  };
  const item = (sec, swClass, label, payload, note) => {
    sec.appendChild(h("div", {
      class: "pal-item", draggable: "true",
      ondragstart: (e) => startDrag(e, { from: "palette", item: payload }),
      ondragend: endDrag,
      ondblclick: () => quickAdd(payload),
      title: "Drag onto the canvas (or double-click to add)",
    }, h("span", { class: `sw ${swClass}` }), label, note ? h("small", {}, note) : null));
  };

  if (match("stock", "material")) {
    item(section("Stock"), "sw-stock", "Stock", { kind: "stock" });
  }

  const setupSec = section("Setups");
  const types = S.setupTypes.filter((t) => SETUP_TYPE_LABELS[t.name] && t.name !== "AdditiveOperation");
  for (const t of types) {
    const label = `${SETUP_TYPE_LABELS[t.name]} setup`;
    if (match(label, "setup")) item(setupSec, "sw-setup", label, { kind: "setup", setupType: t.name });
  }

  const typeSelect = h("select", {
    onchange: async (e) => { S.paletteType = e.target.value; await refreshPaletteStrategies(); },
  }, ...types.map((t) => h("option", { value: t.name, selected: t.name === S.paletteType },
    SETUP_TYPE_LABELS[t.name])));
  const reload = h("button", {
    class: "link", title: "Reload toolpaths and parameters from Fusion",
    onclick: async () => { S.strategies = {}; S.dumps = {}; S.toolLibs = null; S.tools = {}; renderPalette(); await refreshPaletteStrategies(); },
  }, "Reload");
  const tpSec = section("Toolpaths", h("span", { style: "display:flex;gap:8px;align-items:center" }, reload, typeSelect));
  const strategies = S.strategies[S.paletteType];
  if (!strategies) {
    tpSec.appendChild(h("div", { class: "pal-empty" },
      S.strategyError || (S.connected ? "Loading…" : "Connect to Fusion to list toolpaths.")));
  } else {
    const shown = strategies.filter((s) => match(s.title, s.name));
    if (!shown.length) tpSec.appendChild(h("div", { class: "pal-empty" }, "No matches."));
    for (const s of shown) {
      item(tpSec, "sw-toolpath", s.title, { kind: "toolpath", strategy: s.name, title: s.title });
    }
  }

  const libSec = section("Saved templates");
  const libItems = S.library.filter((x) => x.id !== S.template.id && match(x.name, x.id));
  if (!libItems.length) {
    const others = S.library.filter((x) => x.id !== S.template.id).length;
    libSec.appendChild(h("div", { class: "pal-empty" },
      others ? "No matches." : "Saved templates show here, ready to drop into this one."));
  }
  for (const x of libItems) {
    item(libSec, "sw-template", x.name, { kind: "template", ref: x.id, name: x.name, mode: x.mode, blockCount: x.blockCount },
      x.mode === "newSetups" ? "setups" : "toolpaths");
  }

  if (match("import", "capture", "fusion", "setup", "operation")) {
    const fus = section("From Fusion");
    fus.appendChild(h("button", { class: "pal-btn", onclick: openImportSetup, title: "Turn a setup in the open document into Stock + Setup blocks with all its toolpaths" }, "Import a setup…"));
    fus.appendChild(h("button", { class: "pal-btn", onclick: openCaptureOperation, title: "Turn one operation in the open document into a toolpath block" }, "Capture an operation…"));
    fus.appendChild(h("button", { class: "pal-btn", onclick: captureSelected, title: "Capture the operation selected in Fusion's browser" }, "Capture selected operation"));
  }

  const addSec = section("Add-ons");
  for (const a of S.catalog.addons) {
    if (match(a.label, a.description)) {
      item(addSec, "sw-addon", a.label, { kind: "addon", type: a.type }, a.appliesTo.join("/"));
    }
  }
}

async function refreshPaletteStrategies() {
  S.strategyError = null;
  try {
    await loadStrategies(S.paletteType);
  } catch (e) {
    S.strategyError = e.message;
    toast(e.message, "error");
  }
  renderPalette();
}

// ---------------------------------------------------------------- canvas
function errorsFor(id) {
  return S.norm.errors.filter((e) => e.blockId === id);
}

function renderCanvas() {
  const canvas = $("#canvas");
  canvas.innerHTML = "";
  const t = S.template;
  if (!t.stack.length) {
    canvas.appendChild(h("div", { class: "canvas-empty" },
      h("div", {}, h("b", {}, "Drag blocks here.")),
      h("div", {}, "Start with Stock, then a Setup, then toolpaths inside it. Or drop toolpaths straight in to make a template you apply into an existing setup."),
    ));
    canvas.firstChild.appendChild(makeGap(null, 0, true));
    return;
  }
  canvas.appendChild(makeGap(null, 0));
  t.stack.forEach((b, i) => {
    canvas.appendChild(renderBlock(b, String(i + 1)));
    canvas.appendChild(makeGap(null, i + 1));
  });
}

function makeGap(parentId, index, big = false) {
  const gap = h("div", { class: "gap", dataset: { parent: parentId || "", index: String(index) } });
  if (big) gap.style.height = "60px";
  gap.addEventListener("dragover", (e) => {
    if (canDropOnGap(parentId)) { e.preventDefault(); gap.classList.add("drop-ok"); }
  });
  gap.addEventListener("dragleave", () => gap.classList.remove("drop-ok"));
  gap.addEventListener("drop", (e) => { e.preventDefault(); gap.classList.remove("drop-ok"); dropOnGap(parentId, index); });
  return gap;
}

function renderBlock(b, step) {
  const errs = errorsFor(b.id);
  const classes = ["lego", `lego-${b.kind}`];
  if (S.selected === b.id) classes.push("selected");
  if (b.enabled === false) classes.push("disabled");
  if (errs.length) classes.push("has-error");

  let sub = "";
  if (b.kind === "toolpath") sub = b.strategy;
  if (b.kind === "setup") sub = `${SETUP_TYPE_LABELS[b.setupType] || b.setupType} setup`;
  if (b.kind === "stock") sub = stockSummary(b);
  if (b.kind === "template") {
    const e = libraryEntry(b.ref);
    const ver = b.version ? `v${b.version}` : `latest${e ? ` (v${e.latestVersion})` : ""}`;
    const n = (e && e.blockCount) || b.blockCount;
    sub = `template · ${ver} · ${templateMode(b) === "newSetups" ? "creates setups" : "toolpaths"}${n ? ` · ${n} blocks` : ""}${e ? "" : " · missing"}`;
  }

  const el = h("div", {
    class: classes.join(" "), draggable: "true", dataset: { id: b.id },
    title: errs.map((e) => e.message).join("\n") || null,
    onclick: (e) => { e.stopPropagation(); select(b.id); },
    ondragstart: (e) => { e.stopPropagation(); startDrag(e, { from: "block", id: b.id }); el.classList.add("dragging"); },
    ondragend: (e) => { el.classList.remove("dragging"); endDrag(e); },
  },
  h("div", { class: "lego-head" },
    h("span", { class: "step" }, step),
    h("span", { class: "lego-title" }, blockLabel(b)),
    h("span", { class: "lego-sub" }, sub),
    errs.length ? h("span", { class: "lego-err" }, `${errs.length} issue${errs.length > 1 ? "s" : ""}`) : null,
  ));

  if (b.kind === "setup" || b.kind === "toolpath") el.appendChild(renderSockets(b));

  if (b.kind === "setup") {
    const inner = h("div", { class: "lego-inner" });
    inner.appendChild(makeGap(b.id, 0));
    if (!(b.stack || []).length) inner.appendChild(h("div", { class: "inner-empty" }, "Drop toolpaths here"));
    (b.stack || []).forEach((c, j) => {
      inner.appendChild(renderBlock(c, `${step}.${j + 1}`));
      inner.appendChild(makeGap(b.id, j + 1));
    });
    el.appendChild(inner);
  }
  return el;
}

function stockSummary(b) {
  const s = b.settings || {};
  const bits = [];
  if (s.mode) bits.push(s.mode);
  if (s.offsetSides) bits.push(`sides ${s.offsetSides}`);
  if (s.offsetTop) bits.push(`top ${s.offsetTop}`);
  const n = Object.keys(b.defaults || {}).length;
  if (n) bits.push(`${n} stock value${n === 1 ? "" : "s"}`);
  return bits.join(", ") || "stock";
}

function renderSockets(b) {
  const wrap = h("div", { class: "sockets" });
  for (const entry of S.catalog.addons.filter((a) => a.appliesTo.includes(b.kind))) {
    const present = (b.addons || []).filter((a) => a.type === entry.type);
    for (const a of present) {
      wrap.appendChild(h("span", {
        class: `chip${S.selected === a.id ? " selected" : ""}${a.enabled === false ? " off" : ""}`,
        draggable: "true",
        title: entry.description,
        onclick: (e) => { e.stopPropagation(); select(a.id); },
        ondragstart: (e) => { e.stopPropagation(); startDrag(e, { from: "addon", id: a.id }); },
        ondragend: endDrag,
      }, addonLabel(a)));
    }
    if (!present.length || entry.multiple) {
      const socket = h("span", { class: "socket", title: `Drop a ${entry.label} add-on here` },
        entry.multiple && present.length ? `+ ${entry.label}` : entry.label);
      socket.addEventListener("dragover", (e) => {
        if (canDropAddon(b, entry)) { e.preventDefault(); e.stopPropagation(); socket.classList.add("drop-ok"); }
      });
      socket.addEventListener("dragleave", () => socket.classList.remove("drop-ok"));
      socket.addEventListener("drop", (e) => {
        e.preventDefault(); e.stopPropagation(); socket.classList.remove("drop-ok"); dropAddon(b.id);
      });
      socket.addEventListener("click", (e) => { e.stopPropagation(); addAddonTo(b.id, entry.type); });
      wrap.appendChild(socket);
    }
  }
  return wrap;
}

// ---------------------------------------------------------------- drag & drop
function startDrag(e, payload) {
  S.drag = payload;
  e.dataTransfer.effectAllowed = "move";
  e.dataTransfer.setData("text/plain", JSON.stringify(payload));
  if (payload.from !== "palette") $("#trash").classList.add("visible");
}

function endDrag() {
  S.drag = null;
  $("#trash").classList.remove("visible", "drop-ok");
  document.querySelectorAll(".drop-ok").forEach((x) => x.classList.remove("drop-ok"));
}

function dragKind() {
  const d = S.drag;
  if (!d) return null;
  if (d.from === "palette") return d.item.kind;
  if (d.from === "addon") return "addon";
  const loc = findBlock(d.id);
  return loc ? loc.block.kind : null;
}

function dragTemplateMode() {
  const d = S.drag;
  if (!d) return null;
  if (d.from === "palette") return d.item.mode || "intoSetup";
  const loc = findBlock(d.id);
  return loc ? templateMode(loc.block) : null;
}

function canDropOnGap(parentId) {
  const kind = dragKind();
  if (!kind || kind === "addon") return false;
  if (parentId) return kind === "toolpath" || (kind === "template" && dragTemplateMode() === "intoSetup");
  return ["stock", "setup", "toolpath", "template"].includes(kind);
}

function canDropAddon(block, entry) {
  const d = S.drag;
  if (!d) return false;
  let type;
  if (d.from === "palette" && d.item.kind === "addon") type = d.item.type;
  else if (d.from === "addon") { const loc = findAddon(d.id); type = loc && loc.addon.type; }
  return type === entry.type && entry.appliesTo.includes(block.kind);
}

async function dropOnGap(parentId, index) {
  const d = S.drag;
  endDrag();
  if (!d) return;
  if (d.from === "palette") {
    const block = newBlock(d.item);
    const ok = await commit((t) => {
      const list = parentId ? findBlock(parentId, t).block.stack : t.stack;
      list.splice(index, 0, block);
    });
    if (ok) select(block.id);
    return;
  }
  if (d.from === "block") {
    await commit((t) => {
      const loc = findBlock(d.id, t);
      if (!loc) return;
      const target = parentId ? findBlock(parentId, t).block : null;
      if (target && target.id === d.id) return; // into itself
      const list = target ? target.stack : t.stack;
      let i = index;
      if (loc.list === list && loc.index < index) i -= 1;
      loc.list.splice(loc.index, 1);
      list.splice(i, 0, loc.block);
    });
  }
}

async function dropAddon(blockId) {
  const d = S.drag;
  endDrag();
  if (!d) return;
  if (d.from === "palette") return addAddonTo(blockId, d.item.type);
  if (d.from === "addon") {
    await commit((t) => {
      const loc = findAddon(d.id, t);
      const target = findBlock(blockId, t).block;
      if (!loc || loc.block.id === blockId) return;
      loc.block.addons.splice(loc.index, 1);
      (target.addons = target.addons || []).push(loc.addon);
    });
  }
}

async function addAddonTo(blockId, type) {
  const addon = newAddon(type);
  const ok = await commit((t) => {
    const b = findBlock(blockId, t).block;
    (b.addons = b.addons || []).push(addon);
  });
  if (ok) select(addon.id);
}

async function quickAdd(item) {
  // Double-click in the palette: add to the selected block/setup or the end.
  const sel = S.selected && (findBlock(S.selected) || findAddon(S.selected));
  const selBlock = sel ? (sel.block || null) : null;
  if (item.kind === "addon") {
    if (!selBlock) { toast("Select a block first, then double-click an add-on."); return; }
    return addAddonTo(selBlock.id, item.type);
  }
  const block = newBlock(item);
  const ok = await commit((t) => {
    if (item.kind === "toolpath" || (item.kind === "template" && item.mode !== "newSetups")) {
      const selLoc = selBlock ? findBlock(selBlock.id, t) : null;
      const setup = selLoc ? (selLoc.block.kind === "setup" ? selLoc.block : selLoc.parent) : null;
      const lastSetup = [...t.stack].reverse().find((b) => b.kind === "setup");
      const target = setup || lastSetup;
      if (target) { target.stack.push(block); return; }
    }
    t.stack.push(block);
  });
  if (ok) select(block.id);
}

async function removeSelected() {
  const id = S.selected;
  if (!id) return;
  await removeById(id);
}

async function removeById(id) {
  const ok = await commit((t) => {
    const b = findBlock(id, t);
    if (b) { b.list.splice(b.index, 1); return; }
    const a = findAddon(id, t);
    if (a) a.block.addons.splice(a.index, 1);
  });
  if (ok && S.selected === id) S.selected = null;
  render();
}

function setupTrash() {
  const trash = $("#trash");
  trash.addEventListener("dragover", (e) => {
    if (S.drag && S.drag.from !== "palette") { e.preventDefault(); trash.classList.add("drop-ok"); }
  });
  trash.addEventListener("dragleave", () => trash.classList.remove("drop-ok"));
  trash.addEventListener("drop", (e) => {
    e.preventDefault();
    const d = S.drag;
    endDrag();
    if (d) removeById(d.id);
  });
}

// ---------------------------------------------------------------- selection
function select(id) {
  S.selected = id;
  render();
}

// ---------------------------------------------------------------- inspector
function field(label, control, help) {
  return h("div", { class: "field" }, h("label", {}, label), control, help ? h("div", { class: "help" }, help) : null);
}

function checkField(label, checked, onchange) {
  return h("div", { class: "field check" },
    h("label", {}, h("input", { type: "checkbox", checked, onchange: (e) => onchange(e.target.checked) }), label));
}

function textInput(value, onchange, { mono = false, placeholder = "" } = {}) {
  return h("input", {
    type: "text", class: mono ? "mono" : "", value: value ?? "", placeholder,
    onchange: (e) => onchange(e.target.value),
  });
}

function renderInspector() {
  const pane = $("#inspector");
  pane.innerHTML = "";
  const blockLoc = S.selected ? findBlock(S.selected) : null;
  const addonLoc = !blockLoc && S.selected ? findAddon(S.selected) : null;
  if (blockLoc) renderBlockInspector(pane, blockLoc.block);
  else if (addonLoc) renderAddonInspector(pane, addonLoc.addon, addonLoc.block);
  else renderTemplateInspector(pane);
}

function issuesList(blockId) {
  const items = [
    ...S.norm.errors.filter((e) => !blockId || e.blockId === blockId).map((e) => ["error", e]),
    ...S.norm.warnings.filter((e) => !blockId || e.blockId === blockId).map((e) => ["warning", e]),
  ];
  if (!items.length) return null;
  return h("div", { class: "issues" }, ...items.map(([kind, e]) => h("div", {
    class: `issue ${kind}`, onclick: () => e.blockId && select(e.blockId),
  }, e.message)));
}

function renderTemplateInspector(pane) {
  const t = S.template;
  appendAll(pane,
    h("div", { class: "kind" }, "Template"),
    h("h2", {}, t.name || "Untitled"),
    h("p", { class: "muted" }, S.norm.mode === "newSetups"
      ? "Creates new setups when applied."
      : "Toolpaths only: applied into a setup you pick."),
  );
  if (S.norm.mode === "intoSetup") {
    const types = S.setupTypes.filter((x) => SETUP_TYPE_LABELS[x.name] && x.name !== "AdditiveOperation");
    pane.appendChild(field("Setup type", h("select", {
      onchange: (e) => commit((d) => { d.setupType = e.target.value; }),
    }, ...types.map((x) => h("option", { value: x.name, selected: x.name === t.setupType }, SETUP_TYPE_LABELS[x.name])))));
  }
  pane.appendChild(h("p", { class: "muted" }, "Select a block or add-on to edit it. Delete removes the selection."));
  const issues = issuesList(null);
  if (issues) pane.appendChild(issues);
  if (S.libraryInfo) pane.appendChild(h("p", { class: "muted mono" }, `Library: ${S.libraryInfo.templatesDir}`));
}

function renderTemplateBlockInspector(pane, b) {
  const e = libraryEntry(b.ref);
  appendAll(pane,
    h("div", { class: "kind" }, "Nested template"),
    h("h2", {}, blockLabel(b)),
    h("p", { class: "muted mono" }, b.ref),
    e ? null : h("div", { class: "issue error" }, "This template is not in the library."),
  );
  pane.appendChild(checkField("Enabled", b.enabled !== false,
    (v) => commit((t) => { findBlock(b.id, t).block.enabled = v; })));
  if (e) {
    pane.appendChild(field("Version", h("select", {
      onchange: (ev) => commit((t) => { findBlock(b.id, t).block.version = ev.target.value ? Number(ev.target.value) : null; }),
    }, h("option", { value: "", selected: !b.version }, `Latest (v${e.latestVersion}), follows updates`),
    ...[...e.versions].reverse().map((v) => h("option", { value: v, selected: b.version === v }, `Pinned to v${v}`)))));
  }
  pane.appendChild(h("p", { class: "muted" }, "Linked, not copied: applying uses the saved template. Unpack to copy its blocks in and edit them here."));
  pane.appendChild(h("div", { class: "row-actions" },
    h("button", { onclick: () => unpackTemplate(b.id), disabled: !e }, "Unpack"),
    h("button", { onclick: () => openTemplateForEdit(b.ref), disabled: !e }, "Open template"),
    h("button", { class: "danger", onclick: () => removeById(b.id) }, "Delete")));
  const issues = issuesList(b.id);
  if (issues) pane.appendChild(issues);
}

function reId(block) {
  const b = clone(block);
  b.id = uid(b.kind === "setup" ? "setup" : b.kind === "stock" ? "stock" : b.kind === "template" ? "tpl" : "tp");
  for (const a of b.addons || []) a.id = uid(a.type);
  if (b.stack) b.stack = b.stack.map(reId);
  return b;
}

async function unpackTemplate(blockId) {
  const b = findBlock(blockId).block;
  let child;
  try { child = await call("loadTemplate", { id: b.ref, version: b.version }); } catch (e) { toast(e.message, "error"); return; }
  const blocks = child.stack.map(reId);
  await commit((t) => {
    const loc = findBlock(blockId, t);
    loc.list.splice(loc.index, 1, ...blocks);
  });
  S.selected = null;
  render();
}

async function openTemplateForEdit(ref) {
  if (S.dirty && !confirm("Discard unsaved changes to this template?")) return;
  try { await loadTemplate(await call("loadTemplate", { id: ref })); } catch (e) { toast(e.message, "error"); }
}

function renderBlockInspector(pane, b) {
  if (b.kind === "template") { renderTemplateBlockInspector(pane, b); return; }
  const kindLabel = b.kind === "toolpath" ? `Toolpath · ${b.strategy}` : b.kind === "setup"
    ? `${SETUP_TYPE_LABELS[b.setupType] || b.setupType} setup` : "Stock";
  appendAll(pane, h("div", { class: "kind" }, kindLabel), h("h2", {}, blockLabel(b)));
  pane.appendChild(field("Name", textInput(b.name, (v) => commit((t) => { findBlock(b.id, t).block.name = v; }))));
  pane.appendChild(checkField("Enabled", b.enabled !== false,
    (v) => commit((t) => { findBlock(b.id, t).block.enabled = v; })));

  if (b.kind === "stock") {
    pane.appendChild(h("hr"));
    const holder = h("div", {}, h("div", { class: "muted" }, "Loading stock options…"));
    pane.appendChild(holder);
    renderStockFields(holder, b);
  }

  const changed = Object.keys(b.defaults || {}).length;
  pane.appendChild(h("hr"));
  const label = b.kind === "toolpath" ? "Edit all toolpath parameters"
    : b.kind === "setup" ? "Edit all setup parameters" : "Other stock parameters";
  pane.appendChild(h("div", { class: "row-actions" },
    h("button", { onclick: () => openParamEditor(b.id) }, label),
    h("button", { class: "danger", onclick: () => removeById(b.id) }, "Delete")));
  pane.appendChild(h("p", { class: "muted" }, changed
    ? `${changed} default${changed > 1 ? "s" : ""} set on this block.`
    : "All parameters at Fusion defaults (or owned by add-ons)."));

  const owners = ownersOf(b.id);
  if (owners.length) {
    pane.appendChild(h("div", { class: "owned-note" },
      "Owned elsewhere: ", owners.map((o) => `${o.pattern} (${o.ownerLabel})`).join(", ")));
  }
  const issues = issuesList(b.id);
  if (issues) pane.appendChild(issues);
}

async function renderStockFields(holder, b) {
  let dump = null;
  try { dump = await loadDump(b); } catch (e) { /* offline: plain inputs */ }
  holder.innerHTML = "";
  for (const f of S.catalog.stockFields) {
    holder.appendChild(renderSettingField(f, (b.settings || {})[f.key], dump, (v) =>
      commit((t) => { const blk = findBlock(b.id, t).block; blk.settings = blk.settings || {}; blk.settings[f.key] = v; })));
  }
}

function showIfOk(f, settings) {
  if (!f.showIf) return true;
  const [key, val] = f.showIf.split("=");
  return val === undefined ? !!settings[key] : settings[key] === val;
}

function renderAddonInspector(pane, a, block) {
  const entry = catalogEntry(a.type);
  appendAll(pane,
    h("div", { class: "kind" }, `Add-on on ${blockLabel(block)}`),
    h("h2", {}, entry.label),
    h("p", { class: "muted" }, entry.description),
  );
  pane.appendChild(checkField("Enabled", a.enabled !== false,
    (v) => commit((t) => { findAddon(a.id, t).addon.enabled = v; })));
  const holder = h("div", {}, h("div", { class: "muted" }, "Loading…"));
  pane.appendChild(holder);
  pane.appendChild(h("div", { class: "row-actions" },
    h("button", { onclick: () => select(block.id) }, `Go to ${blockLabel(block)}`),
    h("button", { class: "danger", onclick: () => removeById(a.id) }, "Remove")));
  const owned = ownersOf(block.id).filter((o) => o.ownerId === a.id).map((o) => o.pattern);
  if (owned.length) pane.appendChild(h("div", { class: "owned-note" }, "Owns: ", owned.join(", ")));
  renderAddonFields(holder, a, block);
}

async function renderAddonFields(holder, a, block) {
  const entry = catalogEntry(a.type);
  let dump = null;
  const needsDump = entry.fields.some((f) => ["paramChoice", "paramName", "paramValue"].includes(f.kind));
  if (needsDump) {
    try { dump = await loadDump(block); } catch (e) { toast(e.message, "error"); }
  }
  holder.innerHTML = "";
  const settings = a.settings || {};
  const set = (key, v) => commit((t) => {
    const ad = findAddon(a.id, t).addon;
    ad.settings = ad.settings || {};
    ad.settings[key] = v;
  });
  for (const f of entry.fields) {
    if (!showIfOk(f, settings)) continue;
    if (f.kind === "tool") { holder.appendChild(await renderToolField(settings.tool || {}, (v) => set("tool", v))); continue; }
    if (f.kind === "paramName") { holder.appendChild(renderParamNameField(f, settings[f.key], dump, block, a, (v) => set(f.key, v))); continue; }
    if (f.kind === "paramValue") { holder.appendChild(renderParamValueField(f, settings[f.key], dump && dump.byName[settings[f.for]], (v) => set(f.key, v))); continue; }
    holder.appendChild(renderSettingField(f, settings[f.key], dump, (v) => set(f.key, v)));
  }
}

function renderSettingField(f, value, dump, onchange) {
  if (f.kind === "bool") return checkField(f.label, !!value, onchange);
  if (f.kind === "expr" || f.kind === "text") {
    return field(f.label, textInput(value, onchange, { mono: f.kind === "expr", placeholder: f.kind === "expr" ? "e.g. 0.05 in" : "" }));
  }
  if (f.kind === "choice") {
    return field(f.label, h("select", { onchange: (e) => onchange(e.target.value) },
      ...f.choices.map((c) => h("option", { value: c.value, selected: c.value === (value ?? "") }, c.name))), f.help);
  }
  if (f.kind === "paramChoice") {
    const p = dump && dump.byName[f.param];
    if (!p || !p.choices) {
      return field(f.label, textInput(value, onchange, { mono: true }),
        dump ? `Fusion has no '${f.param}' choice list here; type the value.` : "Connect to Fusion to list choices.");
    }
    return field(f.label, h("select", { onchange: (e) => onchange(e.target.value) },
      h("option", { value: "", selected: !value }, isFormula(p.expression)
        ? "(Fusion default)" : `(Fusion default: ${choiceName(p, unquote(p.expression))})`),
      ...p.choices.map((c) => h("option", { value: unquote(c.value), selected: unquote(c.value) === unquote(value) }, c.name))));
  }
  return field(f.label, textInput(value, onchange));
}

function isFormula(expr) {
  const t = String(expr || "");
  return t.includes("_") || t.includes("?") || t.includes("(") || t.includes("Math.");
}

function choiceName(p, value) {
  const c = (p.choices || []).find((x) => unquote(x.value) === unquote(value));
  return c ? c.name : value;
}

function renderParamNameField(f, value, dump, block, addon, onchange) {
  const listId = uid("dl");
  const input = h("input", {
    type: "text", class: "mono", value: value || "", list: listId, placeholder: "parameter name",
    onchange: (e) => onchange(e.target.value.trim()),
  });
  const dl = h("datalist", { id: listId });
  if (dump) {
    for (const p of dump.parameters) {
      const owner = ownerOfParam(block.id, p.name);
      if (owner && owner.ownerId !== addon.id) continue;
      dl.appendChild(h("option", { value: p.name }, p.title || ""));
    }
  }
  const p = dump && value ? dump.byName[value] : null;
  const help = !value ? "Start typing to search Fusion's parameters." : p ? p.title : dump ? "Not a parameter of this strategy." : null;
  return h("div", {}, field(f.label, input, help), dl);
}

function renderParamValueField(f, value, p, onchange) {
  if (p && p.kind === "choice" && p.choices) {
    return field(f.label, h("select", { onchange: (e) => onchange(quote(e.target.value)) },
      h("option", { value: "", selected: !value }, "(pick)"),
      ...p.choices.map((c) => h("option", { value: unquote(c.value), selected: quote(c.value) === quote(unquote(value || "")) }, c.name))));
  }
  if (p && p.kind === "boolean") {
    return field(f.label, h("select", { onchange: (e) => onchange(e.target.value) },
      ...["true", "false"].map((v) => h("option", { value: v, selected: v === value }, v))));
  }
  return field(f.label, textInput(value, onchange, { mono: true, placeholder: p ? p.expression : "expression" }),
    p ? `Fusion default: ${p.expression}` : null);
}

function cuttingNote(tool, onchange) {
  const cutting = tool.cutting || {};
  const names = Object.keys(cutting);
  if (!names.length) return null;
  const rows = names.map((n) => h("div", { class: "mono", style: "font-size:11.5px" }, `${n.replace("tool_", "")} = ${cutting[n]}`));
  return h("div", { class: "owned-note" },
    h("div", {}, h("b", {}, `Cutting data from Fusion (${names.length})`), " is written after the preset, so these values win:"),
    ...rows,
    h("div", { style: "margin-top:6px" }, h("button", {
      onclick: () => { const t2 = { ...tool }; delete t2.cutting; onchange(t2); },
    }, "Use the preset's values instead")));
}

async function renderToolField(tool, onchange) {
  const box = h("div", {});
  if (tool.json) {
    box.appendChild(h("div", { class: "owned-note" },
      h("b", {}, `T${tool.number ?? "?"} · ${tool.description || "tool"} · ${tool.diameter || ""}${tool.flutes ? ` · ${tool.flutes} flutes` : ""}`),
      h("div", {}, "An exact copy of the tool from the operation it was captured from, including any edits made there."),
      h("div", { style: "margin-top:6px" }, h("button", {
        onclick: () => { const t2 = { ...tool }; delete t2.json; onchange(t2); },
      }, "Pick from a library instead"))));
    if (tool.preset) box.appendChild(h("p", { class: "muted" }, `Preset: ${tool.preset}`));
    const note = cuttingNote(tool, onchange);
    if (note) box.appendChild(note);
    return box;
  }
  let libs = [];
  try { libs = await loadToolLibs(); } catch (e) {
    box.appendChild(h("div", { class: "help" }, e.message));
    return box;
  }
  const libSelect = h("select", {
    onchange: (e) => onchange({ library: e.target.value, description: null, number: null, preset: null }),
  }, h("option", { value: "", selected: !tool.library }, "(pick a library)"),
  ...libs.map((l) => h("option", { value: l.url, selected: l.url === tool.library }, `${l.name} · ${l.location}`)));
  box.appendChild(field("Tool library", libSelect));
  if (!tool.library) return box;

  let tools = [];
  try { tools = await loadTools(tool.library); } catch (e) {
    box.appendChild(h("div", { class: "help" }, e.message));
    return box;
  }
  const sameTool = (x) => x.description === tool.description && (tool.number == null || x.number === tool.number);
  const current = (tool.index != null && tools[tool.index] && sameTool(tools[tool.index]))
    ? tools[tool.index] : tools.find(sameTool);
  const toolSelect = h("select", {
    onchange: (e) => {
      const x = tools[Number(e.target.value)];
      onchange({ library: tool.library, index: x.index, description: x.description, number: x.number,
        diameter: x.diameter, flutes: x.flutes, preset: x.presets[0] || null });
    },
  }, h("option", { value: "", selected: !current }, tools.length ? "(pick a tool)" : "(library is empty)"),
  ...tools.map((x, i) => h("option", { value: String(i), selected: x === current },
    `T${x.number ?? "?"} · ${x.description || "(no description)"} · ${x.diameter || ""}`)));
  box.appendChild(field("Tool", toolSelect));
  if (!current) return box;

  const presetSelect = h("select", {
    onchange: (e) => onchange({ ...tool, preset: e.target.value || null }),
  }, h("option", { value: "", selected: !tool.preset }, "(tool defaults)"),
  ...current.presets.map((p) => h("option", { value: p, selected: p === tool.preset }, p)));
  box.appendChild(field("Feeds & speeds preset", presetSelect,
    current.presets.length ? null : "This tool has no presets."));
  const note = cuttingNote(tool, onchange);
  if (note) box.appendChild(note);
  return box;
}

// ---------------------------------------------------------------- status bar
function renderStatus() {
  const bar = $("#statusbar");
  const e = S.norm.errors.length;
  const w = S.norm.warnings.length;
  const blocks = allBlocks().length;
  bar.innerHTML = "";
  appendAll(bar,
    h("span", {}, `${blocks} block${blocks === 1 ? "" : "s"}`),
    h("span", {}, S.norm.mode === "newSetups" ? "Creates new setups" : "Applies into an existing setup"),
    e ? h("span", { class: "err" }, `${e} error${e > 1 ? "s" : ""}`) : h("span", {}, "No errors"),
    w ? h("span", { class: "warn" }, `${w} warning${w > 1 ? "s" : ""}`) : null,
  );
}

// ================================================================ modals
function openModal(title, body, footButtons = []) {
  const modal = $("#modal");
  modal.innerHTML = "";
  appendAll(modal,
    h("div", { class: "modal-head" }, h("h2", {}, title), h("button", { class: "close", onclick: closeModal }, "Close")),
    h("div", { class: "modal-body" }, body),
  );
  if (footButtons.length) modal.appendChild(h("div", { class: "modal-foot" }, ...footButtons));
  $("#modal-backdrop").classList.remove("hidden");
}

function closeModal() {
  $("#modal-backdrop").classList.add("hidden");
  $("#modal").innerHTML = "";
}

// ---------------------------------------------------------------- parameter editor
async function openParamEditor(blockId) {
  const b = findBlock(blockId).block;
  let dump;
  try { dump = await loadDump(b); } catch (e) { toast(e.message, "error"); return; }
  const isStock = b.kind === "stock";
  const stockWritten = new Set();
  if (isStock) {
    const s = b.settings || {};
    if (s.mode) stockWritten.add("job_stockMode");
    if (s.offsetSides || s.offsetTop || s.offsetBottom) stockWritten.add("job_stockOffsetMode");
    if (s.offsetSides) stockWritten.add("job_stockOffsetSides");
    if (s.offsetTop) stockWritten.add("job_stockOffsetTop");
    if (s.offsetBottom) stockWritten.add("job_stockOffsetBottom");
  }

  const filter = h("input", { type: "search", placeholder: "Filter by name or title" });
  const changedOnly = h("input", { type: "checkbox" });
  const tbody = h("tbody");
  const table = h("table", { class: "params" },
    h("thead", {}, h("tr", {}, h("th", {}, "Name"), h("th", {}, "Title"), h("th", {}, "Value"), h("th", {}, "Owner"))),
    tbody);

  const draw = () => {
    const cur = findBlock(blockId).block; // re-read after commits
    const q = filter.value.trim().toLowerCase();
    tbody.innerHTML = "";
    let shown = 0;
    for (const p of dump.parameters) {
      if (isStock && !S.catalog.stockOwns.some((pat) => patternMatches(pat, p.name))) continue;
      if (q && !`${p.name} ${p.title}`.toLowerCase().includes(q)) continue;
      const has = Object.prototype.hasOwnProperty.call(cur.defaults || {}, p.name);
      if (changedOnly.checked && !has) continue;
      if (++shown > 600) break;

      let owner = isStock ? null : ownerOfParam(blockId, p.name);
      if (isStock && stockWritten.has(p.name)) owner = { ownerLabel: "Stock settings", ownerId: blockId };
      const locked = !!owner || p.kind === "geometry" || p.isEditable === false;
      const value = has ? cur.defaults[p.name] : p.expression;
      const row = h("tr", { class: `${has ? "changed" : ""} ${locked ? "locked" : ""}` },
        h("td", { class: "mono" }, p.name),
        h("td", {}, p.title || ""),
        h("td", { class: "val" }, locked ? lockedValue(p, owner) : valueEditor(p, value, (v) => setDefault(blockId, p, v))),
        h("td", { class: "owner" },
          owner ? h("span", { class: "owner-tag", title: "Click to go to the owner", onclick: () => { closeModal(); select(owner.ownerId); } }, owner.ownerLabel)
            : has ? h("button", { class: "link", onclick: () => setDefault(blockId, p, null) }, "Reset")
              : h("span", { class: "muted" }, "Fusion default")),
      );
      tbody.appendChild(row);
    }
    if (!shown) tbody.appendChild(h("tr", {}, h("td", { colspan: "4", class: "muted" }, "Nothing matches.")));
  };

  async function setDefault(id, p, v) {
    await commit((t) => {
      const blk = findBlock(id, t).block;
      blk.defaults = blk.defaults || {};
      if (v === null || v === undefined || v === p.expression) delete blk.defaults[p.name];
      else blk.defaults[p.name] = v;
    }, { quiet: true });
    draw();
  }

  filter.addEventListener("input", draw);
  changedOnly.addEventListener("change", draw);
  const title = isStock ? "Stock parameters" : `${blockLabel(b)} · all parameters`;
  openModal(title, h("div", {},
    h("div", { class: "modal-tools" }, filter, h("label", { class: "muted" }, changedOnly, " Changed only"),
      h("span", { class: "muted" }, `${dump.count} parameters · values you set become this block's defaults`)),
    table));
  draw();
  filter.focus();
}

function lockedValue(p, owner) {
  if (p.kind === "geometry") return h("span", { class: "muted" }, "selection (set by geometry add-ons, Milestone 3)");
  if (owner) return h("span", { class: "muted" }, `set by ${owner.ownerLabel}`);
  return h("span", { class: "mono" }, p.expression || "");
}

function valueEditor(p, value, onchange) {
  if (p.kind === "boolean") {
    return h("select", { onchange: (e) => onchange(e.target.value) },
      ...["true", "false"].map((v) => h("option", { value: v, selected: String(value).toLowerCase() === v }, v)));
  }
  if (p.kind === "choice" && p.choices) {
    const cur = unquote(value);
    return h("select", { onchange: (e) => onchange(quote(e.target.value)) },
      ...p.choices.map((c) => h("option", { value: unquote(c.value), selected: unquote(c.value) === cur }, c.name)));
  }
  return h("input", { type: "text", class: "mono", value: value ?? "", onchange: (e) => onchange(e.target.value) });
}

// ---------------------------------------------------------------- library
async function openLibrary() {
  let list;
  try { list = await call("listTemplates"); } catch (e) { toast(e.message, "error"); return; }
  const body = h("div", {});
  if (!list.length) body.appendChild(h("p", { class: "muted" }, "No templates saved yet."));
  for (const item of list) {
    const versionSelect = h("select", {}, ...[...item.versions].reverse().map((v) => h("option", { value: v }, `v${v}`)));
    body.appendChild(h("div", { class: "lib-row" },
      h("div", {}, h("b", {}, item.name), h("div", { class: "muted mono" }, item.id)),
      h("span", { class: "muted" }, item.mode === "newSetups" ? "Creates setups" : "Into a setup"),
      versionSelect,
      h("button", {
        onclick: async () => {
          if (S.dirty && !confirm("Discard unsaved changes?")) return;
          const tpl = await call("loadTemplate", { id: item.id, version: Number(versionSelect.value) });
          await loadTemplate(tpl);
          closeModal();
        },
      }, "Open")));
  }
  if (S.libraryInfo) body.appendChild(h("p", { class: "muted mono" }, S.libraryInfo.templatesDir));
  openModal("Open template", body);
}

async function loadTemplate(tpl) {
  S.template = tpl;
  S.undo = []; S.redo = []; S.selected = null; S.dirty = false;
  await renormalize();
  render();
}

async function saveTemplate() {
  try {
    const saved = await call("saveTemplate", { template: S.template });
    S.template = saved;
    S.dirty = false;
    await renormalize();
    render();
    toast(`Saved ${saved.name} v${saved.version}`);
    await refreshLibrary();
    render();
  } catch (e) {
    toast(e.message, "error");
  }
}

async function newTemplate() {
  if (S.dirty && !confirm("Discard unsaved changes?")) return;
  await loadTemplate(await call("newTemplate", { name: "Untitled" }));
}

// ---------------------------------------------------------------- apply
async function openApply() {
  let compiled;
  try { compiled = await call("compile", { template: S.template }); } catch (e) { toast(e.message, "error"); return; }
  if (!compiled.ok) {
    openModal("Can't apply yet", h("div", {},
      h("p", {}, "Fix these first:"),
      h("ul", {}, ...compiled.errors.map((e) => h("li", {}, e.message)))));
    return;
  }
  const plan = compiled.plan;
  const body = h("div", {});
  let setupSelect = null;
  if (plan.mode === "intoSetup") {
    let setups = [];
    try { setups = await call("listSetups"); } catch (e) { toast(e.message, "error"); return; }
    if (!setups.length) {
      openModal("No setup to apply into", h("p", {}, "This template has toolpaths only. Create a setup in Fusion first, or add Stock and Setup blocks to the template."));
      return;
    }
    setupSelect = h("select", {}, ...setups.map((s) => h("option", { value: s.index }, `${s.name} (${s.operationType}, ${s.operationCount} ops)`)));
    body.appendChild(field("Apply into setup", setupSelect));
  }
  const generate = h("input", { type: "checkbox" });
  body.appendChild(h("div", { class: "field check" }, h("label", {}, generate, "Generate toolpaths after creating them")));
  body.appendChild(h("h3", {}, "Will create"));
  body.appendChild(planPreview(plan));
  if (compiled.warnings.length) {
    body.appendChild(h("div", { class: "warn-list" }, ...compiled.warnings.map((w) => h("div", {}, w.message))));
  }
  const go = h("button", {
    class: "primary",
    onclick: async () => {
      go.disabled = true;
      go.textContent = "Applying…";
      try {
        const out = await call("applyTemplate", {
          template: S.template,
          setup_index: setupSelect ? Number(setupSelect.value) : null,
          generate: generate.checked,
        });
        showReport(out);
      } catch (e) {
        toast(e.message, "error");
        go.disabled = false;
        go.textContent = "Apply";
      }
    },
  }, "Apply");
  openModal("Apply to Fusion", body, [h("button", { onclick: closeModal }, "Cancel"), go]);
}

function planPreview(plan) {
  const opLine = (op) => h("li", {}, `${op.name} `, h("span", { class: "muted" },
    `${op.strategy}${op.tool ? ` · ${op.tool.description || "tool"}${op.tool.preset ? ` / ${op.tool.preset}` : ""}` : ""} · ${op.params.length} settings`));
  if (plan.mode === "intoSetup") return h("ol", { class: "plan-list" }, ...plan.operations.map(opLine));
  return h("ol", { class: "plan-list" }, ...plan.setups.map((s) => h("li", {},
    h("b", {}, s.name), h("span", { class: "muted" }, ` · ${SETUP_TYPE_LABELS[s.setupType] || s.setupType} setup · ${s.params.length} settings`),
    h("ol", { class: "plan-list" }, ...s.operations.map(opLine)))));
}

function showReport(out) {
  const body = h("div", {});
  if (!out.report) {
    body.appendChild(h("ul", {}, ...(out.errors || []).map((e) => h("li", {}, e.message))));
  } else {
    const r = out.report;
    body.appendChild(h("p", { class: r.failed ? "report-bad" : "report-ok" },
      r.failed ? `Stopped at ${r.failed.name}: ${r.failed.error}` : `Created ${r.created.length} item${r.created.length === 1 ? "" : "s"}.`));
    if (r.warning) body.appendChild(h("p", { class: "warn-list" }, r.warning));
    body.appendChild(h("ol", { class: "plan-list" }, ...r.created.map((c) => h("li", {},
      `${c.kind === "setup" ? "Setup" : "Toolpath"}: ${c.name}`,
      c.warnings.length ? h("div", { class: "warn-list" }, ...c.warnings.map((w) => h("div", {}, w))) : null))));
  }
  openModal("Apply report", body, [h("button", { class: "primary", onclick: closeModal }, "Done")]);
}

// ---------------------------------------------------------------- import from Fusion
async function insertBlocks(blocks, { intoSetupId = null } = {}) {
  const ok = await commit((t) => {
    const target = intoSetupId ? findBlock(intoSetupId, t).block.stack : t.stack;
    target.push(...blocks);
  });
  if (ok && blocks.length) select(blocks[blocks.length - 1].id);
  return ok;
}

function selectedSetupId() {
  const loc = S.selected && findBlock(S.selected);
  if (!loc) return null;
  if (loc.block.kind === "setup") return loc.block.id;
  return loc.parent ? loc.parent.id : null;
}

async function openImportSetup() {
  let setups;
  try { setups = await call("listSetups"); } catch (e) { toast(e.message, "error"); return; }
  if (!setups.length) { toast("The open document has no setups to import.", "error"); return; }
  const body = h("div", {},
    h("p", { class: "muted" }, "Creates a Stock block and a Setup block with every toolpath in it. Only values that differ from Fusion's defaults are kept; each toolpath's tool comes along as a Tool add-on."),
    ...setups.map((su) => h("div", { class: "lib-row" },
      h("div", {}, h("b", {}, su.name), h("div", { class: "muted" }, `${su.operationType} · ${su.operationCount} operations`)),
      h("span", {}), h("span", {}),
      h("button", {
        onclick: async (ev) => {
          ev.target.disabled = true; ev.target.textContent = "Importing…";
          try {
            const out = await call("captureSetup", { setup_index: su.index });
            closeModal();
            await insertBlocks(out.blocks);
            if (out.warnings.length) toast(`${out.warnings.length} operation(s) skipped: ${out.warnings[0]}`, "error");
            else toast(`Imported ${su.name} with ${out.blocks[1].stack.length} toolpaths.`);
          } catch (e) { toast(e.message, "error"); ev.target.disabled = false; ev.target.textContent = "Import"; }
        },
      }, "Import"))));
  openModal("Import a setup from Fusion", body);
}

async function openCaptureOperation() {
  let setups;
  try { setups = await call("listSetups"); } catch (e) { toast(e.message, "error"); return; }
  if (!setups.length) { toast("The open document has no setups.", "error"); return; }
  const setupSelect = h("select", {}, ...setups.map((su) => h("option", { value: su.index }, su.name)));
  const list = h("div", {});
  const load = async () => {
    list.innerHTML = "";
    const ops = await call("listOperations", { setup_index: Number(setupSelect.value) });
    for (const op of ops) {
      list.appendChild(h("div", { class: "lib-row" },
        h("div", {}, h("b", {}, op.name), h("div", { class: "muted mono" }, op.strategy || "")),
        h("span", {}), h("span", {}),
        h("button", {
          onclick: async (ev) => {
            ev.target.disabled = true;
            try {
              const out = await call("captureOperation", { setup_index: Number(setupSelect.value), operation_index: op.index });
              closeModal();
              await placeCaptured(out.block);
            } catch (e) { toast(e.message, "error"); ev.target.disabled = false; }
          },
        }, "Capture")));
    }
  };
  setupSelect.addEventListener("change", load);
  openModal("Capture an operation", h("div", {}, field("Setup", setupSelect), list));
  try { await load(); } catch (e) { toast(e.message, "error"); }
}

async function captureSelected() {
  try {
    const out = await call("captureSelectedOperation");
    await placeCaptured(out.block);
  } catch (e) { toast(e.message, "error"); }
}

async function placeCaptured(block) {
  const setupId = selectedSetupId();
  const ok = await insertBlocks([block], { intoSetupId: setupId });
  if (ok) {
    const n = Object.keys(block.defaults).length;
    toast(`Captured ${block.name}: ${n} value${n === 1 ? " differs" : "s differ"} from Fusion defaults${setupId ? "" : " (added at the end; select a setup first to put it inside)"}.`);
  }
}

// ================================================================ wiring
function wire() {
  $("#palette-search").addEventListener("input", renderPalette);
  $("#tpl-name").addEventListener("change", (e) => commit((t) => { t.name = e.target.value; }));
  $("#btn-new").addEventListener("click", newTemplate);
  $("#btn-open").addEventListener("click", openLibrary);
  $("#btn-save").addEventListener("click", saveTemplate);
  $("#btn-undo").addEventListener("click", undo);
  $("#btn-redo").addEventListener("click", redo);
  $("#btn-apply").addEventListener("click", openApply);
  $("#canvas").addEventListener("click", () => select(null));
  $("#modal-backdrop").addEventListener("click", (e) => { if (e.target.id === "modal-backdrop") closeModal(); });
  setupTrash();

  document.addEventListener("keydown", (e) => {
    const typing = ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName);
    const mod = e.ctrlKey || e.metaKey;
    if (e.key === "Escape") closeModal();
    if (mod && e.key.toLowerCase() === "s") { e.preventDefault(); saveTemplate(); return; }
    if (typing) return;
    if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? redo() : undo(); }
    if ((e.key === "Delete" || e.key === "Backspace") && S.selected) { e.preventDefault(); removeSelected(); }
  });
  window.addEventListener("beforeunload", (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });
}

async function boot() {
  wire();
  if (!token) {
    setConnected(false, "No token");
    document.body.appendChild(h("div", { class: "toast error", style: "position:fixed;top:60px;left:50%;transform:translateX(-50%)" },
      "Open this page from the 'Open Toolpath Blocks' button in Fusion."));
    return;
  }
  try {
    await call("ping");
    S.catalog = await call("catalog");
    S.template = await call("newTemplate", { name: "Untitled" });
    await renormalize();
    setConnected(true);
  } catch (e) {
    setConnected(false);
    toast(e.message, "error");
    return;
  }
  try { S.libraryInfo = await call("libraryInfo"); } catch (e) { /* optional */ }
  await refreshLibrary();
  render();
  try {
    S.setupTypes = await call("listSetupTypes");
    const status = await call("status");
    if (!status.hasCam) toast("Open the Manufacture workspace once so toolpaths can be listed.");
  } catch (e) {
    toast(e.message, "error");
  }
  render();
  refreshPaletteStrategies();
}

boot();
