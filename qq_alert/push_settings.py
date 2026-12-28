"""QQ 推送（DSH-im 主动投递）可视化设置对话框。

读写与 config.json 同目录的 push.json；缺失时显示默认值，保存时才创建文件。
"""

from __future__ import annotations

import json
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from . import config as cfgmod
from .push import (
    DEFAULT_ENDPOINT,
    DEFAULT_TIMEOUT,
    PUSH_CONFIG_NAME,
    load_push_config,
    post_delivery,
)


class PushSettingsDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, base_dir: Path | str) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir)
        self.title("QQ 推送设置（DSH-im）")
        self.resizable(False, False)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        cfg = load_push_config(self.base_dir)
        self.var_enabled = tk.BooleanVar(value=cfg["enabled"])
        self.var_endpoint = tk.StringVar(value=cfg["endpoint"])
        self.var_bot = tk.StringVar(value=cfg["botId"])
        self.var_target = tk.StringVar(value=cfg["targetId"])
        self.var_timeout = tk.StringVar(value=str(cfg["timeout_sec"]))

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)

        ttk.Checkbutton(
            body,
            text="命中规则和私聊消息时，同时通过 QQ 机器人发给我",
            variable=self.var_enabled,
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))

        rows = (
            ("投递地址", self.var_endpoint, 52),
            ("机器人 botId", self.var_bot, 30),
            ("接收目标 targetId", self.var_target, 30),
            ("超时（秒）", self.var_timeout, 8),
        )
        for index, (label, var, width) in enumerate(rows, start=1):
            ttk.Label(body, text=label).grid(row=index, column=0, sticky="e", padx=(0, 8), pady=4)
            ttk.Entry(body, textvariable=var, width=width).grid(
                row=index, column=1, columnspan=2, sticky="w", pady=4
            )

        ttk.Label(
            body,
            text=(
                "投递地址默认指向运行中的 DSH Web（如 http://127.0.0.1:3080/api/dsh-im/delivery/messages）。\n"
                "botId / targetId 可在 DSH 的 dsh-im 配置或对应资料里找到；两项都填才会真正推送。\n"
                "保存后立即生效，无需重启工具。"
            ),
            style="Hint.TLabel",
            justify="left",
        ).grid(row=5, column=0, columnspan=3, sticky="w", pady=(8, 10))

        buttons = ttk.Frame(body)
        buttons.grid(row=6, column=0, columnspan=3, sticky="ew")
        ttk.Button(buttons, text="保存", style="Accent.TButton", command=self._save).pack(side="left")
        ttk.Button(buttons, text="发送测试消息", command=self._test_send).pack(side="left", padx=8)
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right")

        self.status = ttk.Label(body, text="", style="Hint.TLabel")
        self.status.grid(row=7, column=0, columnspan=3, sticky="w", pady=(8, 0))

        self.update_idletasks()
        try:
            self.geometry(f"+{parent.winfo_rootx() + 80}+{parent.winfo_rooty() + 60}")
        except tk.TclError:
            pass
        self.grab_set()
        if not self.var_enabled.get() and not self.var_bot.get() and not self.var_target.get():
            self.status.configure(text="未启用。勾选后填写 botId 和 targetId 并保存即可。")

    def _form_cfg(self) -> dict:
        try:
            timeout = max(1.0, min(30.0, float(self.var_timeout.get().strip() or DEFAULT_TIMEOUT)))
        except ValueError:
            timeout = DEFAULT_TIMEOUT
        return {
            "enabled": bool(self.var_enabled.get()),
            "endpoint": self.var_endpoint.get().strip() or DEFAULT_ENDPOINT,
            "botId": self.var_bot.get().strip(),
            "targetId": self.var_target.get().strip(),
            "timeout_sec": timeout,
        }

    def _save(self) -> bool:
        cfg = self._form_cfg()
        if cfg["enabled"] and (not cfg["botId"] or not cfg["targetId"]):
            messagebox.showwarning("信息不完整", "启用推送需要同时填写 botId 和 targetId。", parent=self)
            return False
        path = self.base_dir / PUSH_CONFIG_NAME
        tmp = path.with_suffix(".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(path)
        except OSError as error:
            messagebox.showerror("保存失败", f"无法写入 {path}：{error}", parent=self)
            return False
        self.status.configure(text=f"已保存到 {path}")
        return True

    def _test_send(self) -> None:
        if not self._save():
            return
        cfg = self._form_cfg()
        if not cfg["enabled"]:
            self.status.configure(text="推送未启用，先勾选启用再测试。")
            return
        self.status.configure(text="正在发送测试消息…")
        self.update_idletasks()
        ok, detail = post_delivery(cfg, "QQ 消息提醒工具：这是一条推送测试消息。")
        if ok:
            self.status.configure(text=f"测试消息已发送（{detail}）。")
            messagebox.showinfo("发送成功", f"测试消息已发送（{detail}）。", parent=self)
        else:
            self.status.configure(text=f"发送失败：{detail}")
            messagebox.showerror("发送失败", detail, parent=self)


def open_push_settings(parent: tk.Misc, base_dir: Path | str | None = None) -> PushSettingsDialog:
    return PushSettingsDialog(parent, base_dir if base_dir is not None else cfgmod.CONFIG_PATH.parent)
