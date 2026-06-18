const state = {
  models: [],
  runtime: null,
  hardware: null,
};

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const message = typeof data.error === "string" ? data.error : data.error?.message;
    throw new Error(message || `HTTP ${res.status}`);
  }
  return data;
}

function fmtTime(ts) {
  if (!ts) return "-";
  return new Date(ts).toLocaleString();
}

function viewModelName(id) {
  const model = state.models.find((item) => item.id === id);
  return model ? model.name : "-";
}

function setView(id) {
  document.querySelectorAll(".view").forEach((view) => {
    view.classList.toggle("active", view.id === id);
  });
  document.querySelectorAll(".nav").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === id);
  });
  const titles = {
    overview: ["Overview", "硬件厂商本地推理运行时控制台"],
    models: ["Models", "导入、下载、删除和查看模型状态"],
    runtime: ["Runtime", "选择模型并启动优化推理后端"],
    providers: ["Providers & API", "配置多标准接口并验证本地网关"],
  };
  $("viewTitle").textContent = titles[id][0];
  $("viewSubtitle").textContent = titles[id][1];
}

function renderRuntime() {
  const runtime = state.runtime || {};
  const running = runtime.status === "running";
  $("runtimePill").textContent = runtime.status || "stopped";
  $("runtimePill").classList.toggle("running", running);
  $("metricStatus").textContent = runtime.status || "stopped";
  $("metricModel").textContent = viewModelName(runtime.model_id);
  $("metricTps").textContent = Number(runtime.tokens_per_second || 0).toFixed(1);
  $("metricFirstToken").textContent = `${runtime.first_token_ms || 0} ms`;

  const specs = [
    ["推理引擎", runtime.backend || "-"],
    ["PID", runtime.pid || "-"],
    ["Uptime", `${runtime.uptime_seconds || 0}s`],
    ["Memory", `${Number(runtime.memory_gb || 0).toFixed(1)} GB`],
    ["Requests", runtime.requests || 0],
    ["Queue", runtime.queue_depth || 0],
  ];
  $("runtimeSpecs").innerHTML = specs.map(([key, value]) => (
    `<div class="spec-row"><span>${key}</span><strong>${value}</strong></div>`
  )).join("");
}

function renderHardware() {
  const hardware = state.hardware;
  if (!hardware) return;
  $("hardwareList").innerHTML = [
    `<div class="hardware-card"><strong>${hardware.host}</strong><span>${hardware.os}</span></div>`,
    ...hardware.accelerators.map((item) => (
      `<div class="hardware-card">
        <strong>${item.name}</strong>
        <span>${item.type} · ${item.status} · recommended: ${item.recommended_backend}</span>
      </div>`
    )),
    ...hardware.backend_builds.map((item) => (
      `<div class="hardware-card">
        <strong>${item.name}</strong>
        <span>${item.status || "configured"} · ${item.features.join(" / ")}</span>
        ${item.path ? `<code>${item.path}</code>` : ""}
      </div>`
    )),
  ].join("");
}

function renderModels() {
  $("modelRows").innerHTML = state.models.map((model) => (
    `<tr>
      <td>
        <strong>${model.name}</strong>
        <div class="muted">${model.path}</div>
      </td>
      <td>${model.quantization}</td>
      <td>${Number(model.context).toLocaleString()}</td>
      <td>${Number(model.size_gb).toFixed(1)} GB</td>
      <td><span class="tag ${model.status}">${model.status}</span></td>
      <td>
        <div class="actions">
          ${model.status === "not_downloaded" ? `<button data-download="${model.id}">下载</button>` : ""}
          ${model.status === "ready" || model.status === "running" ? `<button data-start="${model.id}">启动</button>` : ""}
          <button class="danger" data-delete="${model.id}">删除</button>
        </div>
      </td>
    </tr>`
  )).join("");

  $("startModel").innerHTML = state.models
    .filter((model) => model.status === "ready" || model.status === "running")
    .map((model) => `<option value="${model.id}">${model.name}</option>`)
    .join("");
}

function renderEvents(events) {
  $("eventList").innerHTML = events.map((event) => (
    `<div class="event">
      <strong>${event.level.toUpperCase()}</strong>
      <span>${fmtTime(event.ts)} · ${event.message}</span>
    </div>`
  )).join("");
}

