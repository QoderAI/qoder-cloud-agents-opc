"""macOS Keychain-backed secret storage.

The database and project metadata keep only non-secret configuration. On macOS,
credentials live in the user's login Keychain and therefore are not exposed by
copying ``operra.db`` or a project directory. Tests and non-macOS development can
explicitly use the legacy 0600 SQLite fallback.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Optional


class CredentialVault:
    SERVICE = "com.operra.credentials"

    def __init__(self, enabled: Optional[bool] = None):
        available = sys.platform == "darwin" and bool(shutil.which("security"))
        disabled = os.environ.get("OPERRA_DISABLE_KEYCHAIN") == "1"
        self.enabled = (available and not disabled) if enabled is None else bool(enabled)

    def get(self, account: str) -> str:
        if not self.enabled:
            return ""
        result = subprocess.run(
            ["security", "find-generic-password", "-a", account, "-s", self.SERVICE, "-w"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        return result.stdout.rstrip("\n") if result.returncode == 0 else ""

    def set(self, account: str, value: str) -> None:
        if not self.enabled:
            return
        if not value:
            self.delete(account)
            return
        result = subprocess.run(
            ["security", "add-generic-password", "-U", "-a", account,
             "-s", self.SERVICE, "-w", value],
            capture_output=True, text=True, timeout=10, check=False,
        )
        if result.returncode != 0:
            raise RuntimeError("无法写入 macOS 钥匙串：" + (result.stderr.strip() or "unknown error"))

    def delete(self, account: str) -> None:
        if not self.enabled:
            return
        subprocess.run(
            ["security", "delete-generic-password", "-a", account, "-s", self.SERVICE],
            capture_output=True, text=True, timeout=10, check=False,
        )

    @staticmethod
    def workspace_account(kind: str, workspace_id: str) -> str:
        return f"workspace:{workspace_id}:{kind}"

    @staticmethod
    def project_account(kind: str, workspace_id: str, project_id: str) -> str:
        return f"project:{workspace_id}:{project_id}:{kind}"

    @staticmethod
    def resource_account(resource_id: str) -> str:
        return f"resource:{resource_id}"
