"""云端 Oopz（ADR-027）：custom-tool 桥循环——收到 custom_tool_use→本地执行→回填→续到 end_turn（mock QCA 流，零网络）。"""
import json
import tempfile
import unittest

from app.operator.cloud_xiaoO import CloudXiaoO


class FakeStream:
    def __init__(self, lines): self._lines = lines
    def __enter__(self): return iter([(l + "\n").encode() for l in self._lines])
    def __exit__(self, *a): return False


class TestCloudXiaoO(unittest.TestCase):
    def test_system_prompt_requires_product_knowledge_for_how_to_questions(self):
        prompt = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", {}).system_prompt()
        self.assertIn("get_product_knowledge", prompt)
        self.assertIn("用户主动追问原理时再逐层展开", prompt)

    def test_conversation_id_uses_distinct_qca_sessions(self):
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", {})
        x._agent_id = "agent_x"
        created = []
        def fake_jget(method, path, body=None):
            if path == "/sessions":
                sid = "sess_" + str(len(created) + 1); created.append(sid); return {"id": sid}
            return {}
        x._jget = fake_jget
        x._req = lambda *_a, **_k: FakeStream([
            'data: {"id":"idle","type":"session.status_idle","stop_reason":{"type":"end_turn"}}'])
        list(x.handle_stream("ws", "a", conversation_id="chat_a"))
        list(x.handle_stream("ws", "b", conversation_id="chat_b"))
        self.assertEqual(x._sessions["ws::chat_a"], "sess_1")
        self.assertEqual(x._sessions["ws::chat_b"], "sess_2")

    def test_bridge_executes_local_tool_and_returns_final(self):
        calls = {"tool": []}
        reg = {"list_projects": {"description": "d", "schema": {"type": "object", "properties": {}},
                                 "fn": lambda a: calls["tool"].append(a) or [{"name": "咖啡店", "counts": {"running": 1}}]}}
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", reg)
        x._agent_id = "agent_x"
        x._sessions["ws"] = {"session_id": "sess_x", "last_id": None}
        posts = []
        x._jget = lambda m, p, b=None: (posts.append((p, b)) or {})
        stream_lines = [
            'data: {"id":"e1","type":"agent.custom_tool_use","name":"list_projects","input":{}}',
            'data: {"id":"e2","type":"agent.message","content":[{"type":"text","text":"你有 1 个项目：咖啡店（在轨）"}]}',
            'data: {"id":"e3","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ]
        x._req = lambda method, path, body=None, stream=False: FakeStream(stream_lines)

        out = x.handle("ws", "现在有什么项目？")

        self.assertEqual(len(calls["tool"]), 1)                         # 本地工具被执行
        self.assertIn("咖啡店", out)                                    # 返回 Oopz 的最终回复
        # 回填了 custom_tool_result，且内容含工具结果
        results = [b for p, b in posts if "events" in (b or {}) and
                   b["events"][0].get("type") == "user.custom_tool_result"]
        self.assertEqual(len(results), 1)
        self.assertIn("咖啡店", results[0]["events"][0]["content"][0]["text"])

    def test_unknown_tool_returns_error_result(self):
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", {})
        r = x._exec_tool("nope", {})
        self.assertIn("error", r)

    def test_handle_stream_yields_status_message_final(self):
        reg = {"list_projects": {"description": "d", "schema": {"type": "object", "properties": {}},
                                 "fn": lambda a: [{"name": "咖啡店"}]}}
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", reg)
        x._agent_id = "agent_x"
        x._sessions["ws"] = "sess_x"
        x._jget = lambda m, p, b=None: {}
        stream_lines = [
            'data: {"id":"e1","type":"agent.custom_tool_use","name":"list_projects","input":{}}',
            'data: {"id":"e2","type":"agent.message","content":[{"type":"text","text":"你有 1 个项目：咖啡店"}]}',
            'data: {"id":"e3","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ]
        x._req = lambda method, path, body=None, stream=False: FakeStream(stream_lines)

        evs = list(x.handle_stream("ws", "有什么项目", lang="zh"))
        types = [e["type"] for e in evs]
        self.assertEqual(types[0], "status")                       # 先报工具活动
        self.assertIn("正在查看项目", evs[0]["text"])
        self.assertIn("message", types)                            # 中间增量文本
        self.assertEqual(types[-1], "final")                       # 收尾 final
        self.assertIn("咖啡店", evs[-1]["text"])

    def test_handle_stream_status_localized_en(self):
        reg = {"list_tasks": {"description": "d", "schema": {"type": "object", "properties": {}},
                              "fn": lambda a: []}}
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", reg)
        x._agent_id = "a"; x._sessions["ws"] = "s"
        x._jget = lambda m, p, b=None: {}
        x._req = lambda *a, **k: FakeStream([
            'data: {"id":"e1","type":"agent.custom_tool_use","name":"list_tasks","input":{}}',
            'data: {"id":"e2","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ])
        evs = list(x.handle_stream("ws", "tasks?", lang="en"))
        self.assertEqual(evs[0]["text"], "Checking tasks…")        # 工具活动跟随语言

    def test_add_connector_tool_label_zh(self):
        reg = {"add_connector": {"description": "d", "schema": {"type": "object", "properties": {}},
                                 "fn": lambda a: {"ok": True}}}
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", reg)
        x._agent_id = "a"; x._sessions["ws"] = "s"
        x._jget = lambda m, p, b=None: {}
        x._req = lambda *a, **k: FakeStream([
            'data: {"id":"e1","type":"agent.custom_tool_use","name":"add_connector","input":{}}',
            'data: {"id":"e2","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ])
        evs = list(x.handle_stream("ws", "加连接器", lang="zh"))
        self.assertEqual(evs[0]["text"], "正在添加连接器…")

    def test_handle_delegates_to_stream(self):
        # 阻塞版 handle 仍返回最终文本（消费流式生成器收口）
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", {}, runner=lambda ws, t: "最终答复")
        self.assertEqual(x.handle("ws", "x"), "最终答复")

    def test_http_error_becomes_recovery_not_raw_text(self):
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", {})
        x._agent_id = "a"; x._sessions["ws"] = "s"
        def fail(*_a, **_k):
            raise RuntimeError("QCA API 401 /sessions/s/events: invalid token secret-detail")
        x._jget = fail
        evs = list(x.handle_stream("ws", "hi", lang="zh"))
        err = next(e for e in evs if e["type"] == "error")
        self.assertEqual(err["recovery"]["action"], "settings")
        self.assertNotIn("401", err["text"])
        self.assertNotIn("secret-detail", err["text"])

    def test_session_error_after_mutation_requires_state_check(self):
        reg = {"create_task": {"description": "d", "schema": {"type": "object", "properties": {}},
                               "fn": lambda _a: {"ok": True}}}
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", reg)
        x._agent_id = "a"; x._sessions["ws"] = "s"
        x._jget = lambda *_a, **_k: {}
        x._req = lambda *_a, **_k: FakeStream([
            'data: {"id":"e1","type":"agent.custom_tool_use","name":"create_task","input":{}}',
            'data: {"id":"e2","type":"session.error","error":"connection reset by peer"}',
        ])
        evs = list(x.handle_stream("ws", "建任务", lang="zh"))
        err = next(e for e in evs if e["type"] == "error")
        self.assertTrue(err["recovery"]["may_have_changed"])
        self.assertFalse(err["recovery"]["retryable"])
        self.assertIn("先刷新项目确认", err["recovery"]["next_step"])

    def test_stream_emits_card_on_snapshot_tool(self):
        snap = {"snapshot": True, "id": "t1", "title": "Demo", "one_liner": "进行中", "status_label": "执行中"}
        reg = {"get_task": {"description": "d", "schema": {"type": "object", "properties": {}},
                            "fn": lambda a: snap}}
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", reg)
        x._agent_id = "a"; x._sessions["ws"] = "s"
        x._jget = lambda m, p, b=None: {}
        x._req = lambda *a, **k: FakeStream([
            'data: {"id":"e1","type":"agent.custom_tool_use","name":"get_task","input":{}}',
            'data: {"id":"e2","type":"agent.message","content":[{"type":"text","text":"快照已就绪"}]}',
            'data: {"id":"e3","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ])
        evs = list(x.handle_stream("ws", "进展?", lang="zh"))
        cards = [e for e in evs if e.get("type") == "card"]
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["card"], "task_snapshot")
        self.assertEqual(cards[0]["data"]["id"], "t1")

    def test_stream_emits_card_on_handoff_tool(self):
        handoff = {"handoff": True, "ok": True, "task_id": "t1", "title": "Demo", "note": "已转交"}
        reg = {"revise_task": {"description": "d", "schema": {"type": "object", "properties": {}},
                               "fn": lambda a: handoff}}
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", reg)
        x._agent_id = "a"; x._sessions["ws"] = "s"
        x._jget = lambda m, p, b=None: {}
        x._req = lambda *a, **k: FakeStream([
            'data: {"id":"e1","type":"agent.custom_tool_use","name":"revise_task","input":{}}',
            'data: {"id":"e2","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ])
        evs = list(x.handle_stream("ws", "改颜色", lang="zh"))
        cards = [e for e in evs if e.get("type") == "card" and e.get("card") == "task_handoff"]
        self.assertEqual(len(cards), 1)
        self.assertTrue(cards[0]["data"]["ok"])

    def test_session_creates_with_incremental_streaming(self):
        posts = []
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", {})
        x._agent_id = "agent_x"
        x._jget = lambda m, p, b=None: posts.append((m, p, b)) or {"id": "sess_new"}
        x._ensure_session("ws")
        sess_posts = [b for m, p, b in posts if m == "POST" and p == "/sessions"]
        self.assertEqual(len(sess_posts), 1)
        self.assertTrue(sess_posts[0].get("incremental_streaming_enabled"))

    def test_agent_tools_include_toolset_and_custom(self):
        reg = {"list_projects": {"description": "d", "schema": {"type": "object", "properties": {}}}}
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", reg)
        tools = x._agent_tools()
        self.assertEqual(tools[0]["type"], "agent_toolset_20260401")
        self.assertEqual(tools[1]["type"], "custom")
        self.assertFalse(tools[1]["input_schema"].get("additionalProperties", True))

    def test_handle_stream_yields_partial_deltas(self):
        """QCA 增量流式：content_block_delta/text_delta → partial 累计文本；agent.message 落地。"""
        x = CloudXiaoO(tempfile.mkdtemp(), "pat", "env_x", {})
        x._agent_id = "a"; x._sessions["ws"] = "s"
        x._jget = lambda m, p, b=None: {}
        x._req = lambda *a, **k: FakeStream([
            'data: {"id":"e0","type":"agent.message_start"}',
            'data: {"id":"e1","type":"agent.content_block_delta","delta":{"type":"text_delta","text":"你"}}',
            'data: {"id":"e2","type":"agent.content_block_delta","delta":{"type":"text_delta","text":"好"}}',
            'data: {"id":"e3","type":"agent.message","content":[{"type":"text","text":"你好"}]}',
            'data: {"id":"e4","type":"session.status_idle","stop_reason":{"type":"end_turn"}}',
        ])
        evs = list(x.handle_stream("ws", "hi", lang="zh"))
        partials = [e["text"] for e in evs if e["type"] == "partial"]
        self.assertEqual(partials, ["你", "你好"])
        self.assertIn({"type": "message", "text": "你好"}, evs)
        self.assertEqual(evs[-1]["type"], "final")
        self.assertEqual(evs[-1]["text"], "你好")


if __name__ == "__main__":
    unittest.main()
