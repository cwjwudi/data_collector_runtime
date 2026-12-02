const centralEndpointSelect = document.getElementById("opcua-central-select");
const hostInput = document.getElementById("opcua-host");
const portInput = document.getElementById("opcua-port");
const statusEl = document.getElementById("opcua-status");
const browseNodeInput = document.getElementById("browse-node-id");
const browseList = document.getElementById("browse-list");
const resultEl = document.getElementById("action-result");
const configFileSelect = document.getElementById("config-file-select");
const nameModalOverlay = document.getElementById("name-modal-overlay");
const nameModalInput = document.getElementById("name-modal-input");
const nameModalHint = document.getElementById("name-modal-hint");
const nameModalCancel = document.getElementById("name-modal-cancel");
const nameModalConfirm = document.getElementById("name-modal-confirm");
const confirmModalOverlay = document.getElementById("confirm-modal-overlay");
const confirmModalTitle = document.getElementById("confirm-modal-title");
const confirmModalMessage = document.getElementById("confirm-modal-message");
const confirmModalCancel = document.getElementById("confirm-modal-cancel");
const confirmModalConfirm = document.getElementById("confirm-modal-confirm");

const t = (key, params) => (window.SdI18n ? window.SdI18n.t(key, params) : key);

let currentConfig = createDefaultConfig();
let currentFilename = "";
let centralOpcuaData = { default_endpoint: "", endpoints: {} };
let selectedBrowserEndpointRef = "";
let multiSelectModal = null;
let groupConfigModal = null;
let opcuaStatusState = { state: "idle", url: "" };
let lastResultState = null;
let configFilesEmpty = false;
const PAGE_STATE_KEY = "sd_sma_collector_web_state_v1";
const ALLOWED_DATATYPES = ["bool", "int", "float", "string", "datetime"];
function getFixedIndexColumnOptions() {
  return [
    { value: "collection_time", label: t("collector.config.fixedColCollectionTime") },
    { value: "is_backfill", label: t("collector.config.fixedColIsBackfill") },
    { value: "created_at", label: t("collector.config.fixedColCreatedAt") },
  ];
}
// ponytail: 临时锁死分表间隔。值为 0 时不可改；已有 1..10 只保留当前值并允许改成不分表。
// 恢复可选年份时，把 1..10 加回 partitionIntervalYearOptions，并去掉下方 disabled 判断。
function partitionIntervalYearOptions(currentYears) {
  const current = String(currentYears);
  const noPartLabel = t("collector.config.noPartition");
  if (current === "0") {
    return [{ value: "0", label: noPartLabel }];
  }
  return [
    { value: "0", label: noPartLabel },
    { value: current, label: current },
  ];
}
function getTriggerSourceOptions() {
  return [
    { value: "subscription", label: t("collector.config.triggerSubscription") },
    ...Array.from({ length: 10 }, (_, i) => {
      const seconds = i + 1;
      return { value: String(seconds), label: t("collector.config.triggerPollSeconds", { seconds }) };
    }),
  ];
}

function getTriggerSourceValue(group) {
  if (group.trigger_mode === "subscription" || group.trigger_interval_seconds === "subscription") {
    return "subscription";
  }
  const seconds = Number(group.trigger_interval_seconds);
  return String(Number.isInteger(seconds) && seconds >= 1 && seconds <= 10 ? seconds : 1);
}

function normalizePartitionIntervalYears(value, { forceNoPartition = false } = {}) {
  if (forceNoPartition) {
    return 0;
  }
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < 0 || parsed > 10) {
    return 1;
  }
  return parsed;
}

function createDefaultConfig() {
  return {
    communications: [],
    connections: [],
    points: [],
    groups: [],
    database: {
      type: "mysql",
      name: "",
      host: "127.0.0.1",
      port: 3306,
      auto_create: false,
      data_groups: [],
    },
    logging: {
      level: "INFO",
      output_dir: "logs",
      backup_days: 14,
      rotation_when: "midnight",
      rotation_interval: 1,
      console_enabled: true,
    },
    persistent_queue: {
      enabled: false,
      path: "runtime/queue/collector_outbox.db",
      synchronous: "FULL",
      busy_timeout_ms: 5000,
      lease_seconds: 60,
      retry_interval_seconds: 5,
      max_retry_interval_seconds: 300,
      max_attempts: 0,
      completed_retention_days: 1,
      cleanup_interval_seconds: 3600,
      max_queue_rows: 1000000,
    },
  };
}

function normalizeConfig(payload) {
  const base = createDefaultConfig();
  const next = { ...base, ...payload };
  next.communications = Array.isArray(next.communications) ? next.communications : [];
  next.connections = Array.isArray(next.connections) ? next.connections : [];
  next.points = Array.isArray(next.points) ? next.points : [];
  next.groups = Array.isArray(next.groups) ? next.groups : [];
  next.database = typeof next.database === "object" && next.database ? { ...base.database, ...next.database } : { ...base.database };
  for (const key of ["username", "password", "password_enc", "password_configured", "clear_password"]) {
    delete next.database[key];
  }
  next.logging = typeof next.logging === "object" && next.logging ? { ...base.logging, ...next.logging } : { ...base.logging };
  next.persistent_queue = typeof next.persistent_queue === "object" && next.persistent_queue
    ? { ...base.persistent_queue, ...next.persistent_queue }
    : { ...base.persistent_queue };
  return next;
}

function savePageState() {
  const activeTab = document.querySelector(".tab-btn.active")?.dataset?.tab || "communications";
  const persistedConfig = JSON.parse(JSON.stringify(currentConfig));
  if (Array.isArray(persistedConfig.communications)) {
    for (const comm of persistedConfig.communications) {
      if (comm && typeof comm === "object") {
        if ("password" in comm) comm.password = "";
        delete comm.password_enc;
        delete comm.clear_password;
      }
    }
  }
  const state = {
    currentConfig: persistedConfig,
    currentFilename,
    activeTab,
    opcuaEndpointRef: centralEndpointSelect ? centralEndpointSelect.value || "" : selectedBrowserEndpointRef,
    opcuaHost: hostInput.value || "",
    opcuaPort: portInput.value || "",
    browseNodeId: browseNodeInput.value || "",
  };
  try {
    localStorage.setItem(PAGE_STATE_KEY, JSON.stringify(state));
  } catch (_) {
    // Ignore localStorage errors.
  }
}

