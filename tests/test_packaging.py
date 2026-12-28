"""打包相关测试：数据目录解析、首次向导、QQ 推送设置对话框。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class DataDirTest(unittest.TestCase):
    def _run(self, code: str, env: dict) -> str:
        merged = os.environ.copy()
        merged.update(env)
        out = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(ROOT),
            env=merged,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip().splitlines()

    def test_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            lines = self._run(
                "from qq_alert import config; print(config.DATA_DIR); print(config.CONFIG_PATH)",
                {"QQALERT_DATA_DIR": tmp},
            )
            self.assertEqual(lines[0], tmp)
            self.assertEqual(lines[1], str(Path(tmp) / "config.json"))

    def test_frozen_uses_appdata(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Install" / "QQAlert.exe"
            appdata = Path(tmp) / "Roaming"
            code = (
                "import sys; sys.frozen = True; "
                f"sys.executable = {str(exe)!r}; "
                "from qq_alert import config; print(config.BASE_DIR); print(config.CONFIG_PATH)"
            )
            lines = self._run(code, {"APPDATA": str(appdata), "QQALERT_DATA_DIR": ""})
            self.assertEqual(Path(lines[0]), exe.parent)
            self.assertEqual(Path(lines[1]), appdata / "QQAlert" / "config.json")


class DialogTest(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk

            self.root = tk.Tk()
            self.root.withdraw()
        except Exception:  # noqa: BLE001
            self.skipTest("当前环境没有可用的图形界面")

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def test_push_settings_saves_to_data_dir(self):
        from qq_alert.push_settings import PushSettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            dialog = PushSettingsDialog(self.root, tmp)
            dialog.var_enabled.set(True)
            dialog.var_bot.set("bot-1")
            dialog.var_target.set("user-1")
            dialog.var_timeout.set("7")
            self.assertTrue(dialog._save())
            saved = json.loads((Path(tmp) / "push.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["botId"], "bot-1")
            self.assertEqual(saved["targetId"], "user-1")
            self.assertEqual(saved["timeout_sec"], 7.0)

            with mock.patch("qq_alert.push_settings.post_delivery", return_value=(True, "HTTP 200")) as post, \
                    mock.patch("qq_alert.push_settings.messagebox.showinfo"):
                dialog._test_send()
            post.assert_called_once()
            self.assertEqual(post.call_args[0][0]["botId"], "bot-1")
            dialog.destroy()

    def test_push_settings_requires_bot_and_target(self):
        from qq_alert.push_settings import PushSettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            dialog = PushSettingsDialog(self.root, tmp)
            dialog.var_enabled.set(True)
            with mock.patch("qq_alert.push_settings.messagebox.showwarning"):
                self.assertFalse(dialog._save())
            self.assertFalse((Path(tmp) / "push.json").exists())
            dialog.destroy()

    def test_wizard_skip_marks_done(self):
        from qq_alert import config as cfgmod
        from qq_alert.gui import App

        with tempfile.TemporaryDirectory() as tmp:
            old_cfg, old_log = cfgmod.CONFIG_PATH, cfgmod.LOG_DIR
            try:
                cfgmod.CONFIG_PATH = Path(tmp) / "config.json"
                cfgmod.LOG_DIR = Path(tmp) / "logs"
                cfg = cfgmod.load_config()
                cfg["connection"]["auto_start"] = False
                cfg["onboarding"]["done"] = True  # 先不让 __init__ 自动排程
                app = App(self.root, cfg)
                app.cfg["onboarding"]["done"] = False
                app._open_wizard()
                self.assertIsNotNone(app.wizard_win)
                app.wizard_win._skip()
                saved = json.loads(cfgmod.CONFIG_PATH.read_text(encoding="utf-8"))
                self.assertTrue(saved["onboarding"]["done"])
                app._on_close()
            finally:
                cfgmod.CONFIG_PATH, cfgmod.LOG_DIR = old_cfg, old_log


if __name__ == "__main__":
    unittest.main()
