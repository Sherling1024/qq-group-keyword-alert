"""QQ 推送单元测试：python -m unittest discover -s tests -v"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qq_alert.push import (
    PushNotifier,
    format_push_text,
    load_push_config,
    post_delivery,
)
from qq_alert.rules import Alert, Message


def make_alert(text: str = "明天 10 点开售", rule_name: str = "抢票") -> Alert:
    msg = Message(
        group_id=123456,
        group_name="测试群",
        user_id=1,
        sender_name="小明",
        text=text,
        raw=text,
        message_id=1,
        ts=time.time(),
    )
    return Alert(rule_id="r1", rule_name=rule_name, message=msg, matched=["开售"])


class _Handler(BaseHTTPRequestHandler):
    requests: list[dict] = []
    status = 200
    response = {"sent": True}

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        type(self).requests.append(
            {
                "path": self.path,
                "content_type": self.headers.get("Content-Type"),
                "body": json.loads(raw.decode("utf-8")) if raw else None,
            }
        )
        payload = json.dumps(type(self).response, ensure_ascii=False).encode("utf-8")
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):  # 静默
        pass


class PushTestCase(unittest.TestCase):
    def setUp(self):
        _Handler.requests = []
        _Handler.status = 200
        _Handler.response = {"sent": True}
        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_address[1]}/api/dsh-im/delivery/messages"
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.cfg = {
            "enabled": True,
            "endpoint": self.endpoint,
            "botId": "bot_test",
            "targetId": "self-alert",
            "timeout_sec": 3.0,
        }

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_format_push_text(self):
        text = format_push_text(make_alert())
        self.assertIn("[抢票]", text)
        self.assertIn("测试群(123456)", text)
        self.assertIn("小明", text)
        self.assertIn("明天 10 点开售", text)
        self.assertIn("命中: 开售", text)
        self.assertRegex(text, r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]")

    def test_long_message_truncated(self):
        text = format_push_text(make_alert("开售" + "字" * 500))
        self.assertLessEqual(len(text), 400)
        self.assertIn("…", text)

    def test_load_config_missing_and_values(self):
        cfg = load_push_config(self.base)
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["endpoint"], "http://127.0.0.1:3080/api/dsh-im/delivery/messages")
        (self.base / "push.json").write_text(
            json.dumps(
                {
                    "enabled": True,
                    "endpoint": self.endpoint,
                    "botId": " bot_a ",
                    "targetId": " t1 ",
                    "timeout_sec": 99,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cfg = load_push_config(self.base)
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["botId"], "bot_a")
        self.assertEqual(cfg["targetId"], "t1")
        self.assertEqual(cfg["timeout_sec"], 30.0)

    def test_post_delivery_success(self):
        ok, detail = post_delivery(self.cfg, "hello")
        self.assertTrue(ok, detail)
        self.assertEqual(_Handler.requests[0]["body"], {"botId": "bot_test", "targetId": "self-alert", "text": "hello"})

    def test_post_delivery_http_error(self):
        _Handler.status = 404
        _Handler.response = {"error": {"code": "unknown-target"}}
        ok, detail = post_delivery(self.cfg, "hello")
        self.assertFalse(ok)
        self.assertIn("404", detail)
        self.assertIn("unknown-target", detail)

    def test_post_delivery_unreachable(self):
        cfg = dict(self.cfg, endpoint="http://127.0.0.1:1/none", timeout_sec=1.0)
        ok, detail = post_delivery(cfg, "hello")
        self.assertFalse(ok)
        self.assertTrue(detail)

    def test_send_skips_when_disabled_or_incomplete(self):
        notifier = PushNotifier(self.base, self.base / "logs")
        notifier.send(make_alert())  # 没有 push.json
        (self.base / "push.json").write_text(
            json.dumps({"enabled": True, "endpoint": self.endpoint, "botId": "", "targetId": "t1"}),
            encoding="utf-8",
        )
        notifier.send(make_alert())
        self.assertEqual(_Handler.requests, [])
        self.assertFalse((self.base / "logs").exists())

    def test_send_posts_and_logs(self):
        (self.base / "push.json").write_text(
            json.dumps(
                {"enabled": True, "endpoint": self.endpoint, "botId": "bot_test", "targetId": "self-alert"}
            ),
            encoding="utf-8",
        )
        notifier = PushNotifier(self.base, self.base / "logs")
        notifier.send(make_alert())
        notifier._queue.join()
        self.assertEqual(len(_Handler.requests), 1)
        body = _Handler.requests[0]["body"]
        self.assertEqual(body["botId"], "bot_test")
        self.assertEqual(body["targetId"], "self-alert")
        self.assertIn("[抢票]", body["text"])
        log_files = list((self.base / "logs").glob("push-*.log"))
        self.assertEqual(len(log_files), 1)
        lines = log_files[0].read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("] OK HTTP 200 |", lines[0])
        self.assertIn("命中: 开售", lines[0])

    def test_send_failure_logs_without_raising(self):
        _Handler.status = 503
        _Handler.response = {"error": {"code": "bot-not-connected"}}
        cfg = dict(self.cfg)
        notifier = PushNotifier(self.base, self.base / "logs")
        ok, detail = notifier.deliver(make_alert(), cfg)
        self.assertFalse(ok)
        self.assertIn("503", detail)
        log_files = list((self.base / "logs").glob("push-*.log"))
        self.assertEqual(len(log_files), 1)
        lines = log_files[0].read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("] FAIL HTTP 503", lines[0])


if __name__ == "__main__":
    unittest.main()
