"""Project 抽象 + 项目状态推导 + 今日简报 + LUI（ADR-017）。"""
import unittest

from app.store.event_store import EventStore
from app.services.task_service import TaskService
from app.services.project_service import ProjectService
from app.services.project_pulse import ProjectPulseService
from app.domain.task import TaskStatus
from app.dispatch.dispatcher import Dispatcher
from app.operator.operator import Operator
from app.intent.parser import RuleBasedIntentParser, PROJECT_CREATE, TASK_ASSIGN_PROJECT, TASK_CREATE
from tests.test_dispatcher import FakeAdapter, FakeRegistry, Ev, create_via_op

WS = "ws"


class TestProjectCrud(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.tsvc = TaskService(self.store)
        self.psvc = ProjectService(self.store)

    def test_create_list_link(self):
        p = self.psvc.create_project(WS, "咖啡电商", "做到月销 1000 单")
        self.assertIn(p.id, [x.id for x in self.store.list_projects(WS)])
        t = self.tsvc.create_task(WS, "做一版落地页足够具体的描述", project_id=p.id)
        self.assertEqual([x.id for x in self.store.tasks_of_project(p.id)], [t.id])

    def test_create_normalizes_name(self):
        self.assertEqual(self.psvc.create_project(WS, "   ").name, "未命名项目")   # 全空白→默认
        self.assertEqual(self.psvc.create_project(WS, "  咖啡店  ").name, "咖啡店")  # 去空白
        self.assertEqual(len(self.psvc.create_project(WS, "x" * 300).name), self.psvc.NAME_MAX)  # 超长截断
        self.assertEqual(self.psvc.create_project(WS, "P", "  目标  ").goal, "目标")   # 目标去空白

    def test_status_neutral_stats(self):
        # health（复杂状态）已删，只留中性统计：counts(按桶) / open_loops / recent_done
        p = self.psvc.create_project(WS, "X")
        self.assertEqual(self.psvc.status(p.id).counts, {})
        t = self.tsvc.create_task(WS, "做个足够具体的任务描述内容", project_id=p.id)
        self.tsvc.submit(t.id); self.tsvc.mark_running(t.id, "e", "r")
        self.assertEqual(self.psvc.status(p.id).open_loops, 1)
        self.tsvc.to_review(t.id); self.tsvc.accept(t.id)
        st = self.psvc.status(p.id)
        self.assertEqual(st.open_loops, 0)
        self.assertEqual(st.counts.get("done"), 1)
        self.assertIn(t.title[:6], " ".join(st.recent_done))
        self.assertNotIn("health", st.to_dict())   # 复杂状态字段已彻底删除

    def test_list_status_uses_one_project_snapshot_during_index_repair(self):
        project = self.psvc.create_project(WS, "并发索引项目")
        # list_projects 已经给出有效快照后，不应再经可变 index 二次查找。
        self.store.get_project = lambda _project_id: (_ for _ in ()).throw(
            AssertionError("list_status must not look up the same project twice")
        )
        statuses = self.psvc.list_status(WS)
        self.assertEqual([item.project.id for item in statuses], [project.id])

    def test_review_counts_as_done_not_open(self):
        # ADR-079：有结果(REVIEW)即视为完成——不再算「未结」，且进 recent_done
        p = self.psvc.create_project(WS, "X")
        t = self.tsvc.create_task(WS, "做个足够具体的任务描述内容", project_id=p.id)
        self.tsvc.submit(t.id); self.tsvc.mark_running(t.id, "e", "r"); self.tsvc.to_review(t.id)
        st = self.psvc.status(p.id)   # 停在 REVIEW（没 accept）
        self.assertEqual(st.open_loops, 0, "有结果的任务不应算未结")
        self.assertIn(t.title[:6], " ".join(st.recent_done), "REVIEW 应进最近完成")


class TestQuietProjectPulse(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.tasks = TaskService(self.store)
        self.project = ProjectService(self.store).create_project(WS, "咖啡店")
        self.pulse = ProjectPulseService(self.store)

    def _review(self, goal: str):
        task = self.tasks.create_task(WS, goal, project_id=self.project.id)
        self.tasks.submit(task.id)
        self.tasks.mark_running(task.id, "e", "r")
        return task

    def test_latest_value_uses_clean_deliverable_not_process(self):
        task = self._review("完成落地页")
        self.tasks.activity(task.id, "读取文件并检查 CSS", process=True)
        self.tasks.activity(task.id, "Now I need to use Bash.\n\n## 交付结果\n手冲咖啡落地页已完成，可直接预览 `index.html`。", deliverable=True)
        self.tasks.add_artifact(task.id, "file", "index.html", name="index.html")
        self.tasks.to_review(task.id)
        pulse = self.pulse.latest(self.project.id)
        self.assertEqual(pulse["task_id"], task.id)
        self.assertEqual(pulse["result"], "手冲咖啡落地页已完成，可直接预览 index.html。")
        self.assertEqual(pulse["artifact"]["ref"], "index.html")
        self.assertNotIn("Bash", pulse["result"])

    def test_running_task_does_not_replace_last_outcome(self):
        done = self._review("已交付的页面")
        self.tasks.activity(done.id, "页面已经上线前验收。", deliverable=True)
        self.tasks.to_review(done.id)
        running = self._review("正在做新页面")
        self.tasks.activity(running.id, "还在分析", process=True)
        self.assertEqual(self.pulse.latest(self.project.id)["task_id"], done.id)
        self.tasks.to_review(running.id)
        self.assertEqual(self.pulse.latest(self.project.id)["task_id"], done.id,
                         "只有状态收口、没有正式成果的 Task 不应盖过真实交付")

    def test_falls_back_to_artifact_or_title_and_empty_project_is_none(self):
        self.assertIsNone(self.pulse.latest(self.project.id))
        task = self._review("导出报告")
        self.tasks.add_artifact(task.id, "file", "reports/q2.pdf", name="Q2 报告.pdf")
        self.tasks.to_review(task.id)
        self.assertEqual(self.pulse.latest(self.project.id)["result"], "已交付 Q2 报告.pdf")

    def test_recent_returns_outcome_timeline_without_process_only_tasks(self):
        first = self._review("第一份成果")
        self.tasks.activity(first.id, "第一份报告已经完成。", deliverable=True)
        self.tasks.to_review(first.id)
        second = self._review("第二份成果")
        self.tasks.activity(second.id, "第二份页面已经完成。", deliverable=True)
        self.tasks.to_review(second.id)
        noise = self._review("只有过程")
        self.tasks.activity(noise.id, "正在读取文件", process=True)
        self.tasks.to_review(noise.id)

        recent = self.pulse.recent(self.project.id, limit=8)
        self.assertEqual([x["task_id"] for x in recent], [second.id, first.id])
        self.assertEqual(self.pulse.recent(self.project.id, limit=1)[0]["task_id"], second.id)


class TestProjectLUI(unittest.TestCase):
    def test_parser_and_operator(self):
        p = RuleBasedIntentParser().parse("新建项目 咖啡电商")
        self.assertEqual(p.action, PROJECT_CREATE)
        self.assertEqual(p.slots["name"], "咖啡电商")

        store = EventStore(":memory:"); tsvc = TaskService(store); psvc = ProjectService(store)
        disp = Dispatcher(tsvc, registry=FakeRegistry(FakeAdapter([[Ev("done", "ok")]])), sleep=lambda _: None)
        op = Operator(tsvc, disp, project_service=psvc)
        r = op.handle(WS, "开个项目叫 增长")
        self.assertEqual(r.action, PROJECT_CREATE)
        self.assertEqual([x.name for x in store.list_projects(WS)], ["增长"])


class TestTaskProjectLinking(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.tsvc = TaskService(self.store)
        self.psvc = ProjectService(self.store)
        disp = Dispatcher(self.tsvc, registry=FakeRegistry(FakeAdapter([[Ev("done", "ok")]] * 6)),
                          sleep=lambda _: None)
        self.op = Operator(self.tsvc, disp, project_service=self.psvc)

    def _wait(self, tid, status, tries=300):
        import time
        for _ in range(tries):
            t = self.store.get_task(tid)
            if t and t.status == status:
                return t
            time.sleep(0.01)
        return self.store.get_task(tid)

    def test_parse_create_in_project(self):
        i = RuleBasedIntentParser().parse("在咖啡电商项目下做一版落地页")
        self.assertEqual(i.action, TASK_CREATE)
        self.assertEqual(i.slots["project_ref"], "咖啡电商")
        self.assertEqual(i.slots["goal"], "做一版落地页")

    def test_no_emoji_in_summary(self):
        import re
        emoji = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")
        p = self.psvc.create_project(WS, "P", "g")
        t = self.tsvc.create_task(WS, "做个一定会失败的足够长任务描述", project_id=p.id)
        self.tsvc.submit(t.id); self.tsvc.mark_running(t.id, "e", "r"); self.tsvc.fail(t.id, "炸了")
        # Oopz 规则版状态汇报：纯文本、无 emoji，但文字标签仍在
        reply = self.op._summary(WS).reply
        self.assertFalse(emoji.search(reply), reply)
        self.assertIn("出错", reply)

    def test_parse_assign(self):
        i = RuleBasedIntentParser().parse("把「落地页」放到咖啡电商项目")
        self.assertEqual(i.action, TASK_ASSIGN_PROJECT)
        self.assertEqual(i.target_ref, "落地页")
        self.assertEqual(i.slots["project_ref"], "咖啡电商")

    def test_create_in_project_links(self):
        self.psvc.create_project(WS, "咖啡电商")
        r = create_via_op(self.op, WS, "在咖啡电商项目下做一版完整的单页落地页带支付")
        self.assertEqual(r.action, TASK_CREATE)
        self._wait(r.task_id, TaskStatus.REVIEW)
        proj = self.store.list_projects(WS)[0]
        self.assertIn(r.task_id, [t.id for t in self.store.tasks_of_project(proj.id)])
        # 项目状态因此充实：有任务（counts 非空）
        self.assertTrue(self.psvc.status(proj.id).counts)

    def test_create_in_project_auto_creates_project(self):
        r = create_via_op(self.op, WS, "在增长项目下做一份本月获客计划详细点")
        self.assertEqual([p.name for p in self.store.list_projects(WS)], ["增长"])
        self.assertTrue(self.store.tasks_of_project(self.store.list_projects(WS)[0].id))

    def test_assign_existing_task(self):
        t = self.tsvc.create_task(WS, "做一版卖咖啡的落地页详细需求")
        self.psvc.create_project(WS, "咖啡电商")
        r = self.op.handle(WS, "把「落地页」放到咖啡电商项目")
        self.assertEqual(r.action, TASK_ASSIGN_PROJECT)
        proj = self.store.list_projects(WS)[0]
        self.assertEqual(self.store.get_task(t.id).project_id, proj.id)

    def test_assign_is_gracefully_rejected_when_store_cannot_move_repository_task(self):
        class RepositoryStore(EventStore):
            def set_task_project(self, task_id, project_id):
                raise NotImplementedError("project is repository")

        store = RepositoryStore(":memory:")
        tasks = TaskService(store)
        projects = ProjectService(store)
        projects.create_project(WS, "旧项目")
        projects.create_project(WS, "新项目")
        task = tasks.create_task(WS, "完成一份旧项目落地页", project_id=store.list_projects(WS)[0].id)
        disp = Dispatcher(tasks, registry=FakeRegistry(FakeAdapter([[Ev("done", "ok")]])), sleep=lambda _: None)
        op = Operator(tasks, disp, project_service=projects)

        r = op.handle(WS, "把「旧项目落地页」放到新项目项目")

        self.assertEqual(r.action, TASK_ASSIGN_PROJECT)
        self.assertTrue(r.data["unsupported"])
        self.assertIn("独立仓库", r.reply)
        self.assertEqual(store.get_task(task.id).project_id, store.list_projects(WS)[0].id)


if __name__ == "__main__":
    unittest.main()
