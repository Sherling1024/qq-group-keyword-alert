"""首次启动上手向导：装 NapCat → 开 WebSocket → 填地址 → 建规则 →（main）推送设置。"""

from __future__ import annotations

import socket
import tkinter as tk
import webbrowser
from tkinter import ttk
from urllib.parse import urlsplit


def _check_tcp(url: str, timeout: float = 2.0) -> tuple[bool, str]:
    parts = urlsplit(url if "://" in url else "ws://" + url)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 3001
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, f"{host}:{port} 端口可达"
    except OSError as error:
        return False, f"连不上 {host}:{port}（{error}）"


class Wizard(tk.Toplevel):
    """模态向导；完成或跳过后把 onboarding.done 记为 True 并保存。"""

    def __init__(
        self,
        parent: tk.Misc,
        cfg: dict,
        save_cb,
        has_push: bool,
        apply_conn_cb=None,
        simulate_cb=None,
        open_push_cb=None,
    ) -> None:
        super().__init__(parent)
        self.parent = parent
        self.cfg = cfg
        self.save_cb = save_cb
        self.has_push = has_push
        self.apply_conn_cb = apply_conn_cb
        self.simulate_cb = simulate_cb
        self.open_push_cb = open_push_cb
        self.step = 0
        self.title("上手向导")
        self.resizable(False, False)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._skip)

        self._steps = [
            ("欢迎使用", self._build_welcome),
            ("第 1 步：安装并登录 NapCat", self._build_napcat),
            ("第 2 步：开启 WebSocket 服务", self._build_ws),
            ("第 3 步：建规则并测试提醒", self._build_rules),
        ]
        if self.has_push:
            self._steps.append(("第 4 步（可选）：QQ 推送", self._build_push))

        outer = ttk.Frame(self, padding=(20, 16))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        self.step_label = ttk.Label(outer, text="", style="Title.TLabel")
        self.step_label.grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.body = ttk.Frame(outer)
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.columnconfigure(0, weight=1)

        nav = ttk.Frame(outer)
        nav.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        self.btn_back = ttk.Button(nav, text="上一步", command=self._back)
        self.btn_back.pack(side="left")
        ttk.Button(nav, text="跳过", command=self._skip).pack(side="right")
        self.btn_next = ttk.Button(nav, text="下一步", style="Accent.TButton", command=self._next)
        self.btn_next.pack(side="right", padx=(0, 8))

        self.update_idletasks()
        try:
            self.geometry(f"560x430+{parent.winfo_rootx() + 160}+{parent.winfo_rooty() + 100}")
        except tk.TclError:
            pass
        self.grab_set()
        self._render()

    # ---------- 步骤内容 ----------
    def _clear(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()

    def _text(self, text: str, wraplength: int = 500) -> ttk.Label:
        label = ttk.Label(self.body, text=text, justify="left", wraplength=wraplength)
        label.pack(anchor="w", pady=(0, 6), fill="x")
        return label

    def _build_welcome(self) -> None:
        self._text(
            "这个工具通过 OneBot 协议读取 QQ 消息：群消息命中你设置的关键词时响铃、弹窗并记录；"
            "私聊消息默认全部提醒（包括 DSH 等机器人发来的私聊）。"
        )
        self._text(
            "接下来几步会带你准备 NapCat（QQ 协议端）、连上本工具、并建立第一条规则。"
            "不确定的地方可以随时点「跳过」，之后在主界面点「上手向导」重新打开。"
        )
        if self.has_push:
            self._text("你安装的是 main 版：还可以把命中提醒经 DSH-im 同步推送到手机 QQ。")

    def _build_napcat(self) -> None:
        self._text(
            "NapCat 负责登录你的 QQ 并把消息转成本工具能读的格式。\n"
            "1. 从下方链接下载并安装 NapCat（Windows 版）；\n"
            "2. 启动后用手机 QQ 扫码登录一个用于提醒的 QQ 号；\n"
            "3. 登录成功后它会打开 WebUI（默认 http://127.0.0.1:6099）。"
        )
        ttk.Button(
            self.body,
            text="打开 NapCat 下载页",
            command=lambda: webbrowser.open("https://github.com/NapNeko/NapCatQQ/releases"),
        ).pack(anchor="w", pady=(4, 6))
        self._text("提醒：NapCat 登录的 QQ 号就是后续接收消息、并在 main 版中帮你转发推送的账号。", 500)

    def _build_ws(self) -> None:
        self._text(
            "在 NapCat 的 WebUI 里打开「网络配置」→ 新建「WebSocket 服务器」：\n"
            "Host 填 127.0.0.1，Port 填 13001（或你现有的端口），Token 留空或自定义。\n"
            "保存并启用后，在下面填同样的地址："
        )
        row = ttk.Frame(self.body)
        row.pack(fill="x", pady=(2, 6))
        ttk.Label(row, text="地址").pack(side="left")
        self.var_url = tk.StringVar(value=self.cfg.get("connection", {}).get("url", "ws://127.0.0.1:13001"))
        ttk.Entry(row, textvariable=self.var_url, width=34).pack(side="left", padx=(6, 12))
        ttk.Label(row, text="Token").pack(side="left")
        self.var_token = tk.StringVar(value=self.cfg.get("connection", {}).get("token", ""))
        ttk.Entry(row, textvariable=self.var_token, width=16).pack(side="left", padx=(6, 0))
        ttk.Button(self.body, text="测试端口连通性", command=self._test_conn).pack(anchor="w", pady=(2, 4))
        self.conn_status = ttk.Label(self.body, text="", style="Hint.TLabel")
        self.conn_status.pack(anchor="w", pady=(2, 0))

    def _test_conn(self) -> None:
        ok, detail = _check_tcp(self.var_url.get().strip())
        self.conn_status.configure(text=("✅ " if ok else "❌ ") + detail + ("（下一步会保存该地址）" if ok else "；确认 NapCat 已启动并开启 WebSocket 服务器"))

    def _build_rules(self) -> None:
        self._text(
            "① 在主界面左侧点「＋ 新建」，填写规则名称和关键词（每行一个词），选择要提醒的群，"
            "然后点「保存规则」；\n"
            "② 点下方按钮或主界面「模拟一条消息」，会用当前规则造一条测试消息，"
            "用来验证响铃和弹窗是否正常。\n"
            "③ 私聊消息不需要建规则，默认全部提醒；机器人名单可在左侧「机器人标记」里修改。"
        )
        ttk.Button(self.body, text="模拟一条消息", command=self._simulate).pack(anchor="w", pady=(4, 0))

    def _simulate(self) -> None:
        if self.simulate_cb is not None:
            self.simulate_cb()

    def _build_push(self) -> None:
        self._text(
            "main 版可以把命中提醒和私聊提醒，同时通过 DSH-im 的 QQ 机器人发一条消息到你的 QQ。\n"
            "需要：DSH Web 正在运行（投递地址默认 http://127.0.0.1:3080/...）、"
            "已启用的 dsh-im 机器人 botId、以及接收消息的目标 targetId。\n"
            "现在可以先不配，之后在主界面点「QQ 推送设置…」随时填写。"
        )
        ttk.Button(
            self.body,
            text="打开 QQ 推送设置…",
            command=self._open_push,
        ).pack(anchor="w", pady=(4, 0))

    def _open_push(self) -> None:
        if self.open_push_cb is not None:
            try:
                self.grab_release()
            except tk.TclError:
                pass
            self.open_push_cb()
            try:
                self.grab_set()
            except tk.TclError:
                pass

    # ---------- 导航 ----------
    def _render(self) -> None:
        title, builder = self._steps[self.step]
        self.step_label.configure(text=title)
        self._clear()
        builder()
        self.btn_back.state(["disabled"] if self.step == 0 else ["!disabled"])
        self.btn_next.configure(text="完成" if self.step == len(self._steps) - 1 else "下一步")

    def _next(self) -> None:
        if self.step == 2 and self.apply_conn_cb is not None:
            self.apply_conn_cb(self.var_url.get().strip(), self.var_token.get().strip())
        if self.step >= len(self._steps) - 1:
            self._finish()
            return
        self.step += 1
        self._render()

    def _back(self) -> None:
        if self.step > 0:
            self.step -= 1
            self._render()

    def _finish(self) -> None:
        self.cfg.setdefault("onboarding", {})["done"] = True
        self.save_cb()
        self.destroy()

    def _skip(self) -> None:
        self.cfg.setdefault("onboarding", {})["done"] = True
        self.save_cb()
        self.destroy()
