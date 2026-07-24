"""ConfigService —— Oopz 的「一号管理员」配置中枢（ADR-018，LUI-first）。

声明式配置（assistant + tool 权限 + 资源 mcp/env/file）的统一编辑入口，
并把声明式配置**投影**到当前引擎（经 ConfigApplier）。
Oopz 通过意图调用本服务的方法 = 用语言完成一切配置。
"""
from __future__ import annotations

from typing import Optional

from app.assistant import AssistantProfile
from app.config.applier import ConfigApplier
from app.config.store import ConfigStore
from app.domain.resource import ResourceType


class ConfigService:
    # E2E/单测占位 token —— 绝不能当真实凭据（曾污染共享 operra.db 导致同步 401）
    _GITHUB_PLACEHOLDER_PREFIXES = ("github_pat_E2E", "pt-E2E")

    def __init__(self, config_store: ConfigStore, resource_store, credential_vault=None):
        self.cfg = config_store
        self.res = resource_store
        self.vault = credential_vault

    def _vault_enabled(self) -> bool:
        return bool(self.vault and getattr(self.vault, "enabled", False))

    @property
    def credential_vault_enabled(self) -> bool:
        return self._vault_enabled()

    def _workspace_secret(self, kind: str, ws: str, legacy: str, clear_legacy) -> str:
        if not self._vault_enabled():
            return legacy
        account = self.vault.workspace_account(kind, ws)
        saved = self.vault.get(account)
        if legacy:
            if not saved:
                self.vault.set(account, legacy)
                saved = legacy
            clear_legacy()
        return saved

    @classmethod
    def _effective_github_pat(cls, pat: str) -> str:
        p = (pat or "").strip()
        if not p:
            return ""
        if any(p.startswith(x) for x in cls._GITHUB_PLACEHOLDER_PREFIXES):
            return ""
        return p

    def purge_placeholder_github_pat(self, ws: str) -> bool:
        """若 DB 里是测试占位 token 则清空，返回是否清过。"""
        raw = (self.cfg.get_git(ws).get("pat") or "").strip()
        if raw and not self._effective_github_pat(raw):
            self.set_github_pat(ws, "")
            return True
        return False

    # —— 助手身份（Oopz 改自己：名字/头像/风格）——
    def get_assistant(self, ws: str) -> AssistantProfile:
        return self.cfg.get_assistant(ws)

    def set_assistant(self, ws: str, name: Optional[str] = None,
                      avatar: Optional[str] = None, style: Optional[str] = None) -> AssistantProfile:
        p = self.cfg.get_assistant(ws)
        p = AssistantProfile(name=name or p.name, avatar=avatar or p.avatar, style=style or p.style)
        return self.cfg.set_assistant(ws, p)

    # —— 工具权限 ——
    def set_tool_permission(self, ws: str, tool: str, policy: str):
        return self.cfg.set_tool_permission(ws, tool, policy)

    # —— GitHub 配置（工作区默认凭据；QCA 默认引擎要用用户自己的仓库）——
    def get_github_pat(self, ws: str) -> str:
        git = self.cfg.get_git(ws)
        legacy = self._effective_github_pat(git.get("pat", ""))
        def clear():
            git.pop("pat", None)
            self.cfg.set_git(ws, git)
        return self._effective_github_pat(self._workspace_secret("github", ws, legacy, clear))

    def set_github_pat(self, ws: str, pat: str):
        """手动 PAT：存 pat，清掉 OAuth 续期字段（手贴 PAT 不需要 refresh）。"""
        git = self.cfg.get_git(ws)
        value = (pat or "").strip()
        if self._vault_enabled():
            self.vault.set(self.vault.workspace_account("github", ws), value)
            git.pop("pat", None)
        else:
            git["pat"] = value
        git.pop("verification", None)
        git.pop("refresh_token", None)
        git.pop("expires_at", None)
        git.pop("oauth_pending", None)
        if self._vault_enabled():
            self.vault.delete(self.vault.workspace_account("github_refresh", ws))
            self.vault.delete(self.vault.workspace_account("github_device", ws))
        return self.cfg.set_git(ws, git)

    def set_github_verification(self, ws: str, *, status: str, identity: str = "",
                                message: str = "") -> dict:
        from datetime import datetime, timezone
        git = self.cfg.get_git(ws)
        git["verification"] = {
            "status": status,
            "identity": identity,
            "message": message,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
        self.cfg.set_git(ws, git)
        return dict(git["verification"])

    def get_github_verification(self, ws: str) -> dict:
        return dict(self.cfg.get_git(ws).get("verification") or {"status": "unchecked"})

    def set_github_oauth_pending(self, ws: str, flow: dict) -> dict:
        """Persist a transient Device Flow so browser/app restarts can resume it.

        The device code is a short-lived secret: use Keychain in packaged macOS
        builds and only fall back to the private SQLite config in tests/dev.
        """
        import time as _t
        git = self.cfg.get_git(ws)
        device_code = str(flow.get("device_code") or "").strip()
        expires_in = max(1, int(flow.get("expires_in") or 900))
        pending = {
            "user_code": str(flow.get("user_code") or ""),
            "verification_uri": str(flow.get("verification_uri") or ""),
            "interval": max(2, int(flow.get("interval") or 5)),
            "expires_at": int(_t.time()) + expires_in,
        }
        if self._vault_enabled():
            self.vault.set(self.vault.workspace_account("github_device", ws), device_code)
        else:
            pending["device_code"] = device_code
        git["oauth_pending"] = pending
        self.cfg.set_git(ws, git)
        return self.github_oauth_pending_public(ws)

    def get_github_oauth_pending(self, ws: str) -> dict:
        import time as _t
        pending = dict(self.cfg.get_git(ws).get("oauth_pending") or {})
        if not pending:
            return {}
        if int(pending.get("expires_at") or 0) <= int(_t.time()):
            self.clear_github_oauth_pending(ws)
            return {}
        if self._vault_enabled():
            pending["device_code"] = self.vault.get(
                self.vault.workspace_account("github_device", ws))
        if not pending.get("device_code"):
            self.clear_github_oauth_pending(ws)
            return {}
        return pending

    def github_oauth_pending_public(self, ws: str) -> dict:
        import time as _t
        pending = self.get_github_oauth_pending(ws)
        if not pending:
            return {}
        return {
            "user_code": pending.get("user_code", ""),
            "verification_uri": pending.get("verification_uri", ""),
            "interval": pending.get("interval", 5),
            "expires_in": max(0, int(pending.get("expires_at") or 0) - int(_t.time())),
        }

    def slow_github_oauth_pending(self, ws: str) -> dict:
        git = self.cfg.get_git(ws)
        pending = dict(git.get("oauth_pending") or {})
        if pending:
            pending["interval"] = max(2, int(pending.get("interval") or 5)) + 5
            git["oauth_pending"] = pending
            self.cfg.set_git(ws, git)
        return self.github_oauth_pending_public(ws)

    def clear_github_oauth_pending(self, ws: str) -> None:
        git = self.cfg.get_git(ws)
        if "oauth_pending" in git:
            git.pop("oauth_pending", None)
            self.cfg.set_git(ws, git)
        if self._vault_enabled():
            self.vault.delete(self.vault.workspace_account("github_device", ws))

    def set_github_oauth(self, ws: str, token_resp: dict):
        """一键连接成功：存 access_token + refresh_token + 过期时间（若有）。"""
        import time as _t
        git = self.cfg.get_git(ws)
        token = token_resp.get("access_token", "")
        if self._vault_enabled():
            self.vault.set(self.vault.workspace_account("github", ws), token)
            git.pop("pat", None)
        else:
            git["pat"] = token
        git.pop("verification", None)
        git.pop("oauth_pending", None)
        rt = token_resp.get("refresh_token")
        exp = token_resp.get("expires_in")
        if rt:
            if self._vault_enabled():
                self.vault.set(self.vault.workspace_account("github_refresh", ws), rt)
                git.pop("refresh_token", None)
            else:
                git["refresh_token"] = rt
        else:
            git.pop("refresh_token", None)
            if self._vault_enabled():
                self.vault.delete(self.vault.workspace_account("github_refresh", ws))
        if exp:
            git["expires_at"] = int(_t.time()) + int(exp)
        else:
            git.pop("expires_at", None)
        if self._vault_enabled():
            self.vault.delete(self.vault.workspace_account("github_device", ws))
        return self.cfg.set_git(ws, git)

    def get_valid_github_token(self, ws: str) -> str:
        """返回可用的 GitHub token：access 快过期且有 refresh_token + client_secret 时自动续期并落库。
        无过期信息（OAuth App 不过期 / 手贴 PAT）则原样返回。"""
        import os as _os
        import time as _t
        git = self.cfg.get_git(ws)
        tok = self.get_github_pat(ws)
        rt = (self.vault.get(self.vault.workspace_account("github_refresh", ws))
              if self._vault_enabled() else git.get("refresh_token", ""))
        exp = git.get("expires_at", 0)
        if tok and rt and exp and _t.time() > (exp - 300):   # 提前 5 分钟续
            cid = _os.environ.get("OPERRA_GITHUB_CLIENT_ID")
            cs = _os.environ.get("OPERRA_GITHUB_CLIENT_SECRET")
            if cid and cs:
                try:
                    from app.git import github_oauth
                    r = github_oauth.refresh_token(cid, cs, rt)
                    if r.get("access_token"):
                        self.set_github_oauth(ws, r)
                        return self._effective_github_pat(r["access_token"])
                except Exception:  # noqa: BLE001
                    pass
        return self._effective_github_pat(tok)

    def get_effective_github_token(self, ws: str) -> str:
        """一切 GitHub API 调用的唯一入口：DB（含 OAuth 续期）→ 环境变量 GITHUB_PAT 兜底。"""
        import os as _os
        tok = self._effective_github_pat(self.get_valid_github_token(ws))
        if tok:
            return tok
        return self._effective_github_pat(_os.environ.get("GITHUB_PAT", ""))

    def get_project_github_pat(self, ws: str, project_id: str) -> str:
        if not self._vault_enabled() or not project_id:
            return ""
        return self._effective_github_pat(
            self.vault.get(self.vault.project_account("github", ws, project_id)))

    def set_project_github_pat(self, ws: str, project_id: str, pat: str) -> None:
        if self._vault_enabled() and project_id:
            self.vault.set(self.vault.project_account("github", ws, project_id), (pat or "").strip())

    def resolve_github_token(self, ws: str, project_pat: str = "", project_id: str = "") -> str:
        """项目级 PAT 优先，否则工作区 effective token。"""
        p = self._effective_github_pat((project_pat or "").strip())
        if self._vault_enabled() and project_id:
            saved = self.get_project_github_pat(ws, project_id)
            if p and not saved:
                self.set_project_github_pat(ws, project_id, p)
                saved = p
            p = saved
        if p:
            return p
        return self.get_effective_github_token(ws)

    def github_pat_persisted(self, ws: str) -> bool:
        """OAuth/手动 PAT 是否已落库（不含环境变量兜底）。"""
        return bool(self.get_github_pat(ws))

    def github_connected(self, ws: str) -> bool:
        return bool(self.get_effective_github_token(ws))

    def github_via_env(self, ws: str) -> bool:
        return self.github_connected(ws) and not self.github_pat_persisted(ws)

    def get_effective_qca_pat(self, ws: str) -> str:
        """一切 QCA 调用的唯一入口：DB → 环境变量 QODER_PAT 兜底。"""
        import os as _os
        pat = (self.get_qca_pat(ws) or "").strip()
        if pat:
            return pat
        return (_os.environ.get("QODER_PAT") or "").strip()

    def qca_pat_persisted(self, ws: str) -> bool:
        return bool((self.get_qca_pat(ws) or "").strip())

    def qca_connected(self, ws: str) -> bool:
        return bool(self.get_effective_qca_pat(ws))

    def qca_via_env(self, ws: str) -> bool:
        return self.qca_connected(ws) and not self.qca_pat_persisted(ws)

    # —— QCA 配置（同一 PAT 计费；Oopz 与任务运行时 agent/env 独立，ADR-123）——
    def get_qca_pat(self, ws: str) -> str:
        qca = self.cfg.get_qca(ws)
        legacy = (qca.get("pat") or "").strip()
        def clear():
            qca.pop("pat", None)
            self.cfg.set_qca(ws, qca)
        return self._workspace_secret("qca", ws, legacy, clear)

    def set_qca_pat(self, ws: str, pat: str):
        qca = self.cfg.get_qca(ws)
        value = (pat or "").strip()
        if self._vault_enabled():
            self.vault.set(self.vault.workspace_account("qca", ws), value)
            qca.pop("pat", None)
        else:
            qca["pat"] = value
        qca.pop("verification", None)
        qca.pop("oopz_env_id", None)   # 换 PAT → Oopz 沙箱重新 provision
        return self.cfg.set_qca(ws, qca)

    def get_qca_region(self, ws: str) -> str:
        from app.engine.qca_endpoint import normalize_region
        return normalize_region(self.cfg.get_qca(ws).get("region", ""))

    def set_qca_region(self, ws: str, region: str) -> dict:
        from app.engine.qca_endpoint import normalize_region
        qca = self.cfg.get_qca(ws)
        qca["region"] = normalize_region(region)
        return self.cfg.set_qca(ws, qca)

    def set_qca_verification(self, ws: str, *, status: str, models: Optional[list] = None,
                             message: str = "") -> dict:
        from datetime import datetime, timezone
        qca = self.cfg.get_qca(ws)
        qca["verification"] = {
            "status": status,
            "models": list(models or []),
            "message": message,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
        self.cfg.set_qca(ws, qca)
        return dict(qca["verification"])

    def get_qca_verification(self, ws: str) -> dict:
        return dict(self.cfg.get_qca(ws).get("verification") or {"status": "unchecked"})

    def get_lui_engine(self, ws: str) -> str:
        """Oopz 对话模式：cloud（默认）或 rules（显式快速回退）。"""
        mode = (self.cfg.get_qca(ws).get("lui_engine") or "cloud").strip()
        return mode if mode in ("cloud", "rules") else "cloud"

    def set_lui_engine(self, ws: str, engine: str):
        mode = (engine or "cloud").strip()
        if mode not in ("cloud", "rules"):
            raise ValueError(f"未知 Oopz 模式: {mode}")
        qca = self.cfg.get_qca(ws)
        qca["lui_engine"] = mode
        return self.cfg.set_qca(ws, qca)

    def get_oopz_env_id(self, ws: str) -> str:
        return self.cfg.get_qca(ws).get("oopz_env_id", "")

    def set_oopz_env_id(self, ws: str, env_id: str):
        qca = self.cfg.get_qca(ws)
        if env_id:
            qca["oopz_env_id"] = env_id.strip()
        else:
            qca.pop("oopz_env_id", None)
        return self.cfg.set_qca(ws, qca)

    @staticmethod
    def mask_secret(s: str) -> str:
        if not s:
            return ""
        return (s[:4] + "•" * 6 + s[-4:]) if len(s) > 10 else "•" * len(s)

    # —— 资源（薄封装 ResourceStore，统一入口）。project_id 给定=项目级，否则工作区级 ——
    def add_mcp(self, ws, name, config, project_id=None):
        return self.res.add(ws, ResourceType.MCP, name, config or {}, project_id=project_id)

    def add_env(self, ws, key, value, secret=True, project_id=None):
        return self.res.add(ws, ResourceType.ENV_VAR, key, {"value": value},
                            secret=secret, project_id=project_id)

    # 凭证 = 默认脱敏的环境变量（API key / token / 密钥），QCA 经 session environment_variables 注入
    def add_credential(self, ws, key, value, project_id=None):
        return self.add_env(ws, key, value, secret=True, project_id=project_id)

    def add_file(self, ws, name, content, project_id=None):
        return self.res.add(ws, ResourceType.FILE, name, {"content": content}, project_id=project_id)

    def add_skill(self, ws, name, instructions=None, *, skill_id=None, qca_type="custom",
                  project_id=None):
        """新增技能。内联技能传 `instructions`（playbook 文本，两引擎通用）；
        QCA 已注册技能传 `skill_id`（+ 可选 `qca_type`=qoder/custom，注入 agent.skills）。"""
        payload = {}
        if instructions:
            payload["instructions"] = instructions
        if skill_id:
            payload["skill_id"] = skill_id
            payload["qca_type"] = qca_type
        return self.res.add(ws, ResourceType.SKILL, name, payload, secret=False, project_id=project_id)

    def remove_resource(self, resource_id):
        return self.res.delete(resource_id)

    # —— 投影：把声明式配置落地到当前引擎（幂等，ADR-018 §4）——
    def apply_to(self, ws: str, applier: ConfigApplier, owner: str = "老板") -> dict:
        applier.set_persona(self.get_assistant(ws).system_prompt(owner))
        for tool, pol in self.cfg.tool_permissions(ws).items():
            applier.set_tool_permission(tool, pol)
        servers = {m["name"]: {k: v for k, v in m.items() if k != "name"} for m in self.res.mcp_for(ws)}
        if servers:
            applier.set_mcp(servers)
        env = self.res.env_for(ws)
        if env:
            applier.set_env(env)
        for f in self.res.files_for(ws):
            applier.put_file(f["name"], f.get("content", ""))
        return applier.snapshot()
