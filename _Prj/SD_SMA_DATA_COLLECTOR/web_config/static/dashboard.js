const monitorConfigSelect = document.getElementById("monitor-config-select");
const monitorStatusEl = document.getElementById("monitor-status");
const monitorLogEl = document.getElementById("monitor-log");
const startupAutoEnabled = document.getElementById("startup-auto-enabled");
const startupDelaySeconds = document.getElementById("startup-delay-seconds");
const startupSettingsHint = document.getElementById("startup-settings-hint");

const MONITOR_CONFIG_KEY = "sd_sma_monitor_config_v1";
const t = (key, params) => (window.SdI18n ? window.SdI18n.t(key, params) : key);
let monitorPollInFlight = false;
let lastStatusPayload = null;
let lastStatusError = null;
let lastLogLines = [];
let startupSettings = {
  auto_start_enabled: false,
  auto_start_config: "",
  auto_start_delay_seconds: 3,
};
let startupHintMode = "default";
let startupHintError = "";
let monitorFilesState = { loaded: false, files: [], error: "" };
let logCursor = 0;
let logPaused = false;
let pausedBufferedCount = 0;
let pausedBufferedLines = [];
const LOG_FETCH_LIMIT = 200;
const LOG_FETCH_PAGES_PER_POLL = 3;
const LOG_RENDER_LIMIT = 500;
const LOG_PAUSED_BUFFER_LIMIT = 2000;

function appendLogLines(lines) {
  if (!Array.isArray(lines) || !lines.length) {
    return;
  }
  lastLogLines.push(...lines);
  if (lastLogLines.length > LOG_RENDER_LIMIT) {
    lastLogLines = lastLogLines.slice(-LOG_RENDER_LIMIT);
  }
}

function updatePauseButtonLabel() {
  const btn = document.getElementById("btn-log-pause");
  if (!btn) {
    return;
  }
  if (logPaused) {
    btn.textContent =
      pausedBufferedCount > 0
        ? t("collector.dashboard.btnResumeLogCount", { count: pausedBufferedCount })
        : t("collector.dashboard.btnResumeLog");
  } else {
    btn.textContent = t("collector.dashboard.btnPauseLog");
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || t("collector.common.requestFailed", { status: response.status }));
  }
  return data;
}

function syncMonitorConfigSelect(files) {
  if (!monitorConfigSelect) {
    return;
  }
  monitorFilesState = { loaded: true, files: [...files], error: "" };
  if (!files.length) {
    monitorConfigSelect.innerHTML = "";
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = t("collector.dashboard.noConfigFiles");
    monitorConfigSelect.appendChild(opt);
    return;
  }
  let saved = "";
  try {
    saved = localStorage.getItem(MONITOR_CONFIG_KEY) || "";
  } catch (_) {
    saved = "";
  }
  monitorConfigSelect.innerHTML = "";
  files.forEach((name) => {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    monitorConfigSelect.appendChild(opt);
  });
  const startupConfig = (startupSettings.auto_start_config || "").trim();
  if (startupConfig && files.includes(startupConfig)) {
    monitorConfigSelect.value = startupConfig;
  } else if (saved && files.includes(saved)) {
    monitorConfigSelect.value = saved;
  } else {
    const preferred = files.find((f) => f === "sample_config.json") || files[0];
    monitorConfigSelect.value = preferred;
  }
  try {
    localStorage.setItem(MONITOR_CONFIG_KEY, monitorConfigSelect.value);
  } catch (_) {
    // ignore
  }
}

function renderStartupSettingsHint() {
  if (!startupSettingsHint) {
    return;
  }
  if (startupHintMode === "load_error") {
    startupSettingsHint.textContent = t("collector.dashboard.loadStartupFailed", { msg: startupHintError });
    return;
  }
  if (startupHintMode === "saved_enabled") {
    startupSettingsHint.textContent = t("collector.dashboard.savedAutoStart", {
      filename: startupSettings.auto_start_config || "",
    });
    return;
  }
  if (startupHintMode === "saved_disabled") {
    startupSettingsHint.textContent = t("collector.dashboard.savedNoAutoStart");
    return;
  }
  const filename = startupSettings.auto_start_config || t("collector.dashboard.notSet");
  startupSettingsHint.textContent = startupSettings.auto_start_enabled
    ? t("collector.dashboard.autoStartEnabled", { filename })
    : t("collector.dashboard.autoStartDisabled");
}

function renderStartupSettings() {
  if (startupAutoEnabled) {
    startupAutoEnabled.checked = Boolean(startupSettings.auto_start_enabled);
  }
  if (startupDelaySeconds) {
    startupDelaySeconds.value = String(startupSettings.auto_start_delay_seconds ?? 3);
  }
  renderStartupSettingsHint();
}

