"""提醒动作：响铃（系统蜂鸣 / 自定义 WAV）与命中日志。"""

from __future__ import annotations

import threading
import time
import wave
from pathlib import Path
from typing import Optional

try:  # Windows 专用
    import winsound
except ImportError:  # pragma: no cover - 非 Windows 平台仅用于测试
    winsound = None  # type: ignore[assignment]

# 内置提示音：三声上行，再补一声，容易从环境噪音里分辨出来
DEFAULT_MELODY: tuple[tuple[int, int], ...] = (
    (988, 160),
    (1319, 160),
    (1568, 200),
    (0, 90),
    (1319, 160),
    (1568, 220),
)


def _wav_duration(path: str) -> Optional[float]:
    try:
        with wave.open(path, "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate() or 1
            return frames / float(rate)
    except (wave.Error, OSError, EOFError):
        return None


class SoundPlayer:
    """可打断的响铃线程：新提醒会覆盖旧提醒，点“停止响铃”立即静音。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def playing(self) -> bool:
        thread = self._thread
        return bool(thread and thread.is_alive())

    def play(self, wav_path: str = "", repeats: int = 3) -> None:
        if winsound is None:  # 非 Windows 环境下静默跳过
            return
        self.stop()
        repeat = max(1, min(20, int(repeats or 1)))
        stop = threading.Event()
        with self._lock:
            self._stop = stop
            self._thread = threading.Thread(
                target=self._run,
                args=(wav_path, repeat, stop),
                daemon=True,
                name="alert-sound",
            )
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            thread = self._thread
        if winsound is not None:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except RuntimeError:
                pass
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.5)

    def _run(self, wav_path: str, repeats: int, stop: threading.Event) -> None:
        path = Path(wav_path) if wav_path else None
        if path is not None and not path.is_file():
            path = None
        for _ in range(repeats):
            if stop.is_set():
                return
            if path is not None:
                try:
                    winsound.PlaySound(
                        str(path), winsound.SND_FILENAME | winsound.SND_ASYNC
                    )
                except RuntimeError:
                    return
                wait = _wav_duration(str(path)) or 1.5
                if stop.wait(wait):
                    try:
                        winsound.PlaySound(None, winsound.SND_PURGE)
                    except RuntimeError:
                        pass
                    return
            else:
                for freq, duration in DEFAULT_MELODY:
                    if stop.is_set():
                        return
                    if freq <= 0:
                        if stop.wait(duration / 1000.0):
                            return
                        continue
                    try:
                        winsound.Beep(freq, duration)
                    except RuntimeError:
                        # 部分虚拟机/无声卡环境不支持 Beep
                        return
                    time.sleep(0.01)
            if stop.wait(0.4):
                return


def format_alert_line(alert) -> str:
    msg = alert.message
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(alert.ts))
    if getattr(msg, "chat_type", "group") == "private":
        tag = "私聊·机器人" if getattr(msg, "is_bot", False) else "私聊"
        return (
            f"[{stamp}] [{tag}] {msg.sender_name}({msg.user_id}): "
            f"{msg.preview(200)}"
        )
    group = f"{msg.group_name}({msg.group_id})" if msg.group_name != str(msg.group_id) else str(msg.group_id)
    return (
        f"[{stamp}] [{alert.rule_name}] 群 {group} | {msg.sender_name}: "
        f"{msg.preview(200)} | 命中: {alert.matched_text}"
    )


class AlertLogger:
    """按天追加写入 logs/alerts-YYYYMMDD.log，方便事后回看。"""

    def __init__(self, log_dir: Path | str, enabled: bool = True):
        self.log_dir = Path(log_dir)
        self.enabled = enabled
        self.last_path: Optional[Path] = None

    def write(self, alert) -> Optional[Path]:
        if not self.enabled:
            return None
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            path = self.log_dir / f"alerts-{time.strftime('%Y%m%d')}.log"
            with path.open("a", encoding="utf-8") as handle:
                handle.write(format_alert_line(alert) + "\n")
            self.last_path = path
            return path
        except OSError:
            return None
