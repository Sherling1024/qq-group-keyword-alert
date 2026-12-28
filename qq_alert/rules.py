"""消息匹配引擎：词条、组合（同一时间窗内）、正则、群过滤、冷却。"""

from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Deque, Iterable


@dataclass
class Message:
    """一条归一化后的消息（群聊或私聊）。"""

    group_id: int
    group_name: str
    user_id: int
    sender_name: str
    text: str
    raw: str
    message_id: Any
    ts: float = field(default_factory=time.time)
    self_id: int = 0
    chat_type: str = "group"       # group=群聊 / private=私聊
    is_bot: bool = False           # 私聊发送者是否命中机器人名单

    @property
    def is_private(self) -> bool:
        return self.chat_type == "private"

    def preview(self, limit: int = 120) -> str:
        text = " ".join(self.text.split())
        return text if len(text) <= limit else text[:limit] + "…"


@dataclass
class Rule:
    id: str
    name: str
    enabled: bool = True
    groups: list[int] = field(default_factory=list)
    group_mode: str = "include"      # include=只提醒这些群 / exclude=这些群不提醒
    terms: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    match: str = "any"               # any=任一命中 / all=全部命中
    regex: bool = False
    case_sensitive: bool = False
    scope: str = "message"           # message=同一条消息 / window=时间窗内组合
    window_sec: int = 60
    cooldown_sec: int = 10
    popup: bool = True
    _patterns: list[re.Pattern] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        if self.group_mode not in ("include", "exclude"):
            self.group_mode = "include"
        if self.match not in ("any", "all"):
            self.match = "any"
        if self.scope not in ("message", "window"):
            self.scope = "message"
        flags = 0 if self.case_sensitive else re.IGNORECASE
        self._patterns = []
        for term in self.terms:
            if self.regex:
                try:
                    self._patterns.append(re.compile(term, flags))
                except re.error:
                    # 正则写错时退化为普通文本匹配，不影响其它规则
                    self._patterns.append(re.compile(re.escape(term), flags))
            else:
                self._patterns.append(re.compile(re.escape(term), flags))

    @classmethod
    def from_dict(cls, data: dict) -> "Rule":
        return cls(
            id=str(data.get("id", "")),
            name=str(data.get("name", "未命名规则")),
            enabled=bool(data.get("enabled", True)),
            groups=[int(g) for g in data.get("groups", []) if str(g).isdigit()],
            group_mode=str(data.get("group_mode", "include")),
            terms=[str(t) for t in data.get("terms", []) if str(t).strip()],
            exclude=[str(t) for t in data.get("exclude", []) if str(t).strip()],
            match=str(data.get("match", "any")),
            regex=bool(data.get("regex", False)),
            case_sensitive=bool(data.get("case_sensitive", False)),
            scope=str(data.get("scope", "message")),
            window_sec=int(data.get("window_sec", 60) or 60),
            cooldown_sec=int(data.get("cooldown_sec", 10) or 0),
            popup=bool(data.get("popup", True)),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "groups": list(self.groups),
            "group_mode": self.group_mode,
            "terms": list(self.terms),
            "exclude": list(self.exclude),
            "match": self.match,
            "regex": self.regex,
            "case_sensitive": self.case_sensitive,
            "scope": self.scope,
            "window_sec": self.window_sec,
            "cooldown_sec": self.cooldown_sec,
            "popup": self.popup,
        }

    # ---- 匹配 -------------------------------------------------------
    def group_allowed(self, group_id: int) -> bool:
        if not self.groups:
            return True
        inside = int(group_id) in self.groups
        return inside if self.group_mode == "include" else not inside

    def _find(self, text: str) -> list[str]:
        """返回命中的词条列表（保持规则里的顺序）。"""
        hits = []
        for term, pattern in zip(self.terms, self._patterns):
            if pattern.search(text):
                hits.append(term)
        return hits

    def _excluded(self, text: str) -> bool:
        return any(
            re.search(re.escape(word), text, 0 if self.case_sensitive else re.IGNORECASE)
            for word in self.exclude
        )

    def evaluate(self, text: str) -> list[str] | None:
        """对一段文本做匹配；命中返回命中词条，否则 None。"""
        if not self.terms:
            return None
        if self.exclude and self._excluded(text):
            return None
        hits = self._find(text)
        if not hits:
            return None
        if self.match == "all" and len(hits) < len(self.terms):
            return None
        return hits

    def summary(self, limit: int = 28) -> str:
        joiner = " + " if self.match == "all" else " / "
        text = joiner.join(self.terms)
        if self.regex:
            text = "正则: " + text
        return text if len(text) <= limit else text[:limit] + "…"


