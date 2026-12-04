"""公共前端底座(base.css / i18n.js / zh.js / en.js)与全站 5 服务多语言一致性自检。

离线运行: python -m sd_sma_common.web_i18n_check
校验:
1. zh.js / en.js 字典均可解析、key 集合 100% 对齐、占位符 {var} 100% 一致、无空值
2. i18n.js 引擎接口齐全（含 onChange / formatDate / formatDateTime / syncFromServer / startPolling）
3. 5 个服务后端均挂载 /common 且注册 /api/i18n/state
4. 全站 5 服务页面 data-i18n* 与业务 JS t('key') 引用的 key 都在字典里（防漏配）
5. 字典无死 key（每个 key 至少被一处引用，防堆积）
"""

import ast
import json
import re
import sys
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent / "web"
REPO_ROOT = WEB_DIR.parents[3]
LAUNCHER_STATIC = REPO_ROOT / "_Launcher" / "static"
COLLECTOR_STATIC = REPO_ROOT / "_Prj" / "SD_SMA_DATA_COLLECTOR" / "web_config" / "static"
QUERY_STATIC = REPO_ROOT / "_Prj" / "SD_SMA_DATA_COLLECTOR_QUERY_WEB" / "app" / "static"
ADMIN_STATIC = REPO_ROOT / "_Prj" / "SD_SMA_DB_ADMIN" / "app" / "static"
REPORT_STATIC = REPO_ROOT / "_Prj" / "SD_SMA_REPORT_COPY" / "app" / "static"

ALL_STATIC_DIRS = [
    LAUNCHER_STATIC,
    COLLECTOR_STATIC,
    QUERY_STATIC,
    ADMIN_STATIC,
    REPORT_STATIC,
]

BASE_CSS_VERSION = "20261105_02"
I18N_ASSET_VERSION = "20261204_02"
ALLOW_EMPTY_EN_KEYS = {"query.page.suffix"}
PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def load_dict(filename: str = "zh.js", marker: str = "window.SD_SMA_I18N_ZH") -> dict:
    text = (WEB_DIR / filename).read_text(encoding="utf-8")
    start = text.index(marker) + len(marker)
    payload = text[text.index("=", start) + 1 :].strip().rstrip(";").strip()
    return json.loads(re.sub(r"/\*.*?\*/", "", payload, flags=re.S))


def check_engine() -> None:
    i18n = (WEB_DIR / "i18n.js").read_text(encoding="utf-8")
    for fn in (
        "function t(",
        "function apply(",
        "function register(",
        "function setLang(",
        "function onChange(",
        "function formatDate(",
        "function formatDateTime(",
        "function syncFromServer(",
        "function startPolling(",
        "function applyServerState(",
        "function resolveColumnLabel(",
    ):
        assert fn in i18n, f"i18n.js 缺少 {fn}"
    assert "DICT_WINDOW_KEY + dictKeyFor(" in i18n, "i18n.js 字典名须经 dictKeyFor 查找"
    from sd_sma_common.language_manager import LANGUAGE_PRESETS

    for preset in LANGUAGE_PRESETS:
        assert f"lang: '{preset.lang}'" in i18n, f"i18n.js 缺少语言预设 {preset.lang}"
    base = (WEB_DIR / "base.css").read_text(encoding="utf-8")
    for sel in (".page-nav", ".layout", ".panel", ".row", "button", ".muted", ".hint", ":root"):
        assert sel in base, f"base.css 缺少公共选择器 {sel}"
    html = (QUERY_STATIC / "query.html").read_text(encoding="utf-8")
    assert f"/common/base.css?v={BASE_CSS_VERSION}" in html, "query.html 未引用 base.css"
    assert f"/common/zh.js?v={I18N_ASSET_VERSION}" in html, "query.html 未更新 zh.js 版本号"
    assert f"/common/i18n.js?v={I18N_ASSET_VERSION}" in html, "query.html 未更新 i18n.js 版本号"
    assert f"/static/query.js?v={I18N_ASSET_VERSION}" in html, "query.js 版本号未更新"


def check_services_wiring() -> None:
    service_entries = [
        REPO_ROOT / "_Launcher" / "launcher_web.py",
        REPO_ROOT / "_Prj" / "SD_SMA_DATA_COLLECTOR" / "web_config" / "main.py",
        REPO_ROOT / "_Prj" / "SD_SMA_DATA_COLLECTOR_QUERY_WEB" / "app" / "main.py",
        REPO_ROOT / "_Prj" / "SD_SMA_DB_ADMIN" / "app" / "main.py",
        REPO_ROOT / "_Prj" / "SD_SMA_REPORT_COPY" / "app" / "main.py",
    ]
    for path in service_entries:
        src = path.read_text(encoding="utf-8")
        assert '"/common"' in src or "'/common'" in src, f"{path} 未挂载 /common"
        has_route = (
            "install_language_routes(" in src
            or '"/api/i18n/state"' in src
            or "'/api/i18n/state'" in src
        )
        assert has_route, f"{path} 未注册 /api/i18n/state"


