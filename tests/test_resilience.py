"""ADR-012 弹性原语单测：错误分类 / hollow_success / 脱敏。"""
import unittest

from app.engine import resilience as R


class TestClassify(unittest.TestCase):
    def test_sandbox_500_is_transient(self):
        txt = "Sandbox manager HTTP POST http://cloud-sandbox-manager.qoder.svc:8091/v1/admin/sandboxes failed with status 500"
        self.assertEqual(R.classify_error(txt), R.TRANSIENT_INFRA)

    def test_sandbox_401_is_transient_not_auth(self):
        # 内部 sandbox 的 401 是基建抖动，不是用户凭证失效
        txt = "Sandbox unavailable: ... status 401: Unauthorized"
        self.assertEqual(R.classify_error(txt), R.TRANSIENT_INFRA)

    def test_real_auth_401(self):
        self.assertEqual(R.classify_error("401 Unauthorized: invalid token"), R.AUTH)

    def test_disabled_org_and_403_are_auth(self):
        self.assertEqual(R.classify_error("400 This organization has been disabled"), R.AUTH)
        self.assertEqual(R.classify_error("403 Forbidden"), R.AUTH)

    def test_rate_limited(self):
        self.assertEqual(R.classify_error("429 Too Many Requests"), R.RATE_LIMITED)

    def test_network(self):
        self.assertEqual(R.classify_error("connection reset by peer"), R.NETWORK)

    def test_retryable_set(self):
        self.assertTrue(R.is_retryable(R.TRANSIENT_INFRA))
        self.assertTrue(R.is_retryable(R.NETWORK))
        self.assertFalse(R.is_retryable(R.AUTH))
        self.assertFalse(R.is_retryable(R.BAD_REQUEST))


class TestHollow(unittest.TestCase):
    def test_hollow_when_sandbox_seen_and_no_artifact(self):
        self.assertTrue(R.is_hollow_success("抱歉，我无法完成", produced_artifact=False, sandbox_error_seen=True))

    def test_not_hollow_when_artifact_present(self):
        self.assertFalse(R.is_hollow_success("done", produced_artifact=True, sandbox_error_seen=True))

    def test_hollow_detected_from_text(self):
        self.assertTrue(R.is_hollow_success(
            "Sandbox environment initialization failed, so the sandbox tools (Read, Write, Edit, Bash...) are unavailable",
            produced_artifact=False, sandbox_error_seen=False))