async function loadStartupSettings() {
  try {
    startupSettings = await api("/api/collector/startup-settings");
    startupHintMode = "default";
    startupHintError = "";
  } catch (err) {
    startupHintMode = "load_error";
    startupHintError = String(err.message || err);
  }
  renderStartupSettings();
}

async function saveStartupSettings() {
  const filename = (monitorConfigSelect?.value || "").trim();
  const enabled = Boolean(startupAutoEnabled?.checked);
  if (enabled && !filename) {
    alert(t("collector.dashboard.selectConfigFirst"));
    return;
  }
  const delay = Number(startupDelaySeconds?.value || 0);
  const result = await api("/api/collector/startup-settings", {
    method: "POST",
    body: JSON.stringify({
      auto_start_enabled: enabled,
      auto_start_config: filename,
      auto_start_delay_seconds: Number.isFinite(delay) ? delay : 0,
    }),
  });
  startupSettings = result.settings || startupSettings;
  startupHintMode = enabled ? "saved_enabled" : "saved_disabled";
  renderStartupSettings();
}

async function refreshMonitorFileList() {
  try {
    const data = await api("/api/config/files");
    syncMonitorConfigSelect(data.files || []);
  } catch (err) {
    monitorFilesState = { loaded: true, files: [], error: String(err.message || err) };
    if (monitorConfigSelect) {
      monitorConfigSelect.innerHTML = "";
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = t("collector.dashboard.loadFilesFailed", { msg: monitorFilesState.error });
      monitorConfigSelect.appendChild(opt);
    }
  }
}

function renderMonitor(statusPayload, logLines) {
  if (!monitorStatusEl) {
    return;
  }
  if (lastStatusError && !statusPayload) {
    monitorStatusEl.textContent = t("collector.dashboard.statusFetchFailed", { msg: lastStatusError });
  } else {
    const st = statusPayload || {
      phase: "unknown",
      task_active: false,
      snapshot: null,
      last_error: t("collector.dashboard.statusUnavailable"),
    };
    const snap = st.snapshot;
    let text = t("collector.dashboard.phaseLine", { phase: st.phase });
    if (st.task_active) {
      text += t("collector.dashboard.taskActive");
    }
    text += "\n";
    if (st.last_error) {
      text += `${t("collector.dashboard.errorLine", { msg: st.last_error })}\n`;
    }
    if (snap && !snap.error) {
      const yes = t("collector.dashboard.yes");
      const no = t("collector.dashboard.no");
      text += `${t("collector.dashboard.configPathLine", { path: snap.config_path || "" })}\n`;
      text += `${t("collector.dashboard.loopRunningLine", { value: snap.collector_running ? yes : no })}\n`;
      text += `${t("collector.dashboard.initializedLine", { value: snap.initialized ? yes : no })}\n`;
      text += `${t("collector.dashboard.databaseLine", {
        value: snap.database_connected
          ? t("collector.dashboard.connected")
          : t("collector.dashboard.notConnected"),
      })}\n`;
      const opc = snap.opcua || {};
      text += `${t("collector.dashboard.opcuaAllLine", { value: opc.all_connected ? yes : no })}\n`;
      if (opc.by_name && typeof opc.by_name === "object") {
        text += Object.entries(opc.by_name)
          .map(
            ([k, v]) =>
              `  - ${k}: ${v ? t("collector.dashboard.connected") : t("collector.dashboard.disconnected")}`
          )
          .join("\n");
        text += "\n";
      }
    } else if (snap && snap.error) {
      text += `${t("collector.dashboard.snapshotError", { msg: snap.error })}\n`;
    } else {
      text += `${t("collector.dashboard.noSnapshot")}\n`;
    }
    monitorStatusEl.textContent = text.trimEnd();
  }
  if (monitorLogEl) {
    const lines = Array.isArray(logLines) ? logLines : [];
    const distanceToBottom =
      monitorLogEl.scrollHeight - monitorLogEl.scrollTop - monitorLogEl.clientHeight;
    const shouldStickToBottom = distanceToBottom <= 24;
    monitorLogEl.textContent = lines.slice(-LOG_RENDER_LIMIT).join("\n");
    if (shouldStickToBottom) {
      monitorLogEl.scrollTop = monitorLogEl.scrollHeight;
    }
  }
}

