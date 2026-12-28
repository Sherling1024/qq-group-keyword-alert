"""命中后通过 DSH-im 主动投递把消息转发到 QQ。

配置放在项目根目录的 push.json（可选文件，不随仓库分发），缺失或未启用时
静默跳过。推送在后台线程串行进行，失败只写 logs/push-YYYYMMDD.log，绝不
影响本地响铃/弹窗和界面响应。
"""

from __future__ import annotations

import json
import queue
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

from .notify import format_alert_line

PUSH_CONFIG_NAME = "push.json"
DEFAULT_ENDPOINT = "http://127.0.0.1:3080/api/dsh-im/delivery/messages"
DEFAULT_TIMEOUT = 5.0


def load_push_config(base_dir: Path | str) -> dict[str, Any]:
    """读取 push.json，缺省/损坏时返回未启用配置。"""
    path = Path(base_dir) / PUSH_CONFIG_NAME
    raw: Any = {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    try:
        timeout = float(raw.get("timeout_sec") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    return {
        "enabled": bool(raw.get("enabled", False)),
        "endpoint": str(raw.get("endpoint") or DEFAULT_ENDPOINT).strip() or DEFAULT_ENDPOINT,
        "botId": str(raw.get("botId") or "").strip(),
        "targetId": str(raw.get("targetId") or "").strip(),
        "timeout_sec": max(1.0, min(30.0, timeout)),
    }


def format_push_text(alert) -> str:
    """推送正文：与本地命中日志同一格式，正文摘要限 200 字。"""
    return format_alert_line(alert)


def post_delivery(cfg: dict[str, Any], text: str) -> tuple[bool, str]:
    """POST 到 DSH-im 投递接口，返回 (是否成功, 说明)。"""
    payload = json.dumps(
        {"botId": cfg["botId"], "targetId": cfg["targetId"], "text": text},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        cfg["endpoint"],
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=float(cfg["timeout_sec"])) as response:
            body = response.read().decode("utf-8", "replace")
            if 200 <= response.status < 300:
                return True, f"HTTP {response.status}"
            return False, f"HTTP {response.status} {body[:200]}".strip()
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001
            detail = ""
        return False, f"HTTP {error.code} {detail}".strip()
    except Exception as error:  # noqa: BLE001 - 推送失败不能影响主流程
        return False, f"{type(error).__name__}: {error}"


class PushNotifier:
    """后台串行推送器：send() 立即返回，不阻塞界面线程。"""

    def __init__(
        self,
        base_dir: Path | str,
        log_dir: Path | str,
        echo=None,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.log_dir = Path(log_dir)
        self.echo = echo
        self._queue: "queue.Queue[tuple[Any, dict[str, Any]]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def send(self, alert) -> None:
        """命中时调用：配置不完整或未启用时直接跳过。"""
        cfg = load_push_config(self.base_dir)
        if not cfg["enabled"] or not cfg["botId"] or not cfg["targetId"]:
            return
        self._ensure_worker()
        self._queue.put((alert, cfg))

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self._run,
                name="qq-push",
                daemon=True,
            )
            self._thread.start()

    def _run(self) -> None:
        while True:
            alert, cfg = self._queue.get()
            try:
                self.deliver(alert, cfg)
            except Exception:  # noqa: BLE001 - 后台线程绝不能死
                pass
            finally:
                self._queue.task_done()

    def deliver(self, alert, cfg: dict[str, Any]) -> tuple[bool, str]:
        """执行一次推送并写日志，返回 (是否成功, 说明)。"""
        text = format_push_text(alert)
        ok, detail = post_delivery(cfg, text)
        if ok and self.echo is not None:
            # 推送成功后登记文本，随后从机器人私聊回来的同内容消息会被当成回声忽略
            self.echo.record(text)
        self._write_log(ok, detail, text)
        return ok, detail

    def _write_log(self, ok: bool, detail: str, text: str) -> None:
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            path = self.log_dir / f"push-{time.strftime('%Y%m%d')}.log"
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            line = f"[{stamp}] {'OK' if ok else 'FAIL'} {detail} | {text}\n"
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass
