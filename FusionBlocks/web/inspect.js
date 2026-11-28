// Toolpath Blocks - Milestone 1 page: talk to the add-in, dump parameters.
"use strict";

const TOKEN_KEY = "fusionBlocksToken";

function takeToken() {
  const params = new URLSearchParams(location.search);
  const fromUrl = params.get("token");
  if (fromUrl) {
    sessionStorage.setItem(TOKEN_KEY, fromUrl);
    history.replaceState(null, "", location.pathname); // keep it out of the address bar
    return fromUrl;
  }
  return sessionStorage.getItem(TOKEN_KEY);
}

const token = takeToken();

async function call(method, params = {}) {
  const res = await fetch(`/api/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Blocks-Token": token || "" },
    body: JSON.stringify(params),
  });
  const data = await res.json();
  if (!data.ok) {
    const err = new Error(data.error.message);
    err.info = data.error;
    throw err;
  }
  return data.result;
}

// ---------------------------------------------------------------- state
const $ = (sel) => document.querySelector(sel);
let mode = "strategy";
let lastDump = null;

function setConnected(ok, text) {
  const pill = $("#conn");
  pill.textContent = text;
  pill.className = "pill " + (ok ? "pill-on" : "pill-off");
}

function showMessage(text, isError = false) {
  const el = $("#message");
  el.textContent = text || "";
  el.className = isError ? "error" : "hint";
}

function fillSelect(select, items, label, value) {
  select.innerHTML = "";
  for (const item of items) {
    const opt = document.createElement("option");
    opt.value = value(item);
    opt.textContent = label(item);
    select.appendChild(opt);
  }
}

// ---------------------------------------------------------------- loading
async function refresh() {
  if (!token) {
    setConnected(false, "No token");
    showMessage("Open this page from the 'Open Toolpath Blocks' button in Fusion.", true);
    return;
  }
  try {
    await call("ping");
    setConnected(true, "Connected to Fusion");
  } catch (e) {
    setConnected(false, "Not connected");
    showMessage(e.message, true);
    return;
  }

  const status = await call("status");
  const dl = $("#status");
  dl.innerHTML = "";
  const rows = [
    ["Fusion", status.fusionVersion || "?"],
    ["Document", status.document || "(none)"],
    ["Manufacture data", status.hasCam ? "yes" : "no"],
    ["Setups", String(status.setupCount)],
  ];
  for (const [k, v] of rows) {
    dl.insertAdjacentHTML("beforeend", `<dt>${k}</dt><dd></dd>`);
    dl.lastElementChild.textContent = v;
  }

  if (!status.hasCam || status.setupCount === 0) {
    fillSelect($("#setup"), [], () => "", () => "");
    showMessage("Create at least one setup in the Manufacture workspace, then press Refresh.");
    return;
  }
  const setups = await call("listSetups");
  fillSelect($("#setup"), setups, (s) => `${s.name}  (${s.operationType})`, (s) => s.index);
  await onSetupChange();
  showMessage("");
}

async function onSetupChange() {
  const setupIndex = Number($("#setup").value);
  try {
    const strategies = await call("listStrategies", { setup_index: setupIndex });
    fillSelect($("#strategy"), strategies, (s) => `${s.title}  [${s.name}]`, (s) => s.name);
    const ops = await call("listOperations", { setup_index: setupIndex });
    fillSelect($("#operation"), ops, (o) => `${o.index + 1}. ${o.name}  [${o.strategy}]`, (o) => o.index);
  } catch (e) {
    showMessage(e.message, true);
  }
}

async function load() {
  const setupIndex = Number($("#setup").value);
  showMessage("Loading…");
  try {
    let dump;
    if (mode === "strategy") {
      dump = await call("strategyParameters", { setup_index: setupIndex, strategy: $("#strategy").value });
      $("#result-title").textContent = `Strategy: ${dump.strategy} (${dump.count})`;
    } else if (mode === "setup") {
      dump = await call("setupParameters", { setup_index: setupIndex });
      $("#result-title").textContent = `Setup: ${dump.name} (${dump.count})`;
    } else if (mode === "operation") {
      dump = await call("operationParameters", {
        setup_index: setupIndex, operation_index: Number($("#operation").value),
      });
      $("#result-title").textContent = `Operation: ${dump.name} (${dump.count})`;
    } else {
      dump = await call("selectedOperationParameters");
      $("#result-title").textContent = `Selected: ${dump.name} (${dump.count})`;
    }
    lastDump = dump;
    $("#download").disabled = false;
    renderTable();
    showMessage("Values are in Fusion's internal units (cm, radians); expressions keep your units.");
  } catch (e) {
    showMessage(e.message, true);
  }
}

// ---------------------------------------------------------------- table
function renderTable() {
  const body = $("#params tbody");
  body.innerHTML = "";
  if (!lastDump) return;
  const q = $("#filter").value.trim().toLowerCase();
  const editableOnly = $("#editable-only").checked;
  for (const p of lastDump.parameters) {
    if (editableOnly && p.isEditable === false) continue;
    const hay = `${p.name} ${p.title}`.toLowerCase();
    if (q && !hay.includes(q)) continue;

    const tr = document.createElement("tr");
    const flags = [];
    if (p.isEditable === false) flags.push("read-only");
    if (p.isEnabled === false) flags.push("disabled");
    if (p.isVisible === false) flags.push("hidden");
    const cells = [
      [p.name, "mono"],
      [p.title || "", ""],
      [p.kind + (p.valueType ? ` (${p.valueType.replace("ParameterValue", "")})` : ""), "dim"],
      [p.value === undefined ? "" : JSON.stringify(p.value), "mono"],
      [p.expression || "", "mono"],
      [flags.join(", "), "dim"],
    ];
    for (const [text, cls] of cells) {
      const td = document.createElement("td");
      td.textContent = text;
      if (cls) td.className = cls;
      tr.appendChild(td);
    }
    if (p.choices && p.choices.length) {
      const div = document.createElement("div");
      div.className = "choices";
      div.textContent = "choices: " + p.choices.map((c) => c.value).join(", ");
      tr.children[3].appendChild(div);
    }
    body.appendChild(tr);
  }
}

function download() {
  if (!lastDump) return;
  const blob = new Blob([JSON.stringify(lastDump, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  const base = (lastDump.strategy || lastDump.name || "parameters").replace(/[^\w-]+/g, "_");
  a.href = URL.createObjectURL(blob);
  a.download = `${base}.parameters.json`;
  a.click();
  URL.revokeObjectURL(a.href);
}

// ---------------------------------------------------------------- wiring
document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    mode = tab.dataset.mode;
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
    document.querySelectorAll(".mode").forEach((m) => m.classList.toggle("hidden", m.dataset.mode !== mode));
  });
});
$("#refresh").addEventListener("click", refresh);
$("#setup").addEventListener("change", onSetupChange);
$("#load").addEventListener("click", load);
$("#filter").addEventListener("input", renderTable);
$("#editable-only").addEventListener("change", renderTable);
$("#download").addEventListener("click", download);

refresh();
