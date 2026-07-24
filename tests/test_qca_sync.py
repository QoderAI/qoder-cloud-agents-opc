"""QCA 默认模式（ADR-025）Dispatcher 接线：解析 remote/token + 把仓库挂进 session（离线，本地 bare repo 当 remote）。"""
import subprocess
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

from app.fs.store import FsStore
from app.services.task_service import TaskService
from app.services.project_service import ProjectService
from app.config.store import ConfigStore
from app.config.service import ConfigService
from app.dispatch.dispatcher import Dispatcher
from app.domain.task import TaskStatus


@dataclass
class Ev:
    kind: str
    text: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


class RecordingAdapter:
    def __init__(self): self.spec = None; self.calls = 0
    def start_run(self, spec): self.spec = spec; self.calls += 1; return "r1"
    def stream_events(self, run_id):
        yield Ev("status", "running"); yield Ev("done", "ok")


class FakeRegistry:
    def __init__(self, a): self.a = a
    def get(self, hitl=False, qca_model=None): return self.a


class RecordingQca:
    """模拟 QCA：start_run 返回 sess_ id；记录 resume_run 是否被复用。"""
    def __init__(self): self.started = 0; self.resumed = []
    def start_run(self, spec): self.started += 1; return "sess_1"
    def resume_run(self, sid, spec): self.resumed.append((sid, spec.goal)); return sid
    def stream_events(self, run_id):
        yield Ev("status", "running"); yield Ev("done", "ok")


from tests._repo_helper import bind_project_git


