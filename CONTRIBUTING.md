# Contributing to Operra / 参与 Operra

Thank you for helping build a practical QCA-powered workspace for one-person companies.

感谢你一起构建面向一人公司的 QCA 工作台。

## Before opening a change / 提交前

1. Search existing issues and keep each pull request focused.
2. Describe the OPC user outcome before the implementation details.
3. Never include credentials, customer data, local databases, recordings, or internal process documents.
4. Add or update tests for behavioral changes.
5. Run:

   ```bash
   python -m pytest -q
   node --check app/api/static/app.js
   ```

   UI changes should also pass `python scripts/e2e_ui.py`.

1. 先搜索已有 issue，每个 PR 聚焦一个主题。
2. 先描述对 OPC 用户产生的结果，再描述实现细节。
3. 禁止提交凭证、客户数据、本地数据库、录屏或内部过程文档。
4. 行为变化必须补充或更新测试。
5. 提交前运行上述测试；UI 变化还应运行浏览器 E2E。

## Design principles / 设计原则

- Task is the primary mental model; agent mechanics are progressively disclosed.
- Simplification must not turn execution into an opaque black box.
- Irreversible or external actions require human approval.
- Artifacts and usable outcomes matter more than logs.

- Task 是第一心智，Agent 内部机制按需逐层展示。
- 简化不能让执行过程变成不可解释的黑盒。
- 不可逆或对外动作必须经过人工审批。
- 可用产物与结果比日志更重要。

By contributing, you agree that your contribution is licensed under Apache-2.0.

提交贡献即表示你同意以 Apache-2.0 许可发布该贡献。
