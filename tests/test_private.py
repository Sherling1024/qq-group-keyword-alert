"""私聊默认提醒、机器人标记、推送回声抑制的单元测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qq_alert.config import normalize_config
from qq_alert.notify import format_alert_line
from qq_alert.onebot import parse_event
from qq_alert.private import (
    PRIVATE_RULE_ID,
    EchoSuppressor,
    is_bot_sender,
    make_private_alert,
    parse_bot_list,
)
from qq_alert.rules import Message


def _private_event(text="在吗", nickname="DSH"):
    return {
        "post_type": "message",
        "message_type": "private",
        "self_id": 999,
        "user_id": 123456,
        "message_id": 2,
        "message": [{"type": "text", "data": {"text": text}}],
        "raw_message": text,
        "sender": {"user_id": 123456, "nickname": nickname},
    }


class PrivateEventTest(unittest.TestCase):
    def test_parse_private_event(self):
        msg = parse_event(_private_event())
        self.assertIsNotNone(msg)
        self.assertEqual(msg.chat_type, "private")
        self.assertTrue(msg.is_private)
        self.assertEqual(msg.group_id, 0)
        self.assertEqual(msg.group_name, "私聊")
        self.assertEqual(msg.user_id, 123456)
        self.assertEqual(msg.text, "在吗")

    def test_other_message_types_still_ignored(self):
        self.assertIsNone(parse_event({"post_type": "notice", "message_type": "private"}))
        self.assertIsNone(parse_event({"post_type": "message", "message_type": "discuss"}))

    def test_private_alert_and_format(self):
        msg = parse_event(_private_event())
        msg.is_bot = is_bot_sender(msg, ["DSH"])
        alert = make_private_alert(msg)
        self.assertEqual(alert.rule_id, PRIVATE_RULE_ID)
        line = format_alert_line(alert)
        self.assertIn("私聊·机器人", line)
        self.assertIn("DSH", line)
        self.assertIn("在吗", line)


class BotListTest(unittest.TestCase):
    def test_parse_bot_list(self):
        self.assertEqual(parse_bot_list(" DSH , dsh-classmate，  "), ["DSH", "dsh-classmate"])
        self.assertEqual(parse_bot_list(["a", "A", " b "]), ["a", "b"])
        self.assertEqual(parse_bot_list(None), [])

    def test_match_by_name_or_uid(self):
        by_name = Message(0, "私聊", 1, "DSH-classmate", "hi", "hi", 1, chat_type="private")
        by_uid = Message(0, "私聊", 888, "某昵称", "hi", "hi", 1, chat_type="private")
        normal = Message(0, "私聊", 2, "普通好友", "hi", "hi", 1, chat_type="private")
        self.assertTrue(is_bot_sender(by_name, ["dsh-classmate"]))
        self.assertTrue(is_bot_sender(by_uid, ["888"]))
        self.assertFalse(is_bot_sender(normal, ["DSH", "888"]))
        self.assertFalse(is_bot_sender(by_name, []))

    def test_normalize_config_adds_private_defaults(self):
        cfg = normalize_config({})
        self.assertTrue(cfg["private"]["enabled"])
        self.assertEqual(cfg["private"]["bots"], ["DSH", "DSH-classmate"])


class EchoSuppressionTest(unittest.TestCase):
    def test_same_text_is_echo(self):
        echo = EchoSuppressor(window_sec=60)
        pushed = "[时间] [私聊全部] 群 私聊 | DSH: 你好世界，这是一条足够长的推送文本"
        echo.record(pushed, ts=100.0)
        self.assertTrue(echo.is_echo("这是一条足够长的推送文本", ts=110.0))
        self.assertFalse(echo.is_echo("完全不同的一条足够长的消息", ts=110.0))

    def test_window_expires_and_short_text_ignored(self):
        echo = EchoSuppressor(window_sec=10)
        echo.record("足够长的推送内容在这里", ts=100.0)
        self.assertTrue(echo.is_echo("足够长的推送内容在这里", ts=105.0))
        self.assertFalse(echo.is_echo("足够长的推送内容在这里", ts=200.0))
        self.assertFalse(echo.is_echo("短", ts=101.0))


if __name__ == "__main__":
    unittest.main()
