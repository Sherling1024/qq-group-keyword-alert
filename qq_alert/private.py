"""私聊消息：默认全部提醒、机器人标记与推送回声抑制。"""

from __future__ import annotations

import threading
import time
from typing import Any, Iterable, Optional

from .rules import Alert, Message

PRIVATE_RULE_ID = "__private__"
PRIVATE_RULE_NAME = "私聊全部"
DEFAULT_BOTS: tuple[str, ...] = ("DSH", "DSH-classmate")
ECHO_WINDOW_SEC = 60.0


def parse_bot_list(value: Any) -> list[str]:
    """把机器人名单解析成字符串列表（支持列表或逗号分隔的字符串）。"""
    if value is None:
        return []
    if isinstance(value, str):
        items = value.replace("，", ",").split(",")
    elif isinstance(value, (list, tuple, set)):
        items = [str(item) for item in value]
    else:
        items = [str(value)]
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def is_bot_sender(msg: Message, bots: Iterable[str] | None = None) -> bool:
    """按发送者昵称（忽略大小写）或 QQ 号判断是不是机器人账号。"""
    entries = [str(b).strip() for b in (bots if bots is not None else DEFAULT_BOTS)]
    if not entries:
        return False
    name = str(getattr(msg, "sender_name", "") or "").strip().casefold()
    uid = str(getattr(msg, "user_id", "") or "")
    for entry in entries:
        if not entry:
            continue
        if entry.casefold() == name or entry == uid:
            return True
    return False


def make_private_alert(msg: Message) -> Alert:
    """私聊消息不走关键词规则，直接生成一条“全部私聊”提醒。"""
    return Alert(
        rule_id=PRIVATE_RULE_ID,
        rule_name=PRIVATE_RULE_NAME,
        message=msg,
        matched=[],
        popup=True,
        ts=msg.ts,
    )


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").split())


class EchoSuppressor:
    """记录本工具经 DSH-im 推出去的文本，忽略随后回来的同内容私聊。

    私聊提醒会通过 QQ 机器人发回给用户，而用户的 NapCat 又会把这条
    “机器人发来的私聊”送回本工具；若不拦截，就会自己推给自己无限循环。
    这里只按“最近成功推送过的文本”比对，不屏蔽机器人其他正常消息。
    """

    def __init__(self, window_sec: float = ECHO_WINDOW_SEC) -> None:
        self.window_sec = max(1.0, float(window_sec))
        self._lock = threading.Lock()
        self._recent: list[tuple[float, str]] = []

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_sec
        self._recent = [(ts, text) for ts, text in self._recent if ts >= cutoff]

    def record(self, text: str, ts: Optional[float] = None) -> None:
        """推送成功后登记文本（线程安全）。"""
        key = _normalize_text(text)
        if not key:
            return
        now = time.time() if ts is None else float(ts)
        with self._lock:
            self._prune(now)
            self._recent.append((now, key))

    def is_echo(self, text: str, ts: Optional[float] = None) -> bool:
        """判断一条收到的私聊是不是本工具推送的回声。"""
        key = _normalize_text(text)
        if len(key) < 8:
            return False
        now = time.time() if ts is None else float(ts)
        with self._lock:
            self._prune(now)
            for _, pushed in self._recent:
                if key == pushed or key in pushed or pushed in key:
                    return True
        return False

    def clear(self) -> None:
        with self._lock:
            self._recent.clear()
