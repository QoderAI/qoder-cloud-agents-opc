import pytest

from app.services.app_update import AppUpdateService, SOURCE_URL, UpdateError, source_update_info


def test_source_distribution_reports_official_repository():
    result = source_update_info()
    assert result["distribution"] == "source"
    assert result["source_url"] == SOURCE_URL
    assert "QoderAI/oder-cloud-agents-opc" in result["source_url"]
    assert result["update_available"] is False
    assert result["installable"] is False
    assert "git pull --ff-only" in result["message"]
    assert result["current"]


def test_source_distribution_never_downloads_or_replaces_in_app(tmp_path):
    service = AppUpdateService(str(tmp_path))
    with pytest.raises(UpdateError, match="官方仓库") as download:
        service.download()
    assert download.value.code == "not_installable"
    with pytest.raises(UpdateError, match="官方仓库") as install:
        service.install()
    assert install.value.code == "not_installable"
