from __future__ import annotations

import asyncio
import os
import socket
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pymysql
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from launcher_imports import ConfigImportManager, FilesystemBrowserError
from launcher_security import LauncherSecurityStore
from sd_sma_common.language_manager import (
    LanguageConfigStore,
    LanguageOpcUaWatcher,
    LanguageStateStore,
    install_language_routes,
    list_language_presets,
)
from sd_sma_common.opcua_manager import (
    OpcUaConfigStore,
    OpcUaConnectionManager,
    default_config_store as default_opcua_config_store,
    default_connection_manager,
)
from sd_sma_common.session_bridge import COOKIE_NAME as SDSMA_COOKIE, parse_cookie


SESSION_COOKIE = "sd_sma_launcher_admin"
MANAGED_DB_SERVICES = {"collector_web", "query_web", "db_admin"}
MANAGED_OPCUA_SERVICES = ("collector_web", "query_web")


class _LocalOriginGuardMiddleware:
    def __init__(self, app: Any, database: Any | None = None) -> None:
        self.app = app
        self.database = database

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            method = str(scope.get("method", "GET")).upper()
            if method not in {"GET", "HEAD", "OPTIONS"}:
                if self.database is not None and self.database.applying:
                    response = Response("Database switch in progress", status_code=409)
                    await response(scope, receive, send)
                    return
                headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or ()}
                origin = headers.get("origin", "").strip()
                origin_host = urlsplit(origin).netloc.lower() if origin else ""
                request_host = headers.get("host", "").strip().lower()
                if origin and (urlsplit(origin).scheme not in {"http", "https"} or origin_host != request_host):
                    response = Response("Forbidden origin", status_code=403)
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def create_management_app(
    supervisor: Any,
    security: LauncherSecurityStore,
    importer: ConfigImportManager,
    static_dir: Path,
    network: Any | None = None,
    database: Any | None = None,
    opcua_store: OpcUaConfigStore | None = None,
    opcua_manager: OpcUaConnectionManager | None = None,
    language_config: LanguageConfigStore | None = None,
    language_state: LanguageStateStore | None = None,
    language_watcher: LanguageOpcUaWatcher | None = None,
) -> FastAPI:
    app = FastAPI(title="SD SMA Launcher", version="1.0")
    common_web = static_dir.resolve().parent.parent / "_Prj" / "SD_SMA_COMMON" / "sd_sma_common" / "web"
    app.mount("/common", StaticFiles(directory=str(common_web)), name="common")
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    def _opcua_store() -> OpcUaConfigStore:
        return opcua_store if opcua_store is not None else default_opcua_config_store()

    def _opcua_manager() -> OpcUaConnectionManager:
        return opcua_manager if opcua_manager is not None else default_connection_manager

    lang_cfg_store = language_config if language_config is not None else LanguageConfigStore()
    lang_state_store = language_state if language_state is not None else LanguageStateStore()
    lang_watcher = (
        language_watcher
        if language_watcher is not None
        else LanguageOpcUaWatcher(lang_cfg_store, lang_state_store, _opcua_store(), _opcua_manager())
    )
    install_language_routes(app, state_store=lang_state_store, config_store=lang_cfg_store)

    def _restart_opcua_services() -> list[str]:
        affected = list(MANAGED_OPCUA_SERVICES)
        if supervisor is not None:
            supervisor.restart_if_running(affected)
        return affected

    app.add_middleware(_LocalOriginGuardMiddleware, database=database)

    def hmi_user(request: Request) -> str | None:
        secret = (os.environ.get("SD_SMA_SESSION_SECRET") or "").strip()
        if not secret:
            return None
        ident = parse_cookie(request.cookies.get(SDSMA_COOKIE), secret.encode("utf-8"))
        return ident.user_id if ident else None

    def require_admin(request: Request) -> str:
        user = hmi_user(request)
        if user:
            return user
        if security.pin_mode == "undecided":
            raise HTTPException(428, "请先选择是否启用管理员 PIN")
        if security.pin_mode == "disabled":
            return "pin-disabled"
        token = request.cookies.get(SESSION_COOKIE)
        if not security.verify_session(token):
            raise HTTPException(401, "需要 mappView 用户会话或管理员 PIN")
        return str(token)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/api/launcher/status")
    def status() -> dict[str, Any]:
        result = supervisor.status()
        result["security"] = {
            "pin_configured": security.pin_configured,
            "pin_enabled": security.pin_enabled,
            "pin_mode": security.pin_mode,
            "database_error": security.load_error or security.database_error,
            "database_configuration_required": security.database_configuration_required,
        }
        if network is not None:
            result["network"] = network.status()
        return result

    @app.post("/api/launcher/auth/setup")
    async def setup_pin(request: Request, response: Response) -> dict[str, Any]:
        body = await request.json()
        try:
            token = security.setup_pin(str(body.get("pin", "")))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", max_age=security.session_seconds)
        return {"ok": True, "unlocked": True, "pin_mode": security.pin_mode}

    @app.post("/api/launcher/auth/disable")
    def disable_pin(request: Request, response: Response) -> dict[str, Any]:
        if security.pin_enabled:
            require_admin(request)
        security.disable_pin()
        response.delete_cookie(SESSION_COOKIE)
        return {"ok": True, "unlocked": True, "pin_mode": security.pin_mode}

    @app.post("/api/launcher/auth/unlock")
    async def unlock(request: Request, response: Response) -> dict[str, Any]:
        body = await request.json()
        try:
            token = security.unlock(str(body.get("pin", "")))
        except PermissionError as exc:
            raise HTTPException(429 if "秒后" in str(exc) else 401, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", max_age=security.session_seconds)
        return {"ok": True, "unlocked": True, "pin_mode": security.pin_mode,
                "database_access": security.verify_database_session(token)}

    @app.post("/api/launcher/auth/lock")
    def lock(request: Request, response: Response) -> dict[str, Any]:
        security.lock(request.cookies.get(SESSION_COOKIE))
        response.delete_cookie(SESSION_COOKIE)
        return {"ok": True}

    @app.get("/api/launcher/auth/session")
    def session(request: Request) -> dict[str, Any]:
        user = hmi_user(request)
        pin_ok = security.pin_mode == "disabled" or security.verify_session(request.cookies.get(SESSION_COOKIE))
        return {
            "unlocked": bool(user) or pin_ok,
            "hmi_user": user,
            "pin_configured": security.pin_configured,
            "pin_enabled": security.pin_enabled,
            "pin_mode": security.pin_mode,
            "database_access": security.verify_database_session(request.cookies.get(SESSION_COOKIE)),
        }

    @app.get("/api/launcher/settings/network")
    def network_settings() -> dict[str, Any]:
        if network is None:
            raise HTTPException(503, "网络设置不可用")
        return network.status()

    @app.put("/api/launcher/settings/network")
    async def update_network_settings(request: Request) -> dict[str, Any]:
        require_admin(request)
        if network is None:
            raise HTTPException(503, "网络设置不可用")
        body = await request.json()
        try:
            return network.apply(str(body.get("mode", "")))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/launcher/services/{name}/{action}")
    def service_action(name: str, action: str, request: Request) -> dict[str, Any]:
        require_admin(request)
        try:
            return {"ok": True, "service": supervisor.command(name, action)}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/launcher/credentials")
    def credentials(request: Request) -> dict[str, Any]:
        require_admin(request)
        return security.public_credentials()

    @app.get('/api/launcher/database')
    def database_status(request: Request) -> dict:
        require_admin(request)
        if database is None:
            raise HTTPException(503, '数据库管理不可用')
        return database.status()

    @app.post('/api/launcher/database/test')
    async def database_test(request: Request) -> dict:
        require_admin(request)
        if database is None:
            raise HTTPException(503, '数据库管理不可用')
        try:
            body = await request.json()
            return await asyncio.to_thread(database.test, body)
        except (ValueError, TypeError, RuntimeError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post('/api/launcher/database/credentials/reveal')
    async def reveal_database_credentials(request: Request, response: Response) -> dict:
        require_admin(request)
        if not security.verify_database_session(request.cookies.get(SESSION_COOKIE)):
            raise HTTPException(403, '需要后台管理员解锁')
        if database is None or database.managed is None:
            raise HTTPException(503, '当前环境未安装内置数据库')
        try:
            credentials = await asyncio.to_thread(database.managed.credentials, include_root=True)
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(503, '无法读取托管凭据，请检查原凭据文件和本机权限') from None
        response.headers['Cache-Control'] = 'no-store'
        return {'credentials': credentials}

    @app.post('/api/launcher/database/apply')
    async def database_apply(request: Request) -> dict:
        require_admin(request)
        if database is None:
            raise HTTPException(503, '数据库管理不可用')
        try:
            body = await request.json()
            return await asyncio.to_thread(database.apply, body)
        except (ValueError, TypeError, RuntimeError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/launcher/credentials")
    async def save_credential(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        credential_id = str(body.get("id", ""))
        affected_before = security.services_for_credential(credential_id) if credential_id else []
        try:
            saved = security.upsert_credential(body)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        affected = sorted(set(affected_before + security.services_for_credential(str(saved["id"]))))
        supervisor.restart_if_running(affected)
        return {"ok": True, "credential": saved, "restarted_services": affected}

    @app.delete("/api/launcher/credentials/{credential_id}")
    def delete_credential(credential_id: str, request: Request) -> dict[str, Any]:
        require_admin(request)
        affected = security.services_for_credential(credential_id)
        try:
            security.delete_credential(credential_id)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        supervisor.restart_if_running(affected)
        return {"ok": True, "restarted_services": affected}

    @app.put("/api/launcher/credentials/assignments/{service}")
    async def assign_credential(service: str, request: Request) -> dict[str, Any]:
        require_admin(request)
        if database is not None:
            raise HTTPException(409, '请通过数据库统一应用修改连接')
        if service not in MANAGED_DB_SERVICES:
            raise HTTPException(400, "该服务不使用 Launcher 数据库凭据")
        body = await request.json()
        credential_id = str(body.get("credential_id") or "") or None
        try:
            security.assign(service, credential_id)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        supervisor.restart_if_running([service])
        return {"ok": True, "service": service, "credential_id": credential_id}

    @app.post("/api/launcher/credentials/{credential_id}/test")
    def test_credential(credential_id: str, request: Request) -> dict[str, Any]:
        require_admin(request)
        credential = security.credential_by_id(credential_id)
        if credential is None:
            raise HTTPException(404, "凭据档案不存在")
        try:
            connection = pymysql.connect(
                host=str(credential.get("host", "127.0.0.1")),
                port=int(credential.get("port", 3306)),
                user=str(credential.get("username", "root")),
                password=str(credential.get("password", "")),
                database=str(credential.get("database", "")) or None,
                connect_timeout=5,
                read_timeout=5,
                write_timeout=5,
            )
            connection.close()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(400, "连接失败，请检查地址、账号、权限及认证/TLS要求") from exc
        return {"ok": True, "message": "数据库连接成功"}

    @app.get("/api/launcher/opcua/endpoints")
    def opcua_endpoints(request: Request) -> dict[str, Any]:
        require_admin(request)
        return _opcua_store().list_public_endpoints()

    @app.post("/api/launcher/opcua/endpoints")
    async def save_opcua_endpoint(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "请求体必须是 JSON 对象")
        name = str(body.get("name") or "").strip()
        payload: dict[str, Any] = {
            key: body[key]
            for key in ("endpoint_url", "host", "port", "username", "password", "clear_password", "namespace", "timeout_s")
            if key in body
        }
        try:
            saved = _opcua_store().save_endpoint(name, payload, set_default=bool(body.get("set_default")))
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        affected = _restart_opcua_services()
        return {
            "ok": True,
            "endpoint": saved,
            "default_endpoint": _opcua_store().load_raw()["default_endpoint"],
            "restarted_services": affected,
        }

    @app.put("/api/launcher/opcua/default")
    async def set_default_opcua_endpoint(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "请求体必须是 JSON 对象")
        name = str(body.get("name") or "").strip()
        try:
            default_name = _opcua_store().set_default_endpoint(name)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        affected = _restart_opcua_services()
        return {"ok": True, "default_endpoint": default_name, "restarted_services": affected}

    @app.delete("/api/launcher/opcua/endpoints/{name}")
    def delete_opcua_endpoint(name: str, request: Request) -> dict[str, Any]:
        require_admin(request)
        if not _opcua_store().delete_endpoint(name):
            raise HTTPException(404, "OPC UA 端点不存在")
        affected = _restart_opcua_services()
        return {
            "ok": True,
            "default_endpoint": _opcua_store().load_raw()["default_endpoint"],
            "restarted_services": affected,
        }

    @app.post("/api/launcher/opcua/endpoints/{name}/test")
    async def test_opcua_endpoint(name: str, request: Request) -> dict[str, Any]:
        require_admin(request)
        endpoint = _opcua_store().get_endpoint(name)
        if endpoint is None:
            raise HTTPException(404, "OPC UA 端点不存在")
        try:
            result = await _opcua_manager().check_connection(
                endpoint.endpoint_url,
                username=endpoint.username,
                password=endpoint.password,
                timeout_s=endpoint.timeout_s,
            )
        except Exception as exc:
            raise HTTPException(400, f"OPC UA 连接测试失败: {exc}") from exc
        if not result.get("ok"):
            raise HTTPException(400, str(result.get("message") or "OPC UA 连接失败"))
        return result

    @app.post("/api/launcher/opcua/browse")
    async def browse_opcua_address_space(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        endpoint_ref = str(body.get("endpoint_ref") or "").strip()
        node_id = str(body.get("node_id") or "").strip()
        endpoint = _opcua_store().get_endpoint(endpoint_ref or None)
        if endpoint is None or not endpoint.endpoint_url:
            raise HTTPException(404, f"未找到可用的 OPC UA 连接: {endpoint_ref or '(默认)'}")
        try:
            children = await _opcua_manager().browse_children(
                endpoint.endpoint_url,
                node_id=node_id,
                username=endpoint.username,
                password=endpoint.password,
                timeout_s=endpoint.timeout_s,
                check_grandchildren=True,
            )
        except Exception as exc:
            raise HTTPException(400, f"浏览 OPC UA 地址空间失败: {exc}") from exc
        return {
            "ok": True,
            "endpoint": endpoint.name,
            "endpoint_url": endpoint.endpoint_url,
            "node_id": node_id,
            "children": children,
        }

    @app.get("/api/launcher/language")
    def get_launcher_language(request: Request) -> dict[str, Any]:
        require_admin(request)
        opcua_public = _opcua_store().list_public_endpoints()
        return {
            "config": lang_cfg_store.load(),
            "state": lang_state_store.read(lang_cfg_store),
            "presets": list_language_presets(),
            "endpoints": opcua_public["endpoints"],
            "default_endpoint": opcua_public["default_endpoint"],
        }

    @app.put("/api/launcher/language")
    async def update_launcher_language(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        try:
            saved = lang_cfg_store.save(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        current_state = await lang_watcher.sync_once_async(saved)
        lang_watcher.trigger_refresh()
        return {
            "ok": True,
            "config": saved,
            "state": current_state,
        }

    @app.post("/api/launcher/language/probe")
    async def probe_launcher_language(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        endpoint_ref = str(body.get("endpoint_ref") or "").strip()
        node_id = str(body.get("node_id") or "").strip()
        result = await lang_watcher.probe_node_async(endpoint_ref, node_id)
        if not result.get("ok"):
            raise HTTPException(400, str(result.get("message") or "读取语言节点失败"))
        return result

    @app.get("/api/launcher/filesystem/roots")
    def filesystem_roots(request: Request) -> dict[str, Any]:
        require_admin(request)
        return {"roots": importer.roots()}

    @app.get("/api/launcher/filesystem/entries")
    def filesystem_entries(path: str, request: Request) -> dict[str, Any]:
        require_admin(request)
        try:
            return importer.entries(path)
        except FilesystemBrowserError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/launcher/import/settings")
    def import_settings(request: Request) -> dict[str, Any]:
        require_admin(request)
        return importer.settings()

    @app.put("/api/launcher/import/settings")
    async def update_import_settings(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        try:
            return importer.update_settings(list(body.get("allowed_import_roots") or []))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/launcher/import/inspect")
    async def inspect_import(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        try:
            return importer.inspect(str(body.get("service", "")), list(body.get("paths") or []))
        except (ValueError, FilesystemBrowserError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/launcher/import/apply")
    async def apply_import(request: Request) -> dict[str, Any]:
        require_admin(request)
        body = await request.json()
        try:
            result = importer.apply(str(body.get("preview_token", "")))
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        service_names = [str(item) for item in result.get("services") or [result["service"]]]
        launcher_imported = "launcher" in service_names
        restart_targets = [name for name in service_names if name != "launcher"]
        if launcher_imported:
            security.reload_database()
            for dep in (*MANAGED_OPCUA_SERVICES, *MANAGED_DB_SERVICES):
                if dep not in restart_targets:
                    restart_targets.append(dep)
            await lang_watcher.sync_once_async(lang_cfg_store.load())
            lang_watcher.trigger_refresh()
        before = {item["name"]: item for item in supervisor.status()["services"]}
        running_services = [
            name
            for name in restart_targets
            if before.get(name, {}).get("desired_running") and before.get(name, {}).get("pid")
        ]
        if running_services:
            supervisor.restart_if_running(running_services)
            deadline = asyncio.get_running_loop().time() + 35.0
            while asyncio.get_running_loop().time() < deadline:
                current = {item["name"]: item for item in supervisor.status()["services"]}
                if all(
                    current.get(name, {}).get("state") == "running"
                    and current.get(name, {}).get("health_ready")
                    for name in running_services
                ):
                    break
                if any(current.get(name, {}).get("state") == "failed" for name in running_services):
                    deadline = 0.0
                    break
                await asyncio.sleep(0.25)
            else:
                current = {}
            if not all(
                current.get(name, {}).get("state") == "running"
                and current.get(name, {}).get("health_ready")
                for name in running_services
            ):
                importer.rollback(result)
                if launcher_imported:
                    security.reload_database()
                    await lang_watcher.sync_once_async(lang_cfg_store.load())
                    lang_watcher.trigger_refresh()
                for name in running_services:
                    supervisor.command(name, "start")
                raise HTTPException(500, "新配置健康检查失败，已恢复原配置并重新启动服务")
        result["restarted_services"] = running_services
        result["restarted_if_running"] = bool(running_services)
        return result

    return app


class ManagementServer:
    def __init__(self, app: FastAPI, host: str = "127.0.0.1", port: int = 8090) -> None:
        self.host = host
        self.port = port
        self.app = app
        self.server = self._new_server(host)
        self.thread: threading.Thread | None = None
        self._lock = threading.RLock()

    def _new_server(self, host: str) -> uvicorn.Server:
        # Avoid CPython 3.12 Windows ProactorEventLoop InvalidStateError in IocpProactor._poll.
        loop_mode = "asyncio:SelectorEventLoop" if os.name == "nt" else "auto"
        return uvicorn.Server(
            uvicorn.Config(
                self.app,
                host=host,
                port=self.port,
                log_level="info",
                access_log=False,
                loop=loop_mode,
            )
        )

    def start(self) -> None:
        with self._lock:
            self._start_locked()

    def _start_locked(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            probe_host = "127.0.0.1" if self.host == "0.0.0.0" else self.host
            if sock.connect_ex((probe_host, self.port)) == 0:
                raise RuntimeError(f"管理端口已被占用：{self.host}:{self.port}")
        self.server = self._new_server(self.host)
        self.thread = threading.Thread(target=self.server.run, name="launcher-web", daemon=True)
        self.thread.start()
        deadline = threading.Event()
        for _ in range(100):
            if self.server.started:
                return
            if self.thread and not self.thread.is_alive():
                break
            deadline.wait(0.05)
        raise RuntimeError("Launcher 管理页面启动失败")

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        self.server.should_exit = True
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=5.0)
        self.thread = None

    def rebind_async(self, host: str, callback: Any, delay_seconds: float = 0.5) -> None:
        def worker() -> None:
            error: Exception | None = None
            old_host = self.host
            with self._lock:
                try:
                    self._stop_locked()
                    self.host = host
                    self._start_locked()
                except Exception as exc:  # noqa: BLE001
                    error = exc
                    try:
                        self._stop_locked()
                        self.host = old_host
                        self._start_locked()
                    except Exception as rollback_error:  # noqa: BLE001
                        error = RuntimeError(f"{exc}; management rollback failed: {rollback_error}")
            callback(error)

        timer = threading.Timer(delay_seconds, worker)
        timer.daemon = True
        timer.start()
