"""匹配引擎单元测试：python -m unittest discover -s tests -v"""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qq_alert.onebot import extract_text, parse_event
from qq_alert.rules import Engine, Message, Rule


def make_rule(**kwargs) -> Rule:
    base = {
        "id": "r1",
        "name": "测试规则",
        "terms": ["开售"],
        "groups": [],
        "match": "any",
        "scope": "message",
        "cooldown_sec": 0,
        "window_sec": 60,
    }
    base.update(kwargs)
    return Rule.from_dict(base)


def make_msg(text: str, group_id: int = 1000, ts: float | None = None) -> Message:
    return Message(
        group_id=group_id,
        group_name="测试群",
        user_id=1,
        sender_name="小明",
        text=text,
        raw=text,
        message_id=1,
        ts=time.time() if ts is None else ts,
    )


class RuleTestCase(unittest.TestCase):
    def test_single_keyword_hit(self):
        engine = Engine([make_rule(terms=["开售"])])
        alerts = engine.check(make_msg("今晚 8 点开售，速抢"))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].matched, ["开售"])

    def test_no_hit(self):
        engine = Engine([make_rule(terms=["开售"])])
        self.assertEqual(engine.check(make_msg("随便聊聊")), [])

    def test_any_mode(self):
        engine = Engine([make_rule(terms=["开售", "放票"], match="any")])
        alerts = engine.check(make_msg("刚刚放票了"))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].matched, ["放票"])

    def test_all_mode_requires_every_term(self):
        engine = Engine([make_rule(terms=["张三", "转账"], match="all")])
        self.assertEqual(engine.check(make_msg("张三说话了，但没提钱")), [])
        alerts = engine.check(make_msg("张三让你转账"))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].matched, ["张三", "转账"])

    def test_window_mode_combines_messages(self):
        engine = Engine(
            [make_rule(terms=["张三", "转账"], match="all", scope="window", window_sec=60)]
        )
        now = time.time()
        self.assertEqual(engine.check(make_msg("张三上线了", ts=now)), [])
        alerts = engine.check(make_msg("有人要转账吗", ts=now + 10))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].matched, ["张三", "转账"])
        # 命中后窗口清空：再单独出现一个词不会重复提醒
        self.assertEqual(engine.check(make_msg("张三又来了", ts=now + 20)), [])
        self.assertEqual(len(engine.check(make_msg("开始转账", ts=now + 21))), 1)

    def test_window_expires(self):
        engine = Engine(
            [make_rule(terms=["甲", "乙"], match="all", scope="window", window_sec=30)]
        )
        now = time.time()
        engine.check(make_msg("甲", ts=now))
        self.assertEqual(engine.check(make_msg("乙", ts=now + 31)), [])

    def test_group_filter_include(self):
        engine = Engine([make_rule(terms=["开售"], groups=[222])])
        self.assertEqual(engine.check(make_msg("开售", group_id=111)), [])
        self.assertEqual(len(engine.check(make_msg("开售", group_id=222))), 1)

    def test_group_filter_exclude(self):
        engine = Engine([make_rule(terms=["开售"], groups=[222], group_mode="exclude")])
        self.assertEqual(len(engine.check(make_msg("开售", group_id=111))), 1)
        self.assertEqual(engine.check(make_msg("开售", group_id=222)), [])

    def test_exclude_words_veto(self):
        engine = Engine([make_rule(terms=["开售"], exclude=["广告"])])
        self.assertEqual(engine.check(make_msg("广告：明天开售")), [])
        self.assertEqual(len(engine.check(make_msg("明天开售"))), 1)

    def test_cooldown(self):
        engine = Engine([make_rule(terms=["开售"], cooldown_sec=30)])
        now = time.time()
        self.assertEqual(len(engine.check(make_msg("开售", ts=now))), 1)
        self.assertEqual(engine.check(make_msg("开售", ts=now + 5)), [])
        self.assertEqual(len(engine.check(make_msg("开售", ts=now + 31))), 1)

    def test_regex(self):
        engine = Engine([make_rule(terms=[r"\d+元"], regex=True)])
        self.assertEqual(len(engine.check(make_msg("只要 99元"))), 1)
        self.assertEqual(engine.check(make_msg("只要九十九元")), [])

    def test_case_insensitive_default(self):
        engine = Engine([make_rule(terms=["iPhone"])])
        self.assertEqual(len(engine.check(make_msg("iphone 到货"))), 1)
        engine = Engine([make_rule(terms=["iPhone"], case_sensitive=True)])
        self.assertEqual(engine.check(make_msg("iphone 到货")), [])

    def test_disabled_rule(self):
        engine = Engine([make_rule(terms=["开售"], enabled=False)])
        self.assertEqual(engine.check(make_msg("开售")), [])

    def test_empty_terms(self):
        engine = Engine([make_rule(terms=[])])
        self.assertEqual(engine.check(make_msg("开售")), [])

    def test_multiple_rules_fire(self):
        engine = Engine(
            [
                make_rule(id="a", name="A", terms=["开售"]),
                make_rule(id="b", name="B", terms=["速抢"]),
            ]
        )
        alerts = engine.check(make_msg("开售了，速抢"))
        self.assertEqual({a.rule_name for a in alerts}, {"A", "B"})


class OneBotParseTestCase(unittest.TestCase):
    def test_extract_text_segments(self):
        segments = [
            {"type": "text", "data": {"text": "今晚"}},
            {"type": "image", "data": {"file": "a.jpg"}},
            {"type": "at", "data": {"qq": "123", "name": "小明"}},
            {"type": "text", "data": {"text": " 开售"}},
        ]
        self.assertEqual(extract_text(segments), "今晚[图片]@小明 开售")

    def test_parse_group_message(self):
        event = {
            "post_type": "message",
            "message_type": "group",
            "self_id": 999,
            "group_id": 123456,
            "user_id": 111,
            "message_id": 7,
            "message": [{"type": "text", "data": {"text": "开售啦"}}],
            "raw_message": "开售啦",
            "sender": {"nickname": "昵称", "card": "群名片"},
        }
        msg = parse_event(event)
        self.assertIsNotNone(msg)
        assert msg is not None
        self.assertEqual(msg.group_id, 123456)
        self.assertEqual(msg.sender_name, "群名片")
        self.assertEqual(msg.text, "开售啦")

    def test_parse_ignores_private_and_notice(self):
        self.assertIsNone(parse_event({"post_type": "message", "message_type": "private"}))
        self.assertIsNone(parse_event({"post_type": "notice", "notice_type": "group_increase"}))

    def test_parse_raw_fallback(self):
        event = {
            "post_type": "message",
            "message_type": "group",
            "group_id": 1,
            "message": [],
            "raw_message": "纯文本兜底",
            "sender": {"nickname": "a"},
        }
        msg = parse_event(event)
        assert msg is not None
        self.assertEqual(msg.text, "纯文本兜底")
        self.assertEqual(msg.sender_name, "a")


if __name__ == "__main__":
    unittest.main(verbosity=2)