function loadPageState() {
  try {
    const raw = localStorage.getItem(PAGE_STATE_KEY);
    if (!raw) {
      return;
    }
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed === "object") {
      if (parsed.currentConfig) {
        currentConfig = normalizeConfig(parsed.currentConfig);
      }
      if (typeof parsed.currentFilename === "string") {
        currentFilename = parsed.currentFilename;
      }
      if (typeof parsed.opcuaEndpointRef === "string") {
        selectedBrowserEndpointRef = parsed.opcuaEndpointRef;
      }
      if (typeof parsed.opcuaHost === "string") {
        hostInput.value = parsed.opcuaHost;
      }
      if (typeof parsed.opcuaPort === "string" || typeof parsed.opcuaPort === "number") {
        portInput.value = String(parsed.opcuaPort);
      }
      if (typeof parsed.browseNodeId === "string") {
        browseNodeInput.value = parsed.browseNodeId;
      }
      if (typeof parsed.activeTab === "string" && parsed.activeTab) {
        document.querySelectorAll(".tab-btn").forEach((x) => x.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((x) => x.classList.remove("active"));
        const tabBtn = document.querySelector(`.tab-btn[data-tab="${parsed.activeTab}"]`);
        const tabPanel = document.getElementById(`tab-${parsed.activeTab}`);
        if (tabBtn && tabPanel) {
          tabBtn.classList.add("active");
          tabPanel.classList.add("active");
        }
      }
    }
  } catch (_) {
    // Ignore invalid stored state.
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

function setResult(text, kind = "", state = null) {
  resultEl.textContent = text;
  const inferredKind =
    kind ||
    (/失败|错误|不存在|不能为空|重复|不可|没有可|\bfail(?:ed|ure)?\b|\berror\b|\bnot found\b|\brequired\b|\bempty\b|\bduplicate\b|\bcannot\b/i.test(
      String(text)
    )
      ? "error"
      : "success");
  resultEl.className = `action-result ${inferredKind}`;
  lastResultState = state || { raw: text, kind: inferredKind };
}

function setResultKey(key, params = {}, kind = "") {
  const text = t(key, params);
  setResult(text, kind, { key, params, kind });
}

function getCurrentConfigFileNames() {
  return Array.from(configFileSelect.options)
    .map((opt) => String(opt.value || "").trim())
    .filter(Boolean);
}

function formatFileChangeList(names) {
  if (!names.length) {
    return "";
  }
  const shown = names.slice(0, 5).join(", ");
  return names.length > 5 ? t("collector.config.fileChangeMore", { shown, count: names.length }) : shown;
}

function createInput(value, onChange, type = "text") {
  const input = document.createElement("input");
  input.type = type;
  input.value = value == null ? "" : String(value);
  input.addEventListener("change", () => {
    onChange(input.value);
    savePageState();
  });
  return input;
}

function createCheckbox(checked, onChange) {
  const input = document.createElement("input");
  input.type = "checkbox";
  input.checked = !!checked;
  input.addEventListener("change", () => {
    onChange(input.checked);
    savePageState();
  });
  return input;
}

function createSelect(options, value, onChange) {
  const select = document.createElement("select");
  options.forEach((opt) => {
    const option = document.createElement("option");
    option.value = opt.value;
    option.textContent = opt.label;
    if (String(value) === String(opt.value)) {
      option.selected = true;
    }
    select.appendChild(option);
  });
  select.addEventListener("change", () => {
    onChange(select.value);
    savePageState();
  });
  return select;
}

function createMultiSelect(options, values, onChange) {
  const wrapper = document.createElement("div");
  wrapper.className = "multi-select-inline";
  const summary = document.createElement("span");
  summary.className = "multi-select-inline-summary";
  const openBtn = document.createElement("button");
  openBtn.type = "button";
  openBtn.textContent = t("collector.config.selectPoints");
  const selectedValues = new Set(Array.isArray(values) ? values.map((v) => String(v)) : []);

  function selectedLabel() {
    const names = Array.from(selectedValues);
    if (!names.length) {
      return t("collector.config.notSelected");
    }
    if (names.length <= 2) {
      return names.join(", ");
    }
    return t("collector.config.selectedMore", { items: names.slice(0, 2).join(", "), count: names.length });
  }

  function updateSummary() {
    summary.textContent = selectedLabel();
  }

  openBtn.addEventListener("click", () => {
    if (!options.length) {
      setResultKey("collector.config.noPointsHint", {}, "error");
      return;
    }
    openMultiSelectDialog({
      title: t("collector.config.selectDataPointsTitle"),
      options,
      selectedValues: Array.from(selectedValues),
      onConfirm: (nextValues) => {
        selectedValues.clear();
        nextValues.forEach((v) => selectedValues.add(String(v)));
        updateSummary();
        onChange(Array.from(selectedValues));
        savePageState();
      },
    });
  });

  updateSummary();
  wrapper.appendChild(summary);
  wrapper.appendChild(openBtn);
  return wrapper;
}

function ensureMultiSelectModal() {
  if (multiSelectModal) {
    return multiSelectModal;
  }
  const overlay = document.createElement("div");
  overlay.className = "modal-overlay";
  overlay.style.display = "none";

  const dialog = document.createElement("div");
  dialog.className = "modal-dialog";
  const titleEl = document.createElement("h3");
  titleEl.className = "modal-title";

  const actions = document.createElement("div");
  actions.className = "modal-actions";
  const selectAllBtn = document.createElement("button");
  selectAllBtn.type = "button";
  selectAllBtn.textContent = t("collector.config.btnSelectAll");
  const clearBtn = document.createElement("button");
  clearBtn.type = "button";
  clearBtn.textContent = t("collector.config.btnClear");
  actions.appendChild(selectAllBtn);
  actions.appendChild(clearBtn);

  const optionsContainer = document.createElement("div");
  optionsContainer.className = "modal-options";

  const footer = document.createElement("div");
  footer.className = "modal-footer";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.textContent = t("collector.config.btnCancel");
  const okBtn = document.createElement("button");
  okBtn.type = "button";
  okBtn.textContent = t("collector.config.btnConfirm");
  footer.appendChild(cancelBtn);
  footer.appendChild(okBtn);

  dialog.appendChild(titleEl);
  dialog.appendChild(actions);
  dialog.appendChild(optionsContainer);
  dialog.appendChild(footer);
  overlay.appendChild(dialog);
  document.body.appendChild(overlay);

  multiSelectModal = {
    overlay,
    titleEl,
    optionsContainer,
    selectAllBtn,
    clearBtn,
    cancelBtn,
    okBtn,
    refreshLabels: () => {
      selectAllBtn.textContent = t("collector.config.btnSelectAll");
      clearBtn.textContent = t("collector.config.btnClear");
      cancelBtn.textContent = t("collector.config.btnCancel");
      okBtn.textContent = t("collector.config.btnConfirm");
    },
    close: () => {
      overlay.style.display = "none";
      optionsContainer.innerHTML = "";
    },
  };

  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) {
      multiSelectModal.close();
    }
  });
  cancelBtn.addEventListener("click", () => multiSelectModal.close());

  return multiSelectModal;
}

function openMultiSelectDialog({ title, options, selectedValues, onConfirm }) {
  const modal = ensureMultiSelectModal();
  modal.refreshLabels();
  modal.overlay.style.display = "flex";
  modal.titleEl.textContent = title;
  modal.optionsContainer.innerHTML = "";

  const selected = new Set((selectedValues || []).map((v) => String(v)));
  const checkboxes = [];
  options.forEach((opt, idx) => {
    const row = document.createElement("label");
    row.className = "modal-option";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.id = `modal_multi_${idx}_${String(opt.value).replace(/[^a-zA-Z0-9_]/g, "_")}`;
    checkbox.value = String(opt.value);
    checkbox.checked = selected.has(String(opt.value));
    const text = document.createElement("span");
    text.textContent = opt.label;
    row.appendChild(checkbox);
    row.appendChild(text);
    modal.optionsContainer.appendChild(row);
    checkboxes.push(checkbox);
  });

  modal.selectAllBtn.onclick = () => {
    checkboxes.forEach((cb) => {
      cb.checked = true;
    });
  };
  modal.clearBtn.onclick = () => {
    checkboxes.forEach((cb) => {
      cb.checked = false;
    });
  };
  modal.okBtn.onclick = () => {
    const values = checkboxes.filter((cb) => cb.checked).map((cb) => cb.value);
    onConfirm(values);
    modal.close();
  };
}

function ensureGroupConfigModal() {
  if (groupConfigModal) {
    return groupConfigModal;
  }

  const overlay = document.createElement("div");
  overlay.className = "modal-overlay";
  overlay.style.display = "none";

  const dialog = document.createElement("div");
  dialog.className = "modal-dialog group-config-dialog";

  const titleEl = document.createElement("h3");
  titleEl.className = "modal-title";

  const body = document.createElement("div");
  body.className = "group-config-body";

  const footer = document.createElement("div");
  footer.className = "modal-footer";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.textContent = t("collector.config.btnCancel");
  const okBtn = document.createElement("button");
  okBtn.type = "button";
  okBtn.textContent = t("collector.config.btnSave");
  footer.appendChild(cancelBtn);
  footer.appendChild(okBtn);

  dialog.appendChild(titleEl);
  dialog.appendChild(body);
  dialog.appendChild(footer);
  overlay.appendChild(dialog);
  document.body.appendChild(overlay);

  groupConfigModal = {
    overlay,
    titleEl,
    body,
    cancelBtn,
    okBtn,
    refreshLabels: () => {
      cancelBtn.textContent = t("collector.config.btnCancel");
      okBtn.textContent = t("collector.config.btnSave");
    },
    close: () => {
      overlay.style.display = "none";
      body.innerHTML = "";
    },
  };

  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) {
      groupConfigModal.close();
    }
  });

  return groupConfigModal;
}

function showGroupConfigModal({ title, buildBody, onConfirm }) {
  const modal = ensureGroupConfigModal();
  modal.refreshLabels();
  modal.overlay.style.display = "flex";
  modal.titleEl.textContent = title;
  modal.body.innerHTML = "";
  buildBody(modal.body);

  const cleanup = () => {
    modal.cancelBtn.removeEventListener("click", onCancel);
    modal.okBtn.removeEventListener("click", onOk);
    modal.overlay.removeEventListener("click", onOverlayClick);
  };

  const onCancel = () => {
    cleanup();
    modal.close();
  };

  const onOk = () => {
    const ok = onConfirm();
    if (ok === false) {
      return;
    }
    cleanup();
    modal.close();
    renderGroups();
    savePageState();
  };

  const onOverlayClick = (e) => {
    if (e.target === modal.overlay) {
      onCancel();
    }
  };

  modal.cancelBtn.addEventListener("click", onCancel);
  modal.okBtn.addEventListener("click", onOk);
  modal.overlay.addEventListener("click", onOverlayClick);
}

function createConfigActionButton(text, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary-btn";
  button.textContent = text;
  button.addEventListener("click", onClick);
  return button;
}

function createLockedField(inputNode, locked) {
  if (!locked) {
    return inputNode;
  }
  const wrapper = document.createElement("div");
  wrapper.className = "locked-field-wrap";
  const hint = document.createElement("span");
  hint.className = "lock-hint";
  hint.textContent = t("collector.config.lockedByBatchUpsert");
  wrapper.appendChild(inputNode);
  wrapper.appendChild(hint);
  return wrapper;
}

