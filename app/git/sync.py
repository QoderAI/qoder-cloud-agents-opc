"""Git 同步：本地项目文件夹 ↔ 用户的 GitHub remote（QCA 默认模式，ADR-025）。

token 只在 push/pull 时拼进 URL 临时使用，**不写进 .git/config**（origin 存干净 URL）。
只用 git CLI + 标准库。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from urllib.parse import urlparse, urlunparse


class GitError(Exception):
    pass


class PullResult:
    """pull / sync 结构化结果（P0：冲突/PAT 可被人话呈现）。"""
    __slots__ = ("ok", "code", "message")

    def __init__(self, ok: bool, code: str = "ok", message: str = ""):
        self.ok = ok
        self.code = code      # ok | conflict | auth | network | non_ff | other
        self.message = message or ""


# 别名：push/sync 与 pull 共用同一结果形状
SyncResult = PullResult
PushResult = PullResult


def _scrub_git_text(text: str) -> str:
    """去掉 URL 里的 token，避免人话文案泄漏凭据。"""
    import re
    t = text or ""
    t = re.sub(r"x-access-token:[^@\s]+@", "x-access-token:***@", t, flags=re.I)
    t = re.sub(r"https://[^@\s]+@github\.com", "https://***@github.com", t, flags=re.I)
    return t


def humanize_git_error(text: str) -> str:
    """把 git stderr / GitError 翻成人话（给用户看，不含 token）。"""
    raw = _scrub_git_text(text or "").strip()
    # GitError("push: ...") / "pull: ..." —— 只取冒号后的实质内容
    for prefix in ("push:", "pull:", "fetch:", "clone:", "git "):
        if raw.lower().startswith(prefix):
            raw = raw[len(prefix):].strip()
            break
    s = raw.lower()
    if any(k in s for k in ("must authorize", "sso", "saml", "oauth app", "authorization")) and "403" in s:
        return ("GitHub 需要 SSO 授权：到 github.com/settings/tokens 找到该 PAT，"
                "点「Configure SSO」并授权对应组织后再同步。")
    if any(k in s for k in ("403", "permission denied", "access denied", "write access",
                            "not granted", "repository access denied", "read access")):
        return ("GitHub 权限不足：细粒度 PAT 须勾选该仓库的 Contents 读写；"
                "若仓库是 Operra 自动建的，请确认 PAT 授权范围包含它（或改用 OAuth 一键连接）。")
    if any(k in s for k in ("401", "authentication failed", "invalid username or password",
                            "bad credentials", "invalid credentials")):
        return "GitHub 凭证无效或已过期，请到设置重新连接或更新 PAT。"
    if any(k in s for k in ("conflict", "merge conflict", "refusing to merge", "unmerged files",
                            "fix conflicts", "automatic merge failed", "merge conflict in")):
        return "本地与远端有冲突，无法自动合并。请到项目页点「同步」，或手动解决冲突后再派任务。"
    if any(k in s for k in ("non-fast-forward", "rejected", "failed to push some refs",
                            "would be overwritten", "fetch first", "updates were rejected")):
        return "远端有比你更新的提交，自动合并后仍推不上去。请先到项目页点「同步」，或手动 pull 后再试。"
    if any(k in s for k in ("could not resolve host", "timed out", "connection reset",
                            "network is unreachable", "failed to connect")):
        return "网络连接 GitHub 失败，请检查网络后重试。"
    if "rate limit" in s or "api rate limit" in s:
        return "GitHub 请求过于频繁，请稍后再试。"
    if "repository not found" in s or ("404" in s and "not found" in s):
        return "找不到该仓库：检查 remote 地址是否正确，或 PAT/OAuth 是否有权访问该仓库。"
    if "remote origin already exists" in s:
        return "Git 远程配置异常，请到项目页重新绑定仓库。"
    return raw[:200] if raw else "Git 同步失败。"


def _classify_git_stderr(stderr: str) -> str:
    s = (stderr or "").lower()
    if any(k in s for k in ("conflict", "merge conflict", "refusing to merge", "unmerged files", "fix conflicts",
                            "automatic merge failed", "could not apply", "patch failed", "merge conflict in")):
        return "conflict"
    if any(k in s for k in ("non-fast-forward", "rejected", "failed to push some refs", "would be overwritten")):
        return "non_ff"
    if any(k in s for k in ("403", "permission denied", "access denied", "write access")):
        return "auth"
    if any(k in s for k in ("401", "authentication failed", "bad credentials")):
        return "auth"
    if any(k in s for k in ("could not resolve host", "timed out", "connection")):
        return "network"
    return "other"


def write_gitignore(cwd: str) -> None:
    """保证 `.operra/`（Operra 机器状态）不进用户仓库。已被跟踪的也停止跟踪。"""
    f = Path(cwd) / ".gitignore"
    txt = f.read_text() if f.exists() else ""
    if ".operra" not in txt:
        sep = "" if (not txt or txt.endswith("\n")) else "\n"
        f.write_text(txt + sep + ".operra/\n")
    _git(["rm", "-r", "--cached", "--ignore-unmatch", "-q", ".operra"], cwd, check=False)


def _auth_url(remote: str, token: str) -> str:
    """把 token 拼进 https remote；非 http(s) 或无 token 原样返回（本地/测试 bare repo）。"""
    if not token or not remote.startswith(("http://", "https://")):
        return remote
    p = urlparse(remote)
    host = p.hostname or ""
    if p.port:
        host += f":{p.port}"
    netloc = f"x-access-token:{token}@{host}"
    return urlunparse((p.scheme, netloc, p.path, "", "", ""))


def _git(args, cwd, check=True, timeout=180):
    r = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise GitError(" ".join(args[:2]) + ": " + (r.stderr.strip() or r.stdout.strip()))
    return r


def ensure_repo(cwd: str, remote: str) -> None:
    """保证有 git 仓库、origin 指向（干净的）remote，且 .operra 被忽略。"""
    if not os.path.isdir(os.path.join(cwd, ".git")):
        _git(["init", "-q"], cwd)
    remotes = _git(["remote"], cwd, check=False).stdout.split()
    if "origin" in remotes:
        _git(["remote", "set-url", "origin", remote], cwd)
    else:
        _git(["remote", "add", "origin", remote], cwd)
    write_gitignore(cwd)


def remote_has_commits(remote: str, token: str = "") -> bool:
    """探测远端是否已有提交；鉴权/网络/地址错误必须抛出，不能伪装成空仓库。"""
    url = _auth_url(remote, token)
    r = subprocess.run(["git", "ls-remote", "--heads", url], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        combined = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()
        raise GitError("ls-remote: " + (combined or "远程仓库不可访问"))
    return bool(r.stdout.strip())


def adopt_remote(cwd: str, remote: str, token: str = "", branch: str = "main") -> str:
    """绑定已有 remote：远端非空→把内容并入本地（local=remote，丢弃本地 scaffold）；远端空→把本地 scaffold 推上去。
    返回 'adopted' / 'seeded'。.operra 始终被忽略、不参与。"""
    ensure_repo(cwd, remote)
    if remote_has_commits(remote, token):
        url = _auth_url(remote, token)
        if _git(["fetch", "-q", url, branch], cwd, check=False).returncode != 0:
            _git(["fetch", "-q", url], cwd)
        _git(["reset", "--hard", "FETCH_HEAD"], cwd)
        _git(["branch", "-M", branch], cwd)
        write_gitignore(cwd)
        return "adopted"
    commit_all(cwd, "operra: 初始化项目")
    push(cwd, remote, token, branch=branch)
    return "seeded"


def commit_all(cwd: str, message: str) -> bool:
    """暂存并提交所有改动。无改动返回 False。"""
    _git(["add", "-A"], cwd)
    r = _git(["-c", "user.email=agent@operra.local", "-c", "user.name=Operra",
              "commit", "-m", message], cwd, check=False)
    return "nothing to commit" not in (r.stdout + r.stderr)


def push(cwd: str, remote: str, token: str = "", branch: str = "main", force: bool = False) -> None:
    pr = push_detailed(cwd, remote, token, branch=branch, force=force)
    if not pr.ok:
        raise GitError(pr.message or "push failed")


def push_detailed(cwd: str, remote: str, token: str = "", branch: str = "main",
                   force: bool = False) -> PushResult:
    """结构化 push：区分 non-fast-forward / 凭证 / 网络。"""
    url = _auth_url(remote, token)
    _git(["branch", "-M", branch], cwd, check=False)
    args = ["push", url, f"HEAD:{branch}"]
    if force:
        args.insert(1, "-f")
    r = _git(args, cwd, check=False)
    if r.returncode == 0:
        return PushResult(True, "ok", "")
    combined = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()
    code = _classify_git_stderr(combined)
    return PushResult(False, code, humanize_git_error(combined))


def sync_push_detailed(cwd: str, remote: str, token: str = "", message: str = "operra: sync",
                       branch: str = "main") -> SyncResult:
    """派活/手动同步统一流程：commit → pull（远端非空时）→ push；push 被拒则再 pull 一次后重试 push。"""
    ensure_repo(cwd, remote)
    commit_all(cwd, message)
    try:
        has_commits = remote_has_commits(remote, token)
    except GitError as exc:
        raw = str(exc)
        return SyncResult(False, _classify_git_stderr(raw), humanize_git_error(raw))
    if has_commits:
        pr = pull_detailed(cwd, remote, token, branch)
        if not pr.ok:
            return pr
    pp = push_detailed(cwd, remote, token, branch)
    if pp.ok:
        return SyncResult(True, "ok", "")
    if pp.code != "non_ff":
        return SyncResult(False, pp.code, pp.message)
    pr2 = pull_detailed(cwd, remote, token, branch)
    if not pr2.ok:
        return pr2
    pp2 = push_detailed(cwd, remote, token, branch)
    if pp2.ok:
        return SyncResult(True, "ok", "")
    return SyncResult(False, pp2.code, pp2.message)


def pull(cwd: str, remote: str, token: str = "", branch: str = "main") -> bool:
    """从 remote 拉取（merge）。返回是否成功（失败不抛，让上层决定）。"""
    return pull_detailed(cwd, remote, token, branch).ok


def pull_detailed(cwd: str, remote: str, token: str = "", branch: str = "main") -> PullResult:
    """结构化 pull：区分冲突 / 凭证 / 网络。"""
    url = _auth_url(remote, token)
    # A merge commit must not depend on the host's global git identity. Fresh
    # machines and CI runners commonly have none configured.
    r = _git(["-c", "user.email=agent@operra.local", "-c", "user.name=Operra",
              "pull", "--no-rebase", "--no-edit", url, branch], cwd, check=False)
    if r.returncode == 0:
        return PullResult(True, "ok", "")
    combined = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()
    code = _classify_git_stderr(combined)
    return PullResult(False, code, humanize_git_error(combined))


def clone(remote: str, dest: str, token: str = "", branch: str = "main") -> None:
    """Clone the product branch explicitly instead of trusting remote HEAD.

    Empty/local bare repositories often keep HEAD on ``master`` even after Operra
    pushes ``main``. GitHub normally repairs this metadata, but portable tests,
    self-hosted Git servers and partially initialized remotes may not.
    """
    url = _auth_url(remote, token)
    r = subprocess.run(["git", "clone", "-q", "--branch", branch, url, dest],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise GitError("clone: " + (r.stderr.strip() or r.stdout.strip()))
