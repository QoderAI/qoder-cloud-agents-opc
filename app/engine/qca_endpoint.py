"""Qoder Cloud Agents regional API endpoints.

International and mainland-China PATs share the same shape, so a token cannot
be classified locally.  Operra verifies against both official gateways once,
persists the successful region, and routes every later request consistently.
"""
from __future__ import annotations

import os

GLOBAL = "global"
CN = "cn"
GLOBAL_BASE = "https://api.qoder.com/api/v1/cloud"
CN_BASE = "https://api.qoder.com.cn/api/v1/cloud"


def normalize_region(value: str) -> str:
    return CN if str(value or "").strip().lower() in {CN, "china", "cn-mainland"} else GLOBAL


def base_url(region: str = "") -> str:
    configured = (os.environ.get("QCA_BASE_URL") or "").strip().rstrip("/")
    if configured:
        return configured
    return CN_BASE if normalize_region(region) == CN else GLOBAL_BASE


def candidates(preferred: str = "") -> list[tuple[str, str]]:
    first = normalize_region(preferred)
    ordered = [first, CN if first == GLOBAL else GLOBAL]
    return [(region, CN_BASE if region == CN else GLOBAL_BASE) for region in ordered]


def apply_region(region: str) -> str:
    value = normalize_region(region)
    os.environ["QCA_REGION"] = value
    os.environ["QCA_BASE_URL"] = CN_BASE if value == CN else GLOBAL_BASE
    return value


def verify_pat(pat: str, preferred: str = "", requester=None) -> tuple[str, list[str]]:
    """Return the first official region accepting ``pat`` and its models.

    ``/agents`` is the documented connectivity check shared by both regions.
    The international API also exposes ``/models``; the CN public reference
    currently documents ``ultimate`` in create-Agent examples but does not list
    a Models resource, so a successful CN auth must not be rejected solely
    because that optional discovery endpoint is absent.
    """
    if requester is None:
        from app.engine import qca_provision
        requester = qca_provision._req  # noqa: SLF001
    errors = []
    for region, endpoint in candidates(preferred):
        try:
            requester("GET", "/agents?limit=1", pat, base=endpoint)
            models: list[str] = []
            try:
                raw = requester("GET", "/models", pat, base=endpoint)
                items = (raw.get("data") if isinstance(raw, dict) else raw) or []
                models = [m.get("id") for m in items
                          if isinstance(m, dict) and m.get("is_enabled") and m.get("id")]
            except Exception:  # optional regional capability discovery
                pass
            return region, models or ["ultimate"]
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{region}: {type(exc).__name__}")
    raise ValueError("国际站和中国站均未接受这个 Token（" + ", ".join(errors) + "）")
