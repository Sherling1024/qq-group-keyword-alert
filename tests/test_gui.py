"""界面层集成测试：切换连接模式、新建/保存规则、模拟命中。

无图形环境（如纯命令行 CI）时自动跳过。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tkinter as tk

from qq_alert import config as cfgmod
from qq_alert.gui import App
from qq_alert.rules import Message


class GuiFlowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError:
            self.skipTest("当前环境没有可用的图形界面")
        self.tmp = tempfile.TemporaryDirectory()
        self.old_config_path = cfgmod.CONFIG_PATH
        self.old_log_dir = cfgmod.LOG_DIR
        cfgmod.CONFIG_PATH = Path(self.tmp.name) / "config.json"
        cfgmod.LOG_DIR = Path(self.tmp.name) / "logs"
        cfg = cfgmod.load_config()
        cfg["connection"]["auto_start"] = False  # 测试里不要自动去连真实 NapCat
        cfg["onboarding"]["done"] = True  # 测试里不弹首次上手向导
        self.app = App(self.root, cfg)

    def tearDown(self):
        try:
            self.app._on_close()
        except Exception:
            pass
        cfgmod.CONFIG_PATH = self.old_config_path
        cfgmod.LOG_DIR = self.old_log_dir
        self.tmp.cleanup()

    def _saved(self) -> dict:
        return json.loads(cfgmod.CONFIG_PATH.read_text(encoding="utf-8"))

    def test_switch_connection_mode(self):
        self.app.var_conn_mode.set("反向接收（被动）")
        self.app._on_conn_mode_change()
        self.assertEqual(self.app.cfg["connection"]["mode"], "server")
        self.assertEqual(self.app.var_host.get(), "127.0.0.1")
        self.assertEqual(self._saved()["connection"]["mode"], "server")

        self.app.var_conn_mode.set("主动连接（推荐）")
        self.app._on_conn_mode_change()
        self.assertEqual(self.app.cfg["connection"]["mode"], "client")
        self.assertTrue(self.app.var_url.get().startswith("ws://"))

    def test_create_rule_and_persist(self):
        self.app._add_rule()
        self.app.var_name.set("测试规则")
        self.app.text_terms.delete("1.0", "end")
        self.app.text_terms.insert("1.0", "开售\n放票")
        self.app.var_groups.set("123, 456")
        self.app.var_match.set("全部命中")
        self.app.var_scope.set("时间窗内组合")
        self.app.var_window.set(120)
        self.app._save_rule()

        saved = self._saved()
        self.assertEqual(len(saved["rules"]), 1)
        rule = saved["rules"][0]
        self.assertEqual(rule["name"], "测试规则")
        self.assertEqual(rule["terms"], ["开售", "放票"])
        self.assertEqual(rule["groups"], [123, 456])
        self.assertEqual(rule["match"], "all")
        self.assertEqual(rule["scope"], "window")
        self.assertEqual(rule["window_sec"], 120)

    def test_invalid_regex_rejected(self):
        self.app._add_rule()
        self.app.text_terms.delete("1.0", "end")
        self.app.text_terms.insert("1.0", "[未闭合")
        self.app.var_regex.set(True)
        # _collect_editor 会弹窗提示，这里直接调用它验证返回 None
        import tkinter.messagebox as mb

        original = mb.showerror
        mb.showerror = lambda *a, **k: None
        try:
            self.assertIsNone(self.app._collect_editor())
        finally:
            mb.showerror = original

    def test_simulated_message_hits(self):
        self.app._add_rule()
        self.app.var_name.set("抢票")
        self.app.text_terms.delete("1.0", "end")
        self.app.text_terms.insert("1.0", "开售")
        self.app._save_rule()
        self.app._simulate()
        self.root.update()
        rows = self.app.log_tree.get_children()
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.app.alert_count, 1)
        values = self.app.log_tree.item(rows[0])["values"]
        self.assertEqual(str(values[4]), "抢票")
        log_files = list(cfgmod.LOG_DIR.glob("alerts-*.log"))
        self.assertTrue(log_files, "命中日志没有落盘")

    def test_private_default_alert_and_echo(self):
        pushed = []
        self.app.qq_push.send = lambda alert: pushed.append(alert)
        self.app._simulate_private()
        self.root.update()
        rows = self.app.log_tree.get_children()
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.app.alert_count, 1)
        values = self.app.log_tree.item(rows[0])["values"]
        self.assertEqual(str(values[1]), "私聊")
        self.assertEqual(len(pushed), 1)
        self.assertEqual(pushed[0].rule_id, "__private__")

        # 自己推出去的文本从机器人私聊回来时，只记 echo 日志，不再提醒/推送
        import time
        from qq_alert.private import EchoSuppressor
        from qq_alert.rules import Message

        echo = EchoSuppressor(window_sec=60)
        text = "这一条是刚刚推送出去的很长的提醒文本"
        echo.record(text)
        self.app.echo = echo
        msg = Message(
            0, "私聊", 999, "DSH", text, text, "echo-1",
            ts=time.time(), chat_type="private",
        )
        self.app._handle_message(msg)
        self.root.update()
        self.assertEqual(self.app.alert_count, 1)
        self.assertEqual(len(pushed), 1)
        self.assertEqual(len(self.app.log_tree.get_children()), 1)
        self.assertTrue(list(cfgmod.LOG_DIR.glob("echo-*.log")))

    def test_private_bot_marked(self):
        pushed = []
        self.app.qq_push.send = lambda alert: pushed.append(alert)
        self.app._handle_message(
            Message(
                0, "私聊", 123456, "DSH", "机器人发来的私聊", "机器人发来的私聊", 1,
                chat_type="private",
            )
        )
        self.root.update()
        rows = self.app.log_tree.get_children()
        self.assertEqual(len(rows), 1)
        values = self.app.log_tree.item(rows[0])["values"]
        self.assertIn("机器人", str(values[1]))
        self.assertEqual(len(pushed), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