def check_collector_assets() -> None:
    """执行真实挂载语句，避免导入采集器触发运行时配置或连接 PLC。"""
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles
    from fastapi.testclient import TestClient

    root = REPO_ROOT / "_Prj" / "SD_SMA_DATA_COLLECTOR" / "web_config"
    tree = ast.parse((root / "main.py").read_text(encoding="utf-8"))
    mounts = [
        node
        for node in tree.body
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and ast.unparse(node.value.func) == "app.mount"
        and node.value.args
        and isinstance(node.value.args[0], ast.Constant)
        and node.value.args[0].value == "/common"
    ]
    assert len(mounts) == 1, "采集服务必须挂载 /common"
    app = FastAPI()
    exec(
        compile(ast.Module(body=mounts, type_ignores=[]), str(root / "main.py"), "exec"),
        {"app": app, "StaticFiles": StaticFiles, "COMMON_ROOT": WEB_DIR.parent.parent},
    )
    html = (root / "static" / "config.html").read_text(encoding="utf-8")
    scripts = re.findall(r'<script src="([^"]+)"', html)
    assert (
        scripts.index(next(s for s in scripts if s.startswith("/common/zh.js?")))
        < scripts.index(next(s for s in scripts if s.startswith("/common/i18n.js?")))
        < scripts.index(next(s for s in scripts if s.startswith("/static/config.js?")))
    ), "语言脚本须先于配置脚本加载"
    with TestClient(app) as client:
        for src in [*scripts, f"/common/en.js?v={I18N_ASSET_VERSION}"]:
            if src.startswith("/common/"):
                response = client.get(src)
                assert response.status_code == 200, f"{src}: {response.status_code}"
                assert "javascript" in response.headers["content-type"], src


def collect_used_keys() -> set:
    used = set()
    for static_dir in ALL_STATIC_DIRS:
        for html in static_dir.glob("*.html"):
            text = html.read_text(encoding="utf-8")
            for m in re.finditer(r'data-i18n(?:-(?:html|placeholder|aria|title))?="([^"]+)"', text):
                used.add(m.group(1))
        for js in static_dir.glob("*.js"):
            source = js.read_text(encoding="utf-8")
            for m in re.finditer(
                r"(?:\bSdI18n\.t|\bt|\bsetResultKey|\bsetStatusKey)\(\s*['\"]([a-zA-Z0-9_.-]+)['\"]",
                source,
            ):
                used.add(m.group(1))
            for m in re.finditer(
                r"['\"]((?:dbConfig|dbStorage|launcher|reportCopy|query|specialized|collector|nav|common)\.[\w.]+)['\"]",
                source,
            ):
                used.add(m.group(1))
    return used


def check_dictionaries(zh: dict, en: dict) -> None:
    assert isinstance(zh, dict) and len(zh) >= 40, f"zh.js 字典异常小: {len(zh)} 条"
    assert isinstance(en, dict) and len(en) >= 40, f"en.js 字典异常小: {len(en)} 条"

    zh_only = sorted(set(zh) - set(en))
    en_only = sorted(set(en) - set(zh))
    assert not zh_only, f"en.js 缺失以下 key: {zh_only}"
    assert not en_only, f"zh.js 缺失以下 key: {en_only}"

    for key in sorted(zh):
        zv = zh[key]
        ev = en[key]
        assert isinstance(zv, str) and zv.strip(), f"zh.js key 为空: {key}"
        if key not in ALLOW_EMPTY_EN_KEYS:
            assert isinstance(ev, str) and ev.strip(), f"en.js key 为空: {key}"
        else:
            assert isinstance(ev, str), f"en.js key 类型错误: {key}"
        zp = set(PLACEHOLDER_RE.findall(zv))
        ep = set(PLACEHOLDER_RE.findall(ev))
        assert zp == ep, f"占位符不一致 key={key}: zh={sorted(zp)} vs en={sorted(ep)}"


def main() -> int:
    check_engine()
    check_services_wiring()
    check_collector_assets()
    zh = load_dict("zh.js", "window.SD_SMA_I18N_ZH")
    en = load_dict("en.js", "window.SD_SMA_I18N_EN")
    check_dictionaries(zh, en)

    used = collect_used_keys()
    missing = sorted(k for k in used if k not in zh)
    assert not missing, f"引用了字典里不存在的 key: {missing}"
    dead = sorted(k for k in zh if k not in used)
    assert not dead, f"字典里无人引用的死 key: {dead}"

    query_js = (QUERY_STATIC / "query.js").read_text(encoding="utf-8")
    for legacy in ("请选择批次号", "批次号来源：", "暂无可用 view", "开始时间不能大于结束时间"):
        assert legacy not in query_js, f"query.js 仍硬编码文案: {legacy}"

    print(f"web_i18n_check: OK — zh/en 各 {len(zh)} 条完全对齐, 引用 {len(used)} 处, 5 服务底座挂载正常")
    return 0


if __name__ == "__main__":
    sys.exit(main())