function openBatchUpsertConfig(groupIndex) {
  const group = currentConfig.groups[groupIndex];
  const pointNames = getPointNameOptions();
  const draft = {
    enabled: false,
    start_time_point: "",
    end_time_point: "",
    update_only_when_end_time_is_null: true,
    reject_when_end_time_exists: true,
    allow_idempotent_same_end_time: false,
    ...(group.batch_upsert || {}),
  };

  showGroupConfigModal({
    title: t("collector.config.batchUpsertTitle"),
    buildBody: (body) => {
      const rows = [
        { label: t("collector.config.batchUpsertEnabled"), type: "checkbox", key: "enabled" },
        { label: t("collector.config.batchUpsertStartPoint"), type: "select", key: "start_time_point", placeholder: t("collector.config.selectPointPlaceholder") },
        { label: t("collector.config.batchUpsertEndPoint"), type: "select", key: "end_time_point", placeholder: t("collector.config.selectPointPlaceholder") },
        { label: t("collector.config.batchUpsertUpdateNullOnly"), type: "checkbox", key: "update_only_when_end_time_is_null" },
        { label: t("collector.config.batchUpsertRejectClosed"), type: "checkbox", key: "reject_when_end_time_exists" },
        { label: t("collector.config.batchUpsertAllowIdempotent"), type: "checkbox", key: "allow_idempotent_same_end_time" },
      ];

      rows.forEach((item) => {
        const row = document.createElement("div");
        row.className = "group-config-row";
        const label = document.createElement("label");
        label.className = "group-config-label";
        label.textContent = item.label;
        row.appendChild(label);

        let field;
        if (item.type === "checkbox") {
          field = document.createElement("input");
          field.type = "checkbox";
          field.checked = !!draft[item.key];
          field.addEventListener("change", () => {
            draft[item.key] = field.checked;
          });
        } else {
          field = document.createElement("select");
          const emptyOpt = document.createElement("option");
          emptyOpt.value = "";
          emptyOpt.textContent = item.placeholder || t("collector.config.selectPlaceholder");
          field.appendChild(emptyOpt);
          pointNames.forEach((opt) => {
            const option = document.createElement("option");
            option.value = opt.value;
            option.textContent = opt.label;
            field.appendChild(option);
          });
          field.value = String(draft[item.key] || "");
          field.addEventListener("change", () => {
            draft[item.key] = field.value;
          });
        }
        row.appendChild(field);
        body.appendChild(row);
      });
    },
    onConfirm: () => {
      if (draft.enabled) {
        currentConfig.groups.forEach((group, idx) => {
          if (idx !== groupIndex && group.batch_upsert) {
            group.batch_upsert.enabled = false;
          }
        });
      }
      currentConfig.groups[groupIndex].batch_upsert = { ...draft };
      if (draft.enabled) {
        currentConfig.groups[groupIndex].batch_insert_size = 1;
        currentConfig.groups[groupIndex].partition_interval_years = 0;
        currentConfig.groups[groupIndex].is_parallel = false;
      }
      return true;
    },
  });
}

function openInsertFeedbackConfig(groupIndex) {
  const group = currentConfig.groups[groupIndex];
  const pointNames = getPointNameOptions();
  const draft = {
    feedback_point: "",
    code_success: 0,
    code_unique_conflict: 1,
    code_db_error: 2,
    code_other_error: 3,
    ...(group.insert_feedback || {}),
  };

  showGroupConfigModal({
    title: t("collector.config.insertFeedbackTitle"),
    buildBody: (body) => {
      const rowDefs = [
        { label: t("collector.config.insertFeedbackPoint"), key: "feedback_point", type: "select", placeholder: t("collector.config.selectPointPlaceholder") },
        { label: t("collector.config.insertFeedbackSuccess"), key: "code_success", type: "number" },
        { label: t("collector.config.insertFeedbackConflict"), key: "code_unique_conflict", type: "number" },
        { label: t("collector.config.insertFeedbackDbError"), key: "code_db_error", type: "number" },
        { label: t("collector.config.insertFeedbackOtherError"), key: "code_other_error", type: "number" },
      ];

      rowDefs.forEach((item) => {
        const row = document.createElement("div");
        row.className = "group-config-row";
        const label = document.createElement("label");
        label.className = "group-config-label";
        label.textContent = item.label;
        row.appendChild(label);

        let field;
        if (item.type === "select") {
          field = document.createElement("select");
          const emptyOpt = document.createElement("option");
          emptyOpt.value = "";
          emptyOpt.textContent = item.placeholder || t("collector.config.selectPlaceholder");
          field.appendChild(emptyOpt);
          pointNames.forEach((opt) => {
            const option = document.createElement("option");
            option.value = opt.value;
            option.textContent = opt.label;
            field.appendChild(option);
          });
          field.value = String(draft[item.key] || "");
          field.addEventListener("change", () => {
            draft[item.key] = field.value;
          });
        } else {
          field = document.createElement("input");
          field.type = "number";
          field.step = "1";
          field.value = String(Number(draft[item.key] ?? 0));
          field.addEventListener("change", () => {
            const parsed = Number(field.value);
            draft[item.key] = Number.isFinite(parsed) ? Math.max(0, Math.trunc(parsed)) : 0;
            field.value = String(draft[item.key]);
          });
        }
        row.appendChild(field);
        body.appendChild(row);
      });
    },
    onConfirm: () => {
      currentConfig.groups[groupIndex].insert_feedback = { ...draft };
      return true;
    },
  });
}

function openIndexesConfig(groupIndex) {
  const group = currentConfig.groups[groupIndex];
  const groupPointNames = new Set(Array.isArray(group.data_points) ? group.data_points : []);
  const fixedOptions = getFixedIndexColumnOptions();
  const fixedNames = new Set(fixedOptions.map((item) => item.value));
  const indexColumnOptions = [
    ...fixedOptions,
    ...getPointNameOptions().filter(
      (item) => groupPointNames.has(item.value) && !fixedNames.has(item.value)
    ),
  ];
  const draft = Array.isArray(group.indexes)
    ? group.indexes.map((idx) => ({
        ...idx,
        columns: [...(idx.columns || [])],
        dict:
          (idx.columns || []).length > 0 &&
          (idx.columns || []).every((c) =>
            (Array.isArray(group.dict_fields) ? group.dict_fields : []).includes(c)
          ),
      }))
    : [];
  const anyRowColumns = new Set(draft.flatMap((idx) => idx.columns || []));
  const residualDictFields = (Array.isArray(group.dict_fields) ? group.dict_fields : []).filter(
    (c) => !anyRowColumns.has(c)
  );

  showGroupConfigModal({
    title: t("collector.config.indexesTitle"),
    buildBody: (body) => {
      function renderIndexList() {
        body.innerHTML = "";

        const tip = document.createElement("p");
        tip.style.cssText = "font-size:12px;color:#888;margin:0 0 8px;";
        tip.textContent = t("collector.config.indexesTip");
        body.appendChild(tip);

        draft.forEach((idx, i) => {
          const row = document.createElement("div");
          row.className = "group-config-row";

          const nameInput = createInput(idx.name || "", (v) => {
            draft[i].name = v.trim();
          });
          nameInput.placeholder = t("collector.config.indexNamePlaceholder");
          nameInput.style.width = "130px";
          nameInput.style.flexShrink = "0";

          const colWrapper = document.createElement("div");
          colWrapper.style.flex = "1";
          const colWidget = createMultiSelect(indexColumnOptions, idx.columns || [], (values) => {
            draft[i].columns = values;
          });
          colWrapper.appendChild(colWidget);

          const uniqueCb = createCheckbox(idx.unique || false, (v) => {
            draft[i].unique = v;
          });
          const uniqueLabel = document.createElement("label");
          uniqueLabel.style.padding = "0 4px";
          uniqueLabel.style.fontSize = "12px";
          uniqueLabel.textContent = t("collector.config.indexUnique");
          const uniqueWrap = document.createElement("div");
          uniqueWrap.style.display = "flex";
          uniqueWrap.style.alignItems = "center";
          uniqueWrap.appendChild(uniqueCb);
          uniqueWrap.appendChild(uniqueLabel);

          const dictCb = createCheckbox(idx.dict || false, (v) => {
            draft[i].dict = v;
          });
          const dictLabel = document.createElement("label");
          dictLabel.style.padding = "0 4px";
          dictLabel.style.fontSize = "12px";
          dictLabel.textContent = t("collector.config.indexDict");
          dictLabel.title = t("collector.config.indexDictTitle");
          const dictWrap = document.createElement("div");
          dictWrap.style.display = "flex";
          dictWrap.style.alignItems = "center";
          dictWrap.appendChild(dictCb);
          dictWrap.appendChild(dictLabel);

          const typeSelect = createSelect(
            [
              { value: "btree", label: "btree" },
              { value: "hash", label: "hash" },
            ],
            idx.index_type || "btree",
            (v) => {
              draft[i].index_type = v;
            }
          );

          const delBtn = document.createElement("button");
          delBtn.type = "button";
          delBtn.textContent = t("collector.config.btnDelete");
          delBtn.addEventListener("click", () => {
            draft.splice(i, 1);
            renderIndexList();
          });

          row.appendChild(nameInput);
          row.appendChild(colWrapper);
          row.appendChild(uniqueWrap);
          row.appendChild(dictWrap);
          row.appendChild(typeSelect);
          row.appendChild(delBtn);
          body.appendChild(row);
        });

        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.textContent = t("collector.config.btnAddIndex");
        addBtn.addEventListener("click", () => {
          draft.push({ name: "", columns: [], unique: false, index_type: "btree" });
          renderIndexList();
        });
        body.appendChild(addBtn);
      }

      renderIndexList();
    },
    onConfirm: () => {
      if (draft.length > 0) {
        currentConfig.groups[groupIndex].indexes = draft.map(({ dict, ...idx }) => ({
          ...idx,
          columns: [...(idx.columns || [])],
        }));
      } else {
        delete currentConfig.groups[groupIndex].indexes;
      }
      const dictFieldSet = new Set(residualDictFields);
      for (const idx of draft) {
        if (idx.dict) for (const col of idx.columns || []) dictFieldSet.add(col);
      }
      const dictFields = [...dictFieldSet];
      if (dictFields.length > 0) {
        currentConfig.groups[groupIndex].dict_fields = dictFields;
      } else {
        delete currentConfig.groups[groupIndex].dict_fields;
      }
      return true;
    },
  });
}

