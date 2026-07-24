"""Release/CI supply-chain invariants that must fail closed."""
from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_github_actions_are_pinned_and_checkout_does_not_persist_credentials():
    workflows = list((ROOT / ".github/workflows").glob("*.yml"))
    assert workflows
    for path in workflows:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"uses:\s+actions/[\w-]+@v\d+\b", text), path
        for action, revision in re.findall(r"uses:\s+(actions/[\w-]+)@([^\s#]+)", text):
            assert re.fullmatch(r"[0-9a-f]{40}", revision), (path, action, revision)
        if "actions/checkout@" in text:
            assert "persist-credentials: false" in text, path


def test_ci_uses_read_only_permissions_and_checks_every_frontend_script():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in ci
    for script in ("app.js", "artifact-history.js", "onboarding.js"):
        assert f"node --check app/api/static/{script}" in ci


def test_onboarding_module_loads_before_main_application():
    html = (ROOT / "app/api/static/index.html").read_text(encoding="utf-8")
    assert html.index("onboarding.js") < html.index("app.js")
