import json
import sqlite3

from app.config.service import ConfigService
from app.config.store import ConfigStore
from app.domain.resource import ResourceType
from app.security.credential_vault import CredentialVault
from app.store.resource_store import ResourceStore


class FakeVault:
    enabled = True
    workspace_account = staticmethod(CredentialVault.workspace_account)
    project_account = staticmethod(CredentialVault.project_account)
    resource_account = staticmethod(CredentialVault.resource_account)

    def __init__(self):
        self.values = {}

    def get(self, account):
        return self.values.get(account, "")

    def set(self, account, value):
        if value:
            self.values[account] = value
        else:
            self.values.pop(account, None)

    def delete(self, account):
        self.values.pop(account, None)


def test_workspace_credentials_are_not_written_to_sqlite(tmp_path):
    db = tmp_path / "operra.db"
    vault = FakeVault()
    cfg = ConfigStore(str(db))
    service = ConfigService(cfg, None, credential_vault=vault)

    service.set_github_pat("ws", "github_pat_SECRET123456789")
    service.set_qca_pat("ws", "pt-SECRET123456789")
    service.set_project_github_pat("ws", "proj_1", "github_pat_PROJECT123456")

    raw = db.read_bytes()
    assert b"SECRET123456789" not in raw
    assert b"PROJECT123456" not in raw
    assert service.get_github_pat("ws") == "github_pat_SECRET123456789"
    assert service.get_qca_pat("ws") == "pt-SECRET123456789"
    assert service.resolve_github_token("ws", project_id="proj_1") == "github_pat_PROJECT123456"


def test_legacy_plaintext_credentials_migrate_on_read(tmp_path):
    db = tmp_path / "operra.db"
    cfg = ConfigStore(str(db))
    ConfigService(cfg, None).set_github_pat("ws", "github_pat_OLDSECRET123")
    vault = FakeVault()
    migrated = ConfigService(cfg, None, credential_vault=vault)

    assert migrated.get_github_pat("ws") == "github_pat_OLDSECRET123"
    stored = sqlite3.connect(str(db)).execute(
        "SELECT git_json FROM workspace_config WHERE workspace_id='ws'").fetchone()[0]
    assert "OLDSECRET123" not in stored


def test_secret_resource_payload_lives_in_vault(tmp_path):
    db = tmp_path / "operra.db"
    vault = FakeVault()
    resources = ResourceStore(str(db), credential_vault=vault)
    resource = resources.add("ws", ResourceType.ENV_VAR, "API_KEY",
                             {"value": "resource-secret-value"}, secret=True)

    stored = sqlite3.connect(str(db)).execute(
        "SELECT payload FROM resources WHERE id=?", (resource.id,)).fetchone()[0]
    assert json.loads(stored) == {"_credential_vault": True}
    assert "resource-secret-value" not in stored
    assert resources.get(resource.id).payload["value"] == "resource-secret-value"