function createRow(columns) {
  const row = document.createElement("div");
  row.className = "grid-row";
  row.classList.add(`grid-row-cols-${columns.length}`);
  columns.forEach((node) => row.appendChild(node));
  return row;
}

function createHeaderCell(text) {
  const div = document.createElement("div");
  div.className = "col-header";
  div.textContent = text;
  return div;
}

function appendHeaders(panel, headers) {
  panel.appendChild(createRow(headers.map((h) => createHeaderCell(h))));
}

function createRemoveButton(onClick) {
  const button = document.createElement("button");
  button.textContent = t("collector.config.btnDelete");
  button.addEventListener("click", onClick);
  return button;
}

function rerender() {
  renderCommunications();
  renderConnections();
  renderPoints();
  renderGroups();
  renderDatabase();
  renderLogging();
  savePageState();
}

function refreshPointRelatedControls() {
  renderPoints();
  renderGroups();
  renderConnections();
  renderDatabase();
  savePageState();
}

function normalizePointName(rawName) {
  const base = String(rawName || "").trim() || "point";
  let normalized = "";
  for (const ch of base) {
    normalized += /[a-zA-Z0-9_]/.test(ch) ? ch : "_";
  }
  normalized = normalized.replace(/^_+|_+$/g, "") || "point";
  if (/^[0-9]/.test(normalized)) {
    normalized = `p_${normalized}`;
  }
  return normalized;
}

function getPointNameOptions() {
  return currentConfig.points
    .map((p) => String((p && p.name) || "").trim())
    .filter(Boolean)
    .map((name) => ({ value: name, label: name }));
}

function getGroupNameOptions() {
  return currentConfig.groups
    .map((g) => String((g && g.name) || "").trim())
    .filter(Boolean)
    .map((name) => ({ value: name, label: name }));
}

function getCentralOpcuaOptions(currentRef = "") {
  const ref = String(currentRef || "").trim();
  const endpoints = centralOpcuaData.endpoints || {};
  const defaultName = centralOpcuaData.default_endpoint || "";
  const options = [{ value: "", label: SdI18n.t('collector.opcua.customOption') }];
  for (const [name, info] of Object.entries(endpoints)) {
    const url = info && info.endpoint_url ? info.endpoint_url : "";
    const tag = name === defaultName ? ` [${SdI18n.t('collector.opcua.defaultTag')}]` : "";
    options.push({
      value: name,
      label: url ? `${name}${tag} (${url})` : `${name}${tag}`,
    });
  }
  if (ref && !Object.prototype.hasOwnProperty.call(endpoints, ref)) {
    options.push({
      value: ref,
      label: SdI18n.t('collector.opcua.missingEndpoint', { name: ref }),
    });
  }
  return options;
}

function syncBrowserCentralInputState() {
  const ref = centralEndpointSelect ? String(centralEndpointSelect.value || "").trim() : "";
  selectedBrowserEndpointRef = ref;
  const isCentral = Boolean(ref);
  hostInput.disabled = isCentral;
  portInput.disabled = isCentral;
}

function renderBrowserCentralSelect() {
  if (!centralEndpointSelect) {
    return;
  }
  const options = getCentralOpcuaOptions(selectedBrowserEndpointRef);
  centralEndpointSelect.innerHTML = "";
  for (const opt of options) {
    const el = document.createElement("option");
    el.value = opt.value;
    el.textContent = opt.label;
    centralEndpointSelect.appendChild(el);
  }
  centralEndpointSelect.value = selectedBrowserEndpointRef || "";
  syncBrowserCentralInputState();
}

async function loadCentralOpcuaEndpoints() {
  const data = await api("/api/opcua/central-endpoints");
  centralOpcuaData = {
    default_endpoint: String((data && data.default_endpoint) || ""),
    endpoints: data && data.endpoints && typeof data.endpoints === "object" ? data.endpoints : {},
  };
  renderBrowserCentralSelect();
  renderCommunications();
}

function renderCommunications() {
  const panel = document.getElementById("tab-communications");
  panel.innerHTML = "";
  appendHeaders(panel, [
    t("collector.config.colName"),
    t("collector.config.colType"),
    t("collector.opcua.colCentralEndpoint"),
    t("collector.config.colHost"),
    t("collector.config.colPort"),
    t("collector.config.colActions"),
  ]);
  currentConfig.communications.forEach((item, idx) => {
    const ref = String(item.endpoint_ref || "").trim();
    const hostEl = createInput(item.host || "", (v) => (currentConfig.communications[idx].host = v));
    const portEl = createInput(
      item.port || 4840,
      (v) => (currentConfig.communications[idx].port = Number(v) || 4840),
      "number",
    );
    hostEl.disabled = Boolean(ref);
    portEl.disabled = Boolean(ref);
    const row = createRow([
      createInput(item.name || "", (v) => {
        currentConfig.communications[idx].name = v;
        renderConnections();
      }),
      createSelect([{ value: "opcua", label: "opcua" }], item.type || "opcua", (v) => {
        currentConfig.communications[idx].type = v;
      }),
      createSelect(getCentralOpcuaOptions(ref), ref, (v) => {
        const nextRef = String(v || "").trim();
        if (nextRef) {
          currentConfig.communications[idx].endpoint_ref = nextRef;
        } else {
          delete currentConfig.communications[idx].endpoint_ref;
        }
        hostEl.disabled = Boolean(nextRef);
        portEl.disabled = Boolean(nextRef);
      }),
      hostEl,
      portEl,
      createRemoveButton(() => {
        currentConfig.communications.splice(idx, 1);
        rerender();
      }),
    ]);
    panel.appendChild(row);
  });
  const add = document.createElement("button");
  add.textContent = t("collector.config.btnAddComm");
  add.addEventListener("click", () => {
    const nextItem = { name: "", type: "opcua", host: "127.0.0.1", port: 4840 };
    if (centralOpcuaData.default_endpoint) {
      nextItem.endpoint_ref = centralOpcuaData.default_endpoint;
    }
    currentConfig.communications.push(nextItem);
    renderCommunications();
    renderConnections();
  });
  panel.appendChild(add);
}

function renderConnections() {
  const panel = document.getElementById("tab-connections");
  panel.innerHTML = "";
  appendHeaders(panel, [
    t("collector.config.colName"),
    t("collector.config.colCommunication"),
    t("collector.database.dataGroups"),
    t("collector.config.colHeartbeat"),
    t("collector.config.colActions"),
  ]);
  const communicationOptions = currentConfig.communications.map((c) => ({
    value: c.name || "",
    label: c.name || t("collector.config.unnamedComm"),
  }));
  const groupOptions = getGroupNameOptions();
  const pointOptions = getPointNameOptions();
  currentConfig.connections.forEach((item, idx) => {
    const heartbeatValue = String(item.heartbeat || "").trim();
    const heartbeatOptions = [{ value: "", label: t("collector.config.noHeartbeat") }, ...pointOptions];
    if (heartbeatValue && !heartbeatOptions.some((opt) => String(opt.value) === heartbeatValue)) {
      heartbeatOptions.push({
        value: heartbeatValue,
        label: t("collector.config.notDefinedInPoints", { name: heartbeatValue }),
      });
    }
    const row = createRow([
      createInput(item.name || "", (v) => (currentConfig.connections[idx].name = v)),
      createSelect(
        [{ value: "", label: t("collector.config.selectCommPlaceholder") }, ...communicationOptions],
        item.communication || "",
        (v) => (currentConfig.connections[idx].communication = v)
      ),
      createMultiSelect(groupOptions, item.data_groups || [], (values) => {
        currentConfig.connections[idx].data_groups = values;
      }),
      createSelect(
        heartbeatOptions,
        heartbeatValue,
        (v) => (currentConfig.connections[idx].heartbeat = v)
      ),
      createRemoveButton(() => {
        currentConfig.connections.splice(idx, 1);
        rerender();
      }),
    ]);
    panel.appendChild(row);
  });
  const add = document.createElement("button");
  add.textContent = t("collector.config.btnAddConn");
  add.addEventListener("click", () => {
    currentConfig.connections.push({ name: "", communication: "", data_groups: [], heartbeat: "" });
    renderConnections();
  });
  panel.appendChild(add);
}

