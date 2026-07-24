"""GitHub OAuth 设备流（Device Flow）——「一键连接 GitHub」，免手贴 PAT、免公网回调（ADR-025 体验升级）。

需要一个已注册的 GitHub OAuth App / GitHub App 的 client_id（一次性，部署方配置 OPERRA_GITHUB_CLIENT_ID）。
流程：start → 用户去 verification_uri 输入 user_code → 轮询 poll 直到拿到 access_token。
只用标准库；opener 可注入便于单测。
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Callable, Optional

DEVICE_CODE_URL = "https://github.com/login/device/code"
TOKEN_URL = "https://github.com/login/oauth/access_token"


def _default_opener(req):
    return urllib.request.urlopen(req, timeout=30)


def _post_form(url: str, params: dict, opener: Optional[Callable] = None) -> dict:
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Accept", "application/json")
    # OAuth 响应很小。显式禁用内容编码，避免代理/VPN 错标 gzip 后把
    # 非压缩响应交给客户端解压，最终只暴露难懂的 zlib header 错误。
    req.add_header("Accept-Encoding", "identity")
    req.add_header("User-Agent", "Operra")
    with (opener or _default_opener)(req) as resp:
        return json.loads(resp.read())


def start_device_flow(client_id: str, scope: str = "repo", opener: Optional[Callable] = None) -> dict:
    """返回 {device_code, user_code, verification_uri, expires_in, interval}。"""
    return _post_form(DEVICE_CODE_URL, {"client_id": client_id, "scope": scope}, opener)


def poll_token(client_id: str, device_code: str, opener: Optional[Callable] = None) -> dict:
    """返回 {access_token, [refresh_token, expires_in, ...]} 或 {error: authorization_pending|...}。
    GitHub App 若开启「Expire user authorization tokens」会带 refresh_token + expires_in。"""
    return _post_form(TOKEN_URL, {
        "client_id": client_id, "device_code": device_code,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
    }, opener)


def refresh_token(client_id: str, client_secret: str, refresh: str, opener: Optional[Callable] = None) -> dict:
    """用 refresh_token 换新 access_token（GitHub App 用户令牌过期续期）。**需要 client_secret**。
    返回 {access_token, expires_in, refresh_token, refresh_token_expires_in} 或 {error}。"""
    return _post_form(TOKEN_URL, {
        "client_id": client_id, "client_secret": client_secret,
        "grant_type": "refresh_token", "refresh_token": refresh,
    }, opener)
