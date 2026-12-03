/* ============================================================
 * SD SMA 多语言与日期时间格式前端引擎 (i18n.js)
 *
 * 用法(页面按顺序引入):
 *   <script src="/common/zh.js?v=..."></script>
 *   <script src="/common/i18n.js?v=..."></script>
 *   <script src="/static/xxx.js?v=..."></script>
 *
 * HTML 静态文案:
 *   <span data-i18n="nav.query">查询页</span>         -> textContent
 *   <title data-i18n="page.title">标题</title>        -> document.title / textContent
 *   <input data-i18n-placeholder="a.b" />             -> placeholder
 *   <div data-i18n-aria="a.b"></div>                  -> aria-label
 *   <button data-i18n-title="a.b"></button>           -> title
 *   <span data-i18n-html="a.b"></span>                -> innerHTML (仅限受控非用户输入)
 *
 * 多语言扩展:
 *   新增语言只需在 /common/ 放置 <lang>.js(挂载 window.SD_SMA_I18N_<LANG>)
 *   并在 INSTALLED_LANGS 注册,业务 HTML/JS 零改动。
 * ============================================================ */
(function (global) {
  'use strict';

  var INSTALLED_LANGS = ['zh-CN', 'en'];
  var DEFAULT_LANG = 'zh-CN';
  var DICT_WINDOW_KEY = 'SD_SMA_I18N_';
  var STORAGE_KEY = 'sd_sma_lang';
  var DATE_FORMAT_STORAGE_KEY = 'sd_sma_date_format';
  var STATE_ENDPOINT = '/api/i18n/state';

  var LANGUAGE_PRESETS = [
    { lang: 'zh-CN', local_name: '简体中文', en_name: 'Simplified Chinese' },
    { lang: 'en', local_name: 'English', en_name: 'English' },
    { lang: 'ja', local_name: '日本語', en_name: 'Japanese' },
    { lang: 'ko', local_name: '한국어', en_name: 'Korean' },
    { lang: 'de', local_name: 'Deutsch', en_name: 'German' },
    { lang: 'fr', local_name: 'Français', en_name: 'French' },
    { lang: 'es', local_name: 'Español', en_name: 'Spanish' },
    { lang: 'pt', local_name: 'Português', en_name: 'Portuguese' },
    { lang: 'ru', local_name: 'Русский', en_name: 'Russian' },
    { lang: 'it', local_name: 'Italiano', en_name: 'Italian' },
  ];

  var DATE_FORMATS_BY_LANG = {
    'zh-CN': 'YYYY/MM/DD',
    en: 'MM/DD/YYYY',
    ja: 'YYYY/MM/DD',
    ko: 'YYYY/MM/DD',
    de: 'DD/MM/YYYY',
    fr: 'DD/MM/YYYY',
    es: 'DD/MM/YYYY',
    pt: 'DD/MM/YYYY',
    ru: 'DD/MM/YYYY',
    it: 'DD/MM/YYYY',
  };

  var currentLang = DEFAULT_LANG;
  var currentUiLang = DEFAULT_LANG;
  var currentDateFormat = DATE_FORMATS_BY_LANG[DEFAULT_LANG];
  var currentRevision = -1;
  var serverState = null;
  var dicts = {};
  var pendingLoads = {};
  var listeners = [];
  var pollTimer = null;
  var pollIntervalMs = 2000;
  var syncing = false;
  var scriptBaseUrl = '/common/';
  var scriptVersionQuery = '';

  function detectScriptMeta() {
    var doc = global.document;
    if (!doc) return;
    var el = doc.currentScript;
    if (!el && doc.getElementsByTagName) {
      var scripts = doc.getElementsByTagName('script');
      for (var i = scripts.length - 1; i >= 0; i--) {
        var src = scripts[i].getAttribute('src') || '';
        if (src.indexOf('i18n.js') >= 0) {
          el = scripts[i];
          break;
        }
      }
    }
    if (!el) return;
    var rawSrc = el.getAttribute('src') || '';
    var qIdx = rawSrc.indexOf('?');
    if (qIdx >= 0) {
      scriptVersionQuery = rawSrc.slice(qIdx);
      rawSrc = rawSrc.slice(0, qIdx);
    }
    var slashIdx = rawSrc.lastIndexOf('/');
    if (slashIdx >= 0) {
      scriptBaseUrl = rawSrc.slice(0, slashIdx + 1);
    }
  }

  function normalizeLang(lang) {
    if (!lang) return DEFAULT_LANG;
    var cleaned = String(lang).trim().replace(/_/g, '-');
    var lower = cleaned.toLowerCase();
    if (lower === 'zh' || lower === 'zh-cn' || lower === 'zh-hans' || lower === 'zh-chs') {
      return 'zh-CN';
    }
    if (lower === 'en' || lower === 'en-us' || lower === 'en-gb') {
      return 'en';
    }
    if (Object.prototype.hasOwnProperty.call(DATE_FORMATS_BY_LANG, lower)) {
      return lower;
    }
    return cleaned;
  }

  function resolveUiLang(lang) {
    var norm = normalizeLang(lang);
    if (INSTALLED_LANGS.indexOf(norm) >= 0) return norm;
    if (INSTALLED_LANGS.indexOf('en') >= 0) return 'en';
    return DEFAULT_LANG;
  }

  function dictKeyFor(lang) {
    var norm = normalizeLang(lang);
    if (norm === 'zh-CN') return 'ZH';
    return norm.toUpperCase().replace(/-/g, '_');
  }

  function fileNameFor(lang) {
    var norm = normalizeLang(lang);
    if (norm === 'zh-CN') return 'zh.js';
    return norm + '.js';
  }

  function getLoadedDict(lang) {
    var norm = normalizeLang(lang);
    if (dicts[norm] && Object.keys(dicts[norm]).length > 0) {
      return dicts[norm];
    }
    var fromWindow = global[DICT_WINDOW_KEY + dictKeyFor(norm)];
    if (fromWindow && typeof fromWindow === 'object') {
      dicts[norm] = fromWindow;
      return dicts[norm];
    }
    return dicts[norm] || null;
  }

  function loadDict(lang) {
    return getLoadedDict(lang) || {};
  }

  function ensureDictLoaded(lang) {
    var uiLang = resolveUiLang(lang);
    var existing = getLoadedDict(uiLang);
    if (existing) {
      return Promise.resolve(existing);
    }
    if (pendingLoads[uiLang]) {
      return pendingLoads[uiLang];
    }
    var doc = global.document;
    if (!doc || !doc.createElement) {
      return Promise.resolve({});
    }
    pendingLoads[uiLang] = new Promise(function (resolve) {
      var script = doc.createElement('script');
      script.src = scriptBaseUrl + fileNameFor(uiLang) + scriptVersionQuery;
      script.async = true;
      script.onload = function () {
        delete pendingLoads[uiLang];
        resolve(getLoadedDict(uiLang) || {});
      };
      script.onerror = function () {
        delete pendingLoads[uiLang];
        resolve({});
      };
      (doc.head || doc.documentElement).appendChild(script);
    });
    return pendingLoads[uiLang];
  }

  function lookupRaw(key) {
    var activeDict = loadDict(currentUiLang);
    if (Object.prototype.hasOwnProperty.call(activeDict, key)) {
      return activeDict[key];
    }
    var fallbackDict = loadDict(DEFAULT_LANG);
    if (Object.prototype.hasOwnProperty.call(fallbackDict, key)) {
      return fallbackDict[key];
    }
    return null;
  }

  /** 取文案;当前语言缺 key 自动回落 zh-CN,仍缺失则返回 key 本身 */
  function t(key, params) {
    var found = lookupRaw(key);
    var text = found === null ? key : found;
    if (params) {
      for (var name in params) {
        if (Object.prototype.hasOwnProperty.call(params, name)) {
          text = text.split('{' + name + '}').join(String(params[name]));
        }
      }
    }
    return text;
  }

  /** 扫描并替换 DOM 文案;root 传节点可只处理子树 */
  function apply(root) {
    var doc = global.document;
    if (!doc) return;
    var scope = root || doc;
    if (!root && doc.documentElement) {
      doc.documentElement.lang = currentLang;
    }

    var nodes = scope.querySelectorAll('[data-i18n]');
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var key = el.getAttribute('data-i18n');
      var val = lookupRaw(key);
      if (val !== null) {
        el.textContent = val;
        if (el.tagName === 'TITLE') {
          doc.title = val;
        }
      }
    }

    var htmlNodes = scope.querySelectorAll('[data-i18n-html]');
    for (var h = 0; h < htmlNodes.length; h++) {
      var hEl = htmlNodes[h];
      var hVal = lookupRaw(hEl.getAttribute('data-i18n-html'));
      if (hVal !== null) {
        hEl.innerHTML = hVal;
      }
    }

    var withAttr = scope.querySelectorAll('[data-i18n-placeholder], [data-i18n-aria], [data-i18n-title]');
    for (var j = 0; j < withAttr.length; j++) {
      var node = withAttr[j];
      var ph = node.getAttribute('data-i18n-placeholder');
      var aria = node.getAttribute('data-i18n-aria');
      var titleKey = node.getAttribute('data-i18n-title');
      if (ph) {
        var phVal = lookupRaw(ph);
        if (phVal !== null) node.setAttribute('placeholder', phVal);
      }
      if (aria) {
        var ariaVal = lookupRaw(aria);
        if (ariaVal !== null) node.setAttribute('aria-label', ariaVal);
      }
      if (titleKey) {
        var titleVal = lookupRaw(titleKey);
        if (titleVal !== null) node.setAttribute('title', titleVal);
      }
    }
  }

  function notifyListeners() {
    var snapshot = getState();
    for (var i = 0; i < listeners.length; i++) {
      try {
        listeners[i](snapshot);
      } catch (err) {
        if (global.console && global.console.error) {
          global.console.error('SdI18n listener error:', err);
        }
      }
    }
  }

  function persistLocal(lang, dateFormat) {
    try {
      global.localStorage.setItem(STORAGE_KEY, lang);
      global.localStorage.setItem(DATE_FORMAT_STORAGE_KEY, dateFormat);
    } catch (e) { /* ignore storage errors */ }
  }

  function detectInitialLang() {
    try {
      var saved = global.localStorage.getItem(STORAGE_KEY);
      if (saved) {
        var norm = normalizeLang(saved);
        if (Object.prototype.hasOwnProperty.call(DATE_FORMATS_BY_LANG, norm)) {
          return norm;
        }
      }
    } catch (e) { /* ignore */ }
    return DEFAULT_LANG;
  }

  function applyServerState(state) {
    if (!state || typeof state !== 'object') return Promise.resolve(false);
    var nextLang = normalizeLang(state.lang || DEFAULT_LANG);
    var nextUiLang = resolveUiLang(state.ui_lang || nextLang);
    var nextDateFormat = state.date_format || DATE_FORMATS_BY_LANG[nextLang] || 'YYYY/MM/DD';
    var nextRevision = typeof state.revision === 'number' ? state.revision : currentRevision;

    var changed =
      nextLang !== currentLang ||
      nextUiLang !== currentUiLang ||
      nextDateFormat !== currentDateFormat ||
      (currentRevision < 0 && nextRevision >= 0);

    serverState = state;
    currentRevision = nextRevision;

    if (!changed && getLoadedDict(nextUiLang)) {
      return Promise.resolve(false);
    }

    return ensureDictLoaded(nextUiLang).then(function () {
      currentLang = nextLang;
      currentUiLang = nextUiLang;
      currentDateFormat = nextDateFormat;
      persistLocal(currentLang, currentDateFormat);
      apply();
      notifyListeners();
      return true;
    });
  }

  function syncFromServer() {
    if (syncing || typeof global.fetch !== 'function') {
      return Promise.resolve(false);
    }
    syncing = true;
    return global.fetch(STATE_ENDPOINT, { cache: 'no-store' })
      .then(function (resp) {
        if (!resp.ok) return null;
        return resp.json();
      })
      .then(function (data) {
        if (!data) return false;
        if (
          typeof data.revision === 'number' &&
          data.revision === currentRevision &&
          normalizeLang(data.lang) === currentLang &&
          (data.date_format || '') === currentDateFormat
        ) {
          serverState = data;
          return false;
        }
        return applyServerState(data);
      })
      .catch(function () {
        return false;
      })
      .then(function (changed) {
        syncing = false;
        return changed;
      });
  }

  function startPolling(intervalMs) {
    if (typeof intervalMs === 'number' && intervalMs >= 500) {
      pollIntervalMs = intervalMs;
    }
    if (pollTimer !== null) return;
    pollTimer = global.setInterval(function () {
      if (global.document && global.document.hidden) return;
      syncFromServer();
    }, pollIntervalMs);
  }

  function stopPolling() {
    if (pollTimer !== null) {
      global.clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function setLang(lang) {
    var norm = normalizeLang(lang);
    if (INSTALLED_LANGS.indexOf(norm) < 0) return false;
    var nextFormat = DATE_FORMATS_BY_LANG[norm] || 'YYYY/MM/DD';
    currentLang = norm;
    currentUiLang = resolveUiLang(norm);
    currentDateFormat = nextFormat;
    persistLocal(currentLang, currentDateFormat);
    ensureDictLoaded(currentUiLang).then(function () {
      apply();
      notifyListeners();
    });
    return true;
  }

  function register(lang, dict) {
    dicts[normalizeLang(lang)] = dict || {};
  }

  function onChange(callback) {
    if (typeof callback !== 'function') return function () {};
    listeners.push(callback);
    return function unsubscribe() {
      var idx = listeners.indexOf(callback);
      if (idx >= 0) listeners.splice(idx, 1);
    };
  }

  function pad2(n) {
    return n < 10 ? '0' + n : String(n);
  }

  function parseDateParts(value) {
    if (value === null || value === undefined || value === '') return null;
    if (value instanceof Date) {
      if (isNaN(value.getTime())) return null;
      return {
        y: value.getFullYear(),
        m: value.getMonth() + 1,
        d: value.getDate(),
        H: value.getHours(),
        M: value.getMinutes(),
        S: value.getSeconds(),
        hasTime: true,
      };
    }
    if (typeof value === 'number' && isFinite(value)) {
      var ms = value < 1e12 && value >= 1e9 ? value * 1000 : value;
      var dtNum = new Date(ms);
      if (isNaN(dtNum.getTime())) return null;
      return {
        y: dtNum.getFullYear(),
        m: dtNum.getMonth() + 1,
        d: dtNum.getDate(),
        H: dtNum.getHours(),
        M: dtNum.getMinutes(),
        S: dtNum.getSeconds(),
        hasTime: true,
      };
    }
    var str = String(value).trim();
    if (!str) return null;
    var match = str.match(
      /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T\s](\d{1,2}):(\d{1,2})(?::(\d{1,2})(?:\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$/
    );
    if (match) {
      if (match[7]) {
        var dtTz = new Date(str);
        if (!isNaN(dtTz.getTime())) {
          return {
            y: dtTz.getFullYear(),
            m: dtTz.getMonth() + 1,
            d: dtTz.getDate(),
            H: dtTz.getHours(),
            M: dtTz.getMinutes(),
            S: dtTz.getSeconds(),
            hasTime: match[4] !== undefined,
          };
        }
      }
      return {
        y: parseInt(match[1], 10),
        m: parseInt(match[2], 10),
        d: parseInt(match[3], 10),
        H: match[4] !== undefined ? parseInt(match[4], 10) : 0,
        M: match[5] !== undefined ? parseInt(match[5], 10) : 0,
        S: match[6] !== undefined ? parseInt(match[6], 10) : 0,
        hasTime: match[4] !== undefined,
      };
    }
    var parsed = new Date(str);
    if (!isNaN(parsed.getTime())) {
      return {
        y: parsed.getFullYear(),
        m: parsed.getMonth() + 1,
        d: parsed.getDate(),
        H: parsed.getHours(),
        M: parsed.getMinutes(),
        S: parsed.getSeconds(),
        hasTime: true,
      };
    }
    return null;
  }

  function formatDateParts(parts, fmt) {
    var yyyy = String(parts.y);
    var mm = pad2(parts.m);
    var dd = pad2(parts.d);
    if (fmt === 'MM/DD/YYYY') return mm + '/' + dd + '/' + yyyy;
    if (fmt === 'DD/MM/YYYY') return dd + '/' + mm + '/' + yyyy;
    return yyyy + '/' + mm + '/' + dd;
  }

  function formatDate(value, formatOverride) {
    if (value === null || value === undefined || value === '') return '';
    var parts = parseDateParts(value);
    if (!parts) return String(value);
    return formatDateParts(parts, formatOverride || currentDateFormat);
  }

  function formatDateTime(value, opts) {
    if (value === null || value === undefined || value === '') return '';
    var parts = parseDateParts(value);
    if (!parts) return String(value);
    var fmt = (opts && opts.dateFormat) || currentDateFormat;
    var datePart = formatDateParts(parts, fmt);
    if ((opts && opts.dateOnly) || !parts.hasTime) {
      return datePart;
    }
    var timePart = pad2(parts.H) + ':' + pad2(parts.M);
    if (!opts || opts.includeSeconds !== false) {
      timePart += ':' + pad2(parts.S);
    }
    return datePart + ' ' + timePart;
  }

  function pickColumnLabel(meta, langCode) {
    if (!meta || typeof meta !== 'object') return '';
    var norm = normalizeLang(langCode);
    var labels = meta.labels && typeof meta.labels === 'object' ? meta.labels : null;
    if (labels) {
      if (typeof labels[norm] === 'string' && labels[norm].trim()) {
        return labels[norm].trim();
      }
      for (var k in labels) {
        if (Object.prototype.hasOwnProperty.call(labels, k) && normalizeLang(k) === norm) {
          if (typeof labels[k] === 'string' && labels[k].trim()) {
            return labels[k].trim();
          }
        }
      }
    }
    if (norm === 'zh-CN' && typeof meta.label_zh === 'string' && meta.label_zh.trim()) {
      return meta.label_zh.trim();
    }
    if (norm === 'en' && typeof meta.label_en === 'string' && meta.label_en.trim()) {
      return meta.label_en.trim();
    }
    return '';
  }

  /** 按当前语言解析列显示名: labels[lang] -> labels[ui_lang] -> en -> zh-CN -> 字段名 */
  function resolveColumnLabel(meta, fallbackName, langOverride) {
    var fallback = (meta && meta.name) || fallbackName || '';
    var targetLang = langOverride ? normalizeLang(langOverride) : currentLang;
    var uiLang = langOverride ? resolveUiLang(targetLang) : currentUiLang;
    var order = [targetLang, uiLang, 'en', 'zh-CN'];
    for (var i = 0; i < order.length; i++) {
      var picked = pickColumnLabel(meta, order[i]);
      if (picked) return picked;
    }
    return fallback;
  }

  function getState() {
    return {
      lang: currentLang,
      ui_lang: currentUiLang,
      date_format: currentDateFormat,
      revision: currentRevision,
      server: serverState,
    };
  }

  detectScriptMeta();
  currentLang = detectInitialLang();
  currentUiLang = resolveUiLang(currentLang);
  currentDateFormat = DATE_FORMATS_BY_LANG[currentLang] || 'YYYY/MM/DD';

  global.SdI18n = {
    t: t,
    apply: apply,
    register: register,
    setLang: setLang,
    getLang: function () { return currentLang; },
    getUiLang: function () { return currentUiLang; },
    getDateFormat: function () { return currentDateFormat; },
    getState: getState,
    formatDate: formatDate,
    formatDateTime: formatDateTime,
    normalizeLang: normalizeLang,
    resolveColumnLabel: resolveColumnLabel,
    onChange: onChange,
    syncFromServer: syncFromServer,
    applyServerState: applyServerState,
    startPolling: startPolling,
    stopPolling: stopPolling,
    langs: INSTALLED_LANGS,
    presets: LANGUAGE_PRESETS,
  };

  function bootstrap() {
    if (currentUiLang !== DEFAULT_LANG && !getLoadedDict(currentUiLang)) {
      ensureDictLoaded(currentUiLang).then(function () {
        apply();
        notifyListeners();
      });
    } else {
      apply();
    }
    syncFromServer();
    startPolling(pollIntervalMs);
  }

  if (global.document) {
    if (global.document.readyState === 'loading') {
      global.document.addEventListener('DOMContentLoaded', bootstrap);
    } else {
      bootstrap();
    }
    global.document.addEventListener('visibilitychange', function () {
      if (!global.document.hidden) {
        syncFromServer();
      }
    });
  }
})(window);
