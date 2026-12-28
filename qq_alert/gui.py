"""Tkinter 图形界面。"""

from __future__ import annotations

import queue
import re
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk
from typing import Optional

from . import __version__
from . import config as cfgmod
from .notify import AlertLogger, SoundPlayer
from .private import (
    PRIVATE_RULE_NAME,
    EchoSuppressor,
    is_bot_sender,
    make_private_alert,
)
try:
    from .push import PushNotifier
    HAS_PUSH = True
except ImportError:  # lite 版不含推送模块
    PushNotifier = None  # type: ignore[assignment]
    HAS_PUSH = False
from .onebot import OneBotRunner
from .rules import Alert, Engine, Message, Rule, new_rule_dict, rules_from_config

UI_FONT = ("Microsoft YaHei UI", 10)
UI_FONT_BOLD = ("Microsoft YaHei UI", 10, "bold")

MATCH_LABELS = {"any": "任一命中", "all": "全部命中"}
MATCH_VALUES = {v: k for k, v in MATCH_LABELS.items()}
SCOPE_LABELS = {"message": "同一条消息内", "window": "时间窗内组合"}
SCOPE_VALUES = {v: k for k, v in SCOPE_LABELS.items()}
GROUP_LABELS = {"include": "只提醒这些群", "exclude": "这些群不提醒"}
GROUP_VALUES = {v: k for k, v in GROUP_LABELS.items()}
CONN_LABELS = {"client": "主动连接（推荐）", "server": "反向接收（被动）"}
CONN_VALUES = {v: k for k, v in CONN_LABELS.items()}

STATUS_STYLE = {
    "connecting": ("● 正在连接…", "#d17c00"),
    "listening": ("● 等待协议端连接…", "#d17c00"),
    "connected": ("● 已连接", "#2e7d32"),
    "error": ("● 连接失败", "#c62828"),
    "stopped": ("● 未连接", "#808080"),
}


def _pick_font(root: tk.Misc) -> tuple[str, int]:
    families = set(tkfont.families(root))
    for name in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "SimHei"):
        if name in families:
            return (name, 10)
    return ("TkDefaultFont", 10)


