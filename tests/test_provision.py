"""幂等置备测试（ADR-012 §8.2）：按名复用，否则创建。"""
import unittest

from app.engine.provision import ensure_by_name, provision_qca


class TestEnsureByName(unittest.TestCase):
    def test_reuse_when_exists(self):
        existing = [{"id": "a1", "name": "foo"}, {"id": "a2", "name": "bar"}]
        called = []
        rid, created = ensure_by_name(existing, lambda: called.append(1) or {"id": "new"}, "bar")
        self.assertEqual(rid, "a2")
        self.assertFalse(created)
        self.assertEqual(called, [])          # 没有触发 create

    def test_create_when_absent(self):
        rid, created = ensure_by_name([], lambda: {"id": "new1"}, "baz")
        self.assertEqual(rid, "new1")
        self.assertTrue(created)


class FakeQca:
    def __init__(self, agents, envs):
        self._agents = agents
        self._envs = envs
        self.created = []

    def list_agents(self): return self._agents
    def list_environments(self): return self._envs
    def create_agent(self, name, system="", tools=None):
        self.created.append(("agent", name)); return {"id": "agent_new"}
    def create_environment(self, name):
        self.created.append(("env", name)); return {"id": "env_new"}


class TestProvisionQca(unittest.TestCase):
    def test_all_reused(self):
        fa = FakeQca([{"id": "A", "name": "qcause-test-agent"}],
                     [{"id": "E", "name": "qcause-test-env"}])
        aid, eid = provision_qca(fa, "qcause-test-agent", "qcause-test-env")
        self.assertEqual((aid, eid), ("A", "E"))
        self.assertEqual(fa.created, [])      # 全复用，零创建

    def test_creates_missing(self):
        fa = FakeQca([], [])
        aid, eid = provision_qca(fa, "x", "y")
        self.assertEqual((aid, eid), ("agent_new", "env_new"))
        self.assertEqual(fa.created, [("agent", "x"), ("env", "y")])


if __name__ == "__main__":
    unittest.main()
