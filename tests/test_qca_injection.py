"""QCA 动态资源注入的线格式测试（离线，伪造 _req 捕获请求）。

覆盖实测形状（docs/05 §9）：
- 凭证/env → session body `environment_variables`（KEY=VAL 换行串）
- MCP → agent `mcp_servers` 形状 `{name, type:"url", url}` + environment 放行 allow_mcp_servers
- skill 引用 → agent `skills` 形状 `{type, skill_id}`
"""
import io
import json
import unittest

from app.engine.adapter import RunSpec
from app.engine.qca import QcaAdapter


class _Resp(io.BytesIO):
    """既支持 `with _req() as r: r.read()` 也支持 `_req().read()`。"""
    def __enter__(self): return self
    def __exit__(self, *a): return False
    @property
    def status(self): return 200


def _sse(events):
    """把事件列表打成 SSE 字节流（每条一行 data:）。"""
    return ("".join(f"data: {json.dumps(e)}\n\n" for e in events)).encode()


class FakeQca(QcaAdapter):
    """记录所有 HTTP 请求；按 path 返回最小可用的假响应。"""
    def __init__(self):
        super().__init__("pat", "agent_X", "env_Y")
        self.reqs = []  # [(method, path, body)]
        self.stream_blobs = []  # 每次 GET .../events/stream 依次返回一段 SSE
        self.events_list = []   # GET .../events（非流式）返回的事件（用于续传重建 seen）
        self.events_pages = []  # 分页模式：每次 GET .../events 依次弹出一页（含 has_more/last_id）

    def _req(self, method, path, body=None, stream=False):
        self.reqs.append((method, path, body))
        if "/events/stream" in path:
            return _Resp(self.stream_blobs.pop(0) if self.stream_blobs else b"")
        if method == "GET" and path.split("?")[0].endswith("/events"):
            if self.events_pages:
                return _Resp(json.dumps(self.events_pages.pop(0)).encode())
            return _Resp(json.dumps({"data": self.events_list, "has_more": False}).encode())
        if method == "GET" and path.startswith("/agents/"):
            return _Resp(json.dumps({"id": "agent_X", "version": 1, "mcp_servers": [],
                                     "skills": [], "system": "", "tools": []}).encode())
        if method == "GET" and path.startswith("/environments/"):
            return _Resp(json.dumps({"id": "env_Y", "version": 1,
                                     "config": {"networking": {"allow_mcp_servers": False}}}).encode())
        if method == "POST" and path == "/sessions":
            return _Resp(json.dumps({"id": "sess_1"}).encode())
        return _Resp(b"{}")

    def body_for(self, method, path_prefix):
        for m, p, b in self.reqs:
            if m == method and p.startswith(path_prefix):
                return b
        return None