async function refreshAll() {
  const [models, runtime, hardware, events] = await Promise.all([
    api("/api/models"),
    api("/api/runtime"),
    api("/api/hardware"),
    api("/api/events?limit=30"),
  ]);
  state.models = models.models;
  state.runtime = runtime.runtime;
  state.hardware = hardware.hardware;
  renderModels();
  renderRuntime();
  renderHardware();
  renderEvents(events.events);
}

async function startRuntime(modelId) {
  await api("/api/runtime/start", {
    method: "POST",
    body: JSON.stringify({ model_id: modelId }),
  });
  await refreshAll();
}

function importPayloadFromForm(formEl) {
  const form = new FormData(formEl);
  const payload = Object.fromEntries(form.entries());
  payload.size_gb = Number(payload.size_gb);
  payload.context = Number(payload.context);
  payload.source = "manual";
  payload.status = "ready";
  return payload;
}

function renderImportValidation(validation) {
  const box = $("importValidation");
  box.className = `validation-box ${validation.level}`;
  box.innerHTML = `
    <strong>导入校验：${validation.level}</strong>
    <span>${validation.messages.join(" ")}</span>
    <span>预计运行内存：${Number(validation.estimated_memory_gb || 0).toFixed(1)} GB</span>
  `;
}

async function validateImportForm() {
  const formEl = $("importForm");
  if (!formEl.elements.name.value.trim() || !formEl.elements.path.value.trim()) return;
  try {
    const result = await api("/api/models/validate", {
      method: "POST",
      body: JSON.stringify(importPayloadFromForm(formEl)),
    });
    renderImportValidation(result.validation);
  } catch (err) {
    $("importValidation").className = "validation-box error";
    $("importValidation").innerHTML = `<strong>导入校验：error</strong><span>${err.message}</span>`;
  }
}

function bindEvents() {
  document.querySelectorAll(".nav").forEach((btn) => {
    btn.addEventListener("click", () => setView(btn.dataset.view));
  });

  $("refreshHardware").addEventListener("click", refreshAll);
  $("refreshEvents").addEventListener("click", refreshAll);
  $("refreshModels").addEventListener("click", refreshAll);

  $("openImport").addEventListener("click", () => $("importDialog").showModal());
  $("closeImport").addEventListener("click", () => $("importDialog").close());
  $("importForm").addEventListener("input", () => {
    clearTimeout(window.importValidationTimer);
    window.importValidationTimer = setTimeout(validateImportForm, 300);
  });

  $("importForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const result = await api("/api/models", {
      method: "POST",
      body: JSON.stringify(importPayloadFromForm(event.currentTarget)),
    });
    if (result.validation) renderImportValidation(result.validation);
    $("importDialog").close();
    await refreshAll();
  });

  $("modelRows").addEventListener("click", async (event) => {
    const download = event.target.closest("[data-download]");
    const start = event.target.closest("[data-start]");
    const del = event.target.closest("[data-delete]");
    if (download) {
      await api(`/api/models/${download.dataset.download}/download`, { method: "POST" });
      await refreshAll();
    }
    if (start) {
      await startRuntime(start.dataset.start);
      setView("runtime");
    }
    if (del) {
      const model = state.models.find((item) => item.id === del.dataset.delete);
      if (!confirm(`删除模型 ${model?.name || ""}？`)) return;
      await api(`/api/models/${del.dataset.delete}`, { method: "DELETE" });
      await refreshAll();
    }
  });

  $("startRuntime").addEventListener("click", async () => {
    await startRuntime($("startModel").value);
  });

  $("stopRuntime").addEventListener("click", async () => {
    await api("/api/runtime/stop", { method: "POST" });
    await refreshAll();
  });

  $("sendPrompt").addEventListener("click", async () => {
    try {
      const model = viewModelName(state.runtime?.model_id) || "local-model";
      const result = await api("/v1/chat/completions", {
        method: "POST",
        body: JSON.stringify({
          model,
          messages: [{ role: "user", content: $("promptBox").value }],
        }),
      });
      $("gatewayResult").textContent = JSON.stringify(result, null, 2);
    } catch (err) {
      $("gatewayResult").textContent = err.message;
    }
  });
}

bindEvents();
refreshAll();
setInterval(refreshAll, 4000);
