"""定时任务（ADR-082）：next_run 计算 + FsStore CRUD + Scheduler 触发 + API。"""
import tempfile
import time
import unittest
import json
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.fs.store import FsStore
from app.services.task_service import TaskService
from app.services.project_service import ProjectService
from app.dispatch.scheduler import Scheduler
from app.domain import schedule as S
from app.domain.task import TaskStatus
from app.api.server import build_app


class TestNextRun(unittest.TestCase):
    def test_interval(self):
        s = S.Schedule(id="x", project_id="p", goal="g", kind=S.INTERVAL, minutes=90)
        now = datetime(2026, 6, 29, 10, 0)
        self.assertEqual(S.next_run(s, now), datetime(2026, 6, 29, 11, 30))
        self.assertEqual(S.describe(s), "每 90 分钟")
        self.assertEqual(S.describe(S.Schedule("x", "p", "g", kind=S.INTERVAL, minutes=120)), "每 2 小时")
        self.assertEqual(S.describe(S.Schedule("x", "p", "g", kind=S.INTERVAL, minutes=1440)), "每 1 天")

    def test_daily(self):
        s = S.Schedule(id="x", project_id="p", goal="g", kind=S.DAILY, at="09:00")
        # 当天 9 点已过 → 明天 9 点
        self.assertEqual(S.next_run(s, datetime(2026, 6, 29, 10, 0)), datetime(2026, 6, 30, 9, 0))
        # 当天 9 点未到 → 今天 9 点
        self.assertEqual(S.next_run(s, datetime(2026, 6, 29, 7, 0)), datetime(2026, 6, 29, 9, 0))
        self.assertEqual(S.describe(s), "每天 09:00")

    def test_weekly(self):
        # 2026-06-29 是周一(weekday=0)。每周三(2) 09:00
        s = S.Schedule(id="x", project_id="p", goal="g", kind=S.WEEKLY, at="09:00", weekday=2)
        self.assertEqual(S.next_run(s, datetime(2026, 6, 29, 10, 0)), datetime(2026, 7, 1, 9, 0))
        self.assertEqual(S.describe(s), "每周三 09:00")

    def test_validate(self):
        self.assertIsNone(S.validate(S.INTERVAL, 5, "09:00", 0))
        self.assertIsNotNone(S.validate(S.INTERVAL, 0, "09:00", 0))
        self.assertIsNotNone(S.validate(S.DAILY, 60, "9点", 0))
        self.assertIsNotNone(S.validate("nope", 60, "09:00", 0))
        self.assertIsNone(S.validate_outcome("continue_task", "reports/weekly.md"))
        self.assertIsNotNone(S.validate_outcome("continue_task", ""))
        self.assertIsNotNone(S.validate_outcome("continue_task", "../weekly.md"))

    def test_qca_cron_expression_and_interval_boundary(self):
        self.assertEqual(S.cron_expression(S.Schedule("x", "p", "g", kind=S.DAILY, at="09:30")),
                         "30 9 * * *")
        self.assertEqual(S.cron_expression(S.Schedule("x", "p", "g", kind=S.WEEKLY,
                                                      at="08:05", weekday=0)), "5 8 * * 1")
        self.assertEqual(S.cron_expression(S.Schedule("x", "p", "g", kind=S.INTERVAL,
                                                      minutes=30)), "*/30 * * * *")
        self.assertEqual(S.cron_expression(S.Schedule("x", "p", "g", kind=S.INTERVAL,
                                                      minutes=360)), "0 */6 * * *")
        self.assertIsNotNone(S.validate(S.INTERVAL, 90, "09:00", 0))

    def test_old_schedule_defaults_to_new_task(self):
        s = S.Schedule.from_dict({"id": "x", "project_id": "p", "goal": "g"})
        self.assertEqual(s.run_mode, S.NEW_TASK)
        self.assertEqual(s.provider, S.LOCAL_LEGACY)
        self.assertEqual(s.runs, [])

    def test_new_schedule_defaults_to_qca_deployment(self):
        s = S.Schedule("x", "p", "g")
        self.assertEqual(s.provider, S.QCA_DEPLOYMENT)
        self.assertEqual(s.timezone, "Asia/Shanghai")