class TestQcaInjection(unittest.TestCase):
    def test_env_goes_to_session_environment_variables(self):
        a = FakeQca()
        a.start_run(RunSpec(goal="做点事", env={"OPENAI_API_KEY": "sk-1", "REGION": "us"}))
        body = a.body_for("POST", "/sessions")
        self.assertIn("environment_variables", body)
        self.assertEqual(body["environment_variables"], "OPENAI_API_KEY=sk-1\nREGION=us")

    def test_no_env_no_field(self):
        a = FakeQca()
        a.start_run(RunSpec(goal="做点事"))
        self.assertNotIn("environment_variables", a.body_for("POST", "/sessions"))

    def test_mcp_injected_into_agent_and_env_allowed(self):
        a = FakeQca()
        a.start_run(RunSpec(goal="x", mcp=[{"name": "ctx7", "url": "https://m/mcp"},
                                           {"name": "local", "command": "npx"}]))
        put = a.body_for("PUT", "/agents/")
        self.assertEqual(put["mcp_servers"], [{"name": "ctx7", "type": "url", "url": "https://m/mcp"}])
        # 带 url 的远程 MCP 才注入；本地 stdio（无 url）被跳过
        self.assertEqual(len(put["mcp_servers"]), 1)
        # environment 放行 allow_mcp_servers
        env_put = a.body_for("PUT", "/environments/")
        self.assertTrue(env_put["config"]["networking"]["allow_mcp_servers"])

    def test_skill_reference_injected_into_agent(self):
        a = FakeQca()
        a.start_run(RunSpec(goal="x", skills=[{"type": "custom", "skill_id": "s_1"},
                                              {"type": "qoder", "skill_id": "s_2"}]))
        put = a.body_for("PUT", "/agents/")
        self.assertEqual(put["skills"], [{"type": "custom", "skill_id": "s_1"},
                                         {"type": "qoder", "skill_id": "s_2"}])

    def test_no_resources_no_agent_put(self):
        # 无 mcp/skill → 不发 agent PUT（零额外请求）
        a = FakeQca()
        a.start_run(RunSpec(goal="x"))
        self.assertIsNone(a.body_for("PUT", "/agents/"))

    def test_mcp_auth_headers_preserved(self):
        # 鉴权透传：headers 字典随 MCP 一起注入 agent
        a = FakeQca()
        a.start_run(RunSpec(goal="x", mcp=[{"name": "ctx7", "url": "https://m/mcp",
                                            "headers": {"Authorization": "Bearer tok"}}]))
        put = a.body_for("PUT", "/agents/")
        self.assertEqual(put["mcp_servers"][0]["headers"], {"Authorization": "Bearer tok"})

    def test_norm_mcp_drops_empty_headers(self):
        self.assertEqual(QcaAdapter._norm_mcp([{"name": "x", "url": "u", "headers": {}}]),
                         [{"name": "x", "type": "url", "url": "u"}])

    def test_upload_skill_posts_zip_multipart(self):
        import urllib.request
        captured = {}

        def fake_urlopen(req, timeout=0):
            captured["url"] = req.full_url
            captured["ctype"] = req.headers.get("Content-type")
            captured["body"] = req.data
            return _Resp(json.dumps({"id": "skill_xyz", "name": "周报"}).encode())

        orig = urllib.request.urlopen
        urllib.request.urlopen = fake_urlopen
        try:
            a = FakeQca()
            res = a.upload_skill("周报", "按模板汇总本周进展", "周报技能")
        finally:
            urllib.request.urlopen = orig
        self.assertEqual(res["id"], "skill_xyz")
        self.assertTrue(captured["url"].endswith("/skills"))
        self.assertIn("multipart/form-data", captured["ctype"])
        # body 是 multipart：文件段从 \r\n\r\n 后开始的 zip，到收尾 boundary 前结束
        import io as _io
        import zipfile as _zip
        raw = captured["body"]
        zip_start = raw.index(b"\r\n\r\n") + 4
        zip_end = raw.rindex(b"\r\n--")           # 收尾 boundary 前
        z = _zip.ZipFile(_io.BytesIO(raw[zip_start:zip_end]))
        md = z.read("SKILL.md").decode()
        self.assertIn("name: 周报", md)
        self.assertIn("按模板汇总本周进展", md)

    def test_upload_skill_zip_posts_raw_bytes(self):
        import urllib.request
        captured = {}

        def fake_urlopen(req, timeout=0):
            captured["body"] = req.data
            captured["ctype"] = req.headers.get("Content-type")
            return _Resp(json.dumps({"id": "skill_z", "name": "from-zip"}).encode())

        orig = urllib.request.urlopen
        urllib.request.urlopen = fake_urlopen
        try:
            a = FakeQca()
            res = a.upload_skill_zip(b"PK\x03\x04rawzipbytes", filename="my-skill")
        finally:
            urllib.request.urlopen = orig
        self.assertEqual(res["id"], "skill_z")
        self.assertIn("multipart/form-data", captured["ctype"])
        self.assertIn(b"PK\x03\x04rawzipbytes", captured["body"])
        self.assertIn(b'filename="my-skill.zip"', captured["body"])  # 自动补 .zip

    def test_resume_run_reuses_session_no_new_session(self):
        # 续传：复用已有 session 发新指令，不新建 /sessions
        a = FakeQca()
        rid = a.resume_run("sess_abc", RunSpec(goal="标题再大胆点"))
        self.assertEqual(rid, "sess_abc")
        self.assertNotIn(("POST", "/sessions"), [(m, p) for m, p, _ in a.reqs], "续传不应新建 session")
        ev = a.body_for("POST", "/sessions/sess_abc/events")
        self.assertEqual(ev["events"][0]["content"][0]["text"], "标题再大胆点")

    def test_resume_reseeds_seen_from_cloud_restart_safe(self):
        # 重启安全：续传时从云端事件列表重建 seen（即便内存 seen 是空的）→ 回放被跳过
        a = FakeQca()
        a.events_list = [{"id": "e1"}, {"id": "e2"}]   # 会话里已有 2 条（上一轮）
        a.resume_run("sess_x", RunSpec(goal="继续"))
        self.assertEqual(a._seen["sess_x"], {"e1", "e2"}, "续传应把已有事件灌进 seen")
        # 模拟回放 e1/e2 + 新 e3：只产出新一轮
        a.stream_blobs = [_sse([
            {"id": "e1", "type": "agent.message", "content": [{"type": "text", "text": "旧"}]},
            {"id": "e2", "type": "session.status_idle", "stop_reason": {"type": "end_turn"}},
            {"id": "e3", "type": "agent.message", "content": [{"type": "text", "text": "新结果"}]},
            {"id": "e4", "type": "session.status_idle", "stop_reason": {"type": "end_turn"}}])]
        out = [(e.kind, e.text) for e in a.stream_events("sess_x")]
        self.assertNotIn(("done", "旧"), out)
        self.assertEqual(out[-1], ("done", "新结果"))

    def test_resume_paginates_full_history_no_tail_replay(self):
        """回归（2026-07-02 用户报「续聊时马上重现上一轮最后几条消息」）：
        事件列表默认 asc + 单页上限——只拉一页时**尾部不进 seen**，回放把旧尾巴当新事件重叙。
        修复后按 has_more/last_id 翻页拉全：尾部 e3 也在基线里，只产出真正的新事件 e4。"""
        a = FakeQca()
        a.events_pages = [
            {"data": [{"id": "e1"}, {"id": "e2"}], "has_more": True, "last_id": "e2"},
            {"data": [{"id": "e3"}], "has_more": False, "last_id": "e3"},   # ← 尾页（修复前拿不到）
        ]
        a.resume_run("sess_p", RunSpec(goal="继续"))
        self.assertEqual(a._seen["sess_p"], {"e1", "e2", "e3"}, "基线必须含跨页的全部事件")
        self.assertEqual(a._stream_after.get("sess_p"), "e3", "续传应记录 SSE 起点 after_id")
        # 第二页请求应带游标
        paged = [p for m, p, _ in a.reqs if m == "GET" and "/events?" in p]
        self.assertTrue(any("after_id=e2" in p for p in paged), "翻页应带 after_id 游标")
        # 流回放 e1..e3 + 新 e4 → 只产出 e4（旧尾巴 e3 不再重现）
        a.stream_blobs = [_sse([
            {"id": "e1", "type": "agent.message", "content": [{"type": "text", "text": "旧A"}]},
            {"id": "e3", "type": "agent.message", "content": [{"type": "text", "text": "旧尾巴"}]},
            {"id": "e4", "type": "agent.message", "content": [{"type": "text", "text": "新回复"}]},
            {"id": "e5", "type": "session.status_idle", "stop_reason": {"type": "end_turn"}}])]
        out = [(e.kind, e.text) for e in a.stream_events("sess_p", after_id=a._stream_after.get("sess_p"))]
        stream_paths = [p for m, p, _ in a.reqs if m == "GET" and "/events/stream" in p]
        self.assertTrue(any("after_id=e3" in p for p in stream_paths), "SSE 应从 after_id 续读")
        self.assertNotIn(("done", "旧尾巴"), out)
        texts = [t for _, t in out]
        self.assertNotIn("旧A", texts)
        self.assertEqual(out[-1], ("done", "新回复"))

    def test_incremental_streaming_flag_and_partial_events(self):
        """打字机（ADR-114）：session 创建带 incremental_streaming_enabled；
        content_block_delta/text_delta → RunEvent('partial', 累计文本)；agent.message 落地后重置。"""
        a = FakeQca()
        a.stream_blobs = [_sse([
            {"id": "i0", "type": "agent.message_start"},
            {"id": "i1", "type": "agent.content_block_delta", "delta": {"type": "text_delta", "text": "你好"}},
            {"id": "i2", "type": "agent.content_block_delta", "delta": {"type": "text_delta", "text": "，世界"}},
            {"id": "i3", "type": "agent.content_block_delta", "delta": {"type": "input_json_delta", "partial_json": "{"}},  # 非文本增量：忽略
            {"id": "i4", "type": "agent.message", "content": [{"type": "text", "text": "你好，世界"}]},
            {"id": "i5", "type": "session.status_idle", "stop_reason": {"type": "end_turn"}}])]
        a.start_run(RunSpec(goal="打个招呼"))
        body = a.body_for("POST", "/sessions")
        self.assertTrue(body.get("incremental_streaming_enabled"), "session 应开增量流式")
        events = list(a.stream_events("sess_1"))
        out = [(e.kind, e.text) for e in events]
        partials = [t for k, t in out if k == "partial"]
        self.assertEqual(partials, ["你好", "你好，世界"], "partial 为累计文本、逐块推进")
        self.assertIn(("done", "你好，世界"), out)                     # 完整消息照常收尾
        self.assertEqual([e.data.get("event_id") for e in events if e.kind == "partial"], ["i1", "i2"])
        self.assertEqual(events[-1].data.get("event_id"), "i5")

    def test_agent_message_not_truncated(self):
        """长回复不应在适配器层被 [:2000] 腰斩（任务页对话要展示全文）。"""
        long_text = "【第 1 段】\n" + ("报告正文。" * 800)   # >4000 字
        a = FakeQca()
        a.stream_blobs = [_sse([
            {"id": "e1", "type": "agent.message", "content": [{"type": "text", "text": long_text}]},
            {"id": "e2", "type": "session.status_idle", "stop_reason": {"type": "end_turn"}},
        ])]
        out = [(e.kind, e.text) for e in a.stream_events("sess_1")]
        steps = [t for k, t in out if k == "step"]
        self.assertEqual(len(steps), 1)
        self.assertEqual(len(steps[0]), len(long_text))
        self.assertEqual(out[-1], ("done", long_text))

    def test_stream_cancel_filters_turn_cancelled_message(self):
        """QCA 平台 cancel：agent.message 占位「Turn cancelled」不进 step；以 status_idle cancel 收尾。"""
        a = FakeQca()
        a.stream_blobs = [_sse([
            {"id": "c1", "type": "agent.message", "content": [{"type": "text", "text": "Turn cancelled"}]},
            {"id": "c2", "type": "session.status_idle", "stop_reason": {"type": "cancel"}},
        ])]
        out = [(e.kind, e.text, (e.data or {}).get("stop_reason")) for e in a.stream_events("sess_1")]
        steps = [t for k, t, _ in out if k == "step"]
        self.assertEqual(steps, [])
        self.assertEqual(out[-1][0], "done")
        self.assertEqual(out[-1][2], "cancel")

    def test_stream_dedup_skips_replayed_events(self):
        # QCA 每轮回放整段 history；续传时按已见 id 去重，只产出新事件
        a = FakeQca()
        turn1 = [{"id": "e1", "type": "agent.message", "content": [{"type": "text", "text": "做完了 A"}]},
                 {"id": "e2", "type": "session.status_idle", "stop_reason": {"type": "end_turn"}}]
        # 第二轮：回放 e1/e2 + 新事件 e3/e4
        turn2 = turn1 + [{"id": "e3", "type": "agent.message", "content": [{"type": "text", "text": "又做完了 B"}]},
                         {"id": "e4", "type": "session.status_idle", "stop_reason": {"type": "end_turn"}}]
        a.stream_blobs = [_sse(turn1), _sse(turn2)]
        out1 = [(e.kind, e.text) for e in a.stream_events("sess_x")]
        self.assertEqual(out1[-1], ("done", "做完了 A"))
        out2 = [(e.kind, e.text) for e in a.stream_events("sess_x")]
        # 回放的 e1/e2 被跳过；只剩新一轮的 step+done
        self.assertNotIn(("done", "做完了 A"), out2)
        self.assertEqual(out2[-1], ("done", "又做完了 B"))

    def test_injection_failure_does_not_block_run(self):
        # 注入失败（PUT 抛错）时任务仍照常建 session
        import urllib.error

        class Boom(FakeQca):
            def _req(self, method, path, body=None, stream=False):
                if method == "PUT" and path.startswith("/agents/"):
                    raise urllib.error.HTTPError(path, 500, "boom", {}, None)
                return super()._req(method, path, body, stream)

        a = Boom()
        rid = a.start_run(RunSpec(goal="x", skills=[{"type": "custom", "skill_id": "s"}]))
        self.assertEqual(rid, "sess_1")  # 仍拿到 session
        # 失败原因记录在 last_inject_error（上层写活动流告知用户，不再静默）
        self.assertIsNotNone(a.last_inject_error)
        self.assertIn("HTTPError", a.last_inject_error)

    def test_injection_success_clears_last_error(self):
        a = FakeQca()
        a.last_inject_error = "stale"
        a.start_run(RunSpec(goal="x", skills=[{"type": "custom", "skill_id": "s"}]))
        self.assertIsNone(a.last_inject_error)

    def test_no_resources_keeps_error_none(self):
        a = FakeQca()
        a.start_run(RunSpec(goal="x"))
        self.assertIsNone(a.last_inject_error)


if __name__ == "__main__":
    unittest.main()
