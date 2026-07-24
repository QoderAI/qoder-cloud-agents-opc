#!/usr/bin/env python3
"""QCA 真机冒烟：创建任务、派发到 QCA、回收事件并验收。

运行前设置：
    GITHUB_PAT=<token>
    OPERRA_SMOKE_GITHUB_REPOSITORY=https://github.com/<owner>/<repo>.git

跑法：
    .venv/bin/python scripts/smoke_qca.py ["任务目标"]
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config.service import ConfigService
from app.config.store import ConfigStore
from app.dispatch.dispatcher import Dispatcher
from app.domain.events import EventType
from app.engine.registry import EngineRegistry
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService


def main() -> None:
    remote = os.environ.get("OPERRA_SMOKE_GITHUB_REPOSITORY", "").strip()
    token = os.environ.get("GITHUB_PAT", "").strip()
    if not remote or not token:
        raise SystemExit(
            "请先设置 GITHUB_PAT 和 OPERRA_SMOKE_GITHUB_REPOSITORY。"
        )

    goal = (
        sys.argv[1]
        if len(sys.argv) > 1
        else "创建一个文件 power.txt，内容为 1024，然后用一句话确认。"
    )
    root = tempfile.mkdtemp(prefix="operra-qca-smoke-")
    store = FsStore(root)
    tasks = TaskService(store)
    projects = ProjectService(store)
    config = ConfigService(ConfigStore(":memory:"), None)
    config.set_github_pat("ws_smoke", token)

    project = projects.create_project("ws_smoke", "QCA smoke", "QCA 真机冒烟")
    store.set_project_git(project.id, remote=remote)
    task = tasks.create_task("ws_smoke", goal, project_id=project.id)
    tasks.submit(task.id)

    registry = EngineRegistry()
    print(f"[health] cloud_qca 在线: {registry.get().health()}")
    print(f"[create] {task.id} status={task.status.value} title={task.title!r}")

    dispatcher = Dispatcher(tasks, registry=registry, config_service=config)
    final = dispatcher.run_task(task.id)
    print(f"[dispatch] status={final}")

    print("\n--- Activity ---")
    for event in store.get_events(task.id):
        if event.type == EventType.ACTIVITY:
            print(f"  · {event.payload['text']}")

    print("\n--- Artifacts ---")
    for event in store.get_events(task.id):
        if event.type == EventType.ARTIFACT:
            payload = event.payload
            print(
                f"  📦 [{payload['kind']}] {payload.get('name')} "
                f"{(payload.get('preview') or payload.get('ref'))!r}"
            )

    current = store.get_task(task.id)
    if current.status.value == "review":
        tasks.accept(task.id)
        print(f"\n[accept] status={store.get_task(task.id).status.value}")
    else:
        print(f"\n[end] 最终状态={current.status.value}（非 review，未验收）")


if __name__ == "__main__":
    main()
