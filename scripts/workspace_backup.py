#!/usr/bin/env python3
"""Backup/restore Operra's local machine state without exporting Keychain secrets.

Git repositories remain the portable source for project content. This archive
preserves the local-only layer: Task event logs, chat threads, recycle bin,
feedback outbox, configuration indexes and SQLite metadata.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import stat
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def _copy_meta(source: Path, target: Path, *, ignore_db: bool = False) -> None:
    if not source.is_dir():
        return
    patterns = ["logs", "*.db-wal", "*.db-shm"]
    if ignore_db:
        patterns.append("operra.db")
    shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*patterns))


def snapshot(home: Path, archive: Path) -> dict:
    home = home.expanduser().resolve()
    archive = archive.expanduser().resolve()
    archive.parent.mkdir(parents=True, exist_ok=True)
    projects = []
    with tempfile.TemporaryDirectory(prefix="operra-backup-") as tmp:
        stage = Path(tmp) / "metadata"
        root_meta = stage / "root" / ".operra"
        _copy_meta(home / ".operra", root_meta, ignore_db=True)
        live_db = home / ".operra" / "operra.db"
        if live_db.exists():
            root_meta.mkdir(parents=True, exist_ok=True)
            source = sqlite3.connect(str(live_db))
            target = sqlite3.connect(str(root_meta / "operra.db"))
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
        for child in sorted(home.iterdir()) if home.is_dir() else []:
            if not child.is_dir() or child.name == ".operra" or not (child / ".operra").is_dir():
                continue
            _copy_meta(child / ".operra", stage / "projects" / child.name / ".operra")
            projects.append(child.name)
        manifest = {
            "schema_version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_home": str(home),
            "projects": projects,
            "contains_keychain_secrets": False,
        }
        stage.mkdir(parents=True, exist_ok=True)
        (stage / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
        temp_archive = archive.with_name(archive.name + ".tmp")
        with tarfile.open(temp_archive, "w:gz") as tar:
            tar.add(stage, arcname="metadata")
        os.replace(temp_archive, archive)
    try:
        archive.chmod(0o600)
    except OSError:
        pass
    return manifest


def _safe_extract(tar: tarfile.TarFile, target: Path) -> None:
    root = target.resolve()
    for member in tar.getmembers():
        if member.issym() or member.islnk() or member.isdev():
            raise ValueError("备份包含不安全链接或设备文件")
        destination = (target / member.name).resolve()
        if destination != root and root not in destination.parents:
            raise ValueError("备份包含不安全路径")
    tar.extractall(target)


def restore(home: Path, archive: Path) -> dict:
    home = home.expanduser().resolve()
    archive = archive.expanduser().resolve()
    if not archive.exists():
        raise FileNotFoundError(str(archive))
    with tempfile.TemporaryDirectory(prefix="operra-restore-") as tmp:
        extracted = Path(tmp)
        with tarfile.open(archive, "r:gz") as tar:
            _safe_extract(tar, extracted)
        stage = extracted / "metadata"
        manifest = json.loads((stage / "manifest.json").read_text(encoding="utf-8"))
        home.mkdir(parents=True, exist_ok=True)
        _copy_meta(stage / "root" / ".operra", home / ".operra")
        projects = stage / "projects"
        for project in sorted(projects.iterdir()) if projects.is_dir() else []:
            _copy_meta(project / ".operra", home / project.name / ".operra")
    # FsStore 启动时会从恢复出的 project/task 状态重新校准全局 index。
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Operra local metadata backup")
    parser.add_argument("command", choices=("snapshot", "restore", "status"))
    parser.add_argument("--home", default=os.environ.get("OPERRA_HOME") or str(Path.home() / "Operra"))
    parser.add_argument("--archive", required=True)
    args = parser.parse_args()
    home, archive = Path(args.home), Path(args.archive)
    if args.command == "snapshot":
        result = snapshot(home, archive)
        print(json.dumps({"ok": True, "archive": str(archive), **result}, ensure_ascii=False))
    elif args.command == "restore":
        result = restore(home, archive)
        print(json.dumps({"ok": True, "home": str(home), **result}, ensure_ascii=False))
    else:
        mode = stat.S_IMODE(archive.stat().st_mode) if archive.exists() else None
        print(json.dumps({"exists": archive.exists(), "archive": str(archive),
                          "mode": oct(mode) if mode is not None else None}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
