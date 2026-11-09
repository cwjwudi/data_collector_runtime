from __future__ import annotations

import asyncio
import logging
import os
import sys
from collections import deque
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.collector_runtime import DataCollectionSystem
from sd_sma_common.service_runtime import HOST_STOP_SECONDS

from .config_manager import CollectorConfigManager


class RingBufferLogHandler(logging.Handler):
    """将根日志器输出复制一份到环形缓冲，供监视页轮询展示。"""

    def __init__(self, maxlen: int = 800) -> None:
        super().__init__()
        self._lines: deque[tuple[int, str]] = deque(maxlen=maxlen)
        self._next_seq = 1
        self.setFormatter(
            logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
        )
        self.setLevel(logging.DEBUG)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._lines.append((self._next_seq, self.format(record)))
            self._next_seq += 1
        except Exception:
            pass

    def get_lines(self) -> list[str]:
        return [line for _, line in self._lines]

    def get_lines_since(self, cursor: int = 0, limit: int = 200) -> dict[str, Any]:
        """按游标增量读取日志。cursor 表示“已消费到的序号”。

        返回:
            lines: 新日志行
            cursor: 最新消费游标
            reset: 是否因为游标过旧被重置到缓冲区起点
            has_more: 当前缓冲区是否还有未返回日志
        """
        if limit <= 0:
            limit = 200
        limit = min(limit, 1000)
        cursor = max(int(cursor or 0), 0)

        latest_cursor = self._next_seq - 1
        if not self._lines:
            return {"lines": [], "cursor": latest_cursor, "reset": False, "has_more": False}

        earliest_seq = self._lines[0][0]
        effective_cursor = cursor
        reset = False
        if cursor < earliest_seq - 1:
            effective_cursor = earliest_seq - 1
            reset = True

        remaining = [(seq, line) for seq, line in self._lines if seq > effective_cursor]
        chunk = remaining[:limit]
        lines = [line for _, line in chunk]
        next_cursor = chunk[-1][0] if chunk else effective_cursor
        has_more = len(remaining) > len(chunk)
        return {
            "lines": lines,
            "cursor": next_cursor,
            "reset": reset,
            "has_more": has_more,
        }

    def clear(self) -> None:
        self._lines.clear()


