"""红点（未查看最新进度）+ 首页鼓励 + 任务永远可追加（ADR-075）。"""
import tempfile
import unittest

from app.fs.store import FsStore
from app.services.task_service import TaskService
from app.services.project_service import ProjectService
from app.domain.task import Task, TaskStatus
from app.api.server import _unseen, _encouragement


def _task(status, updated, seen):
    return Task(id="t", workspace_id="ws", goal="g", status=status,
                updated_at=updated, seen_at=seen)


class TestUnseen(unittest.TestCase):
    def test_noteworthy_unseen_when_updated_after_seen(self):
        # 有结果/需关注的歇脚态 + 有新进度 → 红点
        self.assertTrue(_unseen(_task(TaskStatus.REVIEW, "2026-06-27T10:00", "2026-06-27T09:00")))
        self.assertTrue(_unseen(_task(TaskStatus.DONE, "2026-06-27T10:00", "2026-06-27T09:00")))
        self.assertTrue(_unseen(_task(TaskStatus.FAILED, "2026-06-27T10:00", "2026-06-27T09:00")))
        self.assertTrue(_unseen(_task(TaskStatus.NEEDS_INPUT, "2026-06-27T10:00", "2026-06-27T09:00")))

    def test_seen_clears_dot(self):
        self.assertFalse(_unseen(_task(TaskStatus.REVIEW, "2026-06-27T10:00", "2026-06-27T10:00")))

    def test_running_not_noteworthy(self):
        # 进行中不亮红点（不打扰），即便 updated>seen
        self.assertFalse(_unseen(_task(TaskStatus.RUNNING, "2026-06-27T10:00", "2026-06-27T09:00")))
        self.assertFalse(_unseen(_task(TaskStatus.QUEUED, "2026-06-27T10:00", "2026-06-27T09:00")))


class TestMarkSeen(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-seen-")
        self.store = FsStore(self.root)
        self.psvc = ProjectService(self.store)
        self.tsvc = TaskService(self.store)

    def test_mark_seen_catches_up_to_updated(self):
        from app.domain.events import EventType
        p = self.psvc.create_project("ws", "P")
        t = self.tsvc.create_task("ws", "做点足够具体的事", project_id=p.id)
        self.tsvc.submit(t.id)
        self.store.append_event(t.id, EventType.STATUS_CHANGED, {"from": "queued", "to": "running"})
        self.tsvc.to_review(t.id)            # → REVIEW，updated_at 推进
        tk = self.store.get_task(t.id)
        self.assertTrue(_unseen(tk), "到了 REVIEW 且未看 → 应为未看")
        self.assertTrue(self.store.mark_seen(t.id))
        tk2 = self.store.get_task(t.id)
        self.assertEqual(tk2.seen_at, tk2.updated_at)
        self.assertFalse(_unseen(tk2), "标记已看后 → 不再是未看")


class TestEncouragement(unittest.TestCase):
    def test_pool_over_200_and_per_tier_nonempty(self):
        from app.encouragement import POOLS, total_count
        self.assertGreater(total_count(), 200)
        for tier, pool in POOLS.items():
            self.assertTrue(pool, f"{tier} 池不能为空")

    def test_picks_from_correct_tier(self):
        from app.encouragement import POOLS, tier_of, pick
        for done, running in [(8, 0), (4, 0), (2, 0), (1, 0), (0, 3), (0, 0)]:
            tier = tier_of(done, running)
            heads = {h for h, _ in POOLS[tier]}
            self.assertIn(pick(done, running, "seed")["headline"], heads)

    def test_deterministic_same_seed_stable(self):
        from app.encouragement import pick
        a = pick(4, 0, "2026-06-27:4:0")
        b = pick(4, 0, "2026-06-27:4:0")
        self.assertEqual(a, b)            # 同 seed → 同句（刷新不跳）

    def test_never_pushy_idle(self):
        # 安抚档绝不催促：不出现「待办/快去/赶紧/该」等 push 字眼
        from app.encouragement import POOLS
        pushy = ["待办", "快去", "赶紧", "抓紧", "别偷懒", "该干活"]
        for head, sub in POOLS["idle"]:
            for p in pushy:
                self.assertNotIn(p, head + sub, f"安抚档不应催促：{head}/{sub}")

    def test_en_pool_parity(self):
        # 英文池与中文池逐档等长、同序（索引一一对应，保证当天选中同一句的英译版）
        from app.encouragement import POOLS, POOLS_EN
        self.assertEqual(set(POOLS), set(POOLS_EN))
        for tier in POOLS:
            self.assertEqual(len(POOLS[tier]), len(POOLS_EN[tier]), f"{tier} 中英条数应一致")

    def test_lang_en_picks_english_same_index(self):
        # lang='en' 取英文池；同 seed/同档 → 与中文同一索引（成对的英译版）
        from app.encouragement import POOLS, POOLS_EN, pick, tier_of
        for done, running in [(8, 0), (4, 0), (2, 0), (1, 0), (0, 3), (0, 0)]:
            seed = f"s:{done}:{running}"
            tier = tier_of(done, running)
            en_heads = {h for h, _ in POOLS_EN[tier]}
            got = pick(done, running, seed, lang="en")["headline"]
            self.assertIn(got, en_heads)
            # 找中文同 seed 命中的索引，英文应在同一索引
            zh = pick(done, running, seed, lang="zh")["headline"]
            idx = [h for h, _ in POOLS[tier]].index(zh)
            self.assertEqual(got, POOLS_EN[tier][idx][0])

    def test_en_idle_never_pushy(self):
        from app.encouragement import POOLS_EN
        pushy = ["todo", "hurry", "get to work", "stop slacking", "you should", "must do"]
        for head, sub in POOLS_EN["idle"]:
            low = (head + " " + sub).lower()
            for p in pushy:
                self.assertNotIn(p, low, f"idle EN must not nag: {head}/{sub}")


class TestReopen(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-reopen-")
        self.store = FsStore(self.root)
        self.psvc = ProjectService(self.store)
        self.tsvc = TaskService(self.store)

    def test_done_task_can_reopen(self):
        from app.domain.events import EventType
        p = self.psvc.create_project("ws", "P")
        t = self.tsvc.create_task("ws", "做个足够具体的东西", project_id=p.id)
        self.tsvc.submit(t.id)
        self.store.append_event(t.id, EventType.STATUS_CHANGED, {"from": "queued", "to": "running"})
        self.tsvc.to_review(t.id)
        self.tsvc.accept(t.id)               # → DONE（终态）
        self.assertEqual(self.store.get_task(t.id).status, TaskStatus.DONE)
        self.tsvc.reopen(t.id, "再加个页脚")   # 永远可追加 → 重新打开
        self.assertEqual(self.store.get_task(t.id).status, TaskStatus.RUNNING)


if __name__ == "__main__":
    unittest.main()
