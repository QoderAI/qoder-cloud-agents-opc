"""Oopz 会话服务器持久化（ADR-110 Phase C）：服务端为真、localStorage 只当缓存。
工作台线程 → 隐藏 workspace 系统项目 .operra/chat.json；项目线程 → 该项目 .operra/chat.json。"""
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.fs.store import FsStore
from app.services.project_service import ProjectService


class TestChatPersist(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="operra-chat-")
        self.app = build_app(db_path=":memory:", workspace_root=self.home)
        self.client = TestClient(self.app)

    def test_store_roundtrip_and_cap(self):
        store = FsStore(tempfile.mkdtemp(prefix="operra-chatfs-"))
        p = ProjectService(store).create_project("ws", "X")
        self.assertEqual(store.read_chat(p.id), [])
        msgs = [{"role": "user", "text": f"m{i}"} for i in range(250)]
        store.write_chat(p.id, msgs)
        got = store.read_chat(p.id)
        self.assertEqual(len(got), 200)                      # 只留最近 200 条
        self.assertEqual(got[-1]["text"], "m249")
        # 会话是机器态：落 .operra、不进 git（.gitignore 已挡 .operra/）
        from pathlib import Path
        self.assertTrue((Path(store.project_dir(p.id)) / ".operra" / "chat.json").exists())

    def test_api_workspace_thread(self):
        r = self.client.get("/api/chat?ctx=ws").json()
        self.assertEqual(r["messages"], [])
        put = self.client.put("/api/chat", json={"ctx": "ws", "messages": [
            {"role": "user", "text": "你好"}, {"role": "bot", "text": "在。", "ts": 1},
            {"loading": True},                                # 非法条目（无 role/text）应被丢弃
        ]}).json()
        self.assertTrue(put["ok"])
        r = self.client.get("/api/chat?ctx=ws").json()
        self.assertEqual([m["text"] for m in r["messages"]], ["你好", "在。"])

    def test_api_project_thread_and_unknown(self):
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.client, "P", "g")["id"]
        self.client.put("/api/chat", json={"ctx": f"p:{pid}", "messages": [{"role": "user", "text": "建个任务"}]})
        r = self.client.get(f"/api/chat?ctx=p:{pid}").json()
        self.assertEqual(r["messages"][0]["text"], "建个任务")
        # 不存在的项目/非法 ctx → 空/不写，不报错
        self.assertEqual(self.client.get("/api/chat?ctx=p:proj_nope").json()["messages"], [])
        self.assertFalse(self.client.put("/api/chat", json={"ctx": "t:task_x", "messages": []}).json()["ok"])

    def test_multi_thread_api_title_search_memory_and_archive(self):
        a = self.client.post("/api/chat-threads", json={"ctx": "ws"}).json()
        b = self.client.post("/api/chat-threads", json={"ctx": "ws", "title": "第二个话题"}).json()
        saved = self.client.put(f"/api/chat-threads/{a['id']}/messages", json={"ctx": "ws", "messages": [
            {"role": "user", "text": "查一下咖啡项目进度"}, {"role": "bot", "text": "在轨"},
        ]}).json()
        self.assertIn("咖啡项目", saved["title"])
        self.assertEqual(self.client.get("/api/chat-threads?ctx=ws&q=咖啡").json()[0]["id"], a["id"])
        patched = self.client.patch(f"/api/chat-threads/{a['id']}", json={
            "ctx": "ws", "memory": "用户偏好简短回答", "title": "咖啡进度",
        }).json()
        self.assertEqual(patched["memory"], "用户偏好简短回答")
        full = self.client.get(f"/api/chat-threads/{a['id']}?ctx=ws").json()
        self.assertEqual(len(full["messages"]), 2)
        self.client.patch(f"/api/chat-threads/{a['id']}", json={"ctx": "ws", "archived": True})
        active_ids = [r["id"] for r in self.client.get("/api/chat-threads?ctx=ws").json()]
        self.assertNotIn(a["id"], active_ids); self.assertIn(b["id"], active_ids)
        self.assertEqual(self.client.get("/api/chat-threads?ctx=ws&archived=true").json()[0]["id"], a["id"])


if __name__ == "__main__":
    unittest.main()
