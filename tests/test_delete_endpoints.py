"""项目/任务删除 HTTP 端点（可恢复回收站）：
- 删任务：从活动视图移除，事件/产物可恢复；不存在 404
- 删项目：项目、任务和项目级资源可完整恢复；不存在 404
"""
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app


class TestDeleteEndpoints(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-del-")
        self.app = build_app(":memory:", workspace_root=self.root)
        self.c = TestClient(self.app)

    def _project(self, name="P"):
        from tests._repo_helper import create_project_via_api
        return create_project_via_api(self.c, name)

    def _task(self, pid, goal="做个足够具体的任务描述内容"):
        from app.services.task_service import TaskService
        # 删除端点测试只需要一个持久化 Task。HTTP 创建会立即启动真实后台派发，
        # 与项目级删除同时改 workspace index，在快 runner 上形成无关的竞态。
        task = TaskService(self.app.state.store).create_task(
            "ws_default", goal, project_id=pid,
        )
        return {"id": task.id}

    # —— 任务 ——
    def test_delete_task(self):
        pid = self._project()["id"]
        t = self._task(pid)
        r = self.c.request("DELETE", f"/api/tasks/{t['id']}").json()
        self.assertTrue(r["deleted"])
        self.assertEqual(r["project_id"], pid)
        self.assertEqual(self.c.get(f"/api/tasks/{t['id']}").status_code, 404)
        restored = self.c.post(f"/api/trash/{r['trash_id']}/restore", json={}).json()
        self.assertTrue(restored["restored"])
        self.assertEqual(self.c.get(f"/api/tasks/{t['id']}").status_code, 200)

    def test_delete_task_404(self):
        self.assertEqual(self.c.request("DELETE", "/api/tasks/nope").status_code, 404)

    def test_delete_running_task_allowed(self):
        # 任意状态都可删（含 running）——派发线程在外层 try/except 里，删记录不崩服务
        pid = self._project()["id"]
        from app.services.task_service import TaskService
        # 直接用应用的同一个 store 构造 running，避免 HTTP 创建自动派发线程与第二个
        # FsStore 同时改 workspace index；旧写法在快 Linux runner 上会形成真实竞态。
        svc = TaskService(self.app.state.store)
        t = svc.create_task("ws_default", "做个足够具体的任务描述内容", project_id=pid)
        svc.submit(t.id)
        svc.mark_running(t.id, "cloud_qca", "r1")
        r = self.c.request("DELETE", f"/api/tasks/{t.id}").json()
        self.assertTrue(r["deleted"])
        self.assertEqual(self.c.get(f"/api/tasks/{t.id}").status_code, 404)

    # —— 项目 ——
    def test_delete_project_cascades(self):
        pid = self._project("待删")["id"]
        t = self._task(pid)
        # 给项目加一个项目级资源
        self.c.post("/api/resources", json={"type": "env_var", "name": "K",
                                            "payload": {"value": "v"}, "secret": True, "project_id": pid})
        r = self.c.request("DELETE", f"/api/projects/{pid}").json()
        self.assertTrue(r["deleted"])
        self.assertTrue(r["resources_preserved"])
        self.assertEqual(self.c.get(f"/api/projects/{pid}").status_code, 404)
        self.assertEqual(self.c.get(f"/api/tasks/{t['id']}").status_code, 404)   # 下属任务也没了
        self.assertEqual(len(self.c.get(f"/api/resources?project_id={pid}").json()), 1)
        items = self.c.get("/api/trash").json()
        self.assertEqual(items[0]["id"], r["trash_id"])
        restored = self.c.post(f"/api/trash/{r['trash_id']}/restore", json={}).json()
        self.assertTrue(restored["restored"])
        self.assertEqual(self.c.get(f"/api/projects/{pid}").status_code, 200)
        self.assertEqual(self.c.get(f"/api/tasks/{t['id']}").status_code, 200)

    def test_delete_project_404(self):
        self.assertEqual(self.c.request("DELETE", "/api/projects/nope").status_code, 404)

    def test_delete_one_project_keeps_others(self):
        a = self._project("A")["id"]
        b = self._project("B")["id"]
        self.c.request("DELETE", f"/api/projects/{a}")
        names = [p["name"] for p in self.c.get("/api/projects").json()]
        self.assertEqual(names, ["B"])
        self.assertTrue(b)


if __name__ == "__main__":
    unittest.main()
