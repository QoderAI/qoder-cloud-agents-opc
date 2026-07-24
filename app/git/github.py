"""GitHub API 薄封装：用用户自己的 PAT 建仓库（QCA 默认模式：项目=用户自有 GitHub 仓库）。

只用标准库（urllib）。失败抛 GithubError，调用方转成人话错误。
注入点 `_opener` 便于单测（mock，不打真网络）。
"""
from __future__ import annotations

import json
import urllib.request
from typing import Callable, Optional

API = "https://api.github.com"


class GithubError(Exception):
    pass


def humanize_github_error(msg: str) -> str:
    """把 GitHub API / urllib 错误翻成人话（建仓、whoami 等）。"""
    s = (msg or "").lower()
    if "403" in s and any(k in s for k in ("sso", "saml", "must authorize", "oauth")):
        return ("GitHub 需要 SSO 授权：到 github.com/settings/tokens 对该 PAT 点「Configure SSO」"
                "并授权组织；OAuth 一键连接通常会自动处理。")
    if "403" in s and any(k in s for k in ("resource not accessible", "not accessible")):
        return ("GitHub 权限不足：自动建仓需要 PAT 具备 Administration 权限；"
                "细粒度 PAT 须勾选目标账号/组织的 Administration 与 Contents。")
    if "403" in s:
        return "GitHub 拒绝了该操作（403）：请检查 PAT 权限或 OAuth 授权范围。"
    if "401" in s or "bad credentials" in s:
        return "GitHub 凭证无效或已过期，请到设置重新连接或更新 PAT。"
    if "422" in s and any(k in s for k in ("already exists", "name already exists")):
        return "该仓库名已被占用，请换一个英文名仓库名再试。"
    if "rate limit" in s:
        return "GitHub API 请求过于频繁，请稍后再试。"
    from app.git.sync import humanize_git_error
    return humanize_git_error(msg)


def _default_opener(req):
    return urllib.request.urlopen(req, timeout=30)


def _api(method: str, path: str, pat: str, body: Optional[dict] = None,
         opener: Callable = _default_opener) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + pat)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "Operra")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with opener(req) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:  # noqa
        detail = ""
        try:
            detail = json.loads(e.read()).get("message", "")
        except Exception:  # noqa: BLE001
            pass
        raise GithubError(f"GitHub API {e.code}: {detail or e.reason}")
    except Exception as e:  # noqa: BLE001
        raise GithubError(str(e))


def whoami(pat: str, opener: Callable = _default_opener) -> dict:
    """验证 PAT 是否有效，返回 {login, ...}。"""
    return _api("GET", "/user", pat, opener=opener)


def create_issue(pat: str, repo_full_name: str, title: str, body: str = "",
                 labels: Optional[list] = None, opener: Callable = _default_opener) -> dict:
    """在指定仓库建 issue（意见投递用）。用**用户自己的 PAT**——公共 relay 仓任何登录用户都能建 issue，
    无共享密钥可爆破；真正的隔离/搬运由 relay 仓里的 GitHub Action 负责（ADR-104 支柱③）。"""
    payload = {"title": (title or "feedback")[:250], "body": body or ""}
    if labels:
        payload["labels"] = labels
    r = _api("POST", f"/repos/{repo_full_name}/issues", pat, payload, opener=opener)
    return {"html_url": r.get("html_url", ""), "number": r.get("number")}


def create_repo(pat: str, name: str, description: str = "", private: bool = True,
                opener: Callable = _default_opener) -> dict:
    """在 PAT 所属账号下建一个仓库（默认私有）。返回 {clone_url, html_url, full_name, default_branch}。"""
    repo = _api("POST", "/user/repos", pat, {
        "name": name, "description": description or "", "private": bool(private),
        "auto_init": False,           # 留空仓库 → Operra 用项目 scaffold 作为首个 commit（adopt_remote 会 seed）
    }, opener=opener)
    return {
        "clone_url": repo.get("clone_url", ""),
        "html_url": repo.get("html_url", ""),
        "full_name": repo.get("full_name", ""),
        "default_branch": repo.get("default_branch", "main"),
    }
