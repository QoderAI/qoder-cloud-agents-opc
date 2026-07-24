"""桌面打包入口的公开运行时配置。"""
from __future__ import annotations

import os
import ssl
from pathlib import Path
from unittest.mock import patch

from app.config.public import GITHUB_OAUTH_CLIENT_ID
from app.desktop import configure_runtime_environment
from app.security.ca_bundle import configure_ca_bundle


def test_packaged_runtime_enables_public_github_oauth_client():
    with patch.dict(os.environ, {}, clear=True):
        home = configure_runtime_environment()
        assert home.endswith("Operra")
        assert "OPERRA_GITHUB_CLIENT_ID" not in os.environ


def test_packaged_runtime_preserves_operator_overrides():
    with patch.dict(os.environ, {
        "OPERRA_HOME": "/tmp/custom-operra",
        "OPERRA_GITHUB_CLIENT_ID": "custom-client",
    }, clear=True):
        assert configure_runtime_environment() == "/tmp/custom-operra"
        assert os.environ["OPERRA_GITHUB_CLIENT_ID"] == "custom-client"


def test_packaged_runtime_selects_a_valid_application_ca_bundle(tmp_path):
    ca_bundle = tmp_path / "ca.pem"
    ca_bundle.write_bytes(Path(__import__("certifi").where()).read_bytes())
    env = {}

    selected = configure_ca_bundle(env, candidates=[tmp_path / "missing.pem", ca_bundle])

    assert selected == str(ca_bundle)
    assert env["SSL_CERT_FILE"] == str(ca_bundle)
    assert ssl.create_default_context(cafile=selected).verify_mode == ssl.CERT_REQUIRED


def test_packaged_runtime_preserves_explicit_ca_override(tmp_path):
    explicit = str(tmp_path / "managed-ca.pem")
    env = {"SSL_CERT_FILE": explicit}

    assert configure_ca_bundle(env, candidates=[]) == explicit
    assert env["SSL_CERT_FILE"] == explicit


def test_packaged_runtime_never_installs_invalid_ca_bundle(tmp_path):
    invalid = tmp_path / "invalid.pem"
    invalid.write_text("not a certificate")
    env = {}

    assert configure_ca_bundle(env, candidates=[invalid]) == ""
    assert "SSL_CERT_FILE" not in env
