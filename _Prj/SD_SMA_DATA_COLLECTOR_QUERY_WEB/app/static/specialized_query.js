(function () {
  let queryBusy = false;
  let queryStarted = 0;
  let currentPage = 1;
  let totalPages = 1;
  let totalRecords = null;
  let hasMore = false;
  let currentPageCursor = null;
  let nextPageCursor = null;
  let pageCursorStack = [];
  let currentBinding = null;
  let lastQueryContext = null;
  let selectedCursor = -1;
  let activePluginKey = "";
  let advancedOpcuaMode = false;
  let runtimeRevision = 0;
  let runtimePollTimer = null;
  let runtimePollGeneration = 0;
  let pluginStateKey = null;
  let currentQueryConditions = [];
  let timeRangePicker = null;

  function safeStorageGet(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (_) {
      return null;
    }
  }

  function safeStorageSet(key, value) {
    try {
      window.localStorage.setItem(key, value);
      return true;
    } catch (_) {
      return false;
    }
  }
  const quickPresets = {
    btnRange15Min: "last15m",
    btnRange1H: "last1h",
    btnRange8H: "last8h",
    btnRangeToday: "today",
    btnRangeYesterday: "yesterday",
    btnRange1W: "last1w",
  };
  const quickButtons = Object.keys(quickPresets);

  async function fetchJson(url, opts) {
    const resp = await fetch(url, opts);
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || JSON.stringify(data));
    return data;
  }

  function getPluginKeyFromPath() {
    const match = window.location.pathname.match(/\/plugins\/([^/]+)\.html$/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function enableButtonClickFeedback() {
    for (const btn of document.querySelectorAll("button")) {
      btn.addEventListener("click", () => {
        btn.classList.remove("is-clicked");
        void btn.offsetWidth;
        btn.classList.add("is-clicked");
        setTimeout(() => btn.classList.remove("is-clicked"), 220);
      });
    }
  }

  function setQuickActive(id) {
    for (const btnId of quickButtons) {
      const button = document.getElementById(btnId);
      button?.classList.remove("active");
      button?.setAttribute("aria-pressed", "false");
    }
    const activeButton = document.getElementById(id);
    activeButton?.classList.add("active");
    activeButton?.setAttribute("aria-pressed", "true");
  }

  function applyQuickRange(preset, buttonId) {
    timeRangePicker.applyPreset(preset);
    setQuickActive(buttonId);
    savePluginState();
  }

  function getActiveQuickButtonId() {
    return quickButtons.find((id) => document.getElementById(id)?.classList.contains("active")) || "";
  }

  const ISO_DATETIME_RE = /^\d{4}-\d{2}-\d{2}(?:[T\s]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/;
  let lastRenderedTable = null;

  function formatCellValue(value) {
    if (value == null) return "";
    const text = String(value);
    if (ISO_DATETIME_RE.test(text) && typeof SdI18n !== "undefined" && typeof SdI18n.formatDateTime === "function") {
      return SdI18n.formatDateTime(text);
    }
    return text;
  }

  function formatClock(value) {
    const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/);
    if (!match) return "";
    const iso = `${match[1]}-${match[2]}-${match[3]} ${match[4]}:${match[5]}:${match[6] || "00"}`;
    if (typeof SdI18n !== "undefined" && typeof SdI18n.formatDateTime === "function") {
      return SdI18n.formatDateTime(iso);
    }
    return iso;
  }

  function syncTimeDisplays() {
    for (const [inputId, displayId] of [["startDate", "startTimeDisplay"], ["endDate", "endTimeDisplay"]]) {
      const text = formatClock(document.getElementById(inputId).value);
      const display = document.getElementById(displayId);
      display.textContent = text || SdI18n.t('specialized.time.unset');
      display.classList.toggle("is-empty", !text);
    }
  }

  function updateConditionControls() {
    const locked = advancedOpcuaMode;
    document.getElementById("queryCondition").disabled = locked;
    document.getElementById("queryConditionValue").disabled = locked || !document.getElementById("queryCondition").value;
    timeRangePicker?.setDisabled(locked);
    for (const id of ["startTimeDisplay", "endTimeDisplay", ...quickButtons]) {
      document.getElementById(id).disabled = locked;
    }
  }

  async function loadConditionValues(preferredValue) {
    const name = document.getElementById("queryCondition").value || "";
    const condition = currentQueryConditions.find(item => item.name === name);
    const oldControl = document.getElementById("queryConditionValue");
    const contains = condition?.method === "contains";
    const valueSelect = document.createElement(contains ? "input" : "select");
    valueSelect.id = oldControl.id;
    valueSelect.className = oldControl.className;
    valueSelect.disabled = advancedOpcuaMode || !condition;
    oldControl.replaceWith(valueSelect);
    if (contains) {
      valueSelect.type = "text";
      valueSelect.placeholder = SdI18n.t('query.condition.keyword');
      valueSelect.setAttribute("aria-label", SdI18n.t('query.condition.keyword'));
      valueSelect.value = preferredValue || "";
      return;
    }
    valueSelect.innerHTML = '';
    const placeholderOpt = document.createElement("option");
    placeholderOpt.value = "";
    placeholderOpt.textContent = SdI18n.t('query.condition.valuePlaceholder');
    valueSelect.appendChild(placeholderOpt);
    valueSelect.disabled = advancedOpcuaMode || !name;
    if (!name || advancedOpcuaMode) return;
    const data = await fetchJson(
      `/api/meta/condition-values?view_name=${encodeURIComponent(currentBinding.view_name)}` +
        `&group=${encodeURIComponent(currentBinding.resolved_group)}` +
        `&name=${encodeURIComponent(name)}`,
    );
    for (const item of data.items || []) {
      const option = document.createElement("option");
      option.value = item;
      option.textContent = item;
      valueSelect.appendChild(option);
    }
    if (preferredValue && Array.from(valueSelect.options).some((option) => option.value === preferredValue)) {
      valueSelect.value = preferredValue;
    }
  }

  function resolveConditionLabel(item) {
    if (!item) return "";
    if (typeof SdI18n !== "undefined" && typeof SdI18n.resolveColumnLabel === "function") {
      return SdI18n.resolveColumnLabel(item, item.name || "");
    }
    return item.name || "";
  }

  async function loadQueryConditions(preferredName, preferredValue) {
    const select = document.getElementById("queryCondition");
    select.innerHTML = '';
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = SdI18n.t('query.condition.none');
    select.appendChild(noneOpt);
    currentQueryConditions = [];
    if (advancedOpcuaMode || !currentBinding?.view_name || !currentBinding?.resolved_group) {
      updateConditionControls();
      return;
    }
    try {
      const data = await fetchJson(
        `/api/meta/query-conditions?view_name=${encodeURIComponent(currentBinding.view_name)}` +
          `&group=${encodeURIComponent(currentBinding.resolved_group)}`,
      );
      currentQueryConditions = Array.isArray(data.conditions) ? data.conditions : [];
      for (const item of currentQueryConditions) {
        const option = document.createElement("option");
        option.value = item.name;
        option.textContent = resolveConditionLabel(item);
        select.appendChild(option);
      }
      if (preferredName && currentQueryConditions.some((item) => item.name === preferredName)) {
        select.value = preferredName;
      }
      await loadConditionValues(preferredValue);
    } catch (error) {
      document.getElementById("meta").textContent = error.message;
    }
    updateConditionControls();
  }

  function savePluginState() {
    if (!pluginStateKey) return;
    safeStorageSet(pluginStateKey, JSON.stringify({
      startDate: document.getElementById("startDate").value || "",
      endDate: document.getElementById("endDate").value || "",
      conditionName: document.getElementById("queryCondition").value || "",
      conditionValue: document.getElementById("queryConditionValue").value || "",
      table: document.getElementById("tableSelector").value || "",
      currentPage,
      totalPages,
      totalRecords,
      hasMore,
      currentPageCursor,
      nextPageCursor,
      pageCursorStack,
      lastQueryContext,
      quickActive: getActiveQuickButtonId(),
    }));
  }

  function loadPluginState() {
    if (!pluginStateKey) return null;
    try {
      return JSON.parse(safeStorageGet(pluginStateKey) || "null");
    } catch {
      return null;
    }
  }

  function updatePagerMeta(warnings) {
    const totalKnown = totalRecords !== null && Number.isFinite(totalRecords);
    if (!queryBusy && warnings?.length) {
      document.getElementById("meta").textContent = warnings.join(" | ");
    }
    document.getElementById("pageNumber").value = String(currentPage);
    document.getElementById("totalPageCount").textContent = totalKnown ? String(totalPages) : "—";
    document.getElementById("recordSummary").textContent = totalKnown
      ? SdI18n.t('specialized.records.total', { total: totalRecords })
      : SdI18n.t('specialized.records.counting');
    document.getElementById("btnPrevPage").disabled = queryBusy || currentPage <= 1;
    document.getElementById("btnNextPage").disabled = queryBusy || (advancedOpcuaMode
      ? currentPage >= totalPages
      : !hasMore);
  }

  function renderTable(columns, displayColumns, rows) {
    lastRenderedTable = { columns, displayColumns, rows };
    const table = document.getElementById("resultTable");
    table.innerHTML = "";
    const displayMap = {};
    for (const item of displayColumns || []) if (item?.name) displayMap[item.name] = item;
    const thead = document.createElement("thead");
    const headerRow = document.createElement("tr");
    for (const column of columns || []) {
      const th = document.createElement("th");
      const meta = displayMap[column] || { name: column, label_zh: column, label_en: column };
      th.textContent = typeof SdI18n !== "undefined" && typeof SdI18n.resolveColumnLabel === "function"
        ? SdI18n.resolveColumnLabel(meta, column)
        : (meta.label_zh || meta.label_en || column);
      headerRow.appendChild(th);
    }
    thead.appendChild(headerRow);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    for (let rowIndex = 0; rowIndex < (rows || []).length; rowIndex += 1) {
      const row = rows[rowIndex];
      const tr = document.createElement("tr");
      if (rowIndex === selectedCursor) tr.classList.add("row-selected");
      tr.addEventListener("click", () => {
        selectedCursor = rowIndex;
        renderTable(columns, displayColumns, rows);
        fetch(`/api/plugins/cursor/${encodeURIComponent(activePluginKey)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ cursor: rowIndex }),
        }).catch(() => {});
      });
      for (const column of columns || []) {
        const td = document.createElement("td");
        td.textContent = formatCellValue(row[column]);
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
  }

  function isAdvancedTableListWriteback(binding) {
    const config = binding?.table_list_writeback;
    if (!config?.enabled) return false;
    const mode = String(config.mode || "").trim().toLowerCase();
    if (mode === "advanced" || mode === "opcua") return true;
    const advanced = typeof config.advanced === "object" ? config.advanced : {};
    return Boolean(String(advanced.trigger_node || "").trim() && String(advanced.batch_no_node || "").trim());
  }

  function applyQueryResult(data, targetPage, requestedCursor, proposedStack) {
    renderTable(data.columns || [], data.display_columns || [], data.rows || []);
    selectedCursor = -1;
    if (data.total != null) totalRecords = Math.max(0, Number(data.total) || 0);
    hasMore = Boolean(data.has_more);
    currentPage = Math.max(1, Number(data.page || targetPage));
    const pageSize = Math.max(1, Number(data.page_size || currentBinding.page_size || 10));
    if (advancedOpcuaMode) {
      totalPages = Math.max(1, Math.ceil((totalRecords || 0) / pageSize));
    } else {
      currentPageCursor = requestedCursor;
      nextPageCursor = data.next_cursor || null;
      pageCursorStack = proposedStack;
      totalPages = totalRecords !== null
        ? Math.max(1, Math.ceil(totalRecords / pageSize))
        : currentPage + (hasMore ? 1 : 0);
    }
    updatePagerMeta(data.warnings || []);
    const count = (data.rows || []).length;
    const params = { count, seconds: ((performance.now() - queryStarted) / 1000).toFixed(1) };
    document.getElementById("meta").textContent = count
      ? SdI18n.t('specialized.query.complete', params)
      : SdI18n.t('specialized.query.empty', params);
    if (data.warnings?.length) document.getElementById("meta").textContent += ` · ${data.warnings.join(" | ")}`;
    savePluginState();
  }

  function buildQueryContext() {
    const context = {
      table: document.getElementById("tableSelector").value || undefined,
      startTime: null,
      endTime: null,
      conditionName: "",
      conditionValue: "",
    };
    if (advancedOpcuaMode) return context;
    context.startTime = document.getElementById("startDate").value;
    context.endTime = document.getElementById("endDate").value;
    if (Boolean(context.startTime) !== Boolean(context.endTime)) {
      throw new Error(SdI18n.t('query.js.timePartial'));
    }
    if (context.startTime && context.endTime && new Date(context.startTime).getTime() > new Date(context.endTime).getTime()) {
      throw new Error(SdI18n.t('query.js.timeOrder'));
    }
    context.conditionName = document.getElementById("queryCondition").value || "";
    context.conditionValue = document.getElementById("queryConditionValue").value || "";
    return context;
  }

  function buildPayload(context, page, pageCursor, includeTotal = false) {
    const payload = {
      page,
      page_size: currentBinding.page_size || 10,
      table: context.table,
      cursor: -1,
      pagination_mode: advancedOpcuaMode ? "offset" : "cursor",
      include_total: advancedOpcuaMode || Boolean(includeTotal),
    };
    if (context.startTime) payload.start_time = context.startTime;
    if (context.endTime) payload.end_time = context.endTime;
    if (context.conditionName && context.conditionValue) {
      payload.condition_name = context.conditionName;
      payload.condition_value = context.conditionValue;
    }
    if (pageCursor) payload.page_cursor = pageCursor;
    return payload;
  }

  async function executeQuery(action) {
    if (queryBusy) return;
    queryBusy = true;
    queryStarted = performance.now();
    const button = document.getElementById("btnGo");
    const status = document.getElementById("meta");
    button.disabled = true;
    button.textContent = SdI18n.t('specialized.query.busyButton');
    document.getElementById("resultTable").setAttribute("aria-busy", "true");
    status.textContent = SdI18n.t('specialized.query.running');
    updatePagerMeta();
    try {
      await action();
    } catch (error) {
      status.textContent = SdI18n.t('specialized.query.failed', { reason: error.message });
    } finally {
      queryBusy = false;
      button.disabled = false;
      button.textContent = SdI18n.t('specialized.query.button');
      document.getElementById("resultTable").setAttribute("aria-busy", "false");
      updatePagerMeta();
    }
  }

  async function runFreshQuery(page = 1) {
    return executeQuery(async () => {
      const context = buildQueryContext();
      const targetPage = advancedOpcuaMode ? Math.max(1, page) : 1;
      const data = await fetchJson(`/api/plugins/query/${encodeURIComponent(activePluginKey)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildPayload(context, targetPage, null, true)),
      });
      lastQueryContext = context;
      if (!advancedOpcuaMode) totalRecords = null;
      applyQueryResult(data, targetPage, null, []);
    });
  }

  async function runAdjacentPage(direction) {
    if (!lastQueryContext && !advancedOpcuaMode) return;
    if (direction < 0 && currentPage <= 1) return;
    if (direction > 0 && (advancedOpcuaMode ? currentPage >= totalPages : !hasMore || !nextPageCursor)) return;
    return executeQuery(async () => {
      if (advancedOpcuaMode) {
        const targetPage = Math.min(Math.max(currentPage + direction, 1), totalPages);
        const data = await fetchJson(`/api/plugins/snapshot-page/${encodeURIComponent(activePluginKey)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ page: targetPage }),
        });
        applyQueryResult(data, targetPage, null, []);
        return;
      }

      let requestedCursor = currentPageCursor;
      const proposedStack = [...pageCursorStack];
      let targetPage = currentPage;
      if (direction > 0) {
        proposedStack.push(currentPageCursor);
        requestedCursor = nextPageCursor;
        targetPage += 1;
      } else {
        requestedCursor = proposedStack.length ? proposedStack.pop() : null;
        targetPage -= 1;
      }
      const data = await fetchJson(`/api/plugins/query/${encodeURIComponent(activePluginKey)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...buildPayload(lastQueryContext, targetPage, requestedCursor), write_sql: false }),
      });
      applyQueryResult(data, targetPage, requestedCursor, proposedStack);
    });
  }

  function applyRuntimeState(state) {
    if (!state) return;
    renderTable(state.columns || [], state.display_columns || [], state.rows || []);
    selectedCursor = -1;
    totalRecords = Number(state.total_records || 0);
    totalPages = Math.max(1, Number(state.total_pages || 1));
    currentPage = Math.min(Math.max(Number(state.page || 1), 1), totalPages);
    const warnings = [...(state.warnings || [])];
    if (advancedOpcuaMode && state.has_snapshot === false) {
      warnings.push(SdI18n.t('specialized.snapshot.missing'));
    }
    updatePagerMeta(warnings);
    savePluginState();
  }

  function stopRuntimeStatePolling() {
    runtimePollGeneration += 1;
    if (runtimePollTimer) clearTimeout(runtimePollTimer);
    runtimePollTimer = null;
  }

  function scheduleRuntimeStatePoll(pluginKey, generation, delayMs = 1000) {
    if (generation !== runtimePollGeneration || document.hidden) return;
    runtimePollTimer = setTimeout(() => {
      pollRuntimeState(pluginKey, generation).catch(() => {});
    }, delayMs);
  }

  async function pollRuntimeState(pluginKey, generation) {
    if (generation !== runtimePollGeneration || document.hidden) return;
    try {
      const state = await fetchJson(
        `/api/plugins/runtime-state/${encodeURIComponent(pluginKey)}?since_revision=${runtimeRevision}`,
      );
      if (generation !== runtimePollGeneration) return;
      if (state.changed !== false) {
        runtimeRevision = Number(state.revision || 0);
        applyRuntimeState(state);
      }
    } finally {
      scheduleRuntimeStatePoll(pluginKey, generation);
    }
  }

  function startRuntimeStatePolling(pluginKey) {
    stopRuntimeStatePolling();
    const generation = runtimePollGeneration;
    scheduleRuntimeStatePoll(pluginKey, generation);
  }

  function populateTables(savedTable) {
    const selector = document.getElementById("tableSelector");
    selector.innerHTML = "";
    const schema = currentBinding.schema_report || {};
    const tables = Array.isArray(schema.tables) ? schema.tables : [];
    const defaultTable = currentBinding.resolved_table || "";
    for (const table of tables) {
      const option = document.createElement("option");
      option.value = table;
      option.textContent = schema.table_kinds?.[table] === "fixed" ? SdI18n.t('query.js.fixedTable', { table }) : table;
      selector.appendChild(option);
    }
    if (!tables.length && defaultTable) {
      const option = document.createElement("option");
      option.value = defaultTable;
      option.textContent = defaultTable;
      selector.appendChild(option);
    }
    const preferred = savedTable && Array.from(selector.options).some((item) => item.value === savedTable)
      ? savedTable
      : defaultTable;
    if (preferred) selector.value = preferred;
  }

  function refreshDynamicI18n() {
    syncTimeDisplays();
    timeRangePicker?.refresh();
    updatePagerMeta();
    const condSel = document.getElementById("queryCondition");
    if (condSel && condSel.options) {
      const condByName = new Map(currentQueryConditions.map((item) => [item.name, item]));
      for (let i = 0; i < condSel.options.length; i += 1) {
        const opt = condSel.options[i];
        if (opt.value === "") {
          opt.textContent = SdI18n.t('query.condition.none');
        } else {
          const item = condByName.get(opt.value);
          if (item) opt.textContent = resolveConditionLabel(item);
        }
      }
    }
    const valEl = document.getElementById("queryConditionValue");
    if (valEl) {
      if (valEl.tagName === "INPUT") {
        valEl.placeholder = SdI18n.t('query.condition.keyword');
        valEl.setAttribute("aria-label", SdI18n.t('query.condition.keyword'));
      } else if (valEl.options && valEl.options[0] && valEl.options[0].value === "") {
        valEl.options[0].textContent = SdI18n.t('query.condition.valuePlaceholder');
      }
    }
    if (currentBinding) {
      const currentTable = document.getElementById("tableSelector").value;
      populateTables(currentTable);
    }
    if (lastRenderedTable) {
      renderTable(lastRenderedTable.columns, lastRenderedTable.displayColumns, lastRenderedTable.rows);
    }
  }

  async function run() {
    activePluginKey = getPluginKeyFromPath();
    if (!activePluginKey) throw new Error(SdI18n.t('specialized.error.invalidPath'));
    pluginStateKey = `sd_sma_plugin_state_${activePluginKey}`;
    timeRangePicker = window.TouchTimeRange.attach({
      idPrefix: "plugin-time",
      startInputId: "startDate",
      endInputId: "endDate",
      triggerId: "btnPreciseTime",
      summaryId: "pluginTimeSummary",
    });
    if (typeof SdI18n !== "undefined" && typeof SdI18n.onChange === "function") {
      SdI18n.onChange(refreshDynamicI18n);
    }
    currentBinding = await fetchJson(`/api/plugins/resolve/${encodeURIComponent(activePluginKey)}`);
    advancedOpcuaMode = isAdvancedTableListWriteback(currentBinding);
    const saved = loadPluginState();
    populateTables(saved?.table);
    if (saved?.startDate) document.getElementById("startDate").value = saved.startDate;
    if (saved?.endDate) document.getElementById("endDate").value = saved.endDate;
    timeRangePicker.refresh();
    if (!saved) {
      if (!advancedOpcuaMode) applyQuickRange("last1h", "btnRange1H");
      else setQuickActive("");
    } else {
      setQuickActive(saved.quickActive || "");
    }
    syncTimeDisplays();
    await loadQueryConditions(saved?.conditionName, saved?.conditionValue);
    updateConditionControls();

    document.getElementById("btnGo").addEventListener("click", () => {
      runFreshQuery(1).catch((error) => (document.getElementById("meta").textContent = error.message));
    });
    document.getElementById("tableSelector").addEventListener("change", () => {
      savePluginState();
      if (!advancedOpcuaMode) {
        runFreshQuery(1).catch((error) => (document.getElementById("meta").textContent = error.message));
      }
    });
    document.getElementById("btnPrevPage").addEventListener("click", () => {
      runAdjacentPage(-1).catch((error) => (document.getElementById("meta").textContent = error.message));
    });
    document.getElementById("btnNextPage").addEventListener("click", () => {
      runAdjacentPage(1).catch((error) => (document.getElementById("meta").textContent = error.message));
    });
    document.getElementById("queryCondition").addEventListener("change", () => {
      loadConditionValues()
        .then(() => {
          updateConditionControls();
          savePluginState();
        })
        .catch((error) => {
          document.getElementById("meta").textContent = error.message;
        });
    });
    document.addEventListener("change", event => { if (event.target.id === "queryConditionValue") savePluginState(); });
    for (const [id, preset] of Object.entries(quickPresets)) {
      document.getElementById(id).addEventListener("click", () => applyQuickRange(preset, id));
    }
    for (const id of ["startTimeDisplay", "endTimeDisplay"]) {
      document.getElementById(id).addEventListener("click", () => {
        if (document.getElementById(id).disabled) return;
        document.getElementById("btnPreciseTime").click();
      });
    }
    for (const id of ["startDate", "endDate"]) {
      document.getElementById(id).addEventListener("input", () => {
        setQuickActive("");
        syncTimeDisplays();
        savePluginState();
      });
    }

    enableButtonClickFeedback();
    if (advancedOpcuaMode) {
      const state = await fetchJson(`/api/plugins/runtime-state/${encodeURIComponent(activePluginKey)}`);
      runtimeRevision = Number(state.revision || 0);
      applyRuntimeState(state);
      startRuntimeStatePolling(activePluginKey);
    } else {
      await runFreshQuery(1);
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (!advancedOpcuaMode || !activePluginKey) return;
    if (document.hidden) {
      stopRuntimeStatePolling();
    } else {
      startRuntimeStatePolling(activePluginKey);
      const generation = runtimePollGeneration;
      if (runtimePollTimer) clearTimeout(runtimePollTimer);
      runtimePollTimer = null;
      pollRuntimeState(activePluginKey, generation).catch(() => {});
    }
  });
  window.addEventListener("pagehide", stopRuntimeStatePolling);
  window.addEventListener("beforeunload", stopRuntimeStatePolling);

  run().catch((error) => {
    document.getElementById("meta").textContent = error.message;
  });
})();
