/* Launcher Language Settings & OPC UA Address Space Browser */
(function () {
  'use strict';

  const langState = {
    config: null,
    state: null,
    presets: [],
    endpoints: {},
    defaultEndpoint: '',
    selectedBrowseNode: null,
  };

  function getSelectedMode() {
    const radio = document.querySelector('input[name="languageMode"]:checked');
    return radio ? radio.value : 'manual';
  }

  function updateModeVisibility() {
    const mode = getSelectedMode();
    $('languageManualSection').classList.toggle('hidden', mode !== 'manual');
    $('languageOpcuaSection').classList.toggle('hidden', mode !== 'opcua');
  }

  function formatPresetDisplayName(preset) {
    if (!preset) return '';
    return preset.local_name === preset.en_name
      ? preset.local_name
      : `${preset.local_name} (${preset.en_name})`;
  }

  function renderLanguageStatusBar() {
    const bar = $('languageStatusBar');
    if (!bar) return;
    bar.replaceChildren();
    const st = langState.state;
    if (!st) return;

    const preset = langState.presets.find((item) => item.lang === st.lang);
    const langLabel = preset ? `${st.lang} · ${formatPresetDisplayName(preset)}` : st.lang;
    const isFallback = st.source === 'fallback';
    const badge = document.createElement('span');
    badge.className = `lang-status-badge${isFallback ? ' fallback' : ''}`;
    if (st.mode === 'opcua') {
      badge.textContent = isFallback
        ? SdI18n.t('launcher.language.sourceFallback')
        : SdI18n.t('launcher.language.sourceOpcua');
    } else {
      badge.textContent = SdI18n.t('launcher.language.sourceManual');
    }

    const meta = document.createElement('span');
    meta.className = 'lang-status-meta';
    const updatedText = st.updated_at ? SdI18n.formatDateTime(st.updated_at) : '—';
    const parts = [
      SdI18n.t('launcher.language.activeLang', { value: langLabel }),
      SdI18n.t('launcher.language.activeFormat', { value: st.date_format || 'YYYY/MM/DD' }),
      SdI18n.t('launcher.language.updatedAt', { value: updatedText }),
    ];
    if (st.ui_lang && st.ui_lang !== st.lang) {
      parts.push(SdI18n.t('launcher.language.uiFallbackNote', { uiLang: st.ui_lang }));
    }
    if (st.mode === 'opcua' && st.opcua_raw_value !== null && st.opcua_raw_value !== undefined) {
      parts.push(SdI18n.t('launcher.language.rawValue', { value: String(st.opcua_raw_value) }));
    }
    meta.textContent = parts.join(' · ');
    bar.append(badge, meta);

    if (st.last_error) {
      const err = document.createElement('span');
      err.className = 'error';
      err.textContent = st.last_error;
      bar.append(err);
    }
  }

  function renderBoundHint() {
    const hint = $('languageBoundHint');
    if (!hint) return;
    const nodeId = ($('languageNodeId').value || '').trim();
    if (!nodeId) {
      hint.textContent = SdI18n.t('launcher.language.unboundHint');
      return;
    }
    const shortName = nodeId.split(/[:.]/).pop() || nodeId;
    hint.textContent = SdI18n.t('launcher.language.boundHint', { name: shortName, nodeId });
  }

  function renderPresetTable() {
    const tbody = $('languagePresetTableBody');
    if (!tbody) return;
    tbody.replaceChildren();
    const activeCode = langState.state ? langState.state.code_int : 0;
    const sampleDate = new Date(2026, 10, 30, 14, 25, 23);

    for (const preset of langState.presets) {
      const tr = document.createElement('tr');
      if (preset.code_int === activeCode) {
        tr.className = 'active-preset';
      }
      const tdCode = document.createElement('td');
      tdCode.textContent = String(preset.code_int);

      const tdLang = document.createElement('td');
      tdLang.textContent = preset.lang;

      const tdName = document.createElement('td');
      tdName.textContent = formatPresetDisplayName(preset);

      const tdFmt = document.createElement('td');
      const example = SdI18n.formatDateTime(sampleDate, { dateFormat: preset.date_format });
      tdFmt.textContent = `${preset.date_format} (${example})`;

      const tdStatus = document.createElement('td');
      const tag = document.createElement('span');
      if (preset.locked) {
        tag.className = 'lang-tag locked';
        tag.textContent = SdI18n.t('launcher.language.statusLocked');
      } else if (preset.installed) {
        tag.className = 'lang-tag enabled';
        tag.textContent = SdI18n.t('launcher.language.statusEnabled');
      } else {
        tag.className = 'lang-tag reserved';
        tag.textContent = SdI18n.t('launcher.language.statusReserved');
      }
      tdStatus.append(tag);

      tr.append(tdCode, tdLang, tdName, tdFmt, tdStatus);
      tbody.append(tr);
    }
  }

  function renderFormOptions(preserveSelection) {
    const manualSelect = $('languageManualSelect');
    const prevManual = preserveSelection ? manualSelect.value : langState.config?.manual_lang || 'zh-CN';
    manualSelect.replaceChildren();
    for (const preset of langState.presets.filter((item) => item.installed)) {
      manualSelect.append(new Option(`${formatPresetDisplayName(preset)} (${preset.lang})`, preset.lang));
    }
    manualSelect.value = prevManual || 'zh-CN';

    const epSelect = $('languageOpcuaEndpoint');
    const prevEp = preserveSelection ? epSelect.value : langState.config?.opcua?.endpoint_ref || '';
    epSelect.replaceChildren();
    const defaultName = langState.defaultEndpoint;
    epSelect.append(
      new Option(
        defaultName
          ? SdI18n.t('launcher.language.defaultEndpointOption', { name: defaultName })
          : SdI18n.t('launcher.language.noEndpointOption'),
        ''
      )
    );
    for (const ep of Object.values(langState.endpoints || {})) {
      const label = ep.name === defaultName
        ? `${ep.name} (${ep.endpoint_url}) [${SdI18n.t('launcher.opcua.defaultBadge')}]`
        : `${ep.name} (${ep.endpoint_url})`;
      epSelect.append(new Option(label, ep.name));
    }
    epSelect.value = prevEp;
  }

  async function loadLanguageSettings(preserveForm) {
    try {
      const data = await api('/api/launcher/language');
      langState.config = data.config;
      langState.state = data.state;
      langState.presets = data.presets || [];
      langState.endpoints = data.endpoints || {};
      langState.defaultEndpoint = data.default_endpoint || '';

      renderFormOptions(Boolean(preserveForm));
      if (!preserveForm) {
        const mode = data.config?.mode || 'manual';
        const radio = document.querySelector(`input[name="languageMode"][value="${mode}"]`);
        if (radio) radio.checked = true;
        $('languageNodeId').value = data.config?.opcua?.node_id || '';
        $('languagePollInterval').value = data.config?.opcua?.poll_interval_s ?? 2;
        $('languageProbeResult').classList.add('hidden');
        updateModeVisibility();
      }
      renderBoundHint();
      renderLanguageStatusBar();
      renderPresetTable();
    } catch (error) {
      if (error.status === 401) state.unlocked = false;
      toast(error.message);
    }
  }

  async function saveLanguageSettings(event) {
    event.preventDefault();
    if (!(await ensureAdmin())) return;
    const payload = {
      mode: getSelectedMode(),
      manual_lang: $('languageManualSelect').value || 'zh-CN',
      opcua: {
        endpoint_ref: $('languageOpcuaEndpoint').value || '',
        node_id: ($('languageNodeId').value || '').trim(),
        poll_interval_s: Number($('languagePollInterval').value || 2),
      },
    };
    try {
      const result = await api('/api/launcher/language', {
        method: 'PUT',
        body: JSON.stringify(payload),
      });
      langState.config = result.config;
      langState.state = result.state;
      await SdI18n.applyServerState(result.state);
      renderLanguageStatusBar();
      renderPresetTable();
      toast(SdI18n.t('launcher.language.saved'));
    } catch (error) {
      toast(error.message);
    }
  }

  async function probeLanguageNode() {
    if (!(await ensureAdmin())) return;
    const box = $('languageProbeResult');
    box.classList.remove('hidden', 'error');
    box.textContent = SdI18n.t('launcher.language.probing');
    try {
      const res = await api('/api/launcher/language/probe', {
        method: 'POST',
        body: JSON.stringify({
          endpoint_ref: $('languageOpcuaEndpoint').value || '',
          node_id: ($('languageNodeId').value || '').trim(),
        }),
      });
      if (res.fallback) {
        box.classList.add('error');
        box.textContent = SdI18n.t('launcher.language.probeFallback', {
          raw: String(res.raw_value),
          type: res.raw_type || '-',
          lang: res.resolved_lang,
          format: res.date_format,
        });
      } else {
        box.textContent = SdI18n.t('launcher.language.probeOk', {
          raw: String(res.raw_value),
          type: res.raw_type || '-',
          code: res.resolved_code_int,
          lang: res.resolved_lang,
          format: res.date_format,
        });
      }
    } catch (error) {
      box.classList.add('error');
      box.textContent = error.message;
    }
  }

  function createBrowseNodeElement(item) {
    const wrapper = document.createElement('div');
    const row = document.createElement('div');
    row.className = 'opcua-tree-item';

    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'secondary opcua-tree-toggle';
    toggle.textContent = item.has_children ? '+' : '·';
    toggle.disabled = !item.has_children;

    const label = document.createElement('span');
    label.textContent = item.display_name || item.node_id;

    const cls = document.createElement('span');
    cls.className = 'opcua-tree-class';
    cls.textContent = item.node_class || 'Node';

    row.append(toggle, label, cls);
    wrapper.append(row);

    const childrenBox = document.createElement('div');
    childrenBox.className = 'opcua-tree-children hidden';
    wrapper.append(childrenBox);

    let loaded = false;
    toggle.onclick = async (ev) => {
      ev.stopPropagation();
      if (!item.has_children) return;
      if (!childrenBox.classList.contains('hidden')) {
        childrenBox.classList.add('hidden');
        toggle.textContent = '+';
        return;
      }
      childrenBox.classList.remove('hidden');
      toggle.textContent = '-';
      if (loaded) return;
      childrenBox.textContent = SdI18n.t('launcher.language.browseLoading');
      try {
        const res = await api('/api/launcher/opcua/browse', {
          method: 'POST',
          body: JSON.stringify({
            endpoint_ref: $('languageOpcuaEndpoint').value || '',
            node_id: item.node_id,
          }),
        });
        loaded = true;
        childrenBox.replaceChildren();
        if (!res.children || !res.children.length) {
          childrenBox.textContent = SdI18n.t('launcher.language.browseEmpty');
          return;
        }
        for (const child of res.children) {
          childrenBox.append(createBrowseNodeElement(child));
        }
      } catch (error) {
        childrenBox.textContent = error.message;
      }
    };

    row.onclick = () => {
      document.querySelectorAll('#opcuaBrowseTree .opcua-tree-item.selected').forEach((n) => {
        n.classList.remove('selected');
      });
      row.classList.add('selected');
      langState.selectedBrowseNode = item;
      $('opcuaBrowseSelected').textContent = SdI18n.t('launcher.language.browseChosen', {
        name: item.display_name,
        nodeId: item.node_id,
        nodeClass: item.node_class,
      });
      $('opcuaBrowseConfirm').disabled = false;
    };

    return wrapper;
  }

  async function loadBrowseRoot(nodeId) {
    const tree = $('opcuaBrowseTree');
    const err = $('opcuaBrowseError');
    err.textContent = '';
    langState.selectedBrowseNode = null;
    $('opcuaBrowseSelected').textContent = '';
    $('opcuaBrowseConfirm').disabled = true;
    tree.textContent = SdI18n.t('launcher.language.browseLoading');
    try {
      const res = await api('/api/launcher/opcua/browse', {
        method: 'POST',
        body: JSON.stringify({
          endpoint_ref: $('languageOpcuaEndpoint').value || '',
          node_id: (nodeId || '').trim(),
        }),
      });
      tree.replaceChildren();
      if (!res.children || !res.children.length) {
        tree.textContent = SdI18n.t('launcher.language.browseEmpty');
        return;
      }
      for (const item of res.children) {
        tree.append(createBrowseNodeElement(item));
      }
    } catch (error) {
      tree.replaceChildren();
      err.textContent = error.message;
    }
  }

  async function openOpcuaBrowseDialog() {
    if (!(await ensureAdmin())) return;
    $('opcuaBrowseStartNode').value = '';
    $('opcuaBrowseDialog').showModal();
    await loadBrowseRoot('');
  }

  document.querySelectorAll('input[name="languageMode"]').forEach((radio) => {
    radio.addEventListener('change', updateModeVisibility);
  });
  $('languageForm').addEventListener('submit', saveLanguageSettings);
  $('languageNodeId').addEventListener('input', renderBoundHint);
  $('btnProbeLanguageNode').onclick = probeLanguageNode;
  $('btnClearLanguageNode').onclick = () => {
    $('languageNodeId').value = '';
    $('languageProbeResult').classList.add('hidden');
    renderBoundHint();
  };
  $('btnBrowseLanguageNode').onclick = openOpcuaBrowseDialog;
  $('btnOpcuaBrowseLoad').onclick = () => loadBrowseRoot($('opcuaBrowseStartNode').value);
  $('btnOpcuaBrowseRoot').onclick = () => {
    $('opcuaBrowseStartNode').value = '';
    loadBrowseRoot('');
  };
  $('opcuaBrowseCancel').onclick = () => $('opcuaBrowseDialog').close();
  $('opcuaBrowseConfirm').onclick = () => {
    if (langState.selectedBrowseNode) {
      $('languageNodeId').value = langState.selectedBrowseNode.node_id;
      renderBoundHint();
    }
    $('opcuaBrowseDialog').close();
  };
  $('refreshLanguageState').onclick = () => loadLanguageSettings(true);

  SdI18n.onChange(() => {
    if (langState.presets.length) {
      renderFormOptions(true);
      renderBoundHint();
      renderLanguageStatusBar();
      renderPresetTable();
    }
  });

  window.loadLanguageSettings = () => loadLanguageSettings(false);
})();
