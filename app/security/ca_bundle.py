"""Trusted CA configuration for the packaged desktop runtime.

Finder-launched PyInstaller applications do not inherit a developer shell's
OpenSSL environment.  Configure Python's standard HTTPS stack before any
GitHub or QCA client is imported, while preserving an explicit operator
override and never disabling certificate verification.
"""
from __future__ import annotations

import os
import ssl
from pathlib import Path
from typing import Iterable, MutableMapping, Optional


def _bundled_candidates() -> list[Path]:
    candidates: list[Path] = []
    try:
        import certifi

        candidates.append(Path(certifi.where()))
    except (ImportError, OSError):
        pass

    # macOS provides this stable compatibility path even when a Finder launch
    # cannot see a Homebrew/Python-specific OpenSSL location.
    candidates.append(Path("/etc/ssl/cert.pem"))
    return candidates


def configure_ca_bundle(
    environ: Optional[MutableMapping[str, str]] = None,
    candidates: Optional[Iterable[Path | str]] = None,
) -> str:
    """Set ``SSL_CERT_FILE`` to a validated CA bundle and return its path.

    Explicit ``SSL_CERT_FILE`` values are left untouched.  Application-owned
    candidates are loaded once with a verified SSL context before selection;
    an absent or invalid bundle fails closed by leaving Python's defaults in
    place rather than installing an unverified context.
    """
    env = environ if environ is not None else os.environ
    explicit = str(env.get("SSL_CERT_FILE") or "").strip()
    if explicit:
        return explicit

    choices = list(candidates) if candidates is not None else _bundled_candidates()
    for candidate in choices:
        path = Path(candidate).expanduser()
        if not path.is_file():
            continue
        try:
            ssl.create_default_context(cafile=str(path))
        except (OSError, ssl.SSLError):
            continue
        env["SSL_CERT_FILE"] = str(path)
        return str(path)
    return ""
