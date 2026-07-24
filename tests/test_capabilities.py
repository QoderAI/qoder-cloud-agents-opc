"""P0 实时能力真相：快照来自当前 registry/连接状态，逐轮注入且不含密钥。"""
import json
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.operator.capabilities import build_capability_snapshot
from app.operator.cloud_xiaoO import CloudXiaoO
from tests.test_cloud_xiaoO import FakeStream


class TestCapabilitySnapshot(unittest.TestCase):
    def test_snapshot_is_truthful_versioned_and_secret_free(self):
        a = build_capability_snapshot(
            tool_names=["list_projects", "create_task"],
            qca_connected=False, github_connected=False,
            lui_engine="cloud")
        b = build_capability_snapshot(
            tool_names=["list_projects", "create_task"],
            qca_connected=True, github_connected=True,
            lui_engine="cloud")
        self.assertFalse(a["ready"]["create_task"])
        self.assertTrue(b["ready"]["create_task"])
        self.assertNotEqual(a["capability_version"], b["capability_version"])
        blob = json.dumps(b, ensure_ascii=False).lower()
        self.assertNotIn("authorization", blob)
        self.assertNotIn("secret", blob)
        self.assertNotIn("token_value", blob)
        self.assertEqual(b["boundaries"]["artifact_apply"].startswith("已废弃"), True)
        distribution = b["boundaries"]["distribution"]
        self.assertTrue(distribution.startswith("官方 GitHub 仓库"))
        self.assertIn("GitHub", distribution)
        self.assertIn("git pull", distribution)
        self.assertIn("不提供应用内自动替换", distribution)
        self.assertNotIn("Apple Developer", distribution)

    def test_api_and_registry_reflect_live_tool_set(self):
        app = build_app(":memory:", workspace_root=tempfile.mkdtemp(prefix="operra-cap-api-"))
        client = TestClient(app)
        self.assertIn("get_capabilities", app.state.oopz_registry)
        before = client.get("/api/capabilities").json()
        app.state.oopz_registry["runtime_probe"] = {
            "description": "test", "schema": {"type": "object", "properties": {}},
            "fn": lambda _a: {"ok": True},
        }
        after = client.get("/api/capabilities").json()
        self.assertIn("runtime_probe", after["tools"])
        self.assertNotEqual(before["capability_version"], after["capability_version"])
        self.assertNotIn("pat", json.dumps(after).lower())


class TestCapabilityInjection(unittest.TestCase):
    def test_each_turn_injects_current_authoritative_snapshot(self):
        state = {"connected": False}
        def provider(_ws):
            return build_capability_snapshot(
                tool_names=["get_capabilities"],
                qca_connected=state["connected"], github_connected=True,
                lui_engine="cloud")

        x = CloudXiaoO(tempfile.mkdtemp(prefix="operra-cap-oopz-"), "pat", "env_x", {},
                       capability_provider=provider)
        x._agent_id = "a"; x._sessions["ws"] = "s"
        posts = []
        x._jget = lambda m, p, b=None: posts.append((m, p, b)) or {}
        x._req = lambda *_a, **_k: FakeStream([
            'data: {"id":"e1","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ])

        list(x.handle_stream("ws", "现在能做什么？"))
        state["connected"] = True
        # 新事件 id，避免 QCA 历史回放去重跳过整个第二轮。
        x._req = lambda *_a, **_k: FakeStream([
            'data: {"id":"e2","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ])
        list(x.handle_stream("ws", "现在呢？"))

        messages = [b["events"][0]["content"][0]["text"] for _m, _p, b in posts
                    if b and b.get("events") and b["events"][0].get("type") == "user.message"]
        self.assertEqual(len(messages), 2)
        self.assertTrue(all('<operra_capabilities authoritative="true">' in m for m in messages))
        self.assertIn('"cloud_run": false', messages[0])
        self.assertIn('"cloud_run": true', messages[1])
        self.assertIn("现在能做什么？", messages[0])
        self.assertNotEqual(messages[0], messages[1])


if __name__ == "__main__":
    unittest.main()
