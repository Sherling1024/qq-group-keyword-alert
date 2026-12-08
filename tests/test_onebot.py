"""端到端测试：假装自己是 NapCat，通过真实 WebSocket 给工具推送群消息。"""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import websockets

from qq_alert.onebot import OneBotRunner

EVENT = {
    "post_type": "message",
    "message_type": "group",
    "self_id": 999,
    "group_id": 987654321,
    "user_id": 111222,
    "message_id": 1,
    "message": [{"type": "text", "data": {"text": "今晚 8 点开售，速抢"}}],
    "raw_message": "今晚 8 点开售，速抢",
    "sender": {"user_id": 111222, "nickname": "小明", "card": "小明"},
}


async def _wait_for(getter, timeout: float = 6.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        value = getter()
        if value is not None:
            return value
        await asyncio.sleep(0.05)
    return None


class ClientModeTest(unittest.IsolatedAsyncioTestCase):
    """工具作为客户端，主动连接 NapCat 的 WS 服务端。"""

    async def test_receives_group_message(self):
        received = []
        statuses = []

        async def handler(ws):
            await ws.send(json.dumps(EVENT))
            await asyncio.sleep(0.3)
            await ws.close()

        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            runner = OneBotRunner(
                {"mode": "client", "url": f"ws://127.0.0.1:{port}", "token": ""},
                received.append,
                lambda state, detail="": statuses.append(state),
            )
            runner.start()
            try:
                msg = await _wait_for(lambda: received[0] if received else None)
            finally:
                runner.stop()
                runner.join(timeout=3)

        self.assertIsNotNone(msg, "没有收到消息")
        self.assertEqual(msg.text, "今晚 8 点开售，速抢")
        self.assertEqual(msg.group_id, 987654321)
        self.assertEqual(msg.sender_name, "小明")
        self.assertIn("connected", statuses)

    async def test_wrong_port_reports_error(self):
        statuses = []
        runner = OneBotRunner(
            {"mode": "client", "url": "ws://127.0.0.1:9", "token": ""},
            lambda m: None,
            lambda state, detail="": statuses.append(state),
        )
        runner.start()
        try:
            state = await _wait_for(lambda: "error" if "error" in statuses else None, timeout=6)
        finally:
            runner.stop()
            runner.join(timeout=3)
        self.assertEqual(state, "error")


class TokenFailureTest(unittest.IsolatedAsyncioTestCase):
    """NapCat 配了 token、工具没填时，要给出明确的中文提示。"""

    async def test_token_rejection_reports_hint(self):
        statuses = []

        async def handler(ws):
            await ws.send(
                json.dumps(
                    {
                        "status": "failed",
                        "retcode": 1403,
                        "message": "token验证失败",
                        "wording": "token验证失败",
                    },
                    ensure_ascii=False,
                )
            )
            await asyncio.sleep(0.2)
            await ws.close()

        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            runner = OneBotRunner(
                {"mode": "client", "url": f"ws://127.0.0.1:{port}", "token": ""},
                lambda m: None,
                lambda state, detail="": statuses.append((state, detail)),
            )
            runner.start()
            try:
                hint = await _wait_for(
                    lambda: next(
                        (d for s, d in statuses if s == "error" and "Token" in d), None
                    )
                )
            finally:
                runner.stop()
                runner.join(timeout=3)
        self.assertIsNotNone(hint, "没有识别出 token 验证失败")
        self.assertIn("Token", hint)


class ServerModeTest(unittest.IsolatedAsyncioTestCase):
    """工具作为服务端，NapCat（这里是测试客户端）主动连进来。"""

    async def test_accepts_reverse_connection(self):
        received = []
        statuses = []

        # 找一个空闲端口
        import socket

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()

        runner = OneBotRunner(
            {
                "mode": "server",
                "host": "127.0.0.1",
                "port": port,
                "path": "/onebot",
                "token": "secret",
            },
            received.append,
            lambda state, detail="": statuses.append(state),
        )
        runner.start()
        try:
            ready = await _wait_for(lambda: True if "listening" in statuses else None)
            self.assertTrue(ready, "反向 WS 服务端未启动")

            async with websockets.connect(
                f"ws://127.0.0.1:{port}/onebot",
                additional_headers={"Authorization": "Bearer secret"},
            ) as ws:
                await ws.send(json.dumps(EVENT))
                msg = await _wait_for(lambda: received[0] if received else None)
                self.assertIsNotNone(msg)
                self.assertEqual(msg.group_id, 987654321)
        finally:
            runner.stop()
            runner.join(timeout=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
