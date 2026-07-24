"""文件系统模型（ADR-019）：项目=git 仓库/文件夹，任务=项目里的子集，状态全落盘。"""
import json
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

from app.fs.store import FsStore
from app.services.task_service import TaskService
from app.services.project_service import ProjectService
from app.domain.task import TaskStatus


class TestFsModel(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-fs-")
        self.store = FsStore(self.root)
        self.psvc = ProjectService(self.store)
        self.tsvc = TaskService(self.store)

    def test_project_is_git_folder_with_state(self):
        p = self.psvc.create_project("ws", "咖啡电商", "做到月销 1000 单")
        slug = json.loads((Path(self.root) / ".operra" / "index.json").read_text())["projects"][p.id]
        pdir = Path(self.root) / slug
        self.assertTrue(pdir.is_dir())
        self.assertTrue((pdir / ".git").exists())                       # git 一等公民
        self.assertTrue((pdir / ".operra" / "project.json").exists())   # 状态落盘
        self.assertTrue((pdir / "SPEC.md").exists())                    # 文件系统化：SPEC 在项目根
        self.assertTrue((pdir / "JOURNAL.md").exists())                 # 项目日志在项目根
        self.assertIn("咖啡电商", (pdir / "SPEC.md").read_text())
        self.assertIn("咖啡电商", self.store.read_spec(p.id))
        # 列表/读取
        self.assertEqual([x.name for x in self.store.list_projects()], ["咖啡电商"])
        self.assertEqual(self.store.get_project(p.id).goal, "做到月销 1000 单")

    def test_task_is_subset_of_project_on_disk(self):
        p = self.psvc.create_project("ws", "咖啡电商")
        t = self.tsvc.create_task("ws", "做一版单页落地页带支付", project_id=p.id)
        pdir = Path(self.store.project_dir(p.id))
        tdir = pdir / ".operra" / "tasks" / t.id
        self.assertTrue((tdir / "task.json").exists())
        self.assertTrue((tdir / "events.jsonl").exists())
        self.assertTrue((tdir / "artifacts").is_dir())
        self.assertEqual(self.store.get_task(t.id).status, TaskStatus.DRAFT)
        # 任务归属项目
        self.assertEqual([x.id for x in self.store.tasks_of_project(p.id)], [t.id])

    def test_project_machine_state_is_private_and_existing_modes_are_repaired(self):
        p = self.psvc.create_project("ws", "私有机器态")
        t = self.tsvc.create_task("ws", "验证项目机器数据权限", project_id=p.id)
        self.store.write_chat(p.id, [{"role": "user", "content": "本地上下文"}])
        self.store.set_run_cursor(t.id, "run_1", "evt_1")
        pdir = Path(self.store.project_dir(p.id))
        meta = pdir / ".operra"
        directories = [meta, meta / "tasks", meta / "tasks" / t.id,
                       meta / "tasks" / t.id / "artifacts"]
        files = [meta / "project.json", meta / "chat.json",
                 meta / "tasks" / t.id / "task.json",
                 meta / "tasks" / t.id / "events.jsonl",
                 meta / "tasks" / t.id / "run_cursor.json"]
        for path in directories:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)
        for path in files:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

        # 旧工作区可能由宽松 umask 创建；重新打开时必须自动收敛。
        for path in directories:
            path.chmod(0o755)
        for path in files:
            path.chmod(0o644)
        FsStore(self.root)
        for path in directories:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)
        for path in files:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_task_requires_project(self):
        with self.assertRaises(ValueError):
            self.tsvc.create_task("ws", "游离任务不允许", project_id=None)

    def test_transitions_persist_to_disk(self):
        p = self.psvc.create_project("ws", "X")
        t = self.tsvc.create_task("ws", "做个足够具体的任务描述内容", project_id=p.id)
        self.tsvc.submit(t.id); self.tsvc.mark_running(t.id, "cloud_qca", "r1")
        # 投影落盘
        tdir = Path(self.store.project_dir(p.id)) / ".operra" / "tasks" / t.id
        self.assertEqual(json.loads((tdir / "task.json").read_text())["status"], "running")
        # 事件溯源：events.jsonl 累积、seq 单调
        evs = self.store.get_events(t.id)
        self.assertEqual([e.seq for e in evs], list(range(1, len(evs) + 1)))
        self.assertGreater(len(evs), 2)

    def test_files_revision_bump(self):
        p = self.psvc.create_project("ws", "文件修订")
        self.assertEqual(self.store.files_revision(p.id), (0, ""))
        n = self.store.bump_files_revision(p.id, "upload")
        self.assertEqual(n, 1)
        self.assertEqual(self.store.files_revision(p.id), (1, "upload"))
        self.store.bump_files_revision(p.id, "sync_pull")
        self.assertEqual(self.store.files_revision(p.id), (2, "sync_pull"))

    def test_task_json_atomic_write_survives_concurrent_read(self):
        """回归：SSE /stream 轮询 get_task 时 append_event 写 task.json 不应再 500。"""
        import threading
        p = self.psvc.create_project("ws", "竞态")
        t = self.tsvc.create_task("ws", "测并发读", project_id=p.id)
        tdir = Path(self.store.project_dir(p.id)) / ".operra" / "tasks" / t.id
        errs = []

        def hammer_read():
            for _ in range(200):
                try:
                    self.store.get_task(t.id)
                except Exception as e:  # noqa: BLE001
                    errs.append(e)

        def hammer_write():
            from app.domain.events import EventType
            for i in range(80):
                self.store.append_event(t.id, EventType.ACTIVITY, {"text": f"步{i}"})

        threads = [threading.Thread(target=hammer_read) for _ in range(4)] + [threading.Thread(target=hammer_write)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=10)
        self.assertEqual(errs, [])
        self.assertIsNotNone(self.store.get_task(t.id))

    def test_get_events_survives_unicode_line_separators_and_corrupt_lines(self):
        """回归：抓来的网页正文可能含 U+0085(NEL)/U+2028 等 Unicode 行分隔符。
        json.dumps(ensure_ascii=False) 不转义它们，若读侧用 splitlines() 会误切一条记录、
        json.loads 抛错 → 任务详情 500 → 前端误报「任务不存在」。get_events 必须：
        (1) 只按真正的 \\n 分记录、能完整读回含分隔符的记录；(2) 跳过真正损坏的半截行、不崩。"""
        from app.domain.events import EventType
        p = self.psvc.create_project("ws", "X")
        t = self.tsvc.create_task("ws", "抓取官网内容做知识库", project_id=p.id)
        # 一条正文里带 NEL + 行分隔符的日志事件
        self.store.append_event(t.id, EventType.RUN_EVENT,
                                {"kind": "log", "text": "", "data": {"content": "第一行\x85第二行 第三行"}})
        # 追加一条真正损坏的行（模拟历史半截写入）
        tdir = Path(self.store.project_dir(p.id)) / ".operra" / "tasks" / t.id
        with (tdir / "events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write('{"seq": 999, "type": "run.event", "payload": {"kind": "log", "text": "半截\n')
        evs = self.store.get_events(t.id)                                # 不抛异常
        contents = [e.payload.get("data", {}).get("content") for e in evs if e.type == EventType.RUN_EVENT]
        self.assertIn("第一行\x85第二行 第三行", contents)          # 含分隔符的记录完整读回
        self.assertTrue(all(e.seq != 999 for e in evs))                  # 损坏行被跳过

    def test_agents_md_scaffold_and_status_update(self):
        """AGENTS.md 入口索引（ADR-108 file-system-base）：建项目即 scaffold；
        任务完成时「干到哪」段在标记对之间幂等替换（不是追加）；文件被删可重建。"""
        from app.fs.store import AGENTS_STATUS_BEGIN, AGENTS_STATUS_END
        p = self.psvc.create_project("ws", "咖啡电商", "月销 1000 单")
        pdir = Path(self.store.project_dir(p.id))
        f = pdir / "AGENTS.md"
        self.assertTrue(f.exists())                                   # 建项目即有入口索引
        self.assertTrue((pdir / "INDEX.md").exists())                   # 文件地图 scaffold
        txt = f.read_text()
        self.assertIn("咖啡电商", txt)
        self.assertIn("月销 1000 单", txt)                             # 项目是什么
        self.assertIn(AGENTS_STATUS_BEGIN, txt)                        # 干到哪标记对
        self.assertIn("artifacts/manifest.json", txt)                  # 文件地图指到产物指针
        # 幂等替换：两次更新只留最后一条
        self.store.update_agents_status(p.id, "最近：做完了 A")
        self.store.update_agents_status(p.id, "最近：做完了 B")
        txt = f.read_text()
        self.assertIn("做完了 B", txt)
        self.assertNotIn("做完了 A", txt)
        self.assertEqual(txt.count(AGENTS_STATUS_BEGIN), 1)
        # 文件被删 → 重建并带上状态
        f.unlink()
        self.store.update_agents_status(p.id, "最近：重建后的状态")
        self.assertIn("重建后的状态", f.read_text())
        # ensure_scaffold 也会补上（绑定/adopt 场景）
        f.unlink()
        self.store.ensure_scaffold(p.id)
        self.assertTrue(f.exists())

    def test_schedules_live_in_repo_with_lazy_migration(self):
        """ADR-108：定时任务迁入仓库正文 schedules/schedules.json（认知资产入库）；
        旧位置 .operra/schedules.json 懒迁移（读到即搬家、旧文件删除）。"""
        p = self.psvc.create_project("ws", "X")
        pdir = Path(self.store.project_dir(p.id))
        # 新建的 schedule 落新位置
        s = self.store.add_schedule({"project_id": p.id, "goal": "每天抓一次", "kind": "daily", "at": "09:00"})
        newf = pdir / "schedules" / "schedules.json"
        self.assertTrue(newf.exists())
        self.assertFalse((pdir / ".operra" / "schedules.json").exists())
        self.assertEqual(self.store.get_schedule(s["id"])["goal"], "每天抓一次")
        # 旧位置有存量数据 → 读取时自动搬家
        newf.unlink()
        old = pdir / ".operra" / "schedules.json"
        old.write_text(json.dumps([{"id": "sch_legacy", "project_id": p.id, "goal": "旧的", "kind": "daily", "at": "08:00"}]))
        items = self.store.list_schedules(p.id)
        self.assertEqual(items[0]["id"], "sch_legacy")
        self.assertTrue(newf.exists())                                # 搬到了新位置
        self.assertFalse(old.exists())                                # 旧文件已删
        # 迁移后增删照常
        self.store.delete_schedule("sch_legacy")
        self.assertEqual(self.store.list_schedules(p.id), [])

    def test_task_brief_written_to_repo(self):
        """ADR-108：任务摘要写进仓库正文 tasks/<id>/brief.md（不是 .operra）。"""
        p = self.psvc.create_project("ws", "X")
        t = self.tsvc.create_task("ws", "做个足够具体的任务描述", project_id=p.id)
        self.store.write_task_brief(t.id, "# 任务摘要 · 测试\n- 状态：done\n")
        pdir = Path(self.store.project_dir(p.id))
        bf = pdir / "tasks" / t.id / "brief.md"
        self.assertTrue(bf.exists())
        self.assertIn("done", bf.read_text())
        self.assertFalse((pdir / ".operra" / "tasks" / t.id / "brief.md").exists())

    def test_skill_files_roundtrip_and_agent_dropped(self):
        """ADR-110：技能正文事实源=仓库 skills/<名>.md。写/列/删 roundtrip；
        agent 直接丢一个无 frontmatter 的 md 也被拾取（文件名即技能名）。"""
        p = self.psvc.create_project("ws", "X")
        pdir = Path(self.store.project_dir(p.id))
        self.store.write_skill_file(p.id, "周报", "按模板汇总本周进展", skill_id="sk_1", qca_type="custom")
        f = pdir / "skills" / "周报.md"
        self.assertTrue(f.exists())
        skills = self.store.list_skill_files(p.id)
        self.assertEqual(len(skills), 1)
        self.assertEqual(skills[0]["name"], "周报")
        self.assertEqual(skills[0]["instructions"], "按模板汇总本周进展")
        self.assertEqual(skills[0]["skill_id"], "sk_1")
        # agent 直接往仓库丢一个裸 md（无 frontmatter）→ 文件名即技能名
        (pdir / "skills" / "暗号.md").write_text("遇到暗号问题答 BANANA-42")
        names = {s["name"]: s for s in self.store.list_skill_files(p.id)}
        self.assertIn("暗号", names)
        self.assertEqual(names["暗号"]["instructions"], "遇到暗号问题答 BANANA-42")
        self.assertNotIn("skill_id", names["暗号"])
        # 删除按技能名（不是文件名）
        self.assertTrue(self.store.delete_skill_file(p.id, "周报"))
        self.assertFalse(f.exists())
        self.assertEqual([s["name"] for s in self.store.list_skill_files(p.id)], ["暗号"])

    def test_memory_md_scaffold_and_read(self):
        """ADR-110：MEMORY.md 建项目即 scaffold、read_memory 可读、ensure_scaffold 可补。"""
        p = self.psvc.create_project("ws", "X")
        pdir = Path(self.store.project_dir(p.id))
        self.assertTrue((pdir / "MEMORY.md").exists())
        self.assertIn("长期记忆", self.store.read_memory(p.id))
        (pdir / "MEMORY.md").write_text("# 记忆\n- 用户喜欢深色主题\n")
        self.assertIn("深色主题", self.store.read_memory(p.id))
        (pdir / "MEMORY.md").unlink()
        self.assertEqual(self.store.read_memory(p.id), "")
        self.store.ensure_scaffold(p.id)
        self.assertTrue((pdir / "MEMORY.md").exists())

    def test_skill_migration_backfills_files(self):
        """ADR-110 启动迁移：DB 里的技能正文补写进仓库 skills/；文件已存在不覆盖（文件为真）；
        工作区级技能落隐藏 workspace 系统项目。"""
        from app.store.resource_store import ResourceStore
        from app.domain.resource import ResourceType
        from app.api.server import _migrate_skills_to_files
        res = ResourceStore(":memory:")
        p = self.psvc.create_project("ws", "X")
        res.add("ws", ResourceType.SKILL, "项目技", {"instructions": "DB 里的正文"}, secret=False, project_id=p.id)
        res.add("ws", ResourceType.SKILL, "全局技", {"instructions": "工作区级"}, secret=False)
        self.store.write_skill_file(p.id, "已有技", "文件里的旧正文")
        res.add("ws", ResourceType.SKILL, "已有技", {"instructions": "DB 想覆盖"}, secret=False, project_id=p.id)
        _migrate_skills_to_files(self.store, res)
        names = {s["name"]: s["instructions"] for s in self.store.list_skill_files(p.id)}
        self.assertEqual(names["项目技"], "DB 里的正文")                      # 补写 ✓
        self.assertEqual(names["已有技"], "文件里的旧正文")                    # 已存在不覆盖（文件为真）
        wid = self.store.get_or_create_workspace("ws")
        wnames = {s["name"] for s in self.store.list_skill_files(wid)}
        self.assertIn("全局技", wnames)                                       # 工作区级落系统项目

    def test_project_status_derived_from_fs(self):
        p = self.psvc.create_project("ws", "X")
        self.assertEqual(self.psvc.status(p.id).counts, {})              # 空项目
        t = self.tsvc.create_task("ws", "做个足够具体的任务描述", project_id=p.id)
        self.tsvc.submit(t.id); self.tsvc.mark_running(t.id, "e", "r")
        self.assertEqual(self.psvc.status(p.id).open_loops, 1)           # 1 个未结
        self.tsvc.to_review(t.id); self.tsvc.accept(t.id)
        st = self.psvc.status(p.id)
        self.assertEqual(st.open_loops, 0)
        self.assertEqual(st.counts.get("done"), 1)                      # 中性统计：完成 1

    def test_list_tasks_across_projects(self):
        a = self.psvc.create_project("ws", "A"); b = self.psvc.create_project("ws", "B")
        self.tsvc.create_task("ws", "A 的任务足够具体描述", project_id=a.id)
        self.tsvc.create_task("ws", "B 的任务足够具体描述", project_id=b.id)
        self.assertEqual(len(self.store.list_tasks()), 2)

    def test_persistence_reopen(self):
        p = self.psvc.create_project("ws", "持久化测试")
        t = self.tsvc.create_task("ws", "重开后还在的任务描述", project_id=p.id)
        # 新开一个 store 指向同一 root → 仍能读到
        store2 = FsStore(self.root)
        self.assertEqual([x.name for x in store2.list_projects()], ["持久化测试"])
        self.assertEqual(store2.get_task(t.id).id, t.id)

    def test_missing_or_corrupt_global_index_rebuilds_from_project_state(self):
        p = self.psvc.create_project("ws", "索引恢复")
        t = self.tsvc.create_task("ws", "索引丢失后仍能恢复的任务", project_id=p.id)
        index = Path(self.root) / ".operra" / "index.json"
        index.write_text("{broken", encoding="utf-8")

        reopened = FsStore(self.root)
        self.assertEqual(reopened.get_project(p.id).name, "索引恢复")
        self.assertEqual(reopened.get_task(t.id).goal, "索引丢失后仍能恢复的任务")
        rebuilt = json.loads(index.read_text(encoding="utf-8"))
        self.assertEqual(rebuilt["projects"][p.id], "索引恢复")
        self.assertEqual(rebuilt["tasks"][t.id], p.id)

    def test_clone_reconstructs_project_and_task_history_from_portable_files(self):
        p = self.psvc.create_project("ws", "可迁移项目", "换电脑后继续使用")
        t = self.tsvc.create_task("ws", "产出一份迁移报告", project_id=p.id)
        self.store.write_task_brief(t.id, "# 任务摘要 · 迁移报告\n\n"
                                          "- **目标**：产出一份迁移报告\n"
                                          "- **状态**：review（2026-07-14）\n"
                                          "- **产物**：reports/migration.md\n\n"
                                          "## 结果\n迁移报告已经完成。\n")
        source = Path(self.store.project_dir(p.id))
        clone_root = Path(tempfile.mkdtemp(prefix="operra-clone-"))
        clone = clone_root / source.name
        shutil.copytree(source, clone, ignore=shutil.ignore_patterns(".git", ".operra"))

        rebuilt = FsStore(str(clone_root))
        projects = rebuilt.list_projects()
        self.assertEqual([(x.name, x.goal) for x in projects], [("可迁移项目", "换电脑后继续使用")])
        tasks = rebuilt.tasks_of_project(projects[0].id)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].id, t.id)
        self.assertEqual(tasks[0].status, TaskStatus.REVIEW)
        activities = [e.payload.get("text") for e in rebuilt.get_events(t.id)
                      if e.type == "task.activity"]
        self.assertIn("迁移报告已经完成。", activities)

    def test_portable_files_recover_corrupt_project_and_task_projections(self):
        p = self.psvc.create_project("ws", "投影修复", "机器文件坏了也能读")
        t = self.tsvc.create_task("ws", "从 brief 恢复任务", project_id=p.id)
        self.store.write_task_brief(t.id, "# 任务摘要 · 恢复后的任务\n\n"
                                          "- **目标**：从 brief 恢复任务\n"
                                          "- **状态**：review\n\n"
                                          "## 结果\n投影恢复成功。\n")
        pdir = Path(self.store.project_dir(p.id))
        (pdir / ".operra" / "project.json").write_text("{broken", encoding="utf-8")
        (pdir / ".operra" / "tasks" / t.id / "task.json").write_text("{broken", encoding="utf-8")

        reopened = FsStore(self.root)
        projects = reopened.list_projects()
        self.assertEqual([project.name for project in projects], ["投影修复"])
        restored = reopened.tasks_of_project(projects[0].id)
        self.assertEqual([(task.id, task.title, task.status) for task in restored],
                         [(t.id, "恢复后的任务", TaskStatus.REVIEW)])
        self.assertTrue(list((pdir / ".operra").glob("project.json.corrupt-*")))
        self.assertTrue(list((pdir / ".operra" / "tasks" / t.id).glob("task.json.corrupt-*")))

    def test_delete_task_moves_to_trash_and_can_restore(self):
        p = self.psvc.create_project("ws", "X")
        a = self.tsvc.create_task("ws", "要删掉的任务足够具体描述", project_id=p.id)
        b = self.tsvc.create_task("ws", "保留的任务足够具体描述", project_id=p.id)
        tdir = Path(self.store.project_dir(p.id)) / ".operra" / "tasks" / a.id
        self.assertTrue(self.store.delete_task(a.id))
        self.assertFalse(tdir.exists())                                  # 目录移除
        self.assertIsNone(self.store.get_task(a.id))                     # 取不到了
        self.assertEqual([x.id for x in self.store.tasks_of_project(p.id)], [b.id])  # 另一个不受影响
        idx = json.loads((Path(self.root) / ".operra" / "index.json").read_text())
        self.assertNotIn(a.id, idx["tasks"])                            # 索引清掉
        self.assertFalse(self.store.delete_task(a.id))                   # 二次删→False
        trash = self.store.list_trash()
        self.assertEqual(trash[0]["task_id"], a.id)
        restored = self.store.restore_trash(trash[0]["id"])
        self.assertEqual(restored["task_id"], a.id)
        self.assertIsNotNone(self.store.get_task(a.id))

    def test_workspace_project_hidden_and_stable(self):
        keep = self.psvc.create_project("ws", "正常项目")
        wid = self.store.get_or_create_workspace()
        self.assertEqual(self.store.get_or_create_workspace(), wid)        # get-or-create 稳定
        self.assertTrue(self.store.get_project(wid).system)               # 标记 system
        self.assertNotIn(wid, [p.id for p in self.store.list_projects()])  # 不上首页列表
        self.assertIn(keep.id, [p.id for p in self.store.list_projects()]) # 普通项目仍在
        self.assertTrue(self.store.project_dir(wid))                       # 但可写文件

    def test_delete_project_moves_to_trash_and_can_restore(self):
        p = self.psvc.create_project("ws", "待删项目")
        keep = self.psvc.create_project("ws", "保留项目")
        t = self.tsvc.create_task("ws", "项目下的任务足够具体描述", project_id=p.id)
        pdir = Path(self.store.project_dir(p.id))
        self.assertTrue(self.store.delete_project(p.id))
        self.assertFalse(pdir.exists())                                  # 文件夹连带任务一起没
        self.assertIsNone(self.store.get_project(p.id))
        self.assertIsNone(self.store.get_task(t.id))                     # 项目下任务也取不到
        idx = json.loads((Path(self.root) / ".operra" / "index.json").read_text())
        self.assertNotIn(p.id, idx["projects"])
        self.assertNotIn(t.id, idx["tasks"])                            # 任务索引一并清
        self.assertEqual([x.name for x in self.store.list_projects()], ["保留项目"])  # 别的项目还在
        self.assertFalse(self.store.delete_project(p.id))                # 二次删→False
        self.assertTrue(keep.id)
        trash = self.store.list_trash()
        self.assertEqual(trash[0]["project_id"], p.id)
        restored = self.store.restore_trash(trash[0]["id"])
        self.assertEqual(restored["project_id"], p.id)
        self.assertIsNotNone(self.store.get_project(p.id))
        self.assertIsNotNone(self.store.get_task(t.id))


if __name__ == "__main__":
    unittest.main()