class TestStoreAndScheduler(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-sched-")
        self.store = FsStore(self.root)
        self.svc = TaskService(self.store)
        self.psvc = ProjectService(self.store)
        self.p = self.psvc.create_project("ws_default", "周报项目")

    def test_crud(self):
        s = self.store.add_schedule({"project_id": self.p.id, "goal": "出周报",
                                     "kind": "daily", "at": "09:00", "enabled": True})
        self.assertTrue(s["id"].startswith("sch_"))
        self.assertEqual([x["goal"] for x in self.store.list_schedules(self.p.id)], ["出周报"])
        self.store.update_schedule(s["id"], enabled=False)
        self.assertFalse(self.store.get_schedule(s["id"])["enabled"])
        self.assertTrue(self.store.delete_schedule(s["id"]))
        self.assertEqual(self.store.list_schedules(self.p.id), [])

    def test_tick_fires_due_schedule(self):
        fired_dispatch = []
        sch = Scheduler(self.store, self.svc, lambda tid: fired_dispatch.append(tid), workspace="ws_default")
        now = datetime(2026, 6, 29, 12, 0)
        # 一个已到点的（next_run 在过去）+ 一个未到点的
        self.store.add_schedule({"project_id": self.p.id, "goal": "到点了", "kind": "interval",
                                 "minutes": 60, "enabled": True, "next_run": "2026-06-29T11:00:00"})
        self.store.add_schedule({"project_id": self.p.id, "goal": "还没到", "kind": "interval",
                                 "minutes": 60, "enabled": True, "next_run": "2026-06-29T20:00:00"})
        tids = sch.tick(now)
        self.assertEqual(len(tids), 1, "只应触发到点的那个")
        self.assertEqual(fired_dispatch, tids)
        t = self.store.get_task(tids[0])
        self.assertEqual(t.goal, "到点了")
        self.assertEqual(t.project_id, self.p.id)
        self.assertEqual(t.schedule_id and t.schedule_id.startswith("sch_"), True)
        self.assertEqual(t.status, TaskStatus.QUEUED)   # submit 后入队
        # next_run 被推到了未来（不会原地反复触发）
        again = sch.tick(now)
        self.assertEqual(again, [], "同一时刻不应重复触发")

    def test_fire_carries_qca_model(self):
        """定时任务选了执行模型（UX-7）→ 每次触发建的任务沿用该模型。"""
        sch = Scheduler(self.store, self.svc, lambda tid: None, workspace="ws_default")
        self.store.add_schedule({"project_id": self.p.id, "goal": "带模型的定时", "kind": "interval",
                                 "minutes": 60, "enabled": True, "qca_model": "pro",
                                 "next_run": "2026-06-29T11:00:00"})
        tids = sch.tick(datetime(2026, 6, 29, 12, 0))
        self.assertEqual(len(tids), 1)
        self.assertEqual(self.store.get_task(tids[0]).qca_model, "pro")

    def test_disabled_not_fired(self):
        fired = []
        sch = Scheduler(self.store, self.svc, lambda tid: fired.append(tid))
        self.store.add_schedule({"project_id": self.p.id, "goal": "停用的", "kind": "interval",
                                 "minutes": 60, "enabled": False, "next_run": "2026-06-29T01:00:00"})
        self.assertEqual(sch.tick(datetime(2026, 6, 29, 12, 0)), [])

    def _continue_schedule(self):
        return self.store.add_schedule({
            "project_id": self.p.id, "goal": "更新运营周报", "kind": "interval",
            "minutes": 60, "enabled": True, "run_mode": "continue_task",
            "target_artifact": "reports/weekly.md", "next_run": "2026-06-29T11:00:00",
        })

    def test_continue_mode_reuses_anchor_task(self):
        dispatched = []
        scheduler = Scheduler(self.store, self.svc, dispatched.append, workspace="ws_default")
        raw = self._continue_schedule()
        first = scheduler._fire(raw, datetime(2026, 6, 29, 12, 0))
        self.assertEqual(dispatched, [first])
        saved = self.store.get_schedule(raw["id"])
        self.assertEqual(saved["anchor_task_id"], first)
        self.assertIn("reports/weekly.md", self.store.get_task(first).goal)

        self.svc.mark_running(first, "cloud_qca", "run_1")
        self.svc.to_review(first)
        second = scheduler._fire(saved, datetime(2026, 6, 29, 13, 0))
        self.assertEqual(second, first)
        self.assertEqual(dispatched, [first, first])
        latest = self.store.get_schedule(raw["id"])
        self.assertEqual([r["status"] for r in latest["runs"]], ["created", "continued"])

    def test_continue_running_queues_followup_without_duplicate_dispatch(self):
        dispatched = []
        scheduler = Scheduler(self.store, self.svc, dispatched.append, workspace="ws_default")
        raw = self._continue_schedule()
        tid = scheduler._fire(raw, datetime(2026, 6, 29, 12, 0))
        self.svc.mark_running(tid, "cloud_qca", "run_1")
        scheduler._fire(self.store.get_schedule(raw["id"]), datetime(2026, 6, 29, 13, 0))
        self.assertEqual(dispatched, [tid])
        events = self.store.get_events(tid)
        self.assertTrue(any(e.payload.get("via") == "recurring_outcome" for e in events))
        self.assertEqual(self.store.get_schedule(raw["id"])["runs"][-1]["status"], "queued_followup")

    def test_continue_needs_input_is_skipped_and_history_is_bounded(self):
        scheduler = Scheduler(self.store, self.svc, lambda tid: None, workspace="ws_default")
        raw = self._continue_schedule()
        tid = scheduler._fire(raw, datetime(2026, 6, 29, 12, 0))
        self.svc.mark_running(tid, "cloud_qca", "run_1")
        self.svc.request_input(tid, "请确认口径")
        scheduler._fire(self.store.get_schedule(raw["id"]), datetime(2026, 6, 29, 13, 0))
        latest = self.store.get_schedule(raw["id"])
        self.assertEqual(latest["runs"][-1]["status"], "skipped")
        self.assertEqual(self.store.get_task(tid).status, TaskStatus.NEEDS_INPUT)
        seeded = [{"fired_at": str(i), "task_id": tid, "status": "created"} for i in range(40)]
        self.store.update_schedule(raw["id"], runs=seeded)
        scheduler._fire(self.store.get_schedule(raw["id"]), datetime(2026, 6, 29, 14, 0))
        self.assertEqual(len(self.store.get_schedule(raw["id"])["runs"]), 30)


class TestScheduleApi(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-schedapi-")
        import os
        self._old_scheduler = os.environ.get("OPERRA_SCHEDULER")
        self._old_provider = os.environ.get("OPERRA_SCHEDULE_PROVIDER")
        os.environ["OPERRA_SCHEDULER"] = "0"   # 测试里不起后台线程
        os.environ["OPERRA_SCHEDULE_PROVIDER"] = "local_legacy"  # 离线 API fixture；生产默认 QCA
        self.c = TestClient(build_app(":memory:", workspace_root=self.root))
        from tests._repo_helper import create_project_via_api
        self.pid = create_project_via_api(self.c, "P", "g")["id"]

    def tearDown(self):
        import os
        for key, value in (("OPERRA_SCHEDULER", self._old_scheduler),
                           ("OPERRA_SCHEDULE_PROVIDER", self._old_provider)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_create_list_toggle_delete(self):
        r = self.c.post(f"/api/projects/{self.pid}/schedules",
                        json={"goal": "每天出日报", "kind": "daily", "at": "08:30"}).json()
        self.assertTrue(r["id"].startswith("sch_"))
        self.assertEqual(r["summary"], "每天 08:30")
        self.assertTrue(r["next_run"])
        lst = self.c.get(f"/api/projects/{self.pid}/schedules").json()
        self.assertEqual(len(lst), 1)
        # 停用
        self.assertFalse(self.c.post(f"/api/schedules/{r['id']}/toggle").json()["enabled"])
        # 删除
        self.assertTrue(self.c.delete(f"/api/schedules/{r['id']}").json()["deleted"])
        self.assertEqual(self.c.get(f"/api/projects/{self.pid}/schedules").json(), [])

    def test_bad_input(self):
        self.assertEqual(self.c.post(f"/api/projects/{self.pid}/schedules",
                                     json={"goal": "", "kind": "daily"}).status_code, 400)
        self.assertEqual(self.c.post(f"/api/projects/{self.pid}/schedules",
                                     json={"goal": "x", "kind": "interval", "minutes": 0}).status_code, 400)
        self.assertEqual(self.c.post(f"/api/projects/{self.pid}/schedules",
                                     json={"goal": "x", "run_mode": "continue_task"}).status_code, 400)
        self.assertEqual(self.c.post(f"/api/projects/{self.pid}/schedules",
                                     json={"goal": "x", "run_mode": "continue_task",
                                           "target_artifact": "../x.md"}).status_code, 400)

    def test_create_recurring_outcome(self):
        r = self.c.post(f"/api/projects/{self.pid}/schedules", json={
            "goal": "持续更新周报", "kind": "weekly", "at": "09:00",
            "run_mode": "continue_task", "target_artifact": "reports/weekly.md",
        }).json()
        self.assertEqual(r["run_mode"], "continue_task")
        self.assertEqual(r["target_artifact"], "reports/weekly.md")
        self.assertEqual(r["runs"], [])


class TestCloudScheduleApi(unittest.TestCase):
    """生产 API 必须投影到 QCA Deployment，而不是等待本机 tick。"""

    def setUp(self):
        import os
        self._env = {k: os.environ.get(k) for k in (
            "OPERRA_SCHEDULER", "OPERRA_SCHEDULE_PROVIDER", "QODER_PAT", "GITHUB_PAT")}
        os.environ.update({"OPERRA_SCHEDULER": "0", "OPERRA_SCHEDULE_PROVIDER": "qca_deployment",
                           "QODER_PAT": "pt-cloud-test", "GITHUB_PAT": "github_pat_cloud_test"})
        self.dep = {
            "id": "dep_test", "status": "active",
            "schedule": {"upcoming_runs_at": ["2026-07-14T01:00:00Z"]},
        }
        self.calls = []
        adapter = SimpleNamespace(agent_id="agent_test", environment_id="env_test")
        adapter.create_deployment = lambda body: self._called("create", body, result=self.dep)
        adapter.get_deployment = lambda did: self.dep
        adapter.list_deployment_runs = lambda did, **kw: {"data": []}
        adapter.pause_deployment = lambda did: self._status("pause", False)
        adapter.unpause_deployment = lambda did: self._status("unpause", True)
        adapter.run_deployment = lambda did: {
            "id": "drun_test", "session_id": "sess_test", "created_at": "2026-07-13T16:00:00Z",
            "trigger_context": {"type": "manual"},
        }
        adapter.stream_events = lambda sid: iter([SimpleNamespace(kind="done", text="云端完成", data={})])
        adapter.archive_deployment = lambda did: self._called("archive", did, result=self.dep)
        self.adapter = adapter
        self._registry = patch("app.engine.registry.EngineRegistry.get", return_value=adapter)
        self._registry.start()
        self.root = tempfile.mkdtemp(prefix="operra-cloud-sched-")
        self.c = TestClient(build_app(":memory:", workspace_root=self.root))
        from tests._repo_helper import create_project_via_api
        self.pid = create_project_via_api(self.c, "云端周报", "g")["id"]

    def tearDown(self):
        import os
        self._registry.stop()
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _called(self, name, payload, result):
        self.calls.append((name, payload))
        return result

    def _status(self, name, active):
        self.calls.append((name, "dep_test"))
        return {**self.dep, "status": "active" if active else "paused"}

    def test_cloud_crud_and_run_projection(self):
        created = self.c.post(f"/api/projects/{self.pid}/schedules", json={
            "goal": "每天更新周报", "kind": "daily", "at": "09:00",
            "run_mode": "continue_task", "target_artifact": "reports/weekly.md",
        })
        self.assertEqual(created.status_code, 200, created.text)
        body = created.json()
        self.assertEqual(body["provider"], "qca_deployment")
        self.assertEqual(body["deployment_id"], "dep_test")
        sent = next(v for k, v in self.calls if k == "create")
        self.assertEqual(sent["schedule"], {"type": "cron", "expression": "0 9 * * *",
                                            "timezone": "Asia/Shanghai"})
        self.assertEqual(sent["metadata"]["operra_schedule_id"], body["id"])
        project_dir = self.c.app.state.store.project_dir(self.pid)
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=project_dir,
                                        capture_output=True, text=True, check=True).stdout, "")
        remote = self.c.app.state.store.get_project_git(self.pid)["remote"]
        remote_schedule = json.loads(subprocess.run(
            ["git", f"--git-dir={remote}", "show", "main:schedules/schedules.json"],
            capture_output=True, text=True, check=True).stdout)
        self.assertEqual(remote_schedule[0]["deployment_id"], "dep_test",
                         "仓库必须拿到最终 deployment_id，不能只保存创建前半成品")
        self.c.get(f"/api/projects/{self.pid}/schedules")
        time.sleep(0.1)
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=project_dir,
                                        capture_output=True, text=True, check=True).stdout, "",
                         "无物质变化的云状态轮询不得改写 tracked schedules.json")

        paused = self.c.post(f"/api/schedules/{body['id']}/toggle").json()
        self.assertFalse(paused["enabled"])
        resumed = self.c.post(f"/api/schedules/{body['id']}/toggle").json()
        self.assertTrue(resumed["enabled"])
        run = self.c.post(f"/api/schedules/{body['id']}/run-now").json()
        self.assertTrue(run["ok"])
        self.assertTrue(run["task_id"].startswith("task_"))
        deleted = self.c.delete(f"/api/schedules/{body['id']}").json()
        self.assertTrue(deleted["deleted"])
        self.assertTrue(deleted["sync_ok"])
        self.assertIn(("archive", "dep_test"), self.calls)
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=project_dir,
                                        capture_output=True, text=True, check=True).stdout, "")
        with tempfile.TemporaryDirectory(prefix="operra-sched-clone-") as clone:
            from app.git import sync as git_sync
            git_sync.clone(remote, clone)
            schedule_file = json.loads((Path(clone) / "schedules/schedules.json").read_text(encoding="utf-8"))
            self.assertEqual(schedule_file, [], "归档后的计划删除必须同步到仓库，不能在 clone 后复活")

    def test_legacy_schedule_is_lazily_migrated_without_local_fire(self):
        legacy = FsStore(self.root).add_schedule({
            "project_id": self.pid, "goal": "旧周报", "kind": "daily", "at": "10:00",
            "enabled": True, "next_run": "2020-01-01T00:00:00",
        })
        self.c.get(f"/api/projects/{self.pid}/schedules")
        latest = None
        for _ in range(50):
            latest = FsStore(self.root).get_schedule(legacy["id"])
            if latest and latest.get("provider") == "qca_deployment":
                break
            time.sleep(0.02)
        self.assertEqual(latest["provider"], "qca_deployment")
        self.assertEqual(latest["deployment_id"], "dep_test")
        project_dir = self.c.app.state.store.project_dir(self.pid)
        status = ""
        for _ in range(100):
            status = subprocess.run(["git", "status", "--porcelain"], cwd=project_dir,
                                    capture_output=True, text=True, check=True).stdout
            if not status:
                break
            time.sleep(0.02)
        self.assertEqual(status, "")
        remote = self.c.app.state.store.get_project_git(self.pid)["remote"]
        remote_schedule = []
        for _ in range(100):
            shown = subprocess.run(
                ["git", f"--git-dir={remote}", "show", "main:schedules/schedules.json"],
                capture_output=True, text=True)
            if shown.returncode == 0:
                remote_schedule = json.loads(shown.stdout)
                break
            time.sleep(0.02)
        migrated = next(item for item in remote_schedule if item["id"] == legacy["id"])
        self.assertEqual(migrated["deployment_id"], "dep_test")
        self.assertEqual(FsStore(self.root).list_tasks("ws_default"), [],
                         "迁移前的过期 next_run 不能再被本地 tick 派发")

    def test_cloud_create_archives_remote_when_final_repo_sync_fails(self):
        failed = SimpleNamespace(ok=False, message="GitHub sync denied")
        with patch("app.git.sync.sync_push_detailed", return_value=failed):
            response = self.c.post(f"/api/projects/{self.pid}/schedules", json={
                "goal": "持续更新周报", "kind": "daily", "at": "09:00",
                "run_mode": "continue_task", "target_artifact": "reports/weekly.md",
            })
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.c.app.state.store.list_schedules(self.pid), [])
        self.assertIn(("archive", "dep_test"), self.calls,
                      "最终仓库状态无法同步时必须归档已创建 Deployment，不能留下计费孤儿")


if __name__ == "__main__":
    unittest.main()
