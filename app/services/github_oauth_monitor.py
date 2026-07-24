"""Server-owned GitHub Device Flow polling.

The authorization lifecycle must not depend on a browser tab, modal, or
background JavaScript timer.  This monitor keeps polling while Operra runs and
resumes a persisted pending flow after restart.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("operra.github_oauth")


class GitHubOAuthMonitor:
    def __init__(self, config, client_id: str, *, enabled: bool = True, on_connected=None):
        self.config = config
        self.client_id = (client_id or "").strip()
        self.enabled = enabled
        self.on_connected = on_connected
        self._guard = threading.Lock()
        self._active: set[str] = set()
        self._poll_locks: dict[str, threading.Lock] = {}

    def _poll_lock(self, workspace_id: str) -> threading.Lock:
        with self._guard:
            return self._poll_locks.setdefault(workspace_id, threading.Lock())

    def poll_once(self, workspace_id: str) -> dict:
        if not self.client_id:
            return {"status": "error", "message": "no_client_id"}
        with self._poll_lock(workspace_id):
            pending = self.config.get_github_oauth_pending(workspace_id)
            if not pending:
                if self.config.github_connected(workspace_id):
                    verification = self.config.get_github_verification(workspace_id)
                    return {"status": "connected", "login": verification.get("identity", "")}
                return {"status": "error", "message": "no_pending_authorization"}
            from app.git import github, github_oauth
            try:
                result = github_oauth.poll_token(self.client_id, pending["device_code"])
            except Exception as exc:  # transient network failure: keep the flow
                log.warning("GitHub OAuth poll deferred: %s", type(exc).__name__)
                return {"status": "pending", "pending": self.config.github_oauth_pending_public(workspace_id)}
            if result.get("access_token"):
                self.config.set_github_oauth(workspace_id, result)
                token = self.config.get_github_pat(workspace_id)
                try:
                    user = github.whoami(token)
                except Exception as exc:  # do not retain a token we could not verify
                    self.config.set_github_pat(workspace_id, "")
                    self.config.clear_github_oauth_pending(workspace_id)
                    return {"status": "error", "message":
                            "GitHub 授权成功但验证失败（" + str(exc)[:120] + "），请重新授权。"}
                login = user.get("login", "")
                self.config.set_github_verification(
                    workspace_id, status="verified", identity=login,
                    message="OAuth 账号身份已验证；具体仓库权限会在绑定时复核")
                self.config.clear_github_oauth_pending(workspace_id)
                if self.on_connected:
                    try:
                        self.on_connected()
                    except Exception as exc:
                        log.warning("post-OAuth callback deferred: %s", type(exc).__name__)
                return {"status": "connected", "login": login}
            error = result.get("error", "")
            if error == "authorization_pending":
                return {"status": "pending", "pending": self.config.github_oauth_pending_public(workspace_id)}
            if error == "slow_down":
                return {"status": "pending", "pending": self.config.slow_github_oauth_pending(workspace_id)}
            self.config.clear_github_oauth_pending(workspace_id)
            return {"status": "error", "message": error or "unknown"}

    def public_status(self, workspace_id: str) -> dict:
        verification = self.config.get_github_verification(workspace_id)
        if self.config.github_connected(workspace_id):
            return {"status": "connected", "login": verification.get("identity", ""), "pending": None}
        pending = self.config.github_oauth_pending_public(workspace_id) or None
        return {"status": "pending" if pending else "idle", "pending": pending}

    def start(self, workspace_id: str) -> bool:
        if not self.enabled or not self.client_id or not self.config.get_github_oauth_pending(workspace_id):
            return False
        with self._guard:
            if workspace_id in self._active:
                return False
            self._active.add(workspace_id)

        def run() -> None:
            try:
                while self.config.get_github_oauth_pending(workspace_id):
                    pending = self.config.get_github_oauth_pending(workspace_id)
                    time.sleep(max(2, int(pending.get("interval") or 5)))
                    result = self.poll_once(workspace_id)
                    if result.get("status") != "pending":
                        break
                    pending = self.config.get_github_oauth_pending(workspace_id)
                    if not pending:
                        break
            finally:
                with self._guard:
                    self._active.discard(workspace_id)

        threading.Thread(target=run, daemon=True,
                         name=f"github-oauth-{workspace_id}").start()
        return True