class TestQcaSync(unittest.TestCase):
    def test_repo_attached_and_token_resolved(self):
        root = tempfile.mkdtemp(prefix="operra-qcasync-")
        store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
        cfg = ConfigService(ConfigStore(":memory:"), None)
        cfg.set_github_pat("ws", "tok_workspace")
        p = psvc.create_project("ws", "咖啡店", "卖手冲")
        bare = bind_project_git(store, p.id, pat=None)
        t = svc.create_task("ws", "做落地页", project_id=p.id); svc.submit(t.id)

        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                          config_service=cfg, sleep=lambda _: None)
        final = disp.run_task(t.id)

        self.assertEqual(final, TaskStatus.REVIEW.value)
        repo = (adapter.spec.engine_opts or {}).get("github_repository")
        self.assertIsNotNone(repo, "QCA 任务应把项目仓库挂进 session")
        self.assertEqual(repo["url"], bare)
        self.assertEqual(repo["token"], "tok_workspace")     # 无项目级覆盖 → workspace 默认
        self.assertEqual(repo["mount_path"], "/workspace/repo")
        # 云端执行说明应注入指令
        self.assertIn("git push", adapter.spec.instructions)

    def test_qca_continuation_resumes_session(self):
        # 改稿/续轮 → 复用同一 QCA 会话续传（保上下文），不新建 session（ADR-079 续）
        root = tempfile.mkdtemp(prefix="operra-qcaresume-")
        store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
        cfg = ConfigService(ConfigStore(":memory:"), None)
        p = psvc.create_project("ws", "P", "g")
        bind_project_git(store, p.id, pat="tok_t")
        t = svc.create_task("ws", "做落地页", project_id=p.id); svc.submit(t.id)
        adapter = RecordingQca()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                          config_service=cfg, sleep=lambda _: None)
        disp.run_task(t.id)                       # 首轮 → 新建会话 sess_1
        self.assertEqual(adapter.started, 1)
        self.assertEqual(adapter.resumed, [])
        svc.revise(t.id, "标题再大胆点")           # 改稿 → REVIEW→RUNNING
        disp.run_task(t.id)                       # 续轮 → 应复用 sess_1
        self.assertEqual(adapter.started, 1, "续轮不应新建会话")
        self.assertEqual(len(adapter.resumed), 1)
        self.assertEqual(adapter.resumed[0][0], "sess_1")
        self.assertIn("标题再大胆点", adapter.resumed[0][1])
        self.assertIn("/workspace/repo", adapter.resumed[0][1])
        self.assertIn("INDEX.md", adapter.resumed[0][1])
        self.assertIn("git push", adapter.resumed[0][1])

    def test_artifact_channel_on_github_remote(self):
        """ADR-108 产物通道：GitHub remote → 注入 GH_TOKEN + persona 带 Releases runbook（含授权声明）；
        非 GitHub remote（本地 bare）→ 不注入、不带 runbook。"""

        class NoSync(Dispatcher):
            def _sync_push(self, *a):
                return True, ""

            def _sync_pull(self, *a):
                pass

        root = tempfile.mkdtemp(prefix="operra-qcaart-")
        store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
        cfg = ConfigService(ConfigStore(":memory:"), None); cfg.set_github_pat("ws", "tok_ws")
        p = psvc.create_project("ws", "P", "g")
        store.set_project_git(p.id, remote="https://github.com/acme/demo.git")
        t = svc.create_task("ws", "做个数据集", project_id=p.id); svc.submit(t.id)
        adapter = RecordingAdapter()
        disp = NoSync(svc, registry=FakeRegistry(adapter),
                      config_service=cfg, sleep=lambda _: None)
        disp.run_task(t.id)
        self.assertEqual(adapter.spec.env.get("GH_TOKEN"), "tok_ws")            # token 显式注入（沙箱 origin 无凭据）
        ins = adapter.spec.instructions
        self.assertIn(f"artifacts/{t.id}", ins)                                  # 一任务一 tag
        self.assertIn("uploads.github.com/repos/acme/demo", ins)                 # runbook 指到正确仓库
        self.assertIn("已授权", ins)                                             # 授权声明前置（省一轮确认）
        self.assertIn("manifest.json", ins)
        # 非 GitHub remote：不开产物通道
        p2 = psvc.create_project("ws", "P2", "g")
        bind_project_git(store, p2.id)
        t2 = svc.create_task("ws", "另一个任务", project_id=p2.id); svc.submit(t2.id)
        adapter2 = RecordingAdapter()
        disp2 = NoSync(svc, registry=FakeRegistry(adapter2),
                       config_service=cfg, sleep=lambda _: None)
        disp2.run_task(t2.id)
        self.assertNotIn("GH_TOKEN", adapter2.spec.env or {})
        self.assertNotIn("uploads.github.com", adapter2.spec.instructions)

    def test_release_artifacts_registered_from_manifest(self):
        """ADR-108：拉回的 artifacts/manifest.json 里本任务 tag 的条目登记成 ARTIFACT 事件；幂等去重；
        其它任务的条目不登记。"""
        import json as _json
        from pathlib import Path as _P
        from app.domain.events import EventType as ET

        root = tempfile.mkdtemp(prefix="operra-qcamf-")
        store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
        cfg = ConfigService(ConfigStore(":memory:"), None)
        p = psvc.create_project("ws", "P", "g")
        store.set_project_git(p.id, remote="https://github.com/acme/demo.git")
        t = svc.create_task("ws", "做个数据集", project_id=p.id)
        mf = _P(store.project_dir(p.id)) / "artifacts" / "manifest.json"
        mf.parent.mkdir(parents=True, exist_ok=True)
        mf.write_text(_json.dumps({"artifacts": [
            {"name": "dataset.bin", "size_bytes": 31457280, "sha256": "abc", "release_tag": f"artifacts/{t.id}", "asset_id": 1},
            {"name": "other.bin", "size_bytes": 10, "sha256": "def", "release_tag": "artifacts/task_someoneelse", "asset_id": 2},
        ]}))
        disp = Dispatcher(svc, registry=FakeRegistry(RecordingAdapter()),
                          config_service=cfg, sleep=lambda _: None)
        disp._register_release_artifacts(store.get_task(t.id))
        arts = [e for e in store.get_events(t.id) if e.type == ET.ARTIFACT]
        self.assertEqual([a.payload["name"] for a in arts], ["dataset.bin"])     # 只登记本任务的
        self.assertEqual(arts[0].payload["kind"], "release_asset")
        self.assertIn("31.5MB", arts[0].payload["preview"])
        # GitHub remote → 带 Release 页面链接，任务页可一键跳转下载
        self.assertEqual(arts[0].payload["url"],
                         f"https://github.com/acme/demo/releases/tag/artifacts/{t.id}")
        disp._register_release_artifacts(store.get_task(t.id))                    # 再跑一遍 → 不重复
        arts = [e for e in store.get_events(t.id) if e.type == ET.ARTIFACT]
        self.assertEqual(len(arts), 1)

    def test_skill_files_are_source_of_truth_in_dispatch(self):
        """ADR-110：派发时技能以仓库 skills/ 文件为事实源——文件覆盖同名 DB 技能正文、
        沿用 DB 缓存的引擎引用；纯文件技能（agent 丢进仓库的）也生效；DB-only（zip 引用）保留。"""
        from app.store.resource_store import ResourceStore
        from app.domain.resource import ResourceType

        root = tempfile.mkdtemp(prefix="operra-skf-")
        store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
        res = ResourceStore(":memory:")
        p = psvc.create_project("ws", "P", "g")
        bind_project_git(store, p.id, pat="tok_t")
        t = svc.create_task("ws", "写周报", project_id=p.id); svc.submit(t.id)
        # DB：同名技能（旧正文 + 引擎引用）+ 一个 zip 引用（无正文）
        res.add("ws", ResourceType.SKILL, "周报", {"instructions": "旧版正文", "skill_id": "sk_db", "qca_type": "custom"}, secret=False, project_id=p.id)
        res.add("ws", ResourceType.SKILL, "zip技能", {"skill_id": "sk_zip", "qca_type": "custom"}, secret=False, project_id=p.id)
        # 文件：同名技能新正文（无 skill_id → 沿用 DB 缓存）+ agent 丢的纯文件技能
        store.write_skill_file(p.id, "周报", "新版正文（文件为准）")
        store.write_skill_file(p.id, "暗号", "答 ZEBRA-77")
        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                          config_service=ConfigService(ConfigStore(":memory:"), res),
                          resources=res, sleep=lambda _: None)
        skills = {s["name"]: s for s in disp._collect_skills("ws", p.id)}
        self.assertEqual(skills["周报"]["instructions"], "新版正文（文件为准）")   # 文件覆盖 DB 正文
        self.assertEqual(skills["周报"]["skill_id"], "sk_db")                    # 引擎引用沿用 DB 缓存
        self.assertEqual(skills["暗号"]["instructions"], "答 ZEBRA-77")          # 纯文件技能生效
        self.assertEqual(skills["zip技能"]["skill_id"], "sk_zip")                # DB-only 引用保留
        # 跑一遍派发：内联技能进人格（QCA 下有 skill_id 的走 refs、纯内联进 persona）
        disp.run_task(t.id)
        self.assertIn("答 ZEBRA-77", adapter.spec.instructions)
        self.assertIn({"type": "custom", "skill_id": "sk_db"}, adapter.spec.skills)

    def test_unbound_project_first_dispatch_fails_friendly(self):
        """ADR-115 产物黑洞防护：未绑 GitHub 仓库的项目，云端首派不进沙箱——
        友好失败并引导绑定（否则 agent 在裸沙箱写文件，产物全丢且用户看不到）。"""
        root = tempfile.mkdtemp(prefix="operra-nobind-")
        store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
        cfg = ConfigService(ConfigStore(":memory:"), None); cfg.set_github_pat("ws", "tok_ws")
        p = psvc.create_project("ws", "没绑仓库的项目", "g")           # 不 set_project_git
        t = svc.create_task("ws", "调研一个产品", project_id=p.id); svc.submit(t.id)
        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                          config_service=cfg, sleep=lambda _: None)
        import os as _os
        old = _os.environ.pop("GITHUB_PAT", None)                     # 兜底 token 也拿掉，模拟真没有
        try:
            final = disp.run_task(t.id)
        finally:
            if old: _os.environ["GITHUB_PAT"] = old
        self.assertEqual(final, TaskStatus.FAILED.value)
        self.assertIsNone(adapter.spec, "不应把任务派进裸沙箱")
        from app.domain.events import EventType as ET
        evs = store.get_events(t.id)
        reason = next(e.payload.get("reason", "") for e in reversed(evs) if e.type == ET.FAILED)
        self.assertIn("绑定 GitHub 仓库", reason)                     # 失败原因是人话引导

    def test_project_pat_overrides_workspace(self):
        root = tempfile.mkdtemp(prefix="operra-qcasync2-")
        store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
        cfg = ConfigService(ConfigStore(":memory:"), None); cfg.set_github_pat("ws", "tok_ws")
        p = psvc.create_project("ws", "x", "y")
        bind_project_git(store, p.id, pat="tok_project")
        t = svc.create_task("ws", "z", project_id=p.id); svc.submit(t.id)
        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                          config_service=cfg, sleep=lambda _: None)
        disp.run_task(t.id)
        self.assertEqual(adapter.spec.engine_opts["github_repository"]["token"], "tok_project")

    def test_sync_conflict_blocks_dispatch(self):
        from app.git import sync as gs
        root = tempfile.mkdtemp(prefix="operra-syncblock-")
        store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
        cfg = ConfigService(ConfigStore(":memory:"), None)
        cfg.set_github_pat("ws", "tok")
        p = psvc.create_project("ws", "P", "g")
        bare = bind_project_git(store, p.id, pat="tok")
        work = store.project_dir(p.id)
        (Path(work) / "f.txt").write_text("local-v1\n")
        gs.ensure_repo(work, bare); gs.commit_all(work, "init"); gs.push(work, bare, force=True)
        other = tempfile.mkdtemp(); gs.clone(bare, other)
        (Path(other) / "f.txt").write_text("remote-v2\n")
        gs.commit_all(other, "remote"); gs.push(other, bare)
        (Path(work) / "f.txt").write_text("local-v3\n")
        gs.commit_all(work, "diverge")
        t = svc.create_task("ws", "做落地页", project_id=p.id); svc.submit(t.id)
        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                          config_service=cfg, sleep=lambda _: None)
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.FAILED.value)
        self.assertIsNone(adapter.spec, "冲突时应阻断派发，不应启动引擎")
        from app.domain.events import EventType
        events = svc.store.get_events(t.id)
        reason = next(e.payload.get("reason", "") for e in reversed(events) if e.type == EventType.FAILED)
        self.assertIn("同步", reason)


if __name__ == "__main__":
    unittest.main()
