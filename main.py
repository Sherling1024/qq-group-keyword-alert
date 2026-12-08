"""QQ 群消息关键词提醒 —— 启动入口。"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _enable_dpi() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass


def _ensure_dependency() -> bool:
    try:
        import websockets  # noqa: F401
    except ImportError:
        message = (
            "缺少依赖：websockets\n\n"
            "请双击运行「安装依赖.bat」，或在命令行执行：\n"
            "    py -3 -m pip install websockets"
        )
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("缺少依赖", message)
            root.destroy()
        except Exception:  # noqa: BLE001
            print(message)
        return False
    return True


def main() -> int:
    _enable_dpi()
    if not _ensure_dependency():
        return 1

    import tkinter as tk

    from qq_alert import config as cfgmod
    from qq_alert.gui import App

    cfgmod.ensure_dirs()
    cfg = cfgmod.load_config()
    root = tk.Tk()
    App(root, cfg)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
