"""OAuth token 自动续期（GitHub App 用户令牌 8h 过期 → 用 refresh_token 续，ADR-025）。"""
import os
import unittest

from app.config.store import ConfigStore
from app.config.service import ConfigService
import app.git.github_oauth as oauth


class TestTokenRefresh(unittest.TestCase):
    def setUp(self):
        self.c = ConfigService(ConfigStore(":memory:"), None)

    def test_store_oauth_and_no_refresh_when_fresh(self):
        self.c.set_github_oauth("ws", {"access_token": "gho_A", "refresh_token": "rt1", "expires_in": 28800})
        self.assertEqual(self.c.get_github_pat("ws"), "gho_A")
        self.assertEqual(self.c.get_valid_github_token("ws"), "gho_A")   # 没快过期 → 原样

    def test_manual_pat_clears_oauth_fields(self):
        self.c.set_github_oauth("ws", {"access_token": "a", "refresh_token": "r", "expires_in": 100})
        self.c.set_github_pat("ws", "ghp_manual")
        self.assertNotIn("refresh_token", self.c.cfg.get_git("ws"))
        self.assertEqual(self.c.get_valid_github_token("ws"), "ghp_manual")

    def test_no_expiry_oauth_app_never_refreshes(self):
        # OAuth App 默认不过期：无 expires_in → 不存 expires_at → 永远返回原 token
        self.c.set_github_oauth("ws", {"access_token": "gho_oauthapp"})
        self.assertEqual(self.c.get_valid_github_token("ws"), "gho_oauthapp")

    def test_auto_refresh_when_near_expiry(self):
        self.c.set_github_oauth("ws", {"access_token": "gho_OLD", "refresh_token": "rt_old", "expires_in": 1})
        os.environ["OPERRA_GITHUB_CLIENT_ID"] = "cid"
        os.environ["OPERRA_GITHUB_CLIENT_SECRET"] = "sec"
        orig = oauth.refresh_token
        oauth.refresh_token = lambda cid, cs, rt, opener=None: {
            "access_token": "gho_NEW", "refresh_token": "rt_new", "expires_in": 28800}
        try:
            tok = self.c.get_valid_github_token("ws")
        finally:
            oauth.refresh_token = orig
            os.environ.pop("OPERRA_GITHUB_CLIENT_ID", None)
            os.environ.pop("OPERRA_GITHUB_CLIENT_SECRET", None)
        self.assertEqual(tok, "gho_NEW")                                  # 续到新 token
        self.assertEqual(self.c.get_github_pat("ws"), "gho_NEW")          # 已落库
        self.assertEqual(self.c.cfg.get_git("ws")["refresh_token"], "rt_new")  # refresh 轮换

    def test_near_expiry_but_no_secret_returns_old(self):
        self.c.set_github_oauth("ws", {"access_token": "gho_OLD", "refresh_token": "rt", "expires_in": 1})
        os.environ.pop("OPERRA_GITHUB_CLIENT_SECRET", None)
        self.assertEqual(self.c.get_valid_github_token("ws"), "gho_OLD")  # 没 secret 不续

    def test_placeholder_pat_treated_as_unset(self):
        self.c.set_github_pat("ws", "github_pat_E2E1234567890")
        self.assertEqual(self.c.get_github_pat("ws"), "")
        self.assertTrue(self.c.purge_placeholder_github_pat("ws"))
        self.assertEqual(self.c.cfg.get_git("ws").get("pat", "x"), "")


if __name__ == "__main__":
    unittest.main()
