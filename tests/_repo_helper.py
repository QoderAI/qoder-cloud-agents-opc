"""测试辅助（ADR-116）：项目必绑仓库后，API 建项目用本地 bare 仓库顶 GitHub（离线可跑）。"""
import subprocess
import tempfile


def bare_repo() -> str:
    d = tempfile.mkdtemp(suffix=".git")
    subprocess.run(["git", "init", "--bare", "-q", d], check=True)
    return d


def bind_project_git(store, project_id, pat="tok_test", bare=None):
    """绑 bare remote + ensure_repo + 初始 push（派发前 sync_push 需要本地有效 git）。
    pat=None 时不写项目级 PAT（走 workspace 默认）。"""
    from app.git import sync as gs
    bare = bare or bare_repo()
    pdir = store.project_dir(project_id)
    if not pdir:
        raise ValueError(f"unknown project {project_id}")
    gs.ensure_repo(pdir, bare)
    push_pat = pat if pat is not None else ""
    try:
        gs.commit_all(pdir, "test: scaffold")
        gs.push(pdir, bare, push_pat, force=True)
    except Exception:
        pass
    if pat is not None:
        store.set_project_git(project_id, remote=bare, pat=pat)
    else:
        store.set_project_git(project_id, remote=bare)
    return bare


def create_project_via_api(client, name="P", goal="", workspace_id="ws_default", **extra):
    body = {"name": name, "goal": goal, "workspace_id": workspace_id, "remote": bare_repo(), **extra}
    return client.post("/api/projects", json=body).json()
