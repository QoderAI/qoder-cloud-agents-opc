import sqlite3
import stat
import tarfile
from pathlib import Path

import pytest

from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService
from scripts.workspace_backup import restore, snapshot


def test_workspace_metadata_snapshot_and_restore(tmp_path: Path):
    source = tmp_path / "source"
    store = FsStore(str(source))
    project = ProjectService(store).create_project("ws", "迁移项目", "保住本地历史")
    task = TaskService(store).create_task("ws", "需要保留的任务历史", project_id=project.id)
    db = source / ".operra" / "operra.db"
    connection = sqlite3.connect(str(db))
    connection.execute("CREATE TABLE marker(value TEXT)")
    connection.execute("INSERT INTO marker VALUES ('kept')")
    connection.commit()
    connection.close()
    (source / ".operra" / "feedback").mkdir()
    (source / ".operra" / "feedback" / "fb_pending.json").write_text('{"id":"fb_pending"}')

    archive = tmp_path / "backup.tar.gz"
    manifest = snapshot(source, archive)
    assert project.name in [store.get_project(pid).name for pid in store._index()["projects"]]
    assert manifest["contains_keychain_secrets"] is False
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600

    target = tmp_path / "target"
    restore(target, archive)
    reopened = FsStore(str(target))
    assert reopened.get_project(project.id).name == "迁移项目"
    assert reopened.get_task(task.id).goal == "需要保留的任务历史"
    assert (target / ".operra" / "feedback" / "fb_pending.json").exists()
    value = sqlite3.connect(str(target / ".operra" / "operra.db")).execute(
        "SELECT value FROM marker").fetchone()[0]
    assert value == "kept"


def test_restore_rejects_path_traversal(tmp_path: Path):
    archive = tmp_path / "traversal.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("../../outside")
        info.size = 0
        tar.addfile(info)
    with pytest.raises(ValueError, match="不安全路径"):
        restore(tmp_path / "target", archive)


def test_restore_rejects_links(tmp_path: Path):
    archive = tmp_path / "link.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("metadata/root/.operra/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)
    with pytest.raises(ValueError, match="不安全链接"):
        restore(tmp_path / "target", archive)