class CollectorHost:
    """在 Uvicorn 同一事件循环内托管 DataCollectionSystem（通过监视页启动/停止）。"""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        self._system: Optional[DataCollectionSystem] = None
        self._phase = "idle"
        self._last_error: Optional[str] = None
        self._log_handler = RingBufferLogHandler()
        self._database_hold = os.getenv('SD_SMA_DATABASE_SWITCH_HOLD') in ('1', 'initial')
        self._database_release = asyncio.Event()
        if not self._database_hold:
            self._database_release.set()
        self._paused_live = False
        self._filename = ''
        self._last_storage = None
        self._stop_requested = False
        self._last_stop = None

    @property
    def phase(self) -> str:
        return self._phase

    def get_log_handler(self) -> RingBufferLogHandler:
        return self._log_handler

    def record_error(self, message: str) -> None:
        self._last_error = message
        record = logging.LogRecord(
            name="web_config.startup",
            level=logging.ERROR,
            pathname=__file__,
            lineno=0,
            msg=message,
            args=(),
            exc_info=None,
        )
        self._log_handler.emit(record)

    @staticmethod
    def resolve_config_file(filename: str, collector_config_dir: Path) -> Path:
        safe = CollectorConfigManager._sanitize_filename(filename)
        target = (collector_config_dir / safe).resolve()
        if target.parent != collector_config_dir.resolve():
            raise ValueError("非法路径")
        return target

    async def start(self, filename: str, collector_config_dir: Path, *, internal: bool = False) -> dict[str, Any]:
        async with self._lock:
            if self._database_hold and not internal:
                raise RuntimeError('数据库正在切换，请稍后启动采集')
            if self._last_storage and (self._last_storage.data_queue or self._last_storage.retry_queue or self._last_storage.dead_letter_queue or getattr(self._last_storage, "_inflight", [])):
                raise RuntimeError('上次采集仍有内存待写任务，请先恢复旧库并排空')
            if self._task and not self._task.done():
                raise RuntimeError("采集已在运行中，请先停止")
            path = self.resolve_config_file(filename, collector_config_dir)
            if not path.is_file():
                raise FileNotFoundError(f"配置文件不存在: {path.name}")

            self._last_error = None
            self._last_stop = None
            self._stop_requested = False
            self._log_handler.clear()
            self._phase = "starting"
            self._filename = filename
            path_str = str(path)

            async def runner() -> None:
                sys_obj: Optional[DataCollectionSystem] = None
                try:
                    sys_obj = DataCollectionSystem(
                        path_str,
                        extra_log_handlers=[self._log_handler],
                    )
                    self._system = sys_obj
                    if not await sys_obj.initialize():
                        self._phase = "error"
                        self._last_error = "初始化失败，请查看下方日志或 data_collector.log"
                        return
                    self._phase = 'paused' if self._database_hold else 'running'
                    if self._stop_requested:
                        return
                    await self._database_release.wait()
                    if self._stop_requested:
                        return
                    self._phase = 'running'
                    await sys_obj.start()
                except asyncio.CancelledError:
                    if sys_obj is not None:
                        sys_obj.running = False
                    raise
                except Exception as exc:  # noqa: BLE001
                    self._phase = "error"
                    self._last_error = str(exc)
                finally:
                    self._phase = "stopping"
                    if sys_obj is not None:
                        self._last_storage = sys_obj.storage_processor
                        try:
                            self._last_stop = await sys_obj.stop()
                        except Exception:
                            self._last_stop = dict(ok=False, remaining=None, reason='shutdown failed')
                            logging.getLogger(__name__).exception("采集停机失败")
                        if self._last_stop and not self._last_stop['ok']:
                            self.record_error(f"停机未完全入库，剩余={self._last_stop['remaining']}。请检查积压与日志。")
                    self._system = None
                    self._task = None
                    self._phase = "idle"

            self._task = asyncio.create_task(runner(), name="sd_sma_collector_host")

        return {"status": "ok", "path": path_str}

    async def stop(self) -> dict[str, Any]:
        async with self._lock:
            if not self._task or self._task.done():
                return {"status": "idle", "result": self._last_stop}
            self._stop_requested = True
            self._database_release.set()
            if self._system is not None:
                self._system.running = False
            task = self._task
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=HOST_STOP_SECONDS)
        except asyncio.TimeoutError:
            self.record_error("采集停机超时，仍在刷新。请检查日志和积压。")
            return {"status": "stopping", "result": dict(ok=False, remaining=None, reason="shutdown timed out")}
        finally:
            if self._database_hold:
                self._database_release.clear()
        return {"status": "stopped", "result": self._last_stop}

    def status(self) -> dict[str, Any]:
        snapshot: Any = None
        if self._system is not None:
            try:
                snapshot = self._system.get_runtime_snapshot()
            except Exception as exc:  # noqa: BLE001
                snapshot = {"error": str(exc)}
        return {
            "phase": self._phase,
            "snapshot": snapshot,
            "last_error": self._last_error,
            "last_stop": self._last_stop,
            "task_active": bool(self._task and not self._task.done()),
        }

    async def pause_database(self) -> dict:
        async with self._lock:
            if self._phase in ('starting', 'stopping'):
                raise RuntimeError('采集正在启动或停止，请稍后重试')
            self._database_hold = True
            self._database_release.clear()
            if self._system and self._system.running:
                self._paused_live = True
                self._phase = 'paused'
                await self._system.data_collector.stop_collection()
            storage = self._system.storage_processor if self._system else self._last_storage
            if storage:
                await storage.drain_for_database_switch()
            return self.database_state()

    def database_state(self) -> dict:
        storage = self._system.storage_processor if self._system else self._last_storage
        return dict(phase=self._phase, filename=self._filename, running=bool(self._system and self._system.running),
                    held=self._database_hold, task_active=bool(self._task and not self._task.done()),
                    storage=storage.get_runtime_metrics() if storage else {})

    async def resume_database(self) -> dict:
        async with self._lock:
            if self._paused_live and self._system:
                system = self._system
                task = system.storage_processor.processing_task
                if task and not task.done():
                    await asyncio.wait_for(asyncio.shield(task), timeout=30)
                await system.storage_processor.start_processing()
                groups = [group for group in system.config.groups if group.name in system.config.database.data_groups]
                await system.data_collector.start_collection(groups, {point.name: point for point in system.config.points})
            self._paused_live = False
            self._database_hold = False
            self._database_release.set()
            return self.database_state()

    async def shutdown(self) -> None:
        stopped = await self.stop()
        result = stopped.get('result')
        stop_file = os.getenv('SD_SMA_SERVICE_STOP_FILE')
        if stop_file and result and not result['ok']:
            storage = self._last_storage
            preserved = result.get('recovery') or (storage and storage.persistent_queue_config.get('enabled'))
            code = 2 if preserved and result['remaining'] is not None else 1
            Path(stop_file).with_suffix('.result').write_text(str(code), encoding='ascii')


_host: Optional[CollectorHost] = None


def get_collector_host() -> CollectorHost:
    global _host
    if _host is None:
        _host = CollectorHost()
    return _host
