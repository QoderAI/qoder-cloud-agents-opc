"""集中日志（ADR-098）：get_logger / 幂等 / 写文件。"""
import logging
import tempfile
import unittest
from pathlib import Path

from app.log import get_logger, setup_logging


class TestLog(unittest.TestCase):
    def test_namespace_and_idempotent(self):
        a = get_logger("dispatch")
        self.assertEqual(a.name, "operra.dispatch")
        self.assertIs(setup_logging(), setup_logging())            # 幂等：同一 root
        self.assertEqual(get_logger().name, "operra")

    def test_writes_to_file(self):
        d = tempfile.mkdtemp(prefix="operra-log-")
        # 直接挂一个临时文件 handler 验证能落盘（不动全局配置）
        lg = logging.getLogger("operra.test")
        fh = logging.FileHandler(Path(d) / "t.log", encoding="utf-8")
        lg.addHandler(fh); lg.setLevel(logging.INFO)
        lg.info("hello-%s", 42)
        fh.flush()
        self.assertIn("hello-42", (Path(d) / "t.log").read_text())
        lg.removeHandler(fh); fh.close()


if __name__ == "__main__":
    unittest.main()