function openVariablePointOverridesConfig(groupIndex) {
  const group = currentConfig.groups[groupIndex];
  const logicalOptions = getPointNameOptions().filter((option) =>
    (group.data_points || []).includes(option.value)
  );
  const sourceOptions = getPointNameOptions();
  const draft = Object.entries(group.variable_point_overrides || {}).map(
    ([logical, source]) => ({ logical, source })
  );

  showGroupConfigModal({
    title: t("collector.config.varOverridesTitle"),
    buildBody: (body) => {
      function renderOverrides() {
        body.innerHTML = "";
        draft.forEach((mapping, i) => {
          const row = document.createElement("div");
          row.className = "group-config-row";
          row.appendChild(
            createSelect(
              [{ value: "", label: t("collector.config.selectLogicalField") }, ...logicalOptions],
              mapping.logical || "",
              (value) => (draft[i].logical = value)
            )
          );
          row.appendChild(
            createSelect(
              [{ value: "", label: t("collector.config.selectSnapshotPoint") }, ...sourceOptions],
              mapping.source || "",
              (value) => (draft[i].source = value)
            )
          );
          const delBtn = document.createElement("button");
          delBtn.type = "button";
          delBtn.textContent = t("collector.config.btnDelete");
          delBtn.addEventListener("click", () => {
            draft.splice(i, 1);
            renderOverrides();
          });
          row.appendChild(delBtn);
          body.appendChild(row);
        });

        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.textContent = t("collector.config.btnAddOverride");
        addBtn.addEventListener("click", () => {
          draft.push({ logical: "", source: "" });
          renderOverrides();
        });
        body.appendChild(addBtn);
      }
      renderOverrides();
    },
    onConfirm: () => {
      const overrides = {};
      for (const mapping of draft) {
        if (!mapping.logical || !mapping.source) continue;
        if (Object.prototype.hasOwnProperty.call(overrides, mapping.logical)) {
          window.alert(t("collector.config.dupLogicalField", { field: mapping.logical }));
          return false;
        }
        overrides[mapping.logical] = mapping.source;
      }
      currentConfig.groups[groupIndex].variable_point_overrides = overrides;
      return true;
    },
  });
}

function renderPoints() {
  const panel = document.getElementById("tab-points");
  panel.innerHTML = "";
  appendHeaders(panel, [
    t("collector.config.colName"),
    t("collector.config.colPath"),
    t("collector.config.colDescription"),
    t("collector.config.colDatatype"),
    t("collector.config.colActions"),
  ]);
  currentConfig.points.forEach((item, idx) => {
    const row = createRow([
      createInput(item.name || "", (v) => {
        currentConfig.points[idx].name = v;
        renderGroups();
        renderConnections();
      }),
      createInput(item.path || "", (v) => (currentConfig.points[idx].path = v)),
      createInput(item.description || "", (v) => (currentConfig.points[idx].description = v)),
      createSelect(
        [{ value: "", label: t("collector.config.emptyOption") }, ...ALLOWED_DATATYPES.map((x) => ({ value: x, label: x }))],
        item.datatype || "",
        (v) => (currentConfig.points[idx].datatype = v)
      ),
      createRemoveButton(() => {
        currentConfig.points.splice(idx, 1);
        rerender();
      }),
    ]);
    panel.appendChild(row);
  });
  const add = document.createElement("button");
  add.textContent = t("collector.config.btnAddPoint");
  add.addEventListener("click", () => {
    currentConfig.points.push({ name: "", path: "", description: "", datatype: "" });
    renderPoints();
    renderConnections();
  });
  panel.appendChild(add);
}