class TestSanitize(unittest.TestCase):
    def test_strips_internal_address(self):
        out = R.sanitize("failed POST http://cloud-sandbox-manager.qoder.svc:8091/v1/admin/sandboxes 500")
        self.assertNotIn("qoder.svc", out)
        self.assertNotIn("cloud-sandbox-manager", out)

    def test_strips_request_id(self):
        self.assertNotIn("req-d8t7cqmsjeffde2ctitg", R.sanitize("error requestId req-d8t7cqmsjeffde2ctitg"))

    def test_strips_tool_xml_leak(self):
        raw = "结论如下\n\n## 附\n1. foo\n</parameter>\n<parameter=old_string>\nClaude Tag\n</parameter>\n</function>"
        out = R.sanitize(raw)
        self.assertNotIn("<parameter", out)
        self.assertNotIn("</function>", out)
        self.assertIn("结论如下", out)

    def test_corrupt_output_detects_leak_and_mid_sentence(self):
        leak = "报告\n<parameter=name>x</parameter>"
        mid = "` 标签），从而将特定上下文快速注入当前对话。" + "x" * 100
        self.assertTrue(R.is_corrupt_output(leak))
        self.assertTrue(R.is_corrupt_output(mid))
        self.assertFalse(R.is_corrupt_output("## 结论\nManaged Agents 是…"))

    def test_process_narration(self):
        self.assertTrue(R.is_process_narration("（思考中…）"))
        self.assertTrue(R.is_process_narration("请求使用工具 Bash"))
        self.assertTrue(R.is_process_narration("开工。先联网搜集 Claude Managed Agents 的最新信息。"))
        self.assertTrue(R.is_process_narration("我先读取 README 了解项目结构。"))
        self.assertFalse(R.is_process_narration("搞定。报告已重写，核心更新：\n\n**新增内容**"))
        self.assertFalse(R.looks_like_deliverable("请求使用工具 Bash"))

    def test_mixed_deliverable_projects_process_paragraphs(self):
        raw = """先看一下现有的 HTML 文件。

Now I need to update the hardcoded rgba values.

## 结论

页面配色已经更新，内容和布局保持不变。

## 交付物

- `reports/landing.html`

## 验证

- 已在浏览器打开并检查标题。"""
        out = R.project_deliverable(raw)
        self.assertTrue(out.cleaned)
        self.assertNotIn("先看一下", out.text)
        self.assertNotIn("Now I need", out.text)
        self.assertIn("## 结论", out.text)
        self.assertIn("reports/landing.html", out.text)
        self.assertEqual(len(out.process_segments), 2)

    def test_projection_preserves_code_lists_and_next_step(self):
        raw = """## 交付物

```js
const note = 'Now I need to keep this literal';
```

下一步建议：请确认品牌色。"""
        out = R.project_deliverable(raw)
        self.assertFalse(out.cleaned)
        self.assertIn("Now I need", out.text)
        self.assertIn("下一步建议", out.text)

    def test_plain_process_message_has_no_deliverable_projection(self):
        out = R.project_deliverable("继续检查剩余的 CSS 变量。")
        self.assertEqual(out.text, "")
        self.assertEqual(out.process_segments, ("继续检查剩余的 CSS 变量。",))

    def test_real_history_file_work_narration_is_removed(self):
        raw = """报告已读完，直接生成 HTML 介绍页。

文件写入成功。现在更新仓库状态。

.

报告内容已读取，直接生成 HTML 介绍页。

老板，这个 HTML 已经存在了 → `reports/claude-managed-agents-intro.html`

上一轮已经生成过，内容覆盖完整。要重新生成/改风格，还是直接看现有的就行？"""
        out = R.project_deliverable(raw)
        self.assertEqual(len(out.process_segments), 4)
        self.assertNotIn("报告已读完", out.text)
        self.assertNotIn("文件写入成功", out.text)
        self.assertNotIn("\n.\n", out.text)
        self.assertIn("老板，这个 HTML 已经存在了", out.text)
        self.assertIn("要重新生成/改风格", out.text)

    def test_recovery_event_hides_raw_error_and_guides_settings(self):
        raw = "QCA API 401 /sessions: invalid token req-secret"
        ev = R.recovery_event(raw, lang="zh")
        self.assertEqual(ev["type"], "error")
        self.assertEqual(ev["recovery"]["category"], R.AUTH)
        self.assertEqual(ev["recovery"]["action"], "settings")
        self.assertNotIn("401", ev["text"])
        self.assertNotIn("req-secret", ev["text"])

    def test_recovery_after_mutation_never_offers_blind_retry(self):
        ev = R.recovery_event("connection reset", may_have_changed=True)
        rec = ev["recovery"]
        self.assertTrue(rec["may_have_changed"])
        self.assertFalse(rec["retryable"])
        self.assertEqual(rec["action"], "")
        self.assertIn("先刷新项目确认", rec["next_step"])

    def test_recovery_localizes_english(self):
        ev = R.recovery_event("429 Too Many Requests", lang="en")
        self.assertIn("temporarily unavailable", ev["recovery"]["title"])
        self.assertEqual(ev["recovery"]["action_label"], "Try Again")


class TestBackoff(unittest.TestCase):
    def test_monotonic_capped(self):
        d0 = R.backoff_delay(0, jitter=0)
        d3 = R.backoff_delay(3, jitter=0)
        d10 = R.backoff_delay(10, jitter=0)
        self.assertLess(d0, d3)
        self.assertLessEqual(d10, 30.0)


if __name__ == "__main__":
    unittest.main()