class App:
    POLL_MS = 120
    MAX_ROWS = 500

    def __init__(self, root: tk.Tk, cfg: dict):
        self.root = root
        self.ui_scale = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.cfg = cfgmod.normalize_config(cfg)
        self.queue: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.engine = Engine(rules_from_config(self.cfg))
        self.sound = SoundPlayer()
        self.alert_log = AlertLogger(
            cfgmod.LOG_DIR, enabled=bool(self.cfg["alert"]["log_to_file"])
        )
        self.echo = EchoSuppressor()
        # push.json 与 config.json 同目录（源码版=项目根，安装版=%APPDATA%\QQAlert）
        self.qq_push = (
            PushNotifier(cfgmod.CONFIG_PATH.parent, cfgmod.LOG_DIR, echo=self.echo)
            if HAS_PUSH
            else None
        )
        self.runner: Optional[OneBotRunner] = None
        self.popup_win: Optional[tk.Toplevel] = None
        self.popup_job: Optional[str] = None
        self.wizard_win: Optional[tk.Toplevel] = None
        self.push_win: Optional[tk.Toplevel] = None
        self.message_count = 0
        self.alert_count = 0
        self._closing = False

        self._init_fonts()
        self._build_ui()
        self._load_alert_settings()
        self._init_conn_vars()
        self._render_conn_fields()
        self._refresh_rules()
        children = self.rule_tree.get_children()
        if children:
            self.rule_tree.selection_set(children[0])
            self.rule_tree.focus(children[0])
            self._on_rule_select()
        self._set_status("stopped", "填写 NapCat 的 WebSocket 地址后点击“开始监听”")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(self.POLL_MS, self._poll)
        if self.cfg["connection"].get("auto_start", True):
            self.root.after(600, self._start_listening)
        if not self.cfg.get("onboarding", {}).get("done", False):
            self.root.after(350, self._open_wizard)

    # ================= 界面搭建 =================
    def _px(self, value: float) -> int:
        """把 96 DPI 下的设计像素换算成当前缩放下的像素。"""
        return int(round(value * self.ui_scale))

    def _init_fonts(self) -> None:
        global UI_FONT, UI_FONT_BOLD
        base = _pick_font(self.root)
        UI_FONT = (base[0], 10)
        UI_FONT_BOLD = (base[0], 10, "bold")
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure(".", font=UI_FONT)
        style.configure("Treeview", rowheight=self._px(26), font=UI_FONT)
        style.configure("Treeview.Heading", font=UI_FONT_BOLD)
        style.configure("Hint.TLabel", foreground="#777777", font=(base[0], 9))
        style.configure("Title.TLabel", font=(base[0], 12, "bold"))
        style.configure("Accent.TButton", font=UI_FONT_BOLD)

    def _initial_geometry(self) -> str:
        scale = self.ui_scale
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        logical_w = screen_w / scale
        logical_h = screen_h / scale
        width = int(min(1180, max(980, logical_w - 80)) * scale)
        height = int(min(880, max(640, logical_h - 160)) * scale)
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        return f"{width}x{height}+{x}+{y}"

    def _build_ui(self) -> None:
        self.root.title(f"{cfgmod.APP_NAME}  v{__version__}")
        self.root.geometry(self._initial_geometry())
        self.root.minsize(self._px(980), self._px(640))
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        top = ttk.Frame(self.root, padding=(14, 12, 14, 2))
        top.grid(row=0, column=0, sticky="ew")
        self._build_header(top)
        self._build_main()
        self._build_log()
        self._build_statusbar()

    def _build_header(self, parent: ttk.Frame) -> None:
        header = ttk.Frame(parent)
        header.pack(fill="x")
        header.columnconfigure(5, weight=1)

        ttk.Label(header, text="连接方式").grid(row=0, column=0, sticky="w")
        self.var_conn_mode = tk.StringVar(value=CONN_LABELS[self.cfg["connection"]["mode"]])
        self.conn_mode_combo = ttk.Combobox(
            header,
            textvariable=self.var_conn_mode,
            values=list(CONN_LABELS.values()),
            state="readonly",
            width=16,
        )
        self.conn_mode_combo.grid(row=0, column=1, sticky="w", padx=(6, 12))
        self.conn_mode_combo.bind("<<ComboboxSelected>>", self._on_conn_mode_change)

        self.conn_fields = ttk.Frame(header)
        self.conn_fields.grid(row=0, column=2, sticky="w")

        ttk.Label(header, text="Token").grid(row=0, column=3, sticky="w", padx=(10, 6))
        self.var_token = tk.StringVar(value=self.cfg["connection"].get("token", ""))
        self.token_entry = ttk.Entry(header, textvariable=self.var_token, width=12, show="•")
        self.token_entry.grid(row=0, column=4, sticky="w")

        buttons = ttk.Frame(header)
        buttons.grid(row=0, column=6, sticky="e", padx=(12, 0))
        self.btn_start = ttk.Button(
            buttons, text="▶ 开始监听", style="Accent.TButton", command=self._start_listening
        )
        self.btn_start.pack(side="left", padx=(0, 6))
        self.btn_stop = ttk.Button(buttons, text="■ 停止", command=self._stop_listening)
        self.btn_stop.pack(side="left")
        self.btn_stop.state(["disabled"])

        # 第二行：提醒设置
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(8, 0))
        bar.columnconfigure(11, weight=1)

        self.var_sound_on = tk.BooleanVar(value=self.cfg["alert"]["sound_enabled"])
        ttk.Checkbutton(
            bar, text="响铃提醒", variable=self.var_sound_on, command=self._save_alert_settings
        ).grid(row=0, column=0, sticky="w")

        self.var_sound_kind = tk.StringVar(value="默认铃声")
        self.sound_kind_combo = ttk.Combobox(
            bar,
            textvariable=self.var_sound_kind,
            values=["默认铃声", "自定义 WAV"],
            state="readonly",
            width=12,
        )
        self.sound_kind_combo.grid(row=0, column=1, padx=(10, 6))
        self.sound_kind_combo.bind("<<ComboboxSelected>>", self._on_sound_kind_change)

        self.var_sound_file = tk.StringVar(value=self.cfg["alert"]["sound_file"])
        self.sound_entry = ttk.Entry(bar, textvariable=self.var_sound_file, width=26)
        self.sound_entry.grid(row=0, column=2, sticky="w")
        self.btn_browse = ttk.Button(bar, text="浏览…", width=7, command=self._browse_sound)
        self.btn_browse.grid(row=0, column=3, padx=(4, 6))
        ttk.Button(bar, text="试听", width=6, command=self._test_sound).grid(row=0, column=4)

        ttk.Label(bar, text="重复").grid(row=0, column=5, sticky="w", padx=(14, 4))
        self.var_repeat = tk.IntVar(value=self.cfg["alert"]["sound_repeat"])
        ttk.Spinbox(
            bar, from_=1, to=20, width=4, textvariable=self.var_repeat, command=self._save_alert_settings
        ).grid(row=0, column=6)
        ttk.Label(bar, text="次").grid(row=0, column=7, sticky="w", padx=(3, 10))

        self.var_popup = tk.BooleanVar(value=self.cfg["alert"]["popup"])
        ttk.Checkbutton(
            bar, text="弹窗提醒", variable=self.var_popup, command=self._save_alert_settings
        ).grid(row=0, column=8, padx=(4, 10))

        self.var_log = tk.BooleanVar(value=self.cfg["alert"]["log_to_file"])
        ttk.Checkbutton(
            bar, text="记录日志", variable=self.var_log, command=self._save_alert_settings
        ).grid(row=0, column=9, padx=(0, 10))

        self.var_auto = tk.BooleanVar(
            value=bool(self.cfg["connection"].get("auto_start", True))
        )
        ttk.Checkbutton(
            bar, text="启动时自动监听", variable=self.var_auto, command=self._save_auto_start
        ).grid(row=0, column=10)

        ttk.Label(
            parent,
            text="提示：先在 NapCat 里开启 WebSocket 服务，再点“开始监听”（详见 README.md）。",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(6, 0))

    def _build_main(self) -> None:
        self.paned = ttk.Panedwindow(self.root, orient="horizontal")
        self.paned.grid(row=1, column=0, sticky="nsew", padx=14, pady=(6, 4))

        left = ttk.Frame(self.paned)
        right = ttk.LabelFrame(self.paned, text=" 规则编辑 ", padding=10)
        self.paned.add(left, weight=2)
        self.paned.add(right, weight=5)

        # 左侧：私聊设置（默认全部提醒，不按关键词过滤）
        private_box = ttk.LabelFrame(left, text=" 私聊消息 ", padding=(8, 4))
        private_box.pack(fill="x", pady=(0, 6))
        private = self.cfg["private"]
        self.var_private_on = tk.BooleanVar(value=bool(private.get("enabled", True)))
        ttk.Checkbutton(
            private_box,
            text="私聊全部提醒（含机器人发来的私聊）",
            variable=self.var_private_on,
            command=self._save_private_settings,
        ).pack(anchor="w")
        bot_row = ttk.Frame(private_box)
        bot_row.pack(fill="x", pady=(4, 0))
        ttk.Label(bot_row, text="机器人标记").pack(side="left")
        self.var_private_bots = tk.StringVar(value=", ".join(private.get("bots", [])))
        bot_entry = ttk.Entry(bot_row, textvariable=self.var_private_bots)
        bot_entry.pack(side="left", fill="x", expand=True, padx=(6, 0))
        bot_entry.bind("<FocusOut>", lambda _e: self._save_private_settings())
        bot_entry.bind("<Return>", lambda _e: self._save_private_settings())
        ttk.Button(
            bot_row, text="模拟私聊", width=9, command=self._simulate_private
        ).pack(side="left", padx=(6, 0))
        ttk.Label(
            private_box,
            text="机器人可填昵称或 QQ 号，逗号分隔；命中后弹窗、日志和推送会标出「机器人」。",
            style="Hint.TLabel",
            wraplength=self._px(320),
        ).pack(anchor="w", pady=(3, 0))

        # 左侧：规则列表
        toolbar = ttk.Frame(left)
        toolbar.pack(fill="x", pady=(0, 6))
        for text, cmd, width in (
            ("＋ 新建", self._add_rule, 7),
            ("复制", self._copy_rule, 6),
            ("删除", self._delete_rule, 6),
        ):
            ttk.Button(toolbar, text=text, width=width, command=cmd).pack(side="left", padx=(0, 4))
        ttk.Button(toolbar, text="↑", width=3, command=lambda: self._move_rule(-1)).pack(side="right", padx=(2, 0))
        ttk.Button(toolbar, text="↓", width=3, command=lambda: self._move_rule(1)).pack(side="right", padx=(2, 0))
        ttk.Button(toolbar, text="启用/停用", width=9, command=self._toggle_rule).pack(side="right", padx=(2, 0))

        tree_wrap = ttk.Frame(left)
        tree_wrap.pack(fill="both", expand=True)
        self.rule_tree = ttk.Treeview(
            tree_wrap,
            columns=("name", "terms", "state"),
            show="headings",
            selectmode="browse",
            height=12,
        )
        self.rule_tree.heading("name", text="规则")
        self.rule_tree.heading("terms", text="词条")
        self.rule_tree.heading("state", text="状态")
        self.rule_tree.column("name", width=self._px(140), anchor="w")
        self.rule_tree.column("terms", width=self._px(170), anchor="w")
        self.rule_tree.column("state", width=self._px(54), anchor="center")
        scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.rule_tree.yview)
        self.rule_tree.configure(yscrollcommand=scroll.set)
        self.rule_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.rule_tree.bind("<<TreeviewSelect>>", self._on_rule_select)
        self.rule_tree.tag_configure("off", foreground="#9a9a9a")

        ttk.Label(
            left,
            text="提示：命中后会响铃、弹窗，并在下方记录。",
            style="Hint.TLabel",
            wraplength=self._px(300),
        ).pack(fill="x", pady=(6, 0))

        self._build_editor(right)
        self.root.after_idle(self._set_initial_sash)

    def _set_initial_sash(self) -> None:
        try:
            self.paned.sashpos(0, self._px(372))
        except tk.TclError:
            pass

    def _build_editor(self, parent: ttk.Frame) -> None:
        grid = ttk.Frame(parent)
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(1, weight=1)
        grid.columnconfigure(3, weight=1)

        pad = {"padx": 6, "pady": 5}

        ttk.Label(grid, text="规则名称").grid(row=0, column=0, sticky="e", **pad)
        self.var_name = tk.StringVar()
        ttk.Entry(grid, textvariable=self.var_name).grid(row=0, column=1, sticky="ew", **pad)

        self.var_enabled = tk.BooleanVar(value=True)
        ttk.Checkbutton(grid, text="启用此规则", variable=self.var_enabled).grid(
            row=0, column=2, columnspan=2, sticky="w", **pad
        )

        ttk.Label(grid, text="群号").grid(row=1, column=0, sticky="e", **pad)
        self.var_groups = tk.StringVar()
        self.groups_entry = ttk.Entry(grid, textvariable=self.var_groups)
        self.groups_entry.grid(row=1, column=1, sticky="ew", **pad)

        self.var_group_mode = tk.StringVar(value=GROUP_LABELS["include"])
        ttk.Combobox(
            grid,
            textvariable=self.var_group_mode,
            values=list(GROUP_LABELS.values()),
            state="readonly",
        ).grid(row=1, column=2, columnspan=2, sticky="ew", **pad)
        ttk.Label(grid, text="留空 = 所有群，多个群号用逗号分隔", style="Hint.TLabel").grid(
            row=2, column=1, columnspan=3, sticky="w", padx=6
        )

        ttk.Label(grid, text="匹配方式").grid(row=3, column=0, sticky="e", **pad)
        self.var_match = tk.StringVar(value=MATCH_LABELS["any"])
        ttk.Combobox(
            grid,
            textvariable=self.var_match,
            values=list(MATCH_LABELS.values()),
            state="readonly",
        ).grid(row=3, column=1, sticky="ew", **pad)

        ttk.Label(grid, text="组合范围").grid(row=4, column=0, sticky="e", **pad)
        self.var_scope = tk.StringVar(value=SCOPE_LABELS["message"])
        ttk.Combobox(
            grid,
            textvariable=self.var_scope,
            values=list(SCOPE_LABELS.values()),
            state="readonly",
        ).grid(row=4, column=1, sticky="ew", **pad)

        ttk.Label(grid, text="时间窗(秒)").grid(row=3, column=2, sticky="e", **pad)
        self.var_window = tk.IntVar(value=60)
        ttk.Spinbox(grid, from_=5, to=86400, textvariable=self.var_window, width=8).grid(
            row=3, column=3, sticky="w", **pad
        )

        ttk.Label(grid, text="冷却(秒)").grid(row=4, column=2, sticky="e", **pad)
        self.var_cooldown = tk.IntVar(value=10)
        ttk.Spinbox(grid, from_=0, to=86400, textvariable=self.var_cooldown, width=8).grid(
            row=4, column=3, sticky="w", **pad
        )

        self.var_regex = tk.BooleanVar(value=False)
        ttk.Checkbutton(grid, text="按正则表达式匹配", variable=self.var_regex).grid(
            row=5, column=1, sticky="w", **pad
        )
        self.var_case = tk.BooleanVar(value=False)
        ttk.Checkbutton(grid, text="区分大小写", variable=self.var_case).grid(
            row=5, column=2, columnspan=2, sticky="w", **pad
        )

        ttk.Label(grid, text="关键词").grid(row=6, column=0, sticky="ne", **pad)
        self.text_terms = tk.Text(grid, height=5, wrap="word", undo=True, font=UI_FONT)
        self.text_terms.grid(row=6, column=1, columnspan=3, sticky="nsew", **pad)
        grid.rowconfigure(6, weight=1)

        ttk.Label(grid, text="排除词").grid(row=7, column=0, sticky="ne", **pad)
        self.text_exclude = tk.Text(grid, height=2, wrap="word", undo=True, font=UI_FONT)
        self.text_exclude.grid(row=7, column=1, columnspan=3, sticky="nsew", **pad)

        ttk.Label(
            grid,
            text="每行一个词条；“任一命中”=出现任意一个就提醒，“全部命中”+“时间窗内组合”=同一时段内几个词都出现才提醒。",
            style="Hint.TLabel",
            wraplength=self._px(430),
            justify="left",
        ).grid(row=8, column=0, columnspan=4, sticky="w", **pad)

        action = ttk.Frame(grid)
        action.grid(row=9, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        ttk.Button(action, text="保存规则", style="Accent.TButton", command=self._save_rule).pack(
            side="left"
        )
        ttk.Button(action, text="还原修改", command=self._reload_editor).pack(side="left", padx=8)
        self.editor_hint = ttk.Label(action, text="", style="Hint.TLabel")
        self.editor_hint.pack(side="left", padx=10)

    def _build_log(self) -> None:
        frame = ttk.LabelFrame(self.root, text=" 消息记录（仅命中） ", padding=(10, 6))
        frame.grid(row=2, column=0, sticky="nsew", padx=14, pady=(4, 4))

        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", pady=(0, 4))
        ttk.Button(toolbar, text="清空", width=6, command=self._clear_log).pack(side="left")
        ttk.Button(toolbar, text="打开日志目录", width=12, command=self._open_log_dir).pack(
            side="left", padx=6
        )
        ttk.Button(toolbar, text="模拟一条消息", width=12, command=self._simulate).pack(side="left")
        ttk.Button(toolbar, text="上手向导", width=9, command=self._open_wizard).pack(
            side="left", padx=(6, 0)
        )
        if HAS_PUSH:
            ttk.Button(toolbar, text="QQ 推送设置…", width=13, command=self._open_push_settings).pack(
                side="left", padx=(6, 0)
            )
        ttk.Label(
            toolbar, text="模拟按钮会用当前规则的关键词造一条测试消息，用来验证响铃和弹窗。",
            style="Hint.TLabel",
        ).pack(side="left", padx=10)

        wrap = ttk.Frame(frame)
        wrap.pack(fill="both", expand=True)
        columns = ("time", "group", "sender", "text", "rule")
        self.log_tree = ttk.Treeview(wrap, columns=columns, show="headings", height=6)
        for key, title, width, anchor in (
            ("time", "时间", self._px(78), "center"),
            ("group", "群", self._px(150), "w"),
            ("sender", "发送者", self._px(110), "w"),
            ("text", "消息内容", self._px(520), "w"),
            ("rule", "命中规则", self._px(120), "w"),
        ):
            self.log_tree.heading(key, text=title)
            self.log_tree.column(key, width=width, anchor=anchor)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.log_tree.yview)
        self.log_tree.configure(yscrollcommand=scroll.set)
        self.log_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.log_tree.tag_configure("odd", background="#f7f7f7")

    def _build_statusbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(14, 2, 14, 8))
        bar.grid(row=3, column=0, sticky="ew")
        bar.columnconfigure(1, weight=1)
        self.status_label = ttk.Label(bar, text="● 未连接", foreground="#808080")
        self.status_label.grid(row=0, column=0, sticky="w")
        self.status_detail = ttk.Label(bar, text="", style="Hint.TLabel")
        self.status_detail.grid(row=0, column=1, sticky="w", padx=10)
        self.counter_label = ttk.Label(bar, text="收到 0 条 · 提醒 0 次", style="Hint.TLabel")
        self.counter_label.grid(row=0, column=2, sticky="e")

    # ================= 连接设置 =================
    def _init_conn_vars(self) -> None:
        conn = self.cfg["connection"]
        self.var_url = tk.StringVar(value=conn.get("url", "ws://127.0.0.1:3001"))
        self.var_host = tk.StringVar(value=conn.get("host", "127.0.0.1"))
        self.var_port = tk.StringVar(value=str(conn.get("port", 3999)))
        self.var_path = tk.StringVar(value=conn.get("path", "/onebot"))

    def _render_conn_fields(self) -> None:
        for widget in self.conn_fields.winfo_children():
            widget.destroy()
        mode = self._current_conn_mode()
        if mode == "server":
            ttk.Label(self.conn_fields, text="监听").pack(side="left")
            ttk.Entry(self.conn_fields, textvariable=self.var_host, width=13).pack(
                side="left", padx=(4, 4)
            )
            ttk.Label(self.conn_fields, text=":").pack(side="left")
            ttk.Entry(self.conn_fields, textvariable=self.var_port, width=6).pack(
                side="left", padx=4
            )
            ttk.Entry(self.conn_fields, textvariable=self.var_path, width=10).pack(
                side="left", padx=(4, 0)
            )
            ttk.Label(self.conn_fields, text="（NapCat 填这里）", style="Hint.TLabel").pack(
                side="left", padx=6
            )
        else:
            ttk.Label(self.conn_fields, text="地址").pack(side="left")
            ttk.Entry(self.conn_fields, textvariable=self.var_url, width=26).pack(
                side="left", padx=4
            )

    def _current_conn_mode(self) -> str:
        return CONN_VALUES.get(self.var_conn_mode.get(), "client")

    def _on_conn_mode_change(self, _event=None) -> None:
        self._read_conn_fields()
        self._render_conn_fields()
        cfgmod.save_config(self.cfg)

    def _read_conn_fields(self) -> None:
        conn = self.cfg["connection"]
        conn["mode"] = self._current_conn_mode()
        conn["token"] = self.var_token.get().strip()
        conn["auto_start"] = bool(self.var_auto.get())
        if conn["mode"] == "server":
            conn["host"] = self.var_host.get().strip() or "127.0.0.1"
            try:
                conn["port"] = int(self.var_port.get())
            except (tk.TclError, ValueError):
                conn["port"] = 3999
            conn["path"] = (self.var_path.get().strip() or "/onebot")
            if not conn["path"].startswith("/"):
                conn["path"] = "/" + conn["path"]
        else:
            conn["url"] = self.var_url.get().strip() or "ws://127.0.0.1:3001"

    def _save_auto_start(self) -> None:
        self._read_conn_fields()
        cfgmod.save_config(self.cfg)

    # ================= 提醒设置 =================
    def _load_alert_settings(self) -> None:
        alert = self.cfg["alert"]
        self.var_sound_on.set(bool(alert["sound_enabled"]))
        self.var_popup.set(bool(alert["popup"]))
        self.var_log.set(bool(alert["log_to_file"]))
        self.var_repeat.set(int(alert["sound_repeat"]))
        self.var_sound_file.set(alert["sound_file"])
        self.var_sound_kind.set("自定义 WAV" if alert["sound_file"] else "默认铃声")
        self._update_sound_widgets()

    def _update_sound_widgets(self) -> None:
        custom = self.var_sound_kind.get() == "自定义 WAV"
        state = ["!disabled"] if custom else ["disabled"]
        self.sound_entry.state(state)
        self.btn_browse.state(state)

    def _on_sound_kind_change(self, _event=None) -> None:
        self._update_sound_widgets()
        if self.var_sound_kind.get() == "自定义 WAV" and not self.var_sound_file.get().strip():
            self._browse_sound()
        self._save_alert_settings()

    def _browse_sound(self) -> None:
        path = filedialog.askopenfilename(
            title="选择提示音", filetypes=[("WAV 音频", "*.wav"), ("所有文件", "*.*")]
        )
        if path:
            self.var_sound_file.set(path)
            self.var_sound_kind.set("自定义 WAV")
            self._update_sound_widgets()
            self._save_alert_settings()

    def _save_alert_settings(self) -> None:
        alert = self.cfg["alert"]
        alert["sound_enabled"] = bool(self.var_sound_on.get())
        alert["popup"] = bool(self.var_popup.get())
        alert["log_to_file"] = bool(self.var_log.get())
        try:
            alert["sound_repeat"] = max(1, min(20, int(self.var_repeat.get())))
        except (tk.TclError, ValueError):
            alert["sound_repeat"] = 3
        alert["sound_file"] = self.var_sound_file.get().strip()
        self.alert_log.enabled = bool(alert["log_to_file"])
        cfgmod.save_config(self.cfg)

    def _test_sound(self) -> None:
        self._save_alert_settings()
        self.sound.play(self.cfg["alert"]["sound_file"], 1)

    # ================= 私聊设置 =================
    def _save_private_settings(self) -> None:
        private = self.cfg["private"]
        private["enabled"] = bool(self.var_private_on.get())
        private["bots"] = cfgmod.parse_bot_list(self.var_private_bots.get())
        cfgmod.save_config(self.cfg)

    # ================= 规则列表 =================
    def _refresh_rules(self, keep: Optional[str] = None) -> None:
        self.rule_tree.delete(*self.rule_tree.get_children())
        for rule in self.cfg["rules"]:
            rid = rule["id"]
            summary = Rule.from_dict(rule).summary(30)
            state = "启用" if rule.get("enabled") else "停用"
            tags = () if rule.get("enabled") else ("off",)
            self.rule_tree.insert(
                "", "end", iid=rid, values=(rule["name"], summary, state), tags=tags
            )
        if keep and self.rule_tree.exists(keep):
            self.rule_tree.selection_set(keep)
            self.rule_tree.focus(keep)
        self.engine.set_rules(rules_from_config(self.cfg))

    def _selected_rule(self) -> Optional[dict]:
        selection = self.rule_tree.selection()
        if not selection:
            return None
        rid = selection[0]
        for rule in self.cfg["rules"]:
            if rule["id"] == rid:
                return rule
        return None

    def _on_rule_select(self, _event=None) -> None:
        rule = self._selected_rule()
        if rule is not None:
            self._load_editor(rule)
            self.editor_hint.configure(text="")

    def _load_editor(self, rule: dict) -> None:
        self.var_name.set(rule.get("name", ""))
        self.var_enabled.set(bool(rule.get("enabled", True)))
        self.var_groups.set(", ".join(str(g) for g in rule.get("groups", [])))
        self.var_group_mode.set(GROUP_LABELS.get(rule.get("group_mode", "include"), GROUP_LABELS["include"]))
        self.var_match.set(MATCH_LABELS.get(rule.get("match", "any"), MATCH_LABELS["any"]))
        self.var_scope.set(SCOPE_LABELS.get(rule.get("scope", "message"), SCOPE_LABELS["message"]))
        self.var_window.set(int(rule.get("window_sec", 60)))
        self.var_cooldown.set(int(rule.get("cooldown_sec", 10)))
        self.var_regex.set(bool(rule.get("regex", False)))
        self.var_case.set(bool(rule.get("case_sensitive", False)))
        self.text_terms.delete("1.0", "end")
        self.text_terms.insert("1.0", "\n".join(rule.get("terms", [])))
        self.text_exclude.delete("1.0", "end")
        self.text_exclude.insert("1.0", "\n".join(rule.get("exclude", [])))

    def _reload_editor(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            return
        self._load_editor(rule)
        self.editor_hint.configure(text="已还原")

    def _collect_editor(self) -> Optional[dict]:
        terms = [line.strip() for line in self.text_terms.get("1.0", "end").splitlines() if line.strip()]
        if not terms:
            messagebox.showwarning("缺少关键词", "请至少填写一个关键词（每行一个）。")
            return None
        regex = bool(self.var_regex.get())
        if regex:
            for term in terms:
                try:
                    re.compile(term)
                except re.error as exc:
                    messagebox.showerror("正则错误", f"关键词 “{term}” 不是合法的正则表达式：\n{exc}")
                    return None
        try:
            window_sec = max(5, min(86400, int(self.var_window.get())))
        except (tk.TclError, ValueError):
            window_sec = 60
        try:
            cooldown = max(0, min(86400, int(self.var_cooldown.get())))
        except (tk.TclError, ValueError):
            cooldown = 10
        exclude = [line.strip() for line in self.text_exclude.get("1.0", "end").splitlines() if line.strip()]
        return {
            "name": self.var_name.get().strip() or "未命名规则",
            "enabled": bool(self.var_enabled.get()),
            "groups": cfgmod.parse_group_ids(self.var_groups.get()),
            "group_mode": GROUP_VALUES.get(self.var_group_mode.get(), "include"),
            "terms": terms,
            "exclude": exclude,
            "match": MATCH_VALUES.get(self.var_match.get(), "any"),
            "scope": SCOPE_VALUES.get(self.var_scope.get(), "message"),
            "window_sec": window_sec,
            "cooldown_sec": cooldown,
            "regex": regex,
            "case_sensitive": bool(self.var_case.get()),
            "popup": True,
        }

    def _save_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            messagebox.showinfo("提示", "请先在左侧选择一条规则，或点击“＋ 新建”。")
            return
        values = self._collect_editor()
        if values is None:
            return
        rule.update(values)
        rule["popup"] = True
        cfgmod.save_config(self.cfg)
        self._refresh_rules(keep=rule["id"])
        self.editor_hint.configure(text=f"已保存（{time.strftime('%H:%M:%S')}）")

    def _add_rule(self) -> None:
        rule = cfgmod.normalize_rule(new_rule_dict())
        self.cfg["rules"].append(rule)
        cfgmod.save_config(self.cfg)
        self._refresh_rules(keep=rule["id"])
        self._load_editor(rule)
        self.var_name.set("")
        self.text_terms.focus_set()
        self.editor_hint.configure(text="填写关键词后点“保存规则”")

    def _copy_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            return
        clone = cfgmod.normalize_rule({**rule, "id": "", "name": rule["name"] + " 副本"})
        self.cfg["rules"].append(clone)
        cfgmod.save_config(self.cfg)
        self._refresh_rules(keep=clone["id"])
        self._load_editor(clone)

    def _delete_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            return
        if not messagebox.askyesno("删除规则", f"确定删除规则“{rule['name']}”吗？"):
            return
        self.cfg["rules"] = [r for r in self.cfg["rules"] if r["id"] != rule["id"]]
        cfgmod.save_config(self.cfg)
        self._refresh_rules()
        self.text_terms.delete("1.0", "end")
        self.text_exclude.delete("1.0", "end")
        self.var_name.set("")
        self.editor_hint.configure(text="已删除")

    def _toggle_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            return
        rule["enabled"] = not bool(rule.get("enabled", True))
        cfgmod.save_config(self.cfg)
        self._refresh_rules(keep=rule["id"])
        self.var_enabled.set(bool(rule["enabled"]))
        self.editor_hint.configure(text="已启用" if rule["enabled"] else "已停用")

    def _move_rule(self, delta: int) -> None:
        rule = self._selected_rule()
        if rule is None:
            return
        rules = self.cfg["rules"]
        index = rules.index(rule)
        target = index + delta
        if 0 <= target < len(rules):
            rules[index], rules[target] = rules[target], rules[index]
            cfgmod.save_config(self.cfg)
            self._refresh_rules(keep=rule["id"])

    # ================= 连接与消息 =================
    def _start_listening(self) -> None:
        if self.runner is not None and self.runner.is_alive():
            return
        self._read_conn_fields()
        self._save_alert_settings()
        cfgmod.save_config(self.cfg)
        self.engine.reset_state()

        def on_message(msg: Message) -> None:
            self.queue.put(("message", msg))

        def on_status(state: str, detail: str = "") -> None:
            self.queue.put(("status", (state, detail)))

        try:
            self.runner = OneBotRunner(self.cfg["connection"], on_message, on_status)
            self.runner.start()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("启动失败", str(exc))
            return
        self.btn_start.state(["disabled"])
        self.btn_stop.state(["!disabled"])
        self._set_status("connecting", "正在连接协议端…")

    def _stop_listening(self) -> None:
        if self.runner is not None:
            self.runner.stop()
            self.runner = None
        self.btn_start.state(["!disabled"])
        self.btn_stop.state(["disabled"])
        self._set_status("stopped", "已停止监听")
        self.sound.stop()

    def _alive(self) -> bool:
        return self.runner is not None and self.runner.is_alive()

    def _poll(self) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            for _ in range(300):
                try:
                    kind, payload = self.queue.get_nowait()
                except queue.Empty:
                    break
                if kind == "message":
                    self._handle_message(payload)  # type: ignore[arg-type]
                elif kind == "status":
                    state, detail = payload  # type: ignore[misc]
                    self._set_status(state, detail)
        except Exception:  # noqa: BLE001 - 轮询线程绝不能死
            pass
        finally:
            try:
                self.root.after(self.POLL_MS, self._poll)
            except tk.TclError:
                pass

    def _handle_message(self, msg: Message) -> None:
        self.message_count += 1
        if getattr(msg, "chat_type", "group") == "private":
            self._handle_private(msg)
            self._update_counter()
            return
        try:
            alerts = self.engine.check(msg)
        except Exception:  # noqa: BLE001
            alerts = []
        for alert in alerts:
            self._fire(alert)
        self._update_counter()

    def _handle_private(self, msg: Message) -> None:
        """私聊默认全部提醒；推送回声只记日志，不弹窗也不再推送。"""
        private = self.cfg["private"]
        if not private.get("enabled", True):
            return
        if self.echo.is_echo(msg.text):
            self._write_echo_log(msg)
            return
        msg.is_bot = is_bot_sender(msg, private.get("bots"))
        self._fire(make_private_alert(msg))

    def _write_echo_log(self, msg: Message) -> None:
        try:
            cfgmod.LOG_DIR.mkdir(parents=True, exist_ok=True)
            path = cfgmod.LOG_DIR / f"echo-{time.strftime('%Y%m%d')}.log"
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            line = f"[{stamp}] 忽略推送回声 {msg.sender_name}({msg.user_id}): {msg.preview(200)}\n"
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass

    def _fire(self, alert: Alert) -> None:
        self.alert_count += 1
        alert_cfg = self.cfg["alert"]
        if alert_cfg["sound_enabled"]:
            self.sound.play(alert_cfg["sound_file"], alert_cfg["sound_repeat"])
        if alert_cfg["popup"] and alert.popup:
            self._show_popup(alert)
        self.alert_log.enabled = bool(alert_cfg["log_to_file"])
        self.alert_log.write(alert)
        try:
            if self.qq_push is not None:
                self.qq_push.send(alert)
        except Exception:  # noqa: BLE001 - 推送异常不影响本地提醒
            pass
        self._add_log_row(alert)
        self._update_counter()

    def _add_log_row(self, alert: Alert) -> None:
        msg = alert.message
        stamp = time.strftime("%H:%M:%S", time.localtime(alert.ts))
        if getattr(msg, "chat_type", "group") == "private":
            group = "🤖 机器人私聊" if getattr(msg, "is_bot", False) else "私聊"
        else:
            group = msg.group_name if msg.group_name != str(msg.group_id) else str(msg.group_id)
        row = (
            stamp,
            group,
            msg.sender_name,
            msg.preview(160),
            alert.rule_name,
        )
        index = len(self.log_tree.get_children())
        self.log_tree.insert("", 0, values=row, tags=("odd",) if index % 2 else ())
        children = self.log_tree.get_children()
        if len(children) > self.MAX_ROWS:
            self.log_tree.delete(*children[self.MAX_ROWS:])

    def _update_counter(self) -> None:
        self.counter_label.configure(text=f"收到 {self.message_count} 条 · 提醒 {self.alert_count} 次")

    def _set_status(self, state: str, detail: str = "") -> None:
        text, color = STATUS_STYLE.get(state, STATUS_STYLE["stopped"])
        if state == "connected" and not self._alive():
            text = STATUS_STYLE["stopped"][0]
        self.status_label.configure(text=text, foreground=color)
        self.status_detail.configure(text=(detail or "")[:120])
        if state in ("error", "stopped") and not self._alive():
            self.btn_start.state(["!disabled"])
            self.btn_stop.state(["disabled"])

    def _show_popup(self, alert: Alert) -> None:
        self._close_popup()
        msg = alert.message
        bg = "#fff6e8"
        is_private = getattr(msg, "chat_type", "group") == "private"
        is_bot = is_private and getattr(msg, "is_bot", False)
        win = tk.Toplevel(self.root)
        self.popup_win = win
        if is_bot:
            win.title("机器人私聊提醒")
        elif is_private:
            win.title("私聊提醒")
        else:
            win.title("关键词提醒")
        win.configure(bg=bg)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", self._close_popup)

        body = tk.Frame(win, bg=bg, padx=self._px(16), pady=self._px(12))
        body.pack(fill="both", expand=True)

        tk.Label(body, text="🤖" if is_bot else "🔔", font=(UI_FONT[0], 20), bg=bg).grid(
            row=0, column=0, rowspan=4, sticky="n", padx=(0, self._px(10))
        )
        title = "🤖 机器人私聊" if is_bot else ("私聊消息" if is_private else f"命中规则：{alert.rule_name}")
        tk.Label(
            body, text=title, font=UI_FONT_BOLD, bg=bg
        ).grid(row=0, column=1, sticky="w")
        if is_private:
            line = f"发送者：{msg.sender_name}（{msg.user_id}）"
        else:
            group = msg.group_name if msg.group_name != str(msg.group_id) else str(msg.group_id)
            line = f"群：{group}　发送者：{msg.sender_name}"
        tk.Label(
            body,
            text=line,
            fg="#6b6b6b",
            bg=bg,
            font=UI_FONT,
        ).grid(row=1, column=1, sticky="w", pady=(self._px(2), self._px(6)))
        tk.Label(
            body,
            text=msg.preview(220),
            bg=bg,
            font=UI_FONT,
            justify="left",
            wraplength=self._px(400),
        ).grid(row=2, column=1, sticky="w")
        note = "机器人消息（私聊默认提醒）" if is_bot else ("私聊消息（默认提醒）" if is_private else f"命中词：{alert.matched_text}")
        tk.Label(
            body, text=note, fg="#6b6b6b", bg=bg, font=UI_FONT
        ).grid(row=3, column=1, sticky="w", pady=(self._px(6), 0))

        buttons = tk.Frame(win, bg=bg)
        buttons.pack(anchor="e", padx=self._px(16), pady=(0, self._px(12)))
        ttk.Button(buttons, text="停止响铃", command=self.sound.stop).pack(
            side="left", padx=(0, self._px(8))
        )
        ttk.Button(buttons, text="知道了", command=self._close_popup).pack(side="left")

        win.update_idletasks()
        width = win.winfo_width()
        height = win.winfo_height()
        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        x = max(20, screen_w - width - self._px(40))
        y = max(20, min(self._px(40), screen_h - height - self._px(60)))
        win.geometry(f"+{x}+{y}")
        win.lift()
        try:
            self.popup_job = win.after(12000, self._close_popup)
        except tk.TclError:
            self.popup_job = None

    def _close_popup(self) -> None:
        win = self.popup_win
        self.popup_win = None
        if win is None:
            return
        try:
            if self.popup_job:
                win.after_cancel(self.popup_job)
        except (tk.TclError, ValueError):
            pass
        self.popup_job = None
        try:
            win.destroy()
        except tk.TclError:
            pass
        self.sound.stop()

    def _clear_log(self) -> None:
        self.log_tree.delete(*self.log_tree.get_children())

    def _open_log_dir(self) -> None:
        import os

        cfgmod.LOG_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(cfgmod.LOG_DIR))  # type: ignore[attr-defined]

    def _simulate(self) -> None:
        rule = self._selected_rule()
        if rule is None or not rule.get("terms"):
            messagebox.showinfo("模拟测试", "请先选择一条有词条的规则。")
            return
        term = rule["terms"][0]
        msg = Message(
            group_id=rule["groups"][0] if rule.get("groups") else 10000,
            group_name="测试群",
            user_id=10001,
            sender_name="测试小号",
            text=f"这是一条模拟消息，内容包含：{term}",
            raw="",
            message_id="test",
            ts=time.time(),
        )
        self._handle_message(msg)

    def _simulate_private(self) -> None:
        msg = Message(
            group_id=0,
            group_name="私聊",
            user_id=10002,
            sender_name="测试私聊",
            text="这是一条模拟私聊消息，用来验证私聊提醒。",
            raw="",
            message_id="test-private",
            ts=time.time(),
            chat_type="private",
        )
        self._handle_message(msg)

    # ================= 上手向导 / 推送设置 =================
    def _open_wizard(self) -> None:
        """打开首次上手向导；已打开则提到最前。"""
        if self.wizard_win is not None and self.wizard_win.winfo_exists():
            self.wizard_win.lift()
            return
        from .wizard import Wizard

        def apply_conn(url: str, token: str) -> None:
            # 向导里配的是连 NapCat 的 WebSocket 服务器，所以固定为主动连接模式
            self.var_conn_mode.set(CONN_LABELS["client"])
            self.var_url.set(url)
            self.var_token.set(token)
            self._read_conn_fields()
            self._render_conn_fields()
            cfgmod.save_config(self.cfg)

        def save_cb() -> None:
            cfgmod.save_config(self.cfg)

        def open_push() -> None:
            self._open_push_settings()

        self.wizard_win = Wizard(
            self.root,
            self.cfg,
            save_cb=save_cb,
            has_push=HAS_PUSH,
            apply_conn_cb=apply_conn,
            simulate_cb=self._simulate,
            open_push_cb=open_push,
        )

    def _open_push_settings(self) -> None:
        if not HAS_PUSH:
            return
        if self.push_win is not None and self.push_win.winfo_exists():
            self.push_win.lift()
            return
        from .push_settings import open_push_settings

        self.push_win = open_push_settings(self.root, cfgmod.CONFIG_PATH.parent)

    # ================= 收尾 =================
    def _on_close(self) -> None:
        self._closing = True
        try:
            self._read_conn_fields()
            self._save_alert_settings()
            cfgmod.save_config(self.cfg)
        except Exception:  # noqa: BLE001
            pass
        if self.runner is not None:
            self.runner.stop()
            self.runner = None
        self.sound.stop()
        self._close_popup()
        self.root.destroy()