function renderGroups() {
  const panel = document.getElementById("tab-groups");
  panel.innerHTML = "";
  const pointOptions = getPointNameOptions();
  currentConfig.groups.forEach((item, idx) => {
    const groupSelectedPointOptions = pointOptions.filter((opt) =>
      (item.data_points || []).includes(opt.value)
    );
    currentConfig.groups[idx].recreate_interval_days =
      Number(currentConfig.groups[idx].recreate_interval_days) || 1;
    const batchUpsertEnabled = !!(item.batch_upsert && item.batch_upsert.enabled);
    currentConfig.groups[idx].partition_interval_years = normalizePartitionIntervalYears(
      currentConfig.groups[idx].partition_interval_years,
      { forceNoPartition: batchUpsertEnabled }
    );
    if (batchUpsertEnabled) {
      currentConfig.groups[idx].batch_insert_size = 1;
      currentConfig.groups[idx].is_parallel = false;
    }

    const card = document.createElement("div");
    card.className = "group-card";
    card.appendChild(
      createRow([
        createHeaderCell(t("collector.config.groupColName")),
        createHeaderCell(t("collector.config.groupColDesc")),
        createHeaderCell(t("collector.config.groupColTriggerType")),
        createHeaderCell(t("collector.config.groupColStaticInterval")),
        createHeaderCell(t("collector.config.groupColDynamicInterval")),
      ])
    );
    card.appendChild(
      createRow([
        createInput(item.name || "", (v) => {
          currentConfig.groups[idx].name = v;
          renderConnections();
          renderDatabase();
        }),
        createInput(item.description || "", (v) => (currentConfig.groups[idx].description = v)),
        createSelect(
          [
            { value: "time", label: "time" },
            { value: "variable", label: "variable" },
            { value: "time_and_variable", label: "time_and_variable" },
          ],
          item.trigger || "time",
          (v) => {
            currentConfig.groups[idx].trigger = v;
            if (v !== "time_and_variable") {
              currentConfig.groups[idx].variable_point_overrides = {};
            }
            if (v !== "time" && v !== "time_and_variable") {
              currentConfig.groups[idx].force_cadence_alignment = false;
            }
            renderGroups();
          }
        ),
        createInput(item.interval_seconds || 1, (v) => (currentConfig.groups[idx].interval_seconds = Number(v) || 1), "number"),
        createSelect(
          [{ value: "", label: t("collector.config.useStaticInterval") }, ...pointOptions],
          item.interval_point || "",
          (v) => (currentConfig.groups[idx].interval_point = v || null)
        ),
      ])
    );
    card.appendChild(
      createRow([
        createHeaderCell(t("collector.config.groupColTriggerPoint")),
        createHeaderCell(t("collector.config.groupColTriggerMode")),
        createHeaderCell(t("collector.config.groupColDataPoints")),
        createHeaderCell(t("collector.config.groupColUniqueKey")),
        createHeaderCell(t("collector.config.groupColEnablePoint")),
      ])
    );
    const advancedActions = document.createElement("div");
    advancedActions.className = "group-config-actions";
    advancedActions.appendChild(
      createConfigActionButton(t("collector.config.batchUpsertTitle"), () => openBatchUpsertConfig(idx))
    );
    advancedActions.appendChild(
      createConfigActionButton(t("collector.config.insertFeedbackTitle"), () => openInsertFeedbackConfig(idx))
    );
    advancedActions.appendChild(
      createConfigActionButton(t("collector.config.btnConfigIndexes"), () => openIndexesConfig(idx))
    );
    if (item.trigger === "time_and_variable") {
      advancedActions.appendChild(
        createConfigActionButton(t("collector.config.btnConfigVarSnapshots"), () =>
          openVariablePointOverridesConfig(idx)
        )
      );
    }
    card.appendChild(
      createRow([
        createSelect(
          [{ value: "", label: t("collector.config.selectPointPlaceholder") }, ...pointOptions],
          item.trigger_point || "",
          (v) => (currentConfig.groups[idx].trigger_point = v)
        ),
        createSelect(
          getTriggerSourceOptions(),
          getTriggerSourceValue(item),
          (v) => {
            if (v === "subscription") {
              currentConfig.groups[idx].trigger_mode = "subscription";
              currentConfig.groups[idx].trigger_interval_seconds = 1;
            } else {
              currentConfig.groups[idx].trigger_mode = "poll";
              currentConfig.groups[idx].trigger_interval_seconds = Number(v);
            }
          }
        ),
        createMultiSelect(pointOptions, item.data_points || [], (values) => {
          currentConfig.groups[idx].data_points = values;
          const overrides = currentConfig.groups[idx].variable_point_overrides || {};
          currentConfig.groups[idx].variable_point_overrides = Object.fromEntries(
            Object.entries(overrides).filter(([logical]) => values.includes(logical))
          );
          if (
            currentConfig.groups[idx].unique_key_point &&
            !values.includes(currentConfig.groups[idx].unique_key_point)
          ) {
            currentConfig.groups[idx].unique_key_point = "";
          }
          if (Array.isArray(currentConfig.groups[idx].dict_fields)) {
            const remaining = currentConfig.groups[idx].dict_fields.filter((f) => values.includes(f));
            if (remaining.length > 0) {
              currentConfig.groups[idx].dict_fields = remaining;
            } else {
              delete currentConfig.groups[idx].dict_fields;
            }
          }
          renderGroups();
        }),
        createSelect(
          [{ value: "", label: t("collector.config.selectPointPlaceholder") }, ...groupSelectedPointOptions],
          item.unique_key_point || "",
          (v) => (currentConfig.groups[idx].unique_key_point = v)
        ),
        createSelect(
          [{ value: "", label: t("collector.config.enablePointAlways") }, ...pointOptions],
          item.enable_point || "",
          (v) => (currentConfig.groups[idx].enable_point = v || null)
        ),
      ])
    );
    card.appendChild(
      createRow([
        createHeaderCell(t("collector.config.groupColResetAfterRead")),
        createHeaderCell(t("collector.config.groupColPartitionYears")),
        createHeaderCell(t("collector.config.groupColBatchSize")),
        createHeaderCell(t("collector.config.groupColParallel")),
        createHeaderCell(t("collector.config.groupColCadenceAlign")),
        createHeaderCell(t("collector.config.groupColMaxBackfill")),
      ])
    );

    const partitionYears = currentConfig.groups[idx].partition_interval_years;
    const partitionYearsInput = createSelect(
      partitionIntervalYearOptions(partitionYears),
      String(partitionYears),
      (v) => {
        const next = normalizePartitionIntervalYears(v, {
          forceNoPartition: batchUpsertEnabled,
        });
        if (next !== 0 && next !== partitionYears) {
          return;
        }
        currentConfig.groups[idx].partition_interval_years = next;
        if (next === 0) {
          renderGroups();
        }
      }
    );
    partitionYearsInput.disabled = batchUpsertEnabled || partitionYears === 0;

    const batchInsertInput = createInput(
      currentConfig.groups[idx].batch_insert_size || 100,
      (v) => (currentConfig.groups[idx].batch_insert_size = Number(v) || 100),
      "number"
    );
    batchInsertInput.disabled = batchUpsertEnabled;

    const cadenceSupported = item.trigger === "time" || item.trigger === "time_and_variable";
    const forceCadenceInput = createCheckbox(
      cadenceSupported && currentConfig.groups[idx].force_cadence_alignment === true,
      (v) => {
        currentConfig.groups[idx].force_cadence_alignment = v;
        renderGroups();
      }
    );
    forceCadenceInput.disabled = !cadenceSupported;
    const maxBackfillInput = createInput(
      Number(currentConfig.groups[idx].max_backfill_ticks) || 1000,
      (v) => {
        const parsed = Math.trunc(Number(v));
        currentConfig.groups[idx].max_backfill_ticks = Math.min(
          100000,
          Math.max(1, Number.isFinite(parsed) ? parsed : 1000)
        );
      },
      "number"
    );
    maxBackfillInput.min = "1";
    maxBackfillInput.max = "100000";
    maxBackfillInput.disabled = !cadenceSupported || item.force_cadence_alignment !== true;

    card.appendChild(
      createRow([
        createCheckbox(item.reset_trigger_after_read !== false, (v) => (currentConfig.groups[idx].reset_trigger_after_read = v)),
        createLockedField(partitionYearsInput, batchUpsertEnabled),
        createLockedField(batchInsertInput, batchUpsertEnabled),
        createLockedField(
          (() => {
            const parallelInput = createCheckbox(
              currentConfig.groups[idx].is_parallel === true,
              (v) => (currentConfig.groups[idx].is_parallel = v)
            );
            parallelInput.disabled = batchUpsertEnabled;
            return parallelInput;
          })(),
          batchUpsertEnabled
        ),
        forceCadenceInput,
        maxBackfillInput,
      ])
    );

    if (cadenceSupported && item.force_cadence_alignment === true) {
      const warning = document.createElement("div");
      warning.className = "database-create-warning";
      warning.textContent = t("collector.config.backfillWarning");
      card.appendChild(warning);
    }

    const deleteRow = document.createElement("div");
    deleteRow.className = "group-delete-row";
    const actionsWrap = document.createElement("div");
    actionsWrap.className = "group-delete-actions";
    actionsWrap.appendChild(advancedActions);

    const deleteBtn = createRemoveButton(() => {
      currentConfig.groups.splice(idx, 1);
      rerender();
    });
    deleteBtn.classList.add("danger-btn", "group-delete-btn");
    deleteRow.appendChild(actionsWrap);
    deleteRow.appendChild(deleteBtn);
    card.appendChild(deleteRow);

    panel.appendChild(card);
  });
  const add = document.createElement("button");
  add.textContent = t("collector.config.btnAddGroup");
  add.addEventListener("click", () => {
    currentConfig.groups.push({
      name: "",
      interval_seconds: 1,
      interval_point: null,
      force_cadence_alignment: false,
      max_backfill_ticks: 1000,
      trigger: "time",
      description: "",
      data_points: [],
      enable_point: null,
      variable_point_overrides: {},
      trigger_point: "",
      trigger_mode: "poll",
      trigger_interval_seconds: 1,
      reset_trigger_after_read: true,
      partition_interval_years: 0,
      recreate_interval_days: 1,
      batch_insert_size: 100,
      is_parallel: false,
    });
    renderGroups();
  });
  panel.appendChild(add);
}

function renderDatabase() {
  const panel = document.getElementById("tab-database");
  const db = currentConfig.database;
  const groupOptions = getGroupNameOptions();
  panel.innerHTML = "";
  const managedHint = document.createElement("p");
  managedHint.className = "hint";
  managedHint.textContent = t("common.database.managedHint");
  panel.appendChild(managedHint);
  appendHeaders(panel, [t("collector.database.dataGroups")]);
  panel.appendChild(
    createRow([
      createMultiSelect(groupOptions, db.data_groups || [], (values) => {
        db.data_groups = values;
      }),
    ])
  );

  const queue = currentConfig.persistent_queue;
  const queueTitle = document.createElement("h3");
  queueTitle.className = "config-subsection-title";
  queueTitle.textContent = t("collector.config.queueTitle");
  panel.appendChild(queueTitle);

  const queueEnabledLabel = document.createElement("label");
  queueEnabledLabel.className = "database-auto-create";
  queueEnabledLabel.appendChild(
    createCheckbox(queue.enabled === true, (checked) => {
      queue.enabled = checked;
      renderDatabase();
    })
  );
  const queueEnabledText = document.createElement("span");
  queueEnabledText.textContent = t("collector.config.queueEnable");
  queueEnabledLabel.appendChild(queueEnabledText);
  panel.appendChild(createRow([queueEnabledLabel]));

  const queueHint = document.createElement("div");
  queueHint.className = "persistent-queue-hint";
  queueHint.textContent = queue.enabled
    ? t("collector.config.queueHintEnabled")
    : t("collector.config.queueHintDisabled");
  panel.appendChild(queueHint);

  if (queue.enabled === true) {
    appendHeaders(panel, [
      t("collector.config.queueColPath"),
      t("collector.config.queueColSync"),
      t("collector.config.queueColBusyTimeout"),
      t("collector.config.queueColLease"),
    ]);
    panel.appendChild(
      createRow([
        createInput(queue.path, (v) => (queue.path = v)),
        createSelect(
          ["OFF", "NORMAL", "FULL", "EXTRA"].map((value) => ({ value, label: value })),
          queue.synchronous,
          (v) => (queue.synchronous = v)
        ),
        createInput(queue.busy_timeout_ms, (v) => (queue.busy_timeout_ms = Number(v)), "number"),
        createInput(queue.lease_seconds, (v) => (queue.lease_seconds = Number(v)), "number"),
      ])
    );
    appendHeaders(panel, [
      t("collector.config.queueColRetryInterval"),
      t("collector.config.queueColMaxRetryInterval"),
      t("collector.config.queueColMaxAttempts"),
      t("collector.config.queueColRetentionDays"),
    ]);
    panel.appendChild(
      createRow([
        createInput(queue.retry_interval_seconds, (v) => (queue.retry_interval_seconds = Number(v)), "number"),
        createInput(queue.max_retry_interval_seconds, (v) => (queue.max_retry_interval_seconds = Number(v)), "number"),
        createInput(queue.max_attempts, (v) => (queue.max_attempts = Number(v)), "number"),
        createInput(queue.completed_retention_days, (v) => (queue.completed_retention_days = Number(v)), "number"),
      ])
    );
    appendHeaders(panel, [
      t("collector.config.queueColCleanupInterval"),
      t("collector.config.queueColMaxRows"),
    ]);
    panel.appendChild(
      createRow([
        createInput(queue.cleanup_interval_seconds, (v) => (queue.cleanup_interval_seconds = Number(v)), "number"),
        createInput(queue.max_queue_rows, (v) => (queue.max_queue_rows = Number(v)), "number"),
      ])
    );
  }
}

