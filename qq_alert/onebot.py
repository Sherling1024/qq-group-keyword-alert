"""OneBot 11 协议接入：连接 NapCat / LLOneBot，接收群聊与私聊消息事件。

支持两种模式：
  client —— 本工具作为 WebSocket 客户端，主动连接协议端（NapCat 的 WS 服务端）
  server —— 本工具作为 WebSocket 服务端（反向 WS），由 NapCat 主动连过来
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Callable, Optional

import websockets
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import serve as ws_serve

from .rules import Message

MAX_FRAME = 16 * 1024 * 1024  # NapCat 的合并转发等消息可能很大

_SEGMENT_LABELS = {
    "image": "[图片]",
    "face": "[表情]",
    "mface": "[表情]",
    "record": "[语音]",
    "video": "[视频]",
    "file": "[文件]",
    "json": "[卡片]",
    "xml": "[卡片]",
    "forward": "[合并转发]",
    "markdown": "[卡片]",
    "light_app": "[小程序]",
    "poke": "[戳一戳]",
}

# 状态：connecting / listening / connected / error / stopped
StatusCallback = Callable[[str, str], None]
MessageCallback = Callable[[Message], None]


def extract_text(message) -> str:
    """把 OneBot 消息段数组拼成可读文本。"""
    if isinstance(message, str):
        return message
    if not isinstance(message, list):
        return ""
    parts: list[str] = []
    for seg in message:
        if not isinstance(seg, dict):
            continue
        seg_type = str(seg.get("type") or "")
        data = seg.get("data") or {}
        if seg_type == "text":
            parts.append(str(data.get("text", "")))
        elif seg_type == "at":
            name = data.get("name") or data.get("qq") or ""
            parts.append("@" + str(name))
        elif seg_type == "reply":
            continue
        elif seg_type in _SEGMENT_LABELS:
            parts.append(_SEGMENT_LABELS[seg_type])
        elif seg_type:
            parts.append(f"[{seg_type}]")
    return "".join(parts)


def _to_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def parse_event(data: dict) -> Optional[Message]:
    """把 OneBot 事件转成 Message；非消息事件返回 None。"""
    if not isinstance(data, dict):
        return None
    if data.get("post_type") != "message":
        return None
    chat_type = data.get("message_type")
    if chat_type not in ("group", "private"):
        return None
    sender = data.get("sender") or {}
    sender_name = (
        str(sender.get("card") or "").strip()
        or str(sender.get("nickname") or "").strip()
        or str(data.get("user_id") or "")
    )
    text = extract_text(data.get("message"))
    if not text and isinstance(data.get("raw_message"), str):
        text = data["raw_message"]
    if chat_type == "private":
        user_id = _to_int(data.get("user_id"), -1)
        if user_id < 0:
            return None
        return Message(
            group_id=0,
            group_name="私聊",
            user_id=user_id,
            sender_name=sender_name,
            text=text,
            raw=str(data.get("raw_message") or text),
            message_id=data.get("message_id"),
            self_id=_to_int(data.get("self_id")),
            chat_type="private",
        )
    group_id = _to_int(data.get("group_id"), -1)
    if group_id < 0:
        return None
    return Message(
        group_id=group_id,
        group_name=str(data.get("group_name") or "").strip() or str(group_id),
        user_id=_to_int(data.get("user_id")),
        sender_name=sender_name,
        text=text,
        raw=str(data.get("raw_message") or text),
        message_id=data.get("message_id"),
        self_id=_to_int(data.get("self_id")),
    )


class OneBotRunner(threading.Thread):
    """在后台线程里跑 asyncio 事件循环，负责连接与重连。"""

    def __init__(
        self,
        settings: dict,
        on_message: MessageCallback,
        on_status: StatusCallback,
        name: str = "onebot",
    ):
        super().__init__(daemon=True, name=name)
        self.settings = dict(settings or {})
        self.on_message = on_message
        self.on_status = lambda state, detail="": on_status(state, detail)
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._task: Optional[asyncio.Task] = None
        self._stop_event = threading.Event()

    # ---- 线程入口 ---------------------------------------------------
    def run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._task = self._loop.create_task(self._main())
            self._loop.run_until_complete(self._task)
        except asyncio.CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001 - 兜底避免线程静默退出
            self._status("error", f"{type(exc).__name__}: {exc}")
        finally:
            try:
                self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            except Exception:  # noqa: BLE001
                pass
            self._loop.close()
            self._status("stopped")

    def stop(self) -> None:
        self._stop_event.set()
        loop = self._loop
        if loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(self._cancel)
            except RuntimeError:
                pass

    def _cancel(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()

    # ---- 内部 -------------------------------------------------------
    def _status(self, state: str, detail: str = "") -> None:
        try:
            self.on_status(state, detail)
        except Exception:  # noqa: BLE001 - 回调异常不能影响连接
            pass

    async def _main(self) -> None:
        if self.settings.get("mode") == "server":
            await self._serve()
        else:
            await self._connect_forever()

    def _headers(self) -> dict[str, str] | None:
        token = str(self.settings.get("token") or "").strip()
        return {"Authorization": f"Bearer {token}"} if token else None

    async def _connect_forever(self) -> None:
        url = str(self.settings.get("url") or "ws://127.0.0.1:3001").strip()
        backoff = 1.0
        while not self._stop_event.is_set():
            self._status("connecting", url)
            connected_at: Optional[float] = None
            try:
                async with ws_connect(
                    url,
                    additional_headers=self._headers(),
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=MAX_FRAME,
                    proxy=None,
                    open_timeout=10,
                    close_timeout=3,
                ) as ws:
                    connected_at = time.monotonic()
                    self._status("connected", url)
                    async for raw in ws:
                        self._handle(raw)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                if self._stop_event.is_set():
                    break
                self._status("error", self._friendly_error(exc))
            if self._stop_event.is_set():
                break
            # 只有稳定连接过 5 秒才重置退避；token 错误这类秒断的情况会逐渐拉长间隔
            if connected_at is not None and time.monotonic() - connected_at >= 5:
                backoff = 1.0
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)

    async def _serve(self) -> None:
        host = str(self.settings.get("host") or "127.0.0.1")
        port = _to_int(self.settings.get("port"), 3999)
        expected_path = str(self.settings.get("path") or "/onebot")
        token = str(self.settings.get("token") or "").strip()
        self._status("connecting", f"ws://{host}:{port}{expected_path}")

        async def handler(ws) -> None:
            if not self._authorize(ws, expected_path, token):
                await ws.close(code=1008, reason="unauthorized")
                return
            self._status("connected", f"{host}:{port}")
            try:
                async for raw in ws:
                    self._handle(raw)
            except websockets.ConnectionClosed:
                pass
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._status("listening", f"ws://{host}:{port}{expected_path}")

        try:
            async with ws_serve(
                handler,
                host,
                port,
                max_size=MAX_FRAME,
                ping_interval=20,
                ping_timeout=20,
            ):
                self._status("listening", f"ws://{host}:{port}{expected_path}")
                await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise
        except OSError as exc:
            self._status("error", f"端口 {port} 无法监听：{exc}")
            await asyncio.sleep(3)

    def _authorize(self, ws, expected_path: str, token: str) -> bool:
        request = getattr(ws, "request", None)
        path = getattr(request, "path", "") if request is not None else ""
        # 允许带查询参数，如 /onebot?access_token=xxx
        base = path.split("?", 1)[0]
        if expected_path and expected_path != "/" and base and base != expected_path:
            return False
        if not token:
            return True
        if "access_token=" in path:
            from urllib.parse import unquote

            if unquote(path.split("access_token=", 1)[1].split("&")[0]) == token:
                return True
        headers = getattr(request, "headers", None) if request is not None else None
        auth = (headers.get("Authorization") if headers else "") or ""
        return auth.strip() in (f"Bearer {token}", f"bearer {token}", token)

    def _handle(self, raw) -> None:
        if isinstance(raw, (bytes, bytearray)):
            raw = bytes(raw).decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return
        if not isinstance(data, dict):
            return
        if data.get("status") == "failed":
            message = str(data.get("message") or data.get("wording") or "")
            if "token" in message.lower() or data.get("retcode") in (1403, 1404):
                self._status(
                    "error",
                    "NapCat 要求 Token：把 NapCat 网络配置里这一项的 Token 填到上方 Token 栏",
                )
            else:
                self._status("error", f"NapCat 返回错误：{message}")
            return
        msg = parse_event(data)
        if msg is None:
            return
        try:
            self.on_message(msg)
        except Exception:  # noqa: BLE001 - 界面回调异常不影响接收
            pass

    def _friendly_error(self, exc: Exception) -> str:
        name = type(exc).__name__
        text = str(exc)
        if isinstance(exc, ConnectionRefusedError):
            return "连接被拒绝：NapCat 的 WebSocket 服务没启动，或地址/端口不对"
        if isinstance(exc, TimeoutError) or "timed out" in text.lower():
            return "连接超时：检查 NapCat 是否在运行、地址端口是否填写正确"
        if isinstance(exc, asyncio.InvalidStateError):
            return text
        return f"{name}: {text}" if text else name