@dataclass
class Alert:
    """一次命中，交给界面层处理。"""

    rule_id: str
    rule_name: str
    message: Message
    matched: list[str]
    popup: bool = True
    ts: float = field(default_factory=time.time)

    @property
    def matched_text(self) -> str:
        return " + ".join(self.matched)


class Engine:
    """有状态的匹配器：时间窗组合需要缓存最近消息。"""

    MAX_BUFFER = 60          # 每个 (规则, 群) 最多缓存的消息条数
    MAX_ALERTS = 8           # 单条消息最多触发几个规则

    def __init__(self, rules: Iterable[Rule] | None = None):
        self.rules: list[Rule] = []
        self._buffers: dict[tuple[str, int], Deque[tuple[float, str]]] = defaultdict(deque)
        self._last_alert: dict[tuple[str, int], float] = {}
        self.set_rules(rules or [])

    def set_rules(self, rules: Iterable[Rule]) -> None:
        self.rules = [r for r in rules if isinstance(r, Rule)]
        self._buffers.clear()
        self._last_alert.clear()

    def check(self, msg: Message) -> list[Alert]:
        """返回该消息触发的提醒（可能为空或多条）。"""
        alerts: list[Alert] = []
        for rule in self.rules:
            if len(alerts) >= self.MAX_ALERTS:
                break
            if not rule.enabled or not rule.terms:
                continue
            if not rule.group_allowed(msg.group_id):
                continue
            hit = self._evaluate_rule(rule, msg)
            if not hit:
                continue
            key = (rule.id, msg.group_id)
            last = self._last_alert.get(key)
            if last is not None and msg.ts - last < rule.cooldown_sec:
                continue
            self._last_alert[key] = msg.ts
            alerts.append(
                Alert(
                    rule_id=rule.id,
                    rule_name=rule.name,
                    message=msg,
                    matched=hit,
                    popup=rule.popup,
                    ts=msg.ts,
                )
            )
        return alerts

    def _evaluate_rule(self, rule: Rule, msg: Message) -> list[str] | None:
        if rule.scope == "window":
            key = (rule.id, msg.group_id)
            buf = self._buffers[key]
            cutoff = msg.ts - rule.window_sec
            while buf and buf[0][0] < cutoff:
                buf.popleft()
            buf.append((msg.ts, msg.text))
            while len(buf) > self.MAX_BUFFER:
                buf.popleft()
            joined = "\n".join(text for _, text in buf)
            hit = rule.evaluate(joined)
            if hit:
                buf.clear()
            return hit
        return rule.evaluate(msg.text)

    def reset_state(self) -> None:
        self._buffers.clear()
        self._last_alert.clear()


def new_rule_dict() -> dict:
    import uuid

    return {
        "id": uuid.uuid4().hex[:12],
        "name": "新规则",
        "enabled": True,
        "groups": [],
        "group_mode": "include",
        "terms": [],
        "exclude": [],
        "match": "any",
        "regex": False,
        "case_sensitive": False,
        "scope": "message",
        "window_sec": 60,
        "cooldown_sec": 10,
        "popup": True,
    }


def rules_from_config(cfg: dict) -> list[Rule]:
    return [Rule.from_dict(r) for r in cfg.get("rules") or [] if isinstance(r, dict)]