function renderLogging() {
  const panel = document.getElementById("tab-logging");
  const logging = currentConfig.logging;
  panel.innerHTML = "";
  appendHeaders(panel, [
    t("collector.config.logColLevel"),
    t("collector.config.logColOutputDir"),
    t("collector.config.logColBackupDays"),
  ]);
  panel.appendChild(
    createRow([
      createSelect(
        [
          { value: "DEBUG", label: "DEBUG" },
          { value: "INFO", label: "INFO" },
          { value: "WARNING", label: "WARNING" },
          { value: "ERROR", label: "ERROR" },
          { value: "CRITICAL", label: "CRITICAL" },
        ],
        logging.level || "INFO",
        (v) => (logging.level = v)
      ),
      createInput(logging.output_dir || "logs", (v) => (logging.output_dir = v)),
      createInput(logging.backup_days || 14, (v) => (logging.backup_days = Number(v) || 14), "number"),
    ])
  );
  appendHeaders(panel, [
    t("collector.config.logColRotationWhen"),
    t("collector.config.logColRotationInterval"),
    t("collector.config.logColConsole"),
  ]);
  panel.appendChild(
    createRow([
      createSelect(
        [
          { value: "S", label: t("collector.config.rotS") },
          { value: "M", label: t("collector.config.rotM") },
          { value: "H", label: t("collector.config.rotH") },
          { value: "D", label: t("collector.config.rotD") },
          { value: "midnight", label: t("collector.config.rotMidnight") },
          { value: "W0", label: t("collector.config.rotW0") },
          { value: "W1", label: t("collector.config.rotW1") },
          { value: "W2", label: t("collector.config.rotW2") },
          { value: "W3", label: t("collector.config.rotW3") },
          { value: "W4", label: t("collector.config.rotW4") },
          { value: "W5", label: t("collector.config.rotW5") },
          { value: "W6", label: t("collector.config.rotW6") },
        ],
        logging.rotation_when || "midnight",
        (v) => (logging.rotation_when = v)
      ),
      createInput(logging.rotation_interval || 1, (v) => (logging.rotation_interval = Number(v) || 1), "number"),
      createCheckbox(logging.console_enabled !== false, (v) => (logging.console_enabled = v)),
    ])
  );
}

async function refreshFileList(options = {}) {
  const { showFeedback = false } = options;
  const beforeFiles = getCurrentConfigFileNames();
  const data = await api(`/api/config/files?ts=${Date.now()}`);
  const files = data.files || [];
  configFileSelect.innerHTML = "";
  files.forEach((name) => {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    configFileSelect.appendChild(opt);
  });
  if (!files.length) {
    configFilesEmpty = true;
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = t("collector.config.noJsonFiles");
    configFileSelect.appendChild(opt);
    currentFilename = "";
    if (showFeedback) {
      setResultKey("collector.config.filesLoadedEmpty", {}, "success");
    }
    return;
  }
  configFilesEmpty = false;

  if (currentFilename && files.includes(currentFilename)) {
    configFileSelect.value = currentFilename;
  } else {
    currentFilename = files[0];
    configFileSelect.value = currentFilename;
  }
  savePageState();
  if (showFeedback) {
    const beforeSet = new Set(beforeFiles);
    const afterSet = new Set(files);
    const added = files.filter((name) => !beforeSet.has(name));
    const removed = beforeFiles.filter((name) => !afterSet.has(name));
    const details = [];
    if (added.length) {
      details.push(t("collector.config.filesAdded", { count: added.length, list: formatFileChangeList(added) }));
    }
    if (removed.length) {
      details.push(t("collector.config.filesRemoved", { count: removed.length, list: formatFileChangeList(removed) }));
    }
    if (!details.length) {
      details.push(t("collector.config.filesNoNew"));
    }
    setResult(
      t("collector.config.filesLoadedSummary", {
        count: files.length,
        details: details.join(t("collector.config.detailSep")),
      }),
      "success"
    );
  }
}

async function loadConfigFile() {
  const filename = (configFileSelect.value || "").trim();
  if (!filename) {
    setResultKey("collector.config.selectConfigFirst", {}, "error");
    return;
  }
  const data = await api(`/api/config/file?filename=${encodeURIComponent(filename)}`);
  currentFilename = data.filename || filename;
  currentConfig = normalizeConfig(data.payload || {});
  rerender();
  setResultKey("collector.config.loadedFile", { file: data.filename }, "success");
  savePageState();
}

async function loadTemplate() {
  const payload = await api("/api/config/template");
  currentConfig = normalizeConfig(payload);
  rerender();
  const filename = await showNameModal("new_config");
  if (!filename) {
    setResultKey("collector.config.cancelledNew", {}, "success");
    return;
  }
  const res = await api("/api/config/write", {
    method: "POST",
    body: JSON.stringify({ payload: currentConfig, filename }),
  });
  currentFilename = filename;
  await refreshFileList();
  setResultKey("collector.config.createdFromTemplate", { path: res.path }, "success");
  savePageState();
}

async function validateTemplate() {
  await api("/api/config/validate", {
    method: "POST",
    body: JSON.stringify({ payload: currentConfig }),
  });
  setResultKey("collector.config.validateOk", {}, "success");
}

async function saveCurrentFile() {
  let filename = (currentFilename || "").trim();
  if (!filename) {
    filename = await showNameModal("new_config");
    if (!filename) {
      setResultKey("collector.config.cancelledSave", {}, "success");
      return;
    }
  }
  const res = await api("/api/config/write", {
    method: "POST",
    body: JSON.stringify({ payload: currentConfig, filename }),
  });
  currentFilename = filename;
  await refreshFileList();
  renderDatabase();
  setResultKey("collector.config.savedFile", { path: res.path }, "success");
  savePageState();
}

async function deleteCurrentFile() {
  const filename = (configFileSelect.value || currentFilename || "").trim();
  if (!filename) {
    setResultKey("collector.config.noFileToDelete", {}, "error");
    return;
  }
  const confirmed = await showConfirmModal({
    title: t("collector.config.deleteTitle1"),
    message: t("collector.config.deleteMsg1", { file: filename }),
  });
  if (!confirmed) {
    setResultKey("collector.config.cancelledDelete", {}, "success");
    return;
  }
  const confirmedAgain = await showConfirmModal({
    title: t("collector.config.deleteTitle2"),
    message: t("collector.config.deleteMsg2", { file: filename }),
  });
  if (!confirmedAgain) {
    setResultKey("collector.config.cancelledDelete", {}, "success");
    return;
  }

  const res = await api("/api/config/file/delete", {
    method: "POST",
    body: JSON.stringify({ filename }),
  });
  currentFilename = "";
  await refreshFileList();
  const nextFilename = (configFileSelect.value || "").trim();
  if (nextFilename) {
    await loadConfigFile();
  } else {
    currentConfig = createDefaultConfig();
    rerender();
  }
  setResultKey("collector.config.deletedFile", { path: res.path }, "success");
  savePageState();
}

function renderOpcuaStatusText() {
  if (!statusEl) {
    return;
  }
  if (opcuaStatusState.state === "connected") {
    statusEl.textContent = t("collector.opcua.connected", { url: opcuaStatusState.url });
  } else if (opcuaStatusState.state === "disconnected") {
    statusEl.textContent = t("collector.config.disconnected");
  } else {
    statusEl.textContent = t("collector.config.notConnected");
  }
}

async function connectOpcua() {
  const endpointRef = centralEndpointSelect ? String(centralEndpointSelect.value || "").trim() : "";
  const body = endpointRef
    ? { endpoint_ref: endpointRef }
    : { host: hostInput.value.trim(), port: Number(portInput.value) };
  const data = await api("/api/opcua/connect", {
    method: "POST",
    body: JSON.stringify(body),
  });
  opcuaStatusState = { state: "connected", url: data.server_url };
  renderOpcuaStatusText();
  setResultKey("collector.opcua.connectSuccess", {}, "success");
}

async function disconnectOpcua() {
  await api("/api/opcua/disconnect", { method: "POST" });
  opcuaStatusState = { state: "disconnected", url: "" };
  renderOpcuaStatusText();
  setResultKey("collector.config.opcuaDisconnected", {}, "success");
}

async function fetchChildren(nodeId) {
  const query = nodeId ? `?node_id=${encodeURIComponent(nodeId)}` : "";
  const data = await api(`/api/opcua/browse${query}`);
  return data.items || [];
}

function createNodeLabel(item) {
  const span = document.createElement("span");
  span.textContent = `${item.display_name} | ${item.node_class} | ${item.node_id}`;
  return span;
}

