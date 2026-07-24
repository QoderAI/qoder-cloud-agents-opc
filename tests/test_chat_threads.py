import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.services.chat_threads import ChatThreadService


class TestChatThreads(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="operra-threads-"))
        (self.root / ".operra").mkdir()
        self.svc = ChatThreadService(self.root)

    def test_create_auto_title_search_and_archive(self):
        t = self.svc.create()
        self.svc.write_messages(t["id"], [{"role": "user", "text": "帮我分析本周销售数据"},
                                           {"role": "bot", "text": "好的"}])
        self.assertIn("分析本周销售", self.svc.get(t["id"])["title"])
        self.assertEqual(self.svc.list(query="销售")[0]["id"], t["id"])
        self.svc.update(t["id"], archived=True)
        self.assertEqual(self.svc.list(), [])
        self.assertEqual(self.svc.list(archived=True)[0]["id"], t["id"])

    def test_long_thread_compacts_to_visible_editable_memory(self):
        t = self.svc.create("长会话")
        msgs = [{"role": "user" if i % 2 == 0 else "bot", "text": f"第 {i} 条长期上下文"} for i in range(130)]
        self.svc.write_messages(t["id"], msgs)
        row = self.svc.get(t["id"])
        self.assertEqual(len(row["messages"]), 60)
        self.assertIn("自动压缩", row["memory"])
        self.assertIn("第 0 条", row["memory"])
        self.svc.update(t["id"], memory="用户确认：周报用中文")
        self.assertEqual(self.svc.get(t["id"])["memory"], "用户确认：周报用中文")

    def test_migrates_legacy_chat_json(self):
        legacy = [{"role": "user", "text": "旧问题"}, {"role": "bot", "text": "旧回答"}]
        (self.root / ".operra" / "chat.json").write_text(json.dumps(legacy, ensure_ascii=False))
        rows = self.svc.list()
        self.assertEqual(rows[0]["id"], "chat_legacy")
        self.assertEqual(self.svc.get("chat_legacy")["messages"], legacy)

    def test_concurrent_service_instances_do_not_lose_new_threads(self):
        def create(index):
            return ChatThreadService(self.root).create(f"并发会话 {index}")["id"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(create, range(24)))
        rows = ChatThreadService(self.root).list()
        self.assertEqual({row["id"] for row in rows}, set(ids))
        self.assertEqual(len(rows), 24)


if __name__ == "__main__":
    unittest.main()
