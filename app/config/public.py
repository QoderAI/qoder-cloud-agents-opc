"""Operra 可公开分发的运行时配置。

这里仅放可随客户端发布的公开标识；密钥、Token 和 client secret 绝不能放在这里。
"""

# OAuth Client IDs are public identifiers, but an official deployment must use
# its own registered GitHub OAuth App. Source users can set
# OPERRA_GITHUB_CLIENT_ID or use a fine-grained PAT in Settings.
GITHUB_OAUTH_CLIENT_ID = ""