function createAddPointButton(item) {
  const btn = document.createElement("button");
  btn.className = "node-button";
  btn.dataset.role = "add-point";
  btn.dataset.added = "false";
  btn.textContent = t("collector.config.btnAddToPoints");
  btn.addEventListener("click", async () => {
    try {
      const nodeId = String(item.node_id || "").trim();
      const candidateName = normalizePointName(item.display_name || item.node_id || "");
      const duplicatedPath = currentConfig.points.some((p) => String((p && p.path) || "").trim() === nodeId);
      if (duplicatedPath) {
        setResultKey("collector.config.dupPointPath", { path: nodeId }, "error");
        return;
      }
      const duplicatedName = currentConfig.points.some((p) => String((p && p.name) || "").trim() === candidateName);
      if (duplicatedName) {
        setResultKey("collector.config.dupPointName", { name: candidateName }, "error");
        return;
      }

      const res = await api("/api/config/points/from-node", {
        method: "POST",
        body: JSON.stringify({
          payload: currentConfig,
          node_id: nodeId,
          display_name: item.display_name,
          datatype: "",
        }),
      });
      const nextConfig = normalizeConfig(res.payload || currentConfig || {});
      const point = res.point && typeof res.point === "object" ? { ...res.point } : null;
      if (point) {
        const pointName = String(point.name || "").trim();
        const pointExists = nextConfig.points.some((p) => String((p && p.name) || "").trim() === pointName);
        if (!pointExists) {
          nextConfig.points.push(point);
        }
      }
      currentConfig = nextConfig;
      refreshPointRelatedControls();
      savePageState();
      btn.disabled = true;
      btn.dataset.added = "true";
      btn.textContent = t("collector.config.btnAddedPoint");
      setResultKey(
        "collector.config.addedPointResult",
        { name: res.point.name, count: currentConfig.points.length },
        "success"
      );
    } catch (error) {
      setResult(error.message, "error");
    }
  });
  return btn;
}

function createExpandButton(item, childContainer) {
  const btn = document.createElement("button");
  btn.className = "node-button";
  btn.dataset.role = "expand";
  btn.textContent = t("collector.config.btnExpand");
  btn.dataset.expanded = "false";
  btn.addEventListener("click", async () => {
    try {
      const expanded = btn.dataset.expanded === "true";
      if (expanded) {
        childContainer.style.display = "none";
        btn.dataset.expanded = "false";
        btn.textContent = t("collector.config.btnExpand");
        return;
      }
      if (!childContainer.dataset.loaded) {
        const children = await fetchChildren(item.node_id);
        renderNodes(children, childContainer);
        childContainer.dataset.loaded = "true";
      }
      childContainer.style.display = "block";
      btn.dataset.expanded = "true";
      btn.textContent = t("collector.config.btnCollapse");
    } catch (error) {
      setResult(error.message, "error");
    }
  });
  return btn;
}

function renderNodes(items, container) {
  container.innerHTML = "";
  items.forEach((item) => {
    const li = document.createElement("li");
    li.appendChild(createNodeLabel(item));
    li.appendChild(createAddPointButton(item));
    if (item.has_children) {
      const childContainer = document.createElement("ul");
      childContainer.className = "list";
      childContainer.style.display = "none";
      li.appendChild(createExpandButton(item, childContainer));
      li.appendChild(childContainer);
    }
    container.appendChild(li);
  });
}

async function browseOpcua() {
  const nodeId = browseNodeInput.value.trim();
  browseList.innerHTML = "";
  const rootItems = await fetchChildren(nodeId || "");
  renderNodes(rootItems, browseList);
  setResultKey("collector.config.loadedRootNodes", { count: rootItems.length }, "success");
}

function bindTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach((x) => x.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((x) => x.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${tab}`).classList.add("active");
      savePageState();
    });
  });
}

function showNameModal(defaultBaseName = "new_config") {
  return new Promise((resolve) => {
    nameModalHint.textContent = t("collector.config.nameModalFixedSuffix");
    nameModalInput.value = defaultBaseName;
    nameModalOverlay.style.display = "flex";
    nameModalInput.focus();
    nameModalInput.select();

    const cleanup = () => {
      nameModalOverlay.style.display = "none";
      nameModalCancel.removeEventListener("click", onCancel);
      nameModalConfirm.removeEventListener("click", onConfirm);
      nameModalOverlay.removeEventListener("click", onOverlayClick);
      nameModalInput.removeEventListener("keydown", onKeyDown);
    };

    const onCancel = () => {
      cleanup();
      resolve("");
    };

    const onConfirm = () => {
      const raw = nameModalInput.value.trim();
      if (!raw) {
        nameModalHint.textContent = t("collector.config.nameModalEmpty");
        return;
      }
      if (/[\\/:*?"<>|]/.test(raw)) {
        nameModalHint.textContent = t("collector.config.nameModalInvalidChars");
        return;
      }
      cleanup();
      resolve(`${raw}.json`);
    };

    const onOverlayClick = (e) => {
      if (e.target === nameModalOverlay) {
        onCancel();
      }
    };

    const onKeyDown = (e) => {
      if (e.key === "Enter") {
        onConfirm();
      } else if (e.key === "Escape") {
        onCancel();
      }
    };

    nameModalCancel.addEventListener("click", onCancel);
    nameModalConfirm.addEventListener("click", onConfirm);
    nameModalOverlay.addEventListener("click", onOverlayClick);
    nameModalInput.addEventListener("keydown", onKeyDown);
  });
}

function showConfirmModal({ title, message }) {
  return new Promise((resolve) => {
    confirmModalTitle.textContent = title || t("collector.config.confirmTitle");
    confirmModalMessage.textContent = message || "";
    confirmModalOverlay.style.display = "flex";

    const cleanup = () => {
      confirmModalOverlay.style.display = "none";
      confirmModalCancel.removeEventListener("click", onCancel);
      confirmModalConfirm.removeEventListener("click", onConfirm);
      confirmModalOverlay.removeEventListener("click", onOverlayClick);
    };

    const onCancel = () => {
      cleanup();
      resolve(false);
    };

    const onConfirm = () => {
      cleanup();
      resolve(true);
    };

    const onOverlayClick = (e) => {
      if (e.target === confirmModalOverlay) {
        onCancel();
      }
    };

    confirmModalCancel.addEventListener("click", onCancel);
    confirmModalConfirm.addEventListener("click", onConfirm);
    confirmModalOverlay.addEventListener("click", onOverlayClick);
  });
}

function refreshCollectorConfigDynamicI18n() {
  const active = document.activeElement;
  if (active && active.closest && active.closest(".tab-panel") && (active.tagName === "INPUT" || active.tagName === "SELECT")) {
    active.dispatchEvent(new Event("change"));
  }
  renderBrowserCentralSelect();
  renderOpcuaStatusText();
  if (configFilesEmpty && configFileSelect && configFileSelect.options[0] && configFileSelect.options[0].value === "") {
    configFileSelect.options[0].textContent = t("collector.config.noJsonFiles");
  }
  if (lastResultState && lastResultState.key) {
    setResultKey(lastResultState.key, lastResultState.params, lastResultState.kind);
  }
  if (browseList) {
    browseList.querySelectorAll('button[data-role="add-point"]').forEach((btn) => {
      btn.textContent =
        btn.dataset.added === "true"
          ? t("collector.config.btnAddedPoint")
          : t("collector.config.btnAddToPoints");
    });
    browseList.querySelectorAll('button[data-role="expand"]').forEach((btn) => {
      btn.textContent =
        btn.dataset.expanded === "true"
          ? t("collector.config.btnCollapse")
          : t("collector.config.btnExpand");
    });
  }
  if (multiSelectModal) {
    multiSelectModal.refreshLabels();
  }
  if (groupConfigModal) {
    groupConfigModal.refreshLabels();
  }
  rerender();
}

window.SdI18n?.onChange?.(() => {
  refreshCollectorConfigDynamicI18n();
});

document.getElementById("btn-refresh-files").addEventListener("click", () => {
  refreshFileList({ showFeedback: true }).catch((error) => setResult(error.message, "error"));
});
document.getElementById("btn-load-file").addEventListener("click", () => {
  loadConfigFile().catch((error) => setResult(error.message, "error"));
});
document.getElementById("btn-load-template").addEventListener("click", () => {
  loadTemplate().catch((error) => setResult(error.message, "error"));
});
document.getElementById("btn-validate").addEventListener("click", () => {
  validateTemplate().catch((error) => setResult(error.message, "error"));
});
document.getElementById("btn-save-file").addEventListener("click", () => {
  saveCurrentFile().catch((error) => setResult(error.message, "error"));
});
document.getElementById("btn-delete-file").addEventListener("click", () => {
  deleteCurrentFile().catch((error) => setResult(error.message, "error"));
});
document.getElementById("btn-connect").addEventListener("click", () => {
  connectOpcua().catch((error) => setResult(error.message, "error"));
});
document.getElementById("btn-disconnect").addEventListener("click", () => {
  disconnectOpcua().catch((error) => setResult(error.message, "error"));
});
document.getElementById("btn-browse").addEventListener("click", () => {
  browseOpcua().catch((error) => setResult(error.message, "error"));
});
if (centralEndpointSelect) {
  centralEndpointSelect.addEventListener("change", () => {
    syncBrowserCentralInputState();
    savePageState();
  });
}

bindTabs();
loadPageState();
renderBrowserCentralSelect();
rerender();
loadCentralOpcuaEndpoints().catch(() => {});
refreshFileList().catch((error) => setResult(error.message, "error"));
window.addEventListener("beforeunload", savePageState);
