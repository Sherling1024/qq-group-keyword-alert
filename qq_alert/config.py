"""配置读写：config.json 的默认值、合并与校验。"""

from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from .private import parse_bot_list


def _resolve_base_dir() -> Path:
    """源码运行时是项目根目录；PyInstaller 冻结后是可执行文件所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _resolve_data_dir(base_dir: Path) -> Path:
    """数据目录：可用环境变量覆盖，其次冻结版放 %APPDATA%\\QQAlert，源码版放项目根目录。"""
    env = os.environ.get("QQALERT_DATA_DIR", "").strip()
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        appdata = os.environ.get("APPDATA", "").strip()
        root = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return root / "QQAlert"
    return base_dir


# 项目根目录（main.py 所在目录；冻结后为 exe 所在目录）
BASE_DIR = _resolve_base_dir()
# 配置、日志、声音等可写数据所在目录
DATA_DIR = _resolve_data_dir(BASE_DIR)
CONFIG_PATH = DATA_DIR / "config.json"
LOG_DIR = DATA_DIR / "logs"
SOUND_DIR = DATA_DIR / "sounds"

APP_NAME = "QQ 群消息提醒"

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "connection": {
        # client = 主动连接 NapCat 的 WebSocket 服务端
        # server = 反向 WebSocket，NapCat 主动连到本工具
        "mode": "client",
        "url": "ws://127.0.0.1:3001",
        "token": "",
        "host": "127.0.0.1",
        "port": 3999,
        "path": "/onebot",
        "auto_start": True,
    },
    "alert": {
        "sound_enabled": True,
        "sound_file": "",          # 留空 = 内置提示音
        "sound_repeat": 3,
        "popup": True,
        "log_to_file": True,
    },
    "private": {
        # 私聊消息默认全部提醒（不按关键词过滤），含机器人发来的私聊
        "enabled": True,
        # 机器人标记名单：可填发送者昵称（忽略大小写）或 QQ 号
        "bots": ["DSH", "DSH-classmate"],
    },
    "onboarding": {
        # 首次启动上手向导是否走完/被跳过；完成后不再自动弹出
        "done": False,
    },
    "rules": [],
}


def default_config() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_CONFIG)


def _deep_merge(base: dict, override: dict) -> dict:
    """把 override 合并进 base 的副本，只合并 dict，其他类型直接覆盖。"""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _as_int_list(value: Any) -> list[int]:
    """群号兼容 "123, 456" / [123, "456"] / 123 等写法。"""
    if value is None:
        return []
    if isinstance(value, (int, str)):
        value = [value]
    out: list[int] = []
    for item in value:
        for piece in str(item).replace("，", ",").split(","):
            piece = piece.strip()
            if piece.isdigit():
                out.append(int(piece))
    # 去重并保持顺序
    seen: set[int] = set()
    return [x for x in out if not (x in seen or seen.add(x))]


def parse_group_ids(value: Any) -> list[int]:
    """把 "123,456" / [123, "456"] 解析成群号列表（供界面调用）。"""
    return _as_int_list(value)


def normalize_config(cfg: dict) -> dict:
    """把外部编辑过的 JSON 收敛到合法范围内，避免报错。"""
    cfg = _deep_merge(default_config(), cfg if isinstance(cfg, dict) else {})

    conn = cfg["connection"]
    if conn.get("mode") not in ("client", "server"):
        conn["mode"] = "client"
    conn["url"] = str(conn.get("url") or "ws://127.0.0.1:3001").strip()
    conn["token"] = str(conn.get("token") or "").strip()
    conn["host"] = str(conn.get("host") or "127.0.0.1").strip()
    conn["path"] = str(conn.get("path") or "/onebot").strip() or "/onebot"
    conn["auto_start"] = bool(conn.get("auto_start", True))
    try:
        conn["port"] = int(conn.get("port") or 3999)
    except (TypeError, ValueError):
        conn["port"] = 3999
    if not (1 <= conn["port"] <= 65535):
        conn["port"] = 3999

    alert = cfg["alert"]
    alert["sound_enabled"] = bool(alert.get("sound_enabled", True))
    alert["popup"] = bool(alert.get("popup", True))
    alert["log_to_file"] = bool(alert.get("log_to_file", True))
    alert["sound_file"] = str(alert.get("sound_file") or "").strip()
    try:
        alert["sound_repeat"] = max(0, min(20, int(alert.get("sound_repeat") or 3)))
    except (TypeError, ValueError):
        alert["sound_repeat"] = 3

    private = cfg["private"]
    private["enabled"] = bool(private.get("enabled", True))
    private["bots"] = parse_bot_list(private.get("bots"))

    onboarding = cfg["onboarding"]
    onboarding["done"] = bool(onboarding.get("done", False))

    rules = []
    for raw in cfg.get("rules") or []:
        if not isinstance(raw, dict):
            continue
        rules.append(normalize_rule(raw))
    cfg["rules"] = rules
    return cfg


def normalize_rule(raw: dict) -> dict:
    from .rules import new_rule_dict

    rule = _deep_merge(new_rule_dict(), raw)
    rule["id"] = str(rule.get("id") or "").strip() or _new_id()
    rule["name"] = str(rule.get("name") or "未命名规则").strip() or "未命名规则"
    rule["enabled"] = bool(rule.get("enabled", True))
    rule["popup"] = bool(rule.get("popup", True))
    rule["regex"] = bool(rule.get("regex", False))
    rule["case_sensitive"] = bool(rule.get("case_sensitive", False))
    rule["group_mode"] = "exclude" if rule.get("group_mode") == "exclude" else "include"
    rule["match"] = "all" if rule.get("match") == "all" else "any"
    rule["scope"] = "window" if rule.get("scope") == "window" else "message"
    rule["groups"] = _as_int_list(rule.get("groups"))
    rule["terms"] = [str(t).strip() for t in (rule.get("terms") or []) if str(t).strip()]
    rule["exclude"] = [str(t).strip() for t in (rule.get("exclude") or []) if str(t).strip()]
    for key, default, lo, hi in (
        ("window_sec", 60, 5, 86400),
        ("cooldown_sec", 10, 0, 86400),
    ):
        try:
            val = int(rule.get(key, default))
        except (TypeError, ValueError):
            val = default
        rule[key] = max(lo, min(hi, val))
    return rule


def _new_id() -> str:
    import uuid

    return uuid.uuid4().hex[:12]


def load_config(path: Path | str | None = None) -> dict:
    """读取配置；文件损坏时备份并回退到默认配置。"""
    path = Path(path) if path is not None else CONFIG_PATH
    if not path.exists():
        cfg = normalize_config(default_config())
        save_config(cfg, path)
        return cfg
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        try:
            backup = path.with_suffix(f".broken-{time.strftime('%Y%m%d%H%M%S')}.json")
            shutil.copy2(path, backup)
        except OSError:
            pass
        cfg = normalize_config(default_config())
        save_config(cfg, path)
        return cfg
    return normalize_config(data)


def save_config(cfg: dict, path: Path | str | None = None) -> None:
    """原子写入，避免程序崩溃时留下半个文件。"""
    path = Path(path) if path is not None else CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(tmp, path)


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    SOUND_DIR.mkdir(parents=True, exist_ok=True)