async function pullLogsIncremental() {
  let pageCount = 0;
  let hasMore = true;
  while (hasMore && pageCount < LOG_FETCH_PAGES_PER_POLL) {
    const logs = await api(`/api/collector/logs?cursor=${encodeURIComponent(logCursor)}&limit=${LOG_FETCH_LIMIT}`);
    const lines = Array.isArray(logs.lines) ? logs.lines : [];
    const nextCursor = Number(logs.cursor || 0);
    const reset = Boolean(logs.reset);
    hasMore = Boolean(logs.has_more);

    if (reset) {
      lastLogLines = [];
      pausedBufferedCount = 0;
      pausedBufferedLines = [];
    }
    if (nextCursor >= logCursor) {
      logCursor = nextCursor;
    }
    if (lines.length) {
      if (logPaused) {
        pausedBufferedCount += lines.length;
        pausedBufferedLines.push(...lines);
        if (pausedBufferedLines.length > LOG_PAUSED_BUFFER_LIMIT) {
          pausedBufferedLines = pausedBufferedLines.slice(-LOG_PAUSED_BUFFER_LIMIT);
        }
      } else {
        appendLogLines(lines);
      }
    }
    pageCount += 1;
  }
}

async function pollMonitor() {
  if (!monitorStatusEl) {
    return;
  }
  if (monitorPollInFlight) {
    return;
  }
  monitorPollInFlight = true;
  try {
    const statusPromise = api("/api/collector/status")
      .then((st) => {
        lastStatusPayload = st;
        lastStatusError = null;
        return st;
      })
      .catch((err) => {
        lastStatusError = String(err.message || err);
        monitorStatusEl.textContent = t("collector.dashboard.statusFetchFailed", { msg: lastStatusError });
        return null;
      });

    const logsPromise = pullLogsIncremental()
      .catch((err) => {
        if (monitorLogEl) {
          monitorLogEl.textContent = t("collector.dashboard.logFetchFailed", { msg: err.message || err });
        }
        return null;
      });

    await logsPromise;
    updatePauseButtonLabel();
    renderMonitor(lastStatusPayload, lastLogLines);

    await statusPromise;
    renderMonitor(lastStatusPayload, lastLogLines);
  } catch (err) {
    lastStatusError = String(err.message || err);
    monitorStatusEl.textContent = t("collector.dashboard.statusFetchFailed", { msg: lastStatusError });
  } finally {
    monitorPollInFlight = false;
  }
}

function refreshDashboardDynamicI18n() {
  updatePauseButtonLabel();
  renderStartupSettingsHint();
  if (monitorFilesState.loaded && !monitorFilesState.files.length && monitorConfigSelect) {
    const opt = monitorConfigSelect.options[0];
    if (opt && opt.value === "") {
      opt.textContent = monitorFilesState.error
        ? t("collector.dashboard.loadFilesFailed", { msg: monitorFilesState.error })
        : t("collector.dashboard.noConfigFiles");
    }
  }
  if (lastStatusPayload || lastStatusError) {
    renderMonitor(lastStatusPayload, lastLogLines);
  }
}

window.SdI18n?.onChange?.(() => {
  refreshDashboardDynamicI18n();
});

monitorConfigSelect?.addEventListener("change", () => {
  try {
    localStorage.setItem(MONITOR_CONFIG_KEY, monitorConfigSelect.value);
  } catch (_) {
    // ignore
  }
});

document.getElementById("btn-collector-start")?.addEventListener("click", () => {
  const fn = (monitorConfigSelect?.value || "").trim();
  if (!fn) {
    alert(t("collector.dashboard.selectConfigPrompt"));
    return;
  }
  api("/api/collector/start", {
    method: "POST",
    body: JSON.stringify({ filename: fn }),
  })
    .then(() => pollMonitor())
    .catch((error) => alert(error.message));
});

document.getElementById("btn-collector-stop")?.addEventListener("click", () => {
  api("/api/collector/stop", { method: "POST", body: JSON.stringify({}) })
    .then(() => pollMonitor())
    .catch((error) => alert(error.message));
});

document.getElementById("btn-save-startup-settings")?.addEventListener("click", () => {
  saveStartupSettings().catch((error) => alert(error.message));
});

document.getElementById("btn-log-pause")?.addEventListener("click", () => {
  logPaused = !logPaused;
  if (!logPaused) {
    appendLogLines(pausedBufferedLines);
    pausedBufferedLines = [];
    pausedBufferedCount = 0;
    renderMonitor(lastStatusPayload, lastLogLines);
  }
  updatePauseButtonLabel();
});

async function initializeDashboard() {
  await loadStartupSettings();
  await refreshMonitorFileList();
  setInterval(pollMonitor, 1000);
  updatePauseButtonLabel();
  pollMonitor();
}

initializeDashboard().catch((error) => {
  if (monitorStatusEl) {
    monitorStatusEl.textContent = t("collector.dashboard.initFailed", { msg: error.message || error });
  }
});
