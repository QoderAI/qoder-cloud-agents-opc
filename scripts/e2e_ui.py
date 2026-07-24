"""浏览器 E2E（自带 fixture + 当前 Python 自起 server）：下钻 UI（项目墙→项目→任务）+ Oopz 浮窗。
跑法：.venv/bin/python scripts/e2e_ui.py
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# 必须在导入 app 模块前设置；app.log 首次 import 就会完成全局 handler 配置。
os.environ["OPERRA_LOG_FILE"] = "0"
from playwright.sync_api import sync_playwright
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService
from app.services.learning_proposals import LearningProposalService
from app.version import version as app_version

errors = []
def check(cond, msg):
    print(("✅" if cond else "❌") + " " + msg)
    if not cond:
        errors.append(msg)


def seed(home):
    """自带 fixture：咖啡店项目 + 一个带产物/活动的待验收任务。"""
    store = FsStore(home); ps = ProjectService(store); ts = TaskService(store)
    p = ps.create_project("ws_default", "咖啡店", "把单店做成线上能下单的小品牌")
    pdir = Path(store.project_dir(p.id)); pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "README.md").write_text("# 咖啡店\n手冲咖啡落地页项目", encoding="utf-8")   # 供文件查看测试 + Markdown 渲染
    (pdir / "index.html").write_text("<!doctype html><h1>手冲咖啡</h1>", encoding="utf-8")   # 产物可点开看全文（代码视图）
    (pdir / "diagram.svg").write_text(                                                     # 图片：走原始字节端点渲染
        '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="20" height="20" fill="#000"/></svg>', encoding="utf-8")
    (pdir / "report.pdf").write_bytes(b"%PDF-1.4\n%fake\n")                                  # 不支持预览的格式
    (pdir / "inputs").mkdir(exist_ok=True)                                                  # 嵌套文件夹：测折叠/展开
    (pdir / "inputs" / "notes.txt").write_text("参考资料", encoding="utf-8")
    t = ts.create_task("ws_default", "做一版手冲咖啡的单页落地页", project_id=p.id)
    ts.submit(t.id); ts.mark_running(t.id, "e", "r")
    ts.activity(t.id, "已读取 SPEC，规划落地页结构", process=True)
    ts.activity(t.id, "使用工具 Write", process=True)
    # 历史兼容 golden：旧 QCA 聚合消息会把中英文过程独白混进正式交付；读取投影必须清掉。
    ts.activity(t.id, "先看一下现有的 HTML 文件。\n\nNow I need to update the hardcoded rgba values.\n\n"
                "## 交付结果\n手冲咖啡落地页已完成，可在右侧预览 `index.html`。\n\n"
                "## 可复用经验\n- [MEMORY] 页面文案先给结论，再补证据", deliverable=True)
    ts.add_artifact(t.id, "file", "index.html", name="index.html", preview="<!doctype html><h1>手冲咖啡</h1>…")
    ts.to_review(t.id)
    learning = LearningProposalService(pdir)
    proposal = learning.create(target="memory", title="页面表达", content="- 页面文案先给结论，再补证据", task_id=t.id)
    learning.apply(proposal["id"])
    # 一个失败任务，验证失败原因横幅
    f = ts.create_task("ws_default", "对接支付", project_id=p.id)
    ts.submit(f.id); ts.mark_running(f.id, "e", "r")
    ts.fail(f.id, "缺少支付商户号，无法继续")
    # 一个已完成（终态）任务，验证给终态任务追加指令时显示可读原因
    d = ts.create_task("ws_default", "导出上季报表", project_id=p.id)
    ts.submit(d.id); ts.mark_running(d.id, "e", "r"); ts.to_review(d.id); ts.accept(d.id)
    # 一个「被打断」任务，验证 interrupted 警示横幅（服务端按 ACTIVITY 含「被中断」判定）
    i = ts.create_task("ws_default", "整理菜单文案", project_id=p.id)
    ts.submit(i.id); ts.mark_running(i.id, "e", "r")
    ts.activity(i.id, "上次执行在服务重启时被中断，已自动收口")
    ts.to_review(i.id)
    # 一个干净任务，专测文件栏同步状态芯片 + 冷却（其它断言别提前访问它，避免进入冷却）
    s2 = ts.create_task("ws_default", "同步状态检查", project_id=p.id)
    ts.submit(s2.id); ts.mark_running(s2.id, "e", "r"); ts.to_review(s2.id)
    e = ps.create_project("ws_default", "周报自动化", "每周自动汇总并发出周报")
    # 专供删除测试的一次性项目 + 任务（删了不影响其它断言）
    dp = ps.create_project("ws_default", "可删除测试项目", "用完即删")
    dt = ts.create_task("ws_default", "可删除测试任务的足够具体描述", project_id=dp.id)
    ts.submit(dt.id); ts.mark_running(dt.id, "e", "r"); ts.to_review(dt.id)
    return f.id, e.id, d.id, dp.id, dt.id, i.id, s2.id


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); return port


HOME = tempfile.mkdtemp(prefix="operra-e2eui-")
E2E_DB = tempfile.mktemp(prefix="operra-e2eui-", suffix=".db")
FAIL_TID, EMPTY_PID, DONE_TID, DEL_PID, DEL_TID, INT_TID, SYNC_TID = seed(HOME)
PORT = free_port()
BASE = f"http://127.0.0.1:{PORT}"
env = {**os.environ, "OPERRA_HOME": HOME, "OPERRA_DB": E2E_DB, "OPERRA_LUI_AGENT": "0",
       "OPERRA_SCHEDULE_PROVIDER": "local_legacy",
        "OPERRA_CREDENTIAL_VERIFY": "0",
        "OPERRA_DISABLE_KEYCHAIN": "1",
       "OPERRA_FEEDBACK_DIR": str(Path(HOME) / ".operra" / "feedback"), "OPERRA_FEEDBACK_RETRY": "0",
       "OPERRA_FEEDBACK_WEBHOOK": "", "GITHUB_TOKEN": "", "GH_TOKEN": "", "OPERRA_LOG_FILE": "0"}
srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.api.server:app", "--port", str(PORT),
                        "--log-level", "warning"], cwd=str(ROOT), env=env)
try:
    import urllib.request
    for _ in range(60):
        try:
            if urllib.request.urlopen(BASE + "/", timeout=1).status == 200:
                break
        except Exception:
            time.sleep(0.3)
    # 初始化门禁：默认工作区先配好两个 Token（否则首页「＋」/Oopz 被门禁隐藏，影响全套断言）；
    # 门禁本身的表现由后面 stub /api/info 的分节单独覆盖。
    import json as _json
    for _path, _body in (("/api/settings/github", {"pat": "github_pat_E2E1234567890"}),
                         ("/api/settings/qca", {"pat": "pt-E2E1234567890"})):
        _req = urllib.request.Request(BASE + _path, data=_json.dumps(_body).encode(),
                                      headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(_req, timeout=5).read()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)   # 文件复制测试
        console_errors = []
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(str(e)))

        # 1) 首页 = 最近成果 + 项目卡（Outcome-first）
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_selector(".project-tile", timeout=8000)
        names = [c.inner_text() for c in page.query_selector_all(".project-tile-top")]
        check(any("咖啡" in n for n in names), f"首页显示项目卡: {names}")
        check(page.query_selector(".project-grid") is not None and page.query_selector(".home-focus") is not None,
              "首页突出最近成果并展示项目卡")
        check(page.query_selector("#xoFab") is not None, "Oopz 浮窗按钮常驻")
        # 顶栏改版：slogan 在 logo 下方、新建项目 进标题栏、无 hero「项目」大标题
        # slogan 永远用英语、不参与中英切换（用户拍板）
        check(page.query_selector(".brand .slogan") is not None
              and "whole team" in page.inner_text(".brand .slogan"), "slogan 在左上角 logo 下方（固化英文）")
        # 顶栏极简：反馈 + 产品说明 ? + ⚙ 设置；新建项目仍在首页列表下，⌘K 提示在浮窗
        tb = page.query_selector_all(".topbar .tb-btn:visible")
        check(len(tb) == 3 and page.query_selector(".topbar .feedback-btn") is not None
              and page.query_selector(".topbar .help-btn") is not None
              and page.query_selector(".topbar .settings-btn") is not None,
              "无更新时顶栏克制显示反馈、产品说明与设置")
        check(page.query_selector(".proj-add") is not None, "首页项目列表下有低调「＋」新建入口")
        check(page.query_selector("#xoPanel .xo-kbd") is not None, "⌘K 快捷键提示在浮窗头部")
        check(page.query_selector(".page-head") is None, "已删掉「项目」hero 大标题")
        # 产品说明中心：? 入口 → 仓库文档渲染 → 自动目录可跳转 → 回首页
        page.click(".topbar .help-btn")
        page.wait_for_selector("#aboutDoc", timeout=5000)
        about_text = page.inner_text("#aboutDoc")
        check("欢迎来到 Operra" in about_text and "为什么需要它" in about_text,
              "首页 ? 打开纯用户视角产品说明")
        check(len(page.query_selector_all("#aboutToc button")) >= 8,
              "产品说明按二级标题生成可点击目录")
        check("日常应该怎么用" in about_text and "你始终拥有控制权" in about_text,
              "产品说明讲清日常用法与用户控制权")
        check("AGENTS.md" not in about_text and "QCA" not in about_text and "Trace" not in about_text,
              "前端说明不暴露不必要的技术实现细节")
        page.click(".brand"); page.wait_for_selector(".project-tile", timeout=5000)
        # 互动区是白色聊天气泡 + 颜文字头像（可点击换）；无黑底、无绿点/「Oopz」署名
        check(page.query_selector(".enc .enc-bubble") is not None, "互动区是聊天气泡")
        check(page.query_selector("button.enc-ava") is not None, "互动区头像可点击")
        check(page.query_selector(".enc-live") is None and page.query_selector(".enc-by") is None,
              "互动区已去掉绿点 + Oopz 署名")
        ava_txt = page.inner_text(".enc-ava").strip()
        check(len(ava_txt) > 0 and "data:image" not in (page.get_attribute(".enc-ava", "style") or ""),
              f"头像是颜文字符号而非 logo：{ava_txt}")
        # 点头像 → 换头像弹窗 → 存自定义 → 生效
        page.click(".enc-ava"); page.wait_for_selector("#avInput", timeout=3000)
        page.fill("#avInput", "(=^.^=)"); page.click("#modalBody button:has-text('保存')")
        page.wait_for_function("() => document.querySelector('.enc-ava') && document.querySelector('.enc-ava').textContent.includes('=^')", timeout=4000)
        check("(=^.^=)" in page.inner_text(".enc-ava"), "自定义头像生效")
        # 文件扩展名校验：锚定小数点，正常文本类放行、无扩展名/二进制拒绝
        ext = page.evaluate("() => [extOk('report.txt'), extOk('notes.md'), extOk('a.py'), extOk('cargo'), extOk('image.png'), extOk('x.config')]")
        check(ext == [True, True, True, False, False, False], f"扩展名校验正确: {ext}")
        fb = page.evaluate("() => [fmtBytes(500), fmtBytes(2048), fmtBytes(2097152)]")
        check(fb == ["500 B", "2.0 KB", "2.0 MB"], f"文件大小可读化: {fb}")
        lb = page.evaluate("() => [loadingBox('加载…').includes('role=\"status\"'), loadingBox().includes('aria-label')]")
        check(lb == [True, True], f"加载态有 role=status / aria-label: {lb}")
        # 表单无障碍：label 与输入关联（get_by_label 能定位即说明可读屏可达）
        page.evaluate("() => openNewProject()")
        page.wait_for_selector("#npName", timeout=3000)
        check(page.get_by_label("项目名").count() > 0, "新建项目「项目名」label 已关联输入")
        check(page.get_by_label("目标（一句话）").count() > 0, "新建项目「目标」label 已关联输入")
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('#scrim').classList.contains('open')", timeout=3000)
        # 首页互动区：有温度的鼓励卡（不催促）——无「待验收/需要你/今天最该做/建议」
        page.wait_for_selector(".enc-head", timeout=5000)
        check(page.query_selector(".enc-head").inner_text().strip() != "", "首页显示鼓励文案")
        home_txt = page.inner_text("#app")
        for pushy in ["待验收", "今天最该做", "需要你", "建议"]:
            check(pushy not in home_txt, f"首页不再出现 push 字眼「{pushy}」")
        check(page.title() == "Operra", "首页 document.title 只显示产品名（无 slogan）")

        # 2) 项目卡直接带最近成果 → 进入项目页
        sc = next(s for s in page.query_selector_all(".project-tile") if "咖啡" in s.inner_text())
        pulse_text = sc.inner_text()
        check("手冲咖啡落地页已完成" in pulse_text and "做一版手冲咖啡" in pulse_text, "最近成果包含一句话结果与来源 Task")
        sc.click()
        page.wait_for_selector(".proj-head", timeout=5000)
        check("咖啡" in page.inner_text(".proj-head"), "进入项目页")
        check("咖啡店" in page.title(), "项目页 document.title 含项目名")
        tabs = page.inner_text(".tabs")
        check(all(k in tabs for k in ["工作台", "自动化", "项目能力"]), "项目页三层导航全中文")
        check("Connectors" not in tabs and "Skills" not in tabs, "tab 无英文残留")
        check(page.query_selector(".tab.on") is not None, "默认选中「工作台」")
        check(page.query_selector(".tabs[role=tablist]") is not None, "tabs 有 role=tablist")
        check(page.get_attribute('.tab[data-tab=work]', 'aria-selected') == "true", "当前 tab aria-selected=true")
        check(page.get_attribute('.tab[data-tab=automation]', 'aria-selected') == "false", "未选 tab aria-selected=false")
        check(page.query_selector(".project-snapshot") is not None and page.query_selector(".outcome-timeline") is not None,
              "工作台显示项目快照和成果时间线")
        work_disclosures = page.query_selector_all("details.work-disclosure")
        check(len(work_disclosures) == 3 and all(d.get_attribute("open") is None for d in work_disclosures),
              "项目工作台任务、交付物与成果历史默认折叠")
        page.click("details.work-disclosure[data-work-section=tasks] > summary")
        page.wait_for_timeout(100)
        check(page.get_attribute("details.work-disclosure[data-work-section=tasks]", "open") is not None,
              "用户可主动展开任务区")
        check(page.query_selector("#tabBody .card .ttl") is not None, "任务 tab 有任务卡片")
        check(page.query_selector("#tabBody .card-new") is not None, "任务 tab 有「新建任务」入口")
        metas = " ".join(m.inner_text() for m in page.query_selector_all("#tabBody .card .meta"))
        check("刚刚" in metas or "前" in metas, "任务卡显示相对时间（刚刚/…前）")

        page.click("button.tab[data-tab=capabilities]"); page.wait_for_timeout(300)
        cap_disclosures = page.query_selector_all("details.cap-section")
        check(len(cap_disclosures) == 5 and all(d.get_attribute("open") is None for d in cap_disclosures),
              "项目能力各分区默认折叠")
        for cap_key in ["connectors", "skills", "creds"]:
            page.click(f"details.cap-section[data-cap={cap_key}] > summary")
        page.click("details.cap-section.cap-files > summary")
        page.wait_for_timeout(100)
        check("README.md" in page.inner_text("#tabBody") or "项目文件" in page.inner_text("#tabBody"), "项目能力中可见文件")
        check(page.get_attribute('.tab[data-tab=capabilities]', 'aria-selected') == "true"
              and page.get_attribute('.tab[data-tab=work]', 'aria-selected') == "false", "切 tab 后 aria-selected 跟随")
        check(page.query_selector(".brain-hero") is not None, "项目能力可视化长期沉淀")
        check(page.query_selector(".learning-setting") is None and "Auto save" not in page.inner_text("#tabBody"),
              "项目页不暴露自动沉淀开关")
        check(page.query_selector("details.cap-learning:not([open])") is not None,
              "项目大脑变更审计默认折叠")
        page.click("details.cap-learning > summary"); page.wait_for_timeout(100)
        check("页面表达" in page.inner_text("details.cap-learning")
              and "页面文案先给结论" in page.inner_text("details.cap-learning")
              and "来源任务" in page.inner_text("details.cap-learning")
              and "使用中" in page.inner_text("details.cap-learning"),
              "自动学习展示内容、来源 Task 与当前状态")
        page.click("details.cap-learning button:has-text('撤销这次学习')")
        page.wait_for_selector("#scrim.open .btn-danger", timeout=3000)
        check(page.inner_text("#scrim.open .btn-danger") == "撤销", "学习回滚使用准确的确认动作")
        page.click("#scrim.open .btn-danger")
        page.wait_for_function("() => document.querySelector('details.cap-learning')?.textContent.includes('已撤销')", timeout=4000)
        check("已撤销" in page.inner_text("details.cap-learning"), "自动学习可安全撤销并刷新审计状态")
        check("交付物" in page.inner_text("#tabBody") and "项目文件" in page.inner_text("#tabBody"),
              "项目文件页以交付物优先分层")
        check(page.query_selector(".inbox-brain:not([open])") is not None,
              "项目大脑默认收进高级折叠层")
        check("来自任务" in page.inner_text("#tabBody") and "任务已登记" in page.inner_text("#tabBody"),
              "交付物显示来源 Task 与验证状态")
        # 文件查看：弹窗标题用文件名（旧代码误用 . 拼接显示 undefined）
        frows = page.query_selector_all("#tabBody .frow")
        target = next((fr for fr in frows if "README.md" in fr.inner_text()), frows[0] if frows else None)
        if target:
            fname = target.query_selector(".fp").inner_text()
            # 文件行可键盘打开：聚焦 + Enter
            check(target.get_attribute("tabindex") == "0", "文件行可聚焦（tabindex=0）")
            target.focus(); page.keyboard.press("Enter")
            page.wait_for_selector("#scrim.open", timeout=3000)
            check("undefined" not in page.inner_text("#modalTitle"), "Enter 键打开文件查看")
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.querySelector('#scrim').classList.contains('open')", timeout=3000)
            target.click()
            page.wait_for_selector("#scrim.open", timeout=3000)
            ttl = page.inner_text("#modalTitle")
            check(fname in ttl and "undefined" not in ttl, "文件查看弹窗标题为文件名（非 undefined）")
            # 文件查看可一键复制
            page.click("#modalBody button:has-text('复制')")
            page.wait_for_function("() => { const t=document.querySelector('#toasts'); return t && t.textContent.includes('已复制'); }", timeout=3000)
            check("已复制" in page.inner_text("#toasts"), "文件查看支持一键复制")
            page.click("#modalBody button:has-text('版本历史')")
            page.wait_for_selector(".version-list .version-row", timeout=3000)
            check("当前文件" in page.inner_text(".version-list"), "文件预览可打开仓库版本历史")
            page.click(".version-list .version-row:first-child")
            page.wait_for_selector(".version-preview", timeout=3000)
            check("咖啡店" in page.inner_text(".version-preview"), "可读取当前工作副本版本")
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.querySelector('#scrim').classList.contains('open')", timeout=3000)

        # 资源管理（项目级）：凭证 → 添加 → 入列 → 删除
        cred_sec = page.locator('.cap-section[data-cap="creds"]')
        check("还没有项目凭证" in cred_sec.inner_text(), "凭证区初始空态")
        check(cred_sec.locator("button.btn").count() > 0, "凭证区有「添加」按钮")
        cred_sec.locator("button.btn").click(); page.wait_for_selector("#cdKey", timeout=3000)
        check(page.get_by_label("名称（环境变量名）").count() > 0, "凭证弹窗 label 已关联输入")
        page.fill("#cdKey", "OPENAI_API_KEY"); page.fill("#cdVal", "sk-e2e-secret")
        page.click("#modalBody button:has-text('添加')")
        page.wait_for_selector(".cap-section .chip", timeout=4000)
        cred_sec = page.locator('.cap-section[data-cap="creds"]')
        check("OPENAI_API_KEY" in cred_sec.inner_text(), "凭证已入列")
        check("sk-e2e-secret" not in page.inner_text("#tabBody"), "凭证值不明文显示（脱敏）")
        # 凭证二次更新：点名字打开编辑，改值 → 保存
        cred_sec.locator(".chip .chip-name").click()
        page.wait_for_selector("#cdVal", timeout=3000)
        check(page.locator(".modal input[disabled]").input_value() == "OPENAI_API_KEY", "凭证编辑弹窗显示名称（预览）")
        page.fill("#cdVal", "sk-e2e-new")
        page.click("#modalBody button:has-text('保存')")
        page.wait_for_function("() => { const t=document.querySelector('#toasts'); return t && t.textContent.includes('已更新'); }", timeout=4000)
        check("已更新" in page.inner_text("#toasts"), "编辑凭证保存成功")
        check("sk-e2e-new" not in page.inner_text("#tabBody"), "更新后的凭证值仍脱敏")
        # Skill：添加一个内联 playbook
        skill_sec = page.locator('.cap-section[data-cap="skills"]')
        skill_sec.locator("button.btn").click(); page.wait_for_selector("#skName", timeout=3000)
        # 技能弹窗支持「上传 zip 包」模式：切换显示文件输入
        check(page.query_selector("button.bind-tab[data-m=zip]") is not None, "Skill 弹窗有「上传 zip 包」入口")
        page.click("button.bind-tab[data-m=zip]"); page.wait_for_timeout(150)
        check(page.is_visible("#skZip"), "切到 zip 模式显示 .zip 文件输入")
        check(page.get_attribute("#skZip", "accept") and "zip" in page.get_attribute("#skZip", "accept"),
              "zip 文件输入限定 .zip")
        page.click("button.bind-tab[data-m=inline]"); page.wait_for_timeout(150)
        check(page.is_visible("#skInst"), "切回手动填写模式显示文本框")
        check("QCA" not in page.inner_text(".modal"), "Skill 弹窗不暴露 QCA 字样（默认登记云端、不问用户）")
        page.fill("#skName", "周报"); page.fill("#skInst", "按模板汇总本周进展")
        page.click("#modalBody button:has-text('添加')")
        page.wait_for_function("() => document.querySelector('.cap-section[data-cap=skills]')?.textContent.includes('周报')", timeout=4000)
        skill_sec = page.locator('.cap-section[data-cap="skills"]')
        check("周报" in skill_sec.inner_text(), "内联 Skill 已入列")
        # 点技能名可编辑；改内容保存（同名 upsert，本地更新会同步到云端）
        skill_sec.locator(".chip .chip-name").click()
        page.wait_for_selector("#skInst", timeout=3000)
        check("按模板汇总本周进展" in page.input_value("#skInst"), "编辑弹窗预填原内容")
        page.fill("#skInst", "改：按新模板汇总本周进展与风险")
        page.click("#modalBody button:has-text('保存')")
        page.wait_for_function("() => { const t=document.querySelector('#toasts'); return t && t.textContent.includes('已更新'); }", timeout=4000)
        check("已更新" in page.inner_text("#toasts"), "编辑技能保存成功")
        # 删除该 skill —— 先二次确认
        skill_sec.locator(".chip .chip-x").click()
        page.wait_for_selector("#scrim.open .btn-danger", timeout=3000)
        check("删除" in page.inner_text("#scrim.open .del-warn"), "删除资源需二次确认")
        page.click("#scrim.open .btn-danger")
        page.wait_for_function("() => ![...document.querySelectorAll('.cap-section')].find(x => x.textContent.includes('技能'))?.querySelector('.chip')", timeout=4000)
        check(page.locator('.cap-section[data-cap="skills"] .chip').count() == 0, "确认后删除资源从列表移除")
        # Connector：表单可达（URL + 鉴权头）→ 创建 → 预览/二次更新
        connector_sec = page.locator('.cap-section[data-cap="connectors"]')
        connector_sec.locator("button.btn").click(); page.wait_for_selector("#mcUrl", timeout=3000)
        check(page.get_by_label("URL（远程 MCP 端点）").count() > 0, "Connector 弹窗有 URL 输入")
        check(page.query_selector("#mcAuth") is not None, "Connector 弹窗有鉴权头输入")
        page.fill("#mcName", "context7"); page.fill("#mcUrl", "https://ctx/mcp"); page.fill("#mcAuth", "Bearer SEKRET")
        # 先验证创建响应已带脱敏事实，再等用户可见的最终投影；不要依赖
        # window._projData 这种刷新中的内部快照，否则慢 runner 会产生假超时。
        with page.expect_response(
                lambda resp: resp.url.endswith("/api/resources")
                and resp.request.method == "POST", timeout=15000) as created_info:
            page.click("#modalBody button:has-text('添加')")
        created = created_info.value.json()
        check(created.get("name") == "context7" and created.get("has_auth") is True,
              "连接器创建响应确认鉴权已脱敏保存")
        page.locator('.cap-section[data-cap="connectors"] .chip .chip-name',
                     has_text="context7").wait_for(state="visible", timeout=15000)
        connector_sec = page.locator('.cap-section[data-cap="connectors"]')
        check("context7" in connector_sec.inner_text(), "连接器已入列")
        check("SEKRET" not in page.inner_text("#tabBody"), "连接器鉴权头不明文显示（脱敏）")
        # 点连接器名 → 预览/编辑：URL 预填、鉴权显示「已设置」、改 URL 保存
        connector_sec.locator(".chip .chip-name").click()
        page.wait_for_selector("#mcUrl", timeout=3000)
        check(page.input_value("#mcUrl") == "https://ctx/mcp", "连接器编辑弹窗预填 URL（预览）")
        check(page.query_selector("#mcClear") is not None, "已设置鉴权时提供「清除鉴权头」选项")
        page.fill("#mcUrl", "https://ctx2/mcp")
        page.click("#modalBody button:has-text('保存')")
        page.wait_for_function("() => { const t=document.querySelector('#toasts'); return t && t.textContent.includes('已更新'); }", timeout=4000)
        check("已更新" in page.inner_text("#toasts"), "编辑连接器保存成功")
        # 删掉连接器收尾（二次确认）
        connector_sec.locator(".chip .chip-x").click()
        page.wait_for_selector("#scrim.open .btn-danger", timeout=3000)
        page.click("#scrim.open .btn-danger")
        page.wait_for_function("() => ![...document.querySelectorAll('.cap-section')].find(x => x.textContent.includes('连接器'))?.querySelector('.chip')", timeout=4000)

        # 周期成果：选择续跑同一 Task + 目标交付物 → 入列 → 暂停 → 删除
        page.click("button.tab[data-tab=automation]"); page.wait_for_timeout(300)
        check(page.query_selector(".automation-hero") is not None and "云端" in page.inner_text(".automation-hero"),
              "自动化页说明云端调度与日志回流")
        check("还没有定时任务" in page.inner_text("#tabBody"), "定时 tab 初始空态")
        page.click("#tabBody >> text=+ 添加"); page.wait_for_selector("#scGoal", timeout=3000)
        page.fill("#scGoal", "每天汇总当日订单出日报")
        page.select_option("#scMode", "continue_task")
        page.fill("#scTarget", "reports/daily.md")
        page.select_option("#scKind", "daily"); page.fill("#scAt", "08:30")
        page.click("#modalBody button:has-text('添加')")
        page.wait_for_selector("#tabBody .srow", timeout=4000)
        srow = page.inner_text("#tabBody .srow")
        check("出日报" in srow and "每天 08:30" in srow, "定时任务入列且显示周期")
        check("持续同一成果" in srow and "reports/daily.md" in srow, "周期成果显示续跑模式与目标交付物")
        # 暂停 → 行变灰(off)
        page.click("#tabBody .srow button:has-text('暂停')")
        page.wait_for_function("() => document.querySelector('#tabBody .srow.off')", timeout=4000)
        check(page.query_selector("#tabBody .srow.off") is not None, "暂停后定时任务置灰")
        # 删除 —— 先二次确认
        page.click("#tabBody .srow .chip-x")
        page.wait_for_selector("#scrim.open .btn-danger", timeout=3000)
        check("删除" in page.inner_text("#scrim.open .del-warn"), "删除定时任务需二次确认")
        page.click("#scrim.open .btn-danger")
        page.wait_for_function("() => !document.querySelector('#tabBody .srow')", timeout=4000)
        check("还没有定时任务" in page.inner_text("#tabBody"), "确认后删除回到空态")

        page.click("button.tab[data-tab=work]"); page.wait_for_timeout(300)
        # 任务卡只显示用户可行动状态，不暴露内部状态机
        cards_txt = page.inner_text("#tabBody")
        check("TRIAGE" not in cards_txt and "REVIEW" not in cards_txt, "任务卡不暴露内部状态词")
        review = None
        for c in page.query_selector_all("#tabBody .card:not(.card-new)"):
            if "落地页" in c.inner_text():
                review = c; break
        # 红点：有结果但未查看的任务亮红点
        check(review is not None and review.query_selector(".reddot") is not None,
              "未查看的有结果任务亮红点")
        (review or page.query_selector("#tabBody .card:not(.card-new)")).click()
        page.wait_for_selector(".task-split", timeout=5000)
        check("落地页" in page.title(), "任务页 document.title 含任务名")

        # 3) 任务页：先看成果，再按需下钻对话与文件
        check(page.query_selector("#app.task-route") is not None, "任务页填满可视区（task-route）")
        check(page.query_selector(".task-outcome") is not None and "成果已就绪" in page.inner_text(".task-outcome"),
              "任务页首屏先显示成果与可信状态")
        check(page.query_selector(".artifact-cover") is not None, "正式交付物以可点击封面呈现")
        check(page.query_selector(".outcome-artifacts:not([open])") is not None,
              "交付物封面默认收进折叠层")
        page.click(".outcome-artifacts > summary"); page.wait_for_timeout(100)
        check(page.is_visible(".outcome-artifacts .artifact-cover"), "用户可主动展开交付物封面")
        ownership = page.evaluate("""() => taskOutcomeHtml(
          {id:'task-without-artifact', bucket:'ready',
           conversation:[{role:'bot', deliverable:true, text:'搞定，已推送。'}], artifacts:[]},
          [{path:'other.html', bucket:'deliverable', source:{task_id:'another-task'}}])""")
        check("交付物未登记" in ownership and "还没有可验证的交付物" in ownership
              and "搞定" not in ownership and "other.html" not in ownership,
              "任务成果严格按来源 Task 归属，不冒用同项目其它任务的交付物")
        check("Outcome not synced" not in page.evaluate("""() => {
              const old = LANG; LANG = 'en';
              const html = taskOutcomeHtml({id:'task-without-artifact', bucket:'ready',
                conversation:[{role:'bot', deliverable:true, text:'搞定，已推送。'}], artifacts:[]}, []);
              LANG = old; return html;
            }""") and "Deliverable not registered" in page.evaluate("""() => {
              const old = LANG; LANG = 'en';
              const html = taskOutcomeHtml({id:'task-without-artifact', bucket:'ready',
                conversation:[{role:'bot', deliverable:true, text:'搞定，已推送。'}], artifacts:[]}, []);
              LANG = old; return html;
            }"""), "未登记交付物的中英文状态语义一致")
        check(page.query_selector(".task-outcome .outcome-close[aria-label='关闭']") is not None,
              "成果浮层提供可访问的关闭按钮")
        check(page.query_selector(".task-outcome button:has-text('设为自动运行')") is not None,
              "已完成 Task 提供转云端自动化入口")
        page.route("**/api/qca/models", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body='{"models":[{"id":"e2e-model","display_name":"E2E"}],"default":"e2e-model"}'))
        page.click(".task-outcome button:has-text('设为自动运行')")
        page.wait_for_selector("#scGoal", timeout=3000)
        check("手冲咖啡" in page.input_value("#scGoal"), "Task 目标自动预填进计划")
        check(page.input_value("#scMode") == "continue_task" and page.input_value("#scTarget") == "index.html",
              "有交付物的 Task 默认持续维护同一路径成果")
        page.keyboard.press("Escape"); page.unroute("**/api/qca/models")
        page.click(".task-outcome .outcome-close")
        check(page.query_selector(".task-outcome") is None, "成果浮层可关闭")
        check(not page.evaluate("() => document.documentElement.scrollHeight > window.innerHeight + 2"), "任务页不出页面滚动")
        check(page.query_selector(".t-chat-col .t-panel-toggle[aria-label='对话']") is not None, "左栏用对话图标（无文字标题）")
        check(page.query_selector("#taskConvo") is not None and page.query_selector("#taskInput") is not None,
              "任务页内嵌对话区 + 底部输入框")
        convo_txt = page.inner_text("#taskConvo")
        check("交付结果" in convo_txt and "规划落地页结构" not in convo_txt
              and "先看一下" not in convo_txt and "Now I need" not in convo_txt,
              "历史聚合消息只展示正式交付，段落级过程/英文思考已下沉")
        # 过程折叠块主要在实时 SSE 时出现；刷新后 conversation API 只留正式交付（ADR-112/121）
        proc = page.query_selector("#taskConvo .convo-proc")
        if proc:
            page.click("#taskConvo .convo-proc summary"); page.wait_for_timeout(150)
            check(page.evaluate("() => document.querySelector('#taskConvo .convo-proc').open"), "点摘要可展开过程")
            page.click("#taskConvo .convo-proc summary"); page.wait_for_timeout(100)
        else:
            check(True, "历史任务无过程块（刷新后只留交付，符合现行口径）")
        check("沉淀经验" not in page.inner_text(".task-head") and page.query_selector(".learning-strip") is None,
              "任务页不再暴露沉淀经验入口或提案列表")
        check("[MEMORY]" not in convo_txt and "可复用经验" not in convo_txt,
              "内部学习标记不会出现在用户任务回执")
        # 即使有正式交付，仍默认只展示对话；用户点文件图标后才展开双栏。
        page.wait_for_selector("#taskSplit", timeout=5000)
        check(page.get_attribute("#taskSplit", "data-layout") == "chat",
              "有交付物时文件栏仍默认折叠")
        page.click(".t-files-col .t-panel-toggle")
        page.wait_for_function("() => document.getElementById('taskSplit')?.dataset.layout === 'split'", timeout=4000)
        check(True, "用户可主动展开对话与文件双栏")
        check(page.evaluate("() => { const c = document.querySelectorAll('.task-split > .t-col');"
                            " if (c.length !== 2) return false; const a=c[0].getBoundingClientRect().width, b=c[1].getBoundingClientRect().width;"
                            " return a > b && a / (a + b) >= .54 && a / (a + b) <= .66; }"),
              "宽屏双栏以对话为主、文件为辅")
        check(page.evaluate("() => !document.getElementById('taskHideChat').hidden"
                            " && !document.getElementById('taskHideFiles').hidden"),
              "两栏展开时各自出现「收起」按钮")
        check(page.evaluate("() => getComputedStyle(document.getElementById('xoFab')).display === 'none'"),
              "任务页隐藏右下角浮窗（本页即对话）")
        # 文件栏打开后停在目录页；分组仍默认折叠，用户按需展开。
        check(page.query_selector(".ftab.ftab-dir.on") is not None, "右栏默认打开文件目录页（图标 tab）")
        page.wait_for_timeout(900)  # 文件同步可能重绘目录；稳定后再操作当前节点。
        inbox_count = page.locator("details.inbox-disclosure").count()
        check(inbox_count >= 2 and page.evaluate(
              "() => [...document.querySelectorAll('details.inbox-disclosure')].every(d => !d.open)"),
              "文件栏交付物与项目文件分组默认折叠")
        for i in range(inbox_count):
            page.locator("details.inbox-disclosure > summary").nth(i).click()
        page.wait_for_function(
            "() => [...document.querySelectorAll('details.inbox-disclosure')].every(d => d.open)", timeout=3000)
        page.wait_for_selector(".ftree .ftree-f", timeout=4000)
        ftree_txt = "\n".join(x.inner_text() for x in page.query_selector_all(".ftree"))
        check("index.html" in ftree_txt and "README.md" in ftree_txt, "目录页列出项目文件")
        # 文件夹默认折叠；展开 inputs/ 后出现 notes.txt，再次点击恢复折叠。
        folder = next((d for d in page.query_selector_all(".ftree-d") if "inputs" in d.inner_text()), None)
        check(folder is not None, "目录树有可折叠的文件夹节点")
        before = len(page.query_selector_all(".ftree-f"))
        folder.click(); page.wait_for_timeout(350)
        after = len(page.query_selector_all(".ftree-f"))
        check(after > before, "默认折叠的文件夹可主动展开")
        folder = next((d for d in page.query_selector_all(".ftree-d") if "inputs" in d.inner_text()), None)
        folder.click(); page.wait_for_timeout(350)
        check(len(page.query_selector_all(".ftree-f")) == before, "再次点击文件夹恢复折叠")
        # HTML 预览：双击 index.html → iframe 渲染页面（可切源码）
        page.click(".ftab.ftab-dir"); page.wait_for_selector(".ftree .ftree-f", timeout=3000)
        target = next((r for r in page.query_selector_all(".ftree .ftree-f") if "index.html" in r.inner_text()), None)
        target.dblclick()
        page.wait_for_selector(".ftab-html-frame", timeout=4000)
        check(page.query_selector(".ftab-html-frame") is not None, "HTML 文件打开 iframe 预览")
        check(page.get_attribute(".ftab-html-frame", "sandbox") == "allow-scripts",
              "HTML 预览无同源权限，不能访问本地 Operra API")
        check("手冲咖啡" in page.frame_locator(".ftab-html-frame").locator("body").inner_text(timeout=4000),
              "HTML 预览渲染出页面标题")
        # 局部批注：选中 iframe 内精确文本 → 写意见 → 作为可见指令送回来源 Task
        page.frame_locator(".ftab-html-frame").locator("h1").evaluate(
            "el => { const r=document.createRange(); r.selectNodeContents(el); const s=window.getSelection(); s.removeAllRanges(); s.addRange(r); }")
        page.wait_for_function("() => document.querySelector('.ftab-html-frame').dataset.annotationSelection === '手冲咖啡'", timeout=3000)
        page.click(".ftab-tools button:has-text('批注修改')")
        page.wait_for_selector("#annotationNote", timeout=3000)
        check("手冲咖啡" in page.inner_text(".annotation-quote"), "HTML 选区被精确带入批注卡")
        check("做一版手冲咖啡" in page.inner_text(".annotation-target"), "批注卡显示来源 Task")
        page.route("**/api/tasks/*/message", lambda r: r.fulfill(
            status=200, content_type="application/json", body='{"ok": true, "note": "收到，按你的反馈继续。"}'))
        page.fill("#annotationNote", "标题改得更有温度")
        page.click("#modalBody button:has-text('送回来源任务')")
        page.wait_for_function("() => { const t=document.querySelector('#toasts'); return t && t.textContent.includes('批注已送回任务'); }", timeout=3000)
        check("批注已送回任务" in page.inner_text("#toasts"), "局部批注作为可见指令送回来源 Task")
        page.click(".ftab-html-tabs button:has-text('源码')"); page.wait_for_selector(".code-body", timeout=4000)
        check(page.query_selector(".code-gutter") is not None, "HTML 可切换到源码视图")
        check("手冲咖啡" in page.inner_text(".code-body"), "源码视图显示全文")
        # 不可信 Markdown：属性引号必须转义，javascript: URL 必须降为 #，不能注入 onerror。
        md_safe = page.evaluate("""() => {
          const d=document.createElement('div');
          d.innerHTML=mdToHtml('![x\\\" onerror=\\\"window.__mdXss=1](javascript:alert(1))');
          const img=d.querySelector('img');
          return !!img && !img.hasAttribute('onerror') && img.getAttribute('src') === '#' && !window.__mdXss;
        }""")
        check(md_safe, "Markdown 图片属性与危险协议不会注入主页面脚本")
        # Markdown 视图：双击 README.md → 渲染出标题
        page.click(".ftab.ftab-dir"); page.wait_for_selector(".ftree .ftree-f", timeout=3000)
        md = next((r for r in page.query_selector_all(".ftree .ftree-f") if "README.md" in r.inner_text()), None)
        md.dblclick(); page.wait_for_selector(".md-view h1", timeout=4000)
        check("咖啡店" in page.inner_text(".md-view h1"), "Markdown 渲染出标题")
        # 图片视图：双击 diagram.svg → <img> 指向原始字节端点
        page.click(".ftab.ftab-dir"); page.wait_for_selector(".ftree .ftree-f", timeout=3000)
        svg = next((r for r in page.query_selector_all(".ftree .ftree-f") if "diagram.svg" in r.inner_text()), None)
        svg.dblclick(); page.wait_for_selector(".ftab-img img", timeout=4000)
        check("/raw?path=" in (page.get_attribute(".ftab-img img", "src") or ""), "图片走原始字节端点渲染")
        # 不支持的格式：双击 report.pdf → 「不方便预览」提示
        page.click(".ftab.ftab-dir"); page.wait_for_selector(".ftree .ftree-f", timeout=3000)
        pdf = next((r for r in page.query_selector_all(".ftree .ftree-f") if "report.pdf" in r.inner_text()), None)
        pdf.dblclick(); page.wait_for_selector(".ftab-nopreview", timeout=4000)
        check("不方便" in page.inner_text(".ftab-nopreview"), "打不开的格式显示不支持预览")
        check(len(page.query_selector_all(".ftab")) >= 3, "右栏支持多标签（目录 + 多个文件）")

        # 4) 追加指令就在任务页对话里发（ADR-107：本页即对话；stub message 端点求确定性）
        check(page.evaluate("() => document.getElementById('taskStop').style.display === 'none'"),
              "非执行中不显示「打断」按钮")
        page.route("**/api/tasks/*/message", lambda r: r.fulfill(
            status=200, content_type="application/json", body='{"ok": true, "note": "已收到"}'))
        # stream 打桩（含 ?after_seq= 查询串，P0-1 续传后 URL 变了）
        page.route(lambda url: "/stream" in url and "/api/tasks/" in url, lambda r: r.fulfill(
            status=200, content_type="text/event-stream", body="data: {}\n\n"))
        page.fill("#taskInput", "标题再大胆一点")
        page.press("#taskInput", "Enter")
        page.wait_for_function("() => document.querySelector('#taskConvo') && "
                               "document.querySelector('#taskConvo').textContent.includes('标题再大胆一点')", timeout=4000)
        check("标题再大胆一点" in page.inner_text("#taskConvo"), "任务页对话里出现我的追加指令气泡")
        page.wait_for_function("() => document.querySelector('#taskConvo').textContent.includes('已收到')", timeout=4000)
        check("已收到" in page.inner_text("#taskConvo"), "对话里出现回执")
        page.unroute("**/api/tasks/*/message")
        # 对话体验对齐一线工具（ADR-114）：Markdown 气泡 / 复制 / 附件 / 排队可见
        check(page.query_selector("#taskConvo .bubble.b-md") is not None, "Oopz 气泡按 Markdown 渲染")
        check(page.query_selector("#taskConvo .msg-copy") is not None, "气泡带 hover 复制按钮")
        check(page.query_selector(".task-composer #taskFileInput") is not None, "任务对话可传附件")
        page.route("**/api/tasks/*/message", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body='{"ok": true, "note": "正在执行中，已记下，本轮完成后接着执行。"}'))
        page.fill("#taskInput", "顺便把标题改小一号")
        page.press("#taskInput", "Enter")
        page.wait_for_selector("#taskConvo .msg-user.queued .q-badge", timeout=4000)
        check("排队" in page.inner_text("#taskConvo .q-badge"), "执行中追加的指令显示「已排队」标记")
        page.unroute("**/api/tasks/*/message")
        # 打断（ADR-113）：非执行中隐藏；发送后出现；点了有「正在停下」回执
        check(page.evaluate("() => document.getElementById('taskStop').style.display !== 'none'"),
              "发送指令后出现「打断」按钮")
        page.route("**/api/tasks/*/interrupt", lambda r: r.fulfill(
            status=200, content_type="application/json", body='{"ok": true, "note": "正在停下…"}'))
        page.click("#taskStop")
        page.wait_for_function("() => document.querySelector('#taskConvo').textContent.includes('正在停下')", timeout=3000)
        check("正在停下" in page.inner_text("#taskConvo"), "点打断出现「正在停下」回执")
        page.unroute("**/api/tasks/*/interrupt")
        page.unroute(lambda url: "/stream" in url and "/api/tasks/" in url)

        # 5) Oopz 浮窗 aria + 关闭（浮窗在任务页隐藏 → 回首页测）
        page.click(".brand"); page.wait_for_selector(".project-grid", timeout=3000)
        if not page.query_selector("#xoPanel.open"):
            page.click("#xoFab")
        page.wait_for_selector("#xoPanel.open", timeout=3000)
        check(page.get_attribute("#xoPanel", "aria-hidden") == "false", "Oopz 面板打开时 aria-hidden=false")
        check(page.get_attribute("#xoFab", "aria-expanded") == "true", "FAB aria-expanded=true")
        # Oopz 会话生命周期：新建/短标题/搜索/记忆/归档，且每个 UI 会话带独立 conversation_id
        page.wait_for_function("() => Object.keys(_xoActiveSessions || {}).length > 0", timeout=5000)
        conversation_ids = []
        def _oopz_thread_stream(route):
            body = _json.loads(route.request.post_data or "{}")
            conversation_ids.append(body.get("conversation_id"))
            route.fulfill(status=200, content_type="text/event-stream",
                          body='data: {"type":"final","text":"已记录"}\n\ndata: {"type":"done"}\n\n')
        page.route("**/api/message/stream", _oopz_thread_stream)
        page.click(".xo-session-new"); page.fill("#xoInput", "周报讨论：只保留关键结论"); page.press("#xoInput", "Enter")
        page.wait_for_function("() => document.querySelector('#xoSessionBtn').textContent.includes('周报讨论')", timeout=5000)
        check("周报讨论" in page.inner_text("#xoSessionBtn"), "首条消息自动生成短会话标题")
        page.click(".xo-session-new"); page.fill("#xoInput", "预算讨论：核对下季度投入"); page.press("#xoInput", "Enter")
        page.wait_for_function("() => document.querySelector('#xoSessionBtn').textContent.includes('预算讨论')", timeout=5000)
        check(len(set(x for x in conversation_ids if x)) == 2, "新会话隔离为不同 QCA conversation_id")
        page.click("#xoSessionBtn"); page.wait_for_selector("#xoSessionSearch", timeout=3000)
        page.fill("#xoSessionSearch", "周报讨论"); page.wait_for_timeout(400)
        check("周报讨论" in page.inner_text(".xo-session-list") and "预算讨论" not in page.inner_text(".xo-session-list"),
              "会话搜索覆盖历史内容")
        page.fill("#xoSessionSearch", ""); page.wait_for_timeout(300)
        page.click(".xo-session-foot button:has-text('会话记忆')"); page.wait_for_selector("#xoMemory", timeout=3000)
        page.fill("#xoMemory", "用户确认：讨论预算时先给结论")
        page.click("#modalBody button:has-text('保存记忆')")
        page.click("#xoSessionBtn"); page.wait_for_selector(".xo-session-row.on", timeout=3000)
        page.click(".xo-session-row.on button[title='归档']")
        page.wait_for_timeout(500)
        check("预算讨论" not in page.inner_text("#xoSessionBtn"), "归档当前会话后自动切到仍活跃会话")
        page.click("#xoSessionBtn"); page.click(".xo-session-foot button:has-text('查看归档')"); page.wait_for_timeout(350)
        check("预算讨论" in page.inner_text(".xo-session-list"), "归档会话可搜索查看并恢复")
        page.click(".xo-session-row button[title='恢复']"); page.wait_for_timeout(400)
        page.unroute("**/api/message/stream")
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('#xoPanel').classList.contains('open')", timeout=3000)
        check(page.get_attribute("#xoPanel", "aria-hidden") == "true", "Oopz 面板关闭后 aria-hidden 复位")

        # 6) 任务页面包屑：去掉第一级「项目」，从项目名开始；回首页点左上 logo
        page.go_back(); page.wait_for_selector(".task-split", timeout=5000)
        crumbs = page.inner_text("#crumbs")
        check(page.query_selector("#crumbs a") is not None and "咖啡" in page.query_selector("#crumbs a").inner_text()
              and crumbs.strip().split("/")[0].strip() != "项目", f"面包屑首项是项目名（已去掉「项目」一级）: {crumbs}")
        page.click(".brand")
        page.wait_for_selector(".project-grid", timeout=3000)
        check(page.query_selector(".enc-head") is not None, "logo 回到首页（最近成果 + 项目）")

        # 7) 失败任务展示失败原因横幅，但仍不替用户自动展开文件栏
        page.goto(BASE + "/#/t/" + FAIL_TID, wait_until="networkidle")
        page.wait_for_selector(".fail-banner", timeout=5000)
        check("缺少支付商户号" in page.inner_text(".fail-banner"), "失败任务显示失败原因横幅")
        check(page.evaluate("() => document.getElementById('taskSplit').dataset.layout === 'chat'"),
              "失败任务也不自动展开文件栏")
        # 失败横幅「反馈这个问题」→ 打开反馈弹窗并预填报错上下文
        page.click(".fail-banner button.btn")
        page.wait_for_selector("#scrim.open .modal", timeout=4000)
        check("缺少支付商户号" in page.inner_text("#scrim.open .modal"), "反馈弹窗预填失败原因")
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('#scrim').classList.contains('open')", timeout=3000)

        # 7b) 被打断任务显示警示横幅，✕ 可关闭且同会话不再弹
        page.goto(BASE + "/#/t/" + INT_TID, wait_until="networkidle")
        page.wait_for_selector(".fail-banner--warn", timeout=5000)
        check("被打断" in page.inner_text(".fail-banner--warn"), "被打断任务显示警示横幅")
        page.click(".fail-banner--warn .fail-banner-close")
        page.wait_for_function("() => !document.querySelector('.fail-banner--warn')", timeout=3000)
        page.reload(wait_until="networkidle"); page.wait_for_selector(".task-split", timeout=5000)
        check(page.query_selector(".fail-banner--warn") is None, "✕ 关闭打断横幅后同会话刷新不再弹")

        # 7c) 文件栏同步状态芯片 + 2 分钟冷却（stub sync 端点求确定性）
        page.route("**/api/projects/*/sync", lambda r: r.fulfill(
            status=200, content_type="application/json", body='{"synced": true, "note": "已与远端同步"}'))
        page.goto(BASE + "/#/t/" + SYNC_TID, wait_until="networkidle")
        page.wait_for_selector(".task-split", timeout=5000)
        page.click(".t-files-col .t-panel-toggle")
        page.wait_for_selector(".fsync-ok", timeout=5000)
        check("已同步" in page.inner_text(".fsync-ok"), "首次进任务页执行同步并显示「已同步」")
        page.unroute("**/api/projects/*/sync")
        # 冷却期内重进同一任务：不打同步端点（stub 若被打会 500），芯片显示缓存态
        page.route("**/api/projects/*/sync", lambda r: r.fulfill(status=500, content_type="application/json", body="{}"))
        page.reload(wait_until="networkidle")
        page.wait_for_selector(".task-split", timeout=5000)
        page.click(".t-files-col .t-panel-toggle")
        page.wait_for_selector(".fsync", timeout=5000)
        check("缓存" in page.inner_text(".fsync"), "2 分钟冷却内重进读缓存（不再拉远端）")
        page.unroute("**/api/projects/*/sync")
        # 两栏展开后点「收起对话栏」→ 文件栏独占；点对话图标回两栏
        page.click("#taskHideChat")
        page.wait_for_function("() => document.getElementById('taskSplit').dataset.layout === 'files'", timeout=3000)
        check(page.evaluate("() => document.querySelectorAll('.task-split > .t-col')[0].getBoundingClientRect().width <= 48"),
              "收起对话栏后对话侧变图标轨、文件栏独占")
        page.click(".t-chat-col .t-panel-toggle")
        page.wait_for_function("() => document.getElementById('taskSplit').dataset.layout === 'split'", timeout=3000)
        check(True, "点对话图标从 files 布局回到两栏")

        # 8) 空态：克制排版块，无 emoji 装饰
        page.goto(BASE + "/#/p/" + EMPTY_PID, wait_until="networkidle")
        page.click("details.work-disclosure[data-work-section=tasks] > summary")
        page.wait_for_selector(".empty .et", timeout=5000)
        et = page.inner_text(".empty .et")
        check("还没有任务" in et, "空项目显示克制空态文案")
        import re as _re
        check(page.query_selector(".empty .big") is None
              and not _re.search(r"[\U0001F000-\U0001FAFF☀-➿]", page.inner_text(".empty")),
              "空态无 emoji 装饰")

        # 9) 弹窗无障碍：打开焦点移入、Esc 关闭焦点归还触发元素
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_selector('button[aria-label="设置"]', timeout=5000)
        page.click('button[aria-label="设置"]')
        page.wait_for_selector('#scrim.open .modal', timeout=4000)
        in_modal = page.evaluate("() => !!(document.activeElement && document.activeElement.closest('.modal'))")
        check(in_modal, "弹窗打开后焦点移入弹窗")
        check(page.get_attribute('.modal', 'aria-labelledby') == 'modalTitle', "弹窗 aria-labelledby 指向标题")
        page.wait_for_selector(".settings-shell", timeout=4000)
        check(len(page.query_selector_all(".settings-nav-item")) == 7,
              "设置分成 7 个贴边双栏一级项（含版本、回收站与关于 Operra）")
        page.wait_for_function("() => { const m=document.querySelector('.settings-mode .modal').getBoundingClientRect(); return Math.abs(innerWidth-m.right)<1 && Math.abs(m.top)<1 && Math.abs(innerHeight-m.height)<2; }", timeout=3000)
        edge = page.evaluate("() => { const m=document.querySelector('.settings-mode .modal').getBoundingClientRect(); return {right:innerWidth-m.right, top:m.top, height:m.height, viewportHeight:innerHeight, nav:document.querySelector('.settings-nav').getBoundingClientRect().right, detail:document.querySelector('.settings-detail').getBoundingClientRect().left}; }")
        check(abs(edge["right"]) < 1 and abs(edge["top"]) < 1 and abs(edge["height"] - edge["viewportHeight"]) < 2,
              "设置面板贴住窗口右侧并占满高度")
        check(abs(edge["nav"] - edge["detail"]) < 1, "设置一级导航与二级内容左右相邻")
        check("版本与更新" in page.inner_text("#modalBody"), "设置提供克制的版本与更新入口")
        page.click(".settings-nav-item:has-text('版本与更新')")
        page.wait_for_selector(".update-center", state="visible", timeout=3000)
        check(app_version() in page.inner_text(".update-center"), "更新入口显示当前语义化版本")
        check("关于 Operra" in page.inner_text("#modalBody"), "设置中提供关于 Operra 的第二入口")
        page.click(".settings-nav-item:has-text('外观与语言')")
        page.wait_for_selector("[data-theme-choice='light']", state="visible", timeout=3000)
        page.click("[data-theme-choice='light']")
        check(page.get_attribute("html", "data-theme") == "light"
              and page.evaluate("() => localStorage.getItem('operra_theme')") == "light",
              "设置可切换浅色并持久化")
        light_bg = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()")
        page.click("[data-theme-choice='dark']")
        dark_bg = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()")
        check(page.get_attribute("html", "data-theme") == "dark" and light_bg != dark_bg,
              "设置可即时切换深色")
        page.click("[data-theme-choice='system']")
        check(page.get_attribute("html", "data-theme-mode") == "system",
              "外观支持跟随系统")
        page.click(".settings-nav-item:has-text('云端执行')")
        page.wait_for_selector("#setQcaPat", state="visible", timeout=4000)
        check(page.get_by_label("云端运行 Token").count() > 0, "设置「云端运行 Token」输入有可读屏标签")
        page.keyboard.press("ArrowDown")
        check(page.get_attribute(".settings-nav-item:has-text('代码仓库 · GitHub')", "aria-selected") == "true"
              and page.is_visible("#settings-github"), "设置一级导航支持方向键横向切换二级内容")
        page.keyboard.press("ArrowUp")
        page.wait_for_selector("#setQcaPat", state="visible", timeout=3000)
        check("QCA" not in page.inner_text(".modal") and "Qoder" in page.inner_text(".modal"),
              "设置只用用户可理解的 Qoder 站点名，不暴露 QCA 内部名")
        # 焦点陷阱：连按 Tab 焦点始终留在弹窗内
        trapped = True
        for _ in range(12):
            page.keyboard.press("Tab")
            if not page.evaluate("() => !!(document.activeElement && document.activeElement.closest('.modal'))"):
                trapped = False; break
        check(trapped, "弹窗内焦点陷阱：Tab 不逃到背景")
        page.keyboard.press('Escape')
        page.wait_for_function("() => !document.querySelector('#scrim').classList.contains('open')", timeout=4000)
        back = page.evaluate("() => document.activeElement === document.querySelector('button[aria-label=\\u8bbe\\u7f6e]')")
        check(back, "弹窗关闭后焦点归还触发按钮")

        # 12) 项目卡可键盘操作：聚焦后 Enter → 进入项目
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_selector(".project-tile", timeout=5000)
        page.query_selector(".project-tile").focus()
        check(page.evaluate("() => !!(document.activeElement && document.activeElement.matches('.project-tile'))"), "项目卡可聚焦")
        page.keyboard.press("Enter"); page.wait_for_timeout(300)
        check("#/p/" in page.evaluate("() => location.hash"), "Enter 进入项目")

        # 14) 任务永远可追加（ADR-107 对话化后）：终态任务页照样有对话输入框，直接说就是追加
        page.goto(BASE + "/#/t/" + DONE_TID, wait_until="domcontentloaded")
        page.wait_for_selector(".task-split", timeout=5000)
        check(page.query_selector("#taskInput") is not None, "终态任务页仍有对话输入框（永远可追加）")
        check(page.evaluate("() => getComputedStyle(document.getElementById('xoFab')).display === 'none'"),
              "终态任务页同样隐藏浮窗（本页即对话）")

        # 15) 首次使用引导：无项目 + 未配运行 Token → 空态引导去设置（stub 返回 200，无控制台错误）
        page.route("**/api/projects*", lambda r: r.fulfill(status=200, content_type="application/json", body="[]"))
        page.route("**/api/info*", lambda r: r.fulfill(status=200, content_type="application/json",
                                                        body='{"engine":"x","qca_pat_set":false,"qca_connected":false,"github_pat_set":false,"github_connected":false,"github_oauth_available":true}'))
        page.goto(BASE, wait_until="networkidle")
        page.reload(wait_until="networkidle")
        page.wait_for_selector(".empty .et", timeout=5000)
        check("配置运行 Token" in page.inner_text(".empty") or "Configure run token" in page.inner_text(".empty"),
              "空态分步：第一步 Token")
        check("连接 GitHub" in page.inner_text(".empty") or "Connect GitHub" in page.inner_text(".empty"),
              "空态分步：第二步 GitHub")
        check("申请" in page.inner_text(".empty") or "Apply for run token" in page.inner_text(".empty"),
              "空态含运行 Token 申请链接")
        check(page.query_selector(".empty .onboard-more") is not None, "空态含书面展开链接")
        check("OAuth" in page.inner_text(".empty") or "一键连接" in page.inner_text(".empty"),
              "空态引导 GitHub OAuth")
        check(page.locator(".empty .onboard-step").count() == 2
              and page.locator(".empty .onboard-state").count() == 2,
              "初始化两项待办分别装入有状态标识的卡片")
        check(page.query_selector(".empty a") is not None, "引导含可点击链接")
        check(page.locator(".proj-add").count() == 0, "未初始化：隐藏新建项目按钮")
        check(not page.is_visible("#xoFab"), "未初始化：隐藏 Oopz")
        page.unroute("**/api/projects*")
        page.unroute("**/api/info*")
        # 仅配 Token、还缺 GitHub → Oopz 与「＋」可用；空态继续引导连接 GitHub；提交新建时再拦
        page.route("**/api/projects*", lambda r: r.fulfill(status=200, content_type="application/json", body="[]"))
        page.route("**/api/info*", lambda r: r.fulfill(status=200, content_type="application/json",
                                                        body='{"engine":"x","qca_pat_set":true,"qca_connected":true,"github_pat_set":false,"github_connected":false,"github_oauth_available":true}'))
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_selector(".empty .et", timeout=5000)
        check(page.locator(".proj-add").count() == 1, "仅配 Token：新建入口可见（缺 GitHub 时提交再拦）")
        check("连接 GitHub" in page.inner_text(".empty") or "Connect GitHub" in page.inner_text(".empty"),
              "仅配 Token：空态继续引导连接 GitHub")
        check(page.is_visible("#xoFab"), "仅配 Token：Oopz 可用")
        page.unroute("**/api/projects*")
        page.unroute("**/api/info*")
        page.goto(BASE, wait_until="networkidle")

        # 红点清除：打开任务会 POST /seen（记录已查看最新进度）。拦截验证该请求发出。
        seen_hits = []
        page.route("**/api/tasks/*/seen", lambda r: (seen_hits.append(r.request.url), r.continue_()))
        page.wait_for_selector(".project-tile", timeout=8000)
        sc = next(s for s in page.query_selector_all(".project-tile") if "咖啡" in s.inner_text())
        sc.click()
        page.wait_for_selector(".proj-head", timeout=5000)
        page.click("button.tab[data-tab=work]"); page.wait_for_timeout(300)
        if page.get_attribute("details.work-disclosure[data-work-section=tasks]", "open") is None:
            page.click("details.work-disclosure[data-work-section=tasks] > summary")
        page.query_selector("#tabBody .card:not(.card-new)").click()
        page.wait_for_selector(".task-split", timeout=5000)
        page.wait_for_timeout(400)
        check(len(seen_hits) >= 1, "打开任务即 POST /seen（清红点）")
        page.unroute("**/api/tasks/*/seen")
        page.goto(BASE, wait_until="networkidle")

        # 真实 UI 路径无控制台错误（在故意注入 500/abort 之前断言）
        real = [e for e in console_errors if "favicon" not in e]
        check(len(real) == 0, f"无 JS 控制台错误（{len(real)}）: {real[:3]}")

        # 10) postJSON 永不假成功：HTTP 500（非 JSON 体）与网络异常都归一成 {error,message}
        #     （故意触发资源加载错误，放在控制台断言之后）
        page.goto(BASE, wait_until="networkidle")
        page.route("**/api/__probe500__",
                   lambda route: route.fulfill(status=500, content_type="text/plain", body="boom"))
        r500 = page.evaluate("async () => await postJSON('/api/__probe500__', {})")
        check(r500.get("error") is True and "500" in (r500.get("message") or ""),
              "postJSON 在 500 非 JSON 体时归一为 error 对象（不假成功）")
        page.unroute("**/api/__probe500__")
        page.route("**/api/__probeabort__", lambda route: route.abort())
        rabort = page.evaluate("async () => await postJSON('/api/__probeabort__', {})")
        check(rabort.get("error") is True, "postJSON 在网络异常时归一为 error 对象")
        page.unroute("**/api/__probeabort__")

        # 11) 不存在的任务/项目 → 友好空态（而非"加载失败 404"）。故意触发 404，放控制台断言之后
        page.goto(BASE + "/#/t/task_nope", wait_until="networkidle")
        page.reload(wait_until="networkidle")
        page.wait_for_selector(".empty .et", timeout=5000)
        check("任务不存在" in page.inner_text(".empty"), "不存在的任务显示「任务不存在」")
        page.goto(BASE + "/#/p/proj_nope", wait_until="networkidle")
        page.reload(wait_until="networkidle")
        page.wait_for_selector(".empty .et", timeout=5000)
        check("项目不存在" in page.inner_text(".empty"), "不存在的项目显示「项目不存在」")

        # 16) 文件打不开 → 友好提示（stub 404，故意触发资源错误，放控制台断言之后）
        page.goto(BASE, wait_until="networkidle")
        page.route("**/api/projects/*/file*",
                   lambda route: route.fulfill(status=404, content_type="application/json", body='{"error":"not_found"}'))
        page.evaluate("() => viewFile('proj_any', 'x.txt')")
        page.wait_for_selector("#scrim.open", timeout=3000)
        page.wait_for_function("() => { const b=document.querySelector('#modalBody'); return b && b.textContent.includes('打不开'); }", timeout=3000)
        check("文件不存在" in page.inner_text("#modalBody"), "文件打不开时显示友好提示")
        page.unroute("**/api/projects/*/file*")
        page.keyboard.press("Escape")

        # 16b) Oopz 流式回复：SSE 端点逐段推（status→message→final），气泡显示最终内容
        if not page.query_selector("#xoPanel.open"):
            page.click("#xoFab")
        page.wait_for_selector("#xoPanel.open", timeout=3000)
        sse_body = ('data: {"type":"status","text":"正在查看项目…"}\n\n'
                    'data: {"type":"message","text":"你有 1 个项目"}\n\n'
                    'data: {"type":"final","text":"你有 1 个项目：咖啡店"}\n\n'
                    'data: {"type":"done"}\n\n')
        page.route("**/api/message/stream", lambda route: route.fulfill(
            status=200, content_type="text/event-stream", body=sse_body))
        page.fill("#xoInput", "有什么项目")
        page.click("#xoSend")
        page.wait_for_function("() => document.querySelector('#xoScroll') && document.querySelector('#xoScroll').textContent.includes('咖啡店')", timeout=5000)
        check("咖啡店" in page.inner_text("#xoScroll"), "Oopz 流式回复气泡显示最终内容")
        page.unroute("**/api/message/stream")

        # 17) Oopz 请求失败 → 结构化恢复卡（不卡在"思考中"，不暴露原始 HTTP/响应体）。
        # stream 与回退端点都 stub 500（glob `**/api/message**` 同时盖 /api/message 与 /api/message/stream）
        page.route("**/api/message**", lambda route: route.fulfill(status=500, content_type="text/plain", body="boom"))
        page.fill("#xoInput", "在吗")
        page.click("#xoSend")
        page.wait_for_selector("#xoScroll .xo-recovery", timeout=5000)
        recovery_txt = page.inner_text("#xoScroll .xo-recovery")
        check("暂时无法连接 Operra" in recovery_txt and "重试" in recovery_txt,
              "Oopz 请求失败显示结构化恢复卡")
        check("HTTP" not in recovery_txt and "500" not in recovery_txt and "boom" not in recovery_txt,
              "Oopz 恢复卡不暴露原始 HTTP 错误")
        page.unroute("**/api/message**")

        # 18) 卡片级删除——任务：项目页任务卡上的 ✕ → 确认 → 卡片就地消失（不进详情页）
        page.goto(f"{BASE}/#/p/{DEL_PID}", wait_until="networkidle"); page.reload(wait_until="networkidle")
        page.wait_for_selector(".tabs", timeout=5000)
        page.click("button.tab[data-tab=work]"); page.wait_for_timeout(250)
        page.click("details.work-disclosure[data-work-section=tasks] > summary")
        tcard = page.locator(".grid .card:not(.card-new)").first
        check(tcard.locator(".card-del").count() > 0, "任务卡上有删除入口（✕）")
        tcard.locator(".card-del").click()                          # stopPropagation：开弹窗而非进详情
        page.wait_for_selector("#scrim.open .btn-danger", timeout=3000)
        check("回收站" in page.inner_text(".modal") and "可" in page.inner_text(".modal"),
              "卡片删任务明确进入可恢复回收站")
        page.click("#scrim.open .btn-danger")
        page.wait_for_timeout(500)
        check(page.evaluate("() => location.hash") == f"#/p/{DEL_PID}", "卡片删任务后仍在项目页（没进详情）")
        check("可删除测试任务" not in page.inner_text("#app"), "卡片删除后任务就地消失")

        # 19) 卷轴级删除——项目：首页卷轴头上的 ✕ → 确认 → 就地消失
        page.goto(BASE + "/", wait_until="networkidle"); page.wait_for_timeout(400)
        pscroll = page.locator(".project-tile", has_text="可删除测试项目").first
        check(pscroll.locator(".scroll-del").count() > 0, "项目卡上有删除入口（✕）")
        pscroll.locator(".scroll-del").click()
        page.wait_for_selector("#scrim.open .btn-danger", timeout=3000)
        check("GitHub" in page.inner_text(".modal"), "删项目确认说明远程仓库不受影响")
        page.click("#scrim.open .btn-danger")
        page.wait_for_timeout(500)
        check("可删除测试项目" not in page.inner_text("#app"), "删除后项目从首页消失")
        # 详情页也仍保留删除入口（冗余但有用）——存活项目上做个存在性检查
        page.goto(f"{BASE}/#/p/{EMPTY_PID}", wait_until="networkidle"); page.wait_for_timeout(300)
        check(page.query_selector(".proj-head .btn-danger-link") is not None, "项目详情页仍有删除入口")

        # 20) 一键反馈（支柱②，ADR-107 移进设置作一级项）：⚙ 设置 → 旁侧切到「反馈」→ 填写提交
        page.goto(BASE, wait_until="networkidle"); page.wait_for_timeout(300)
        page.click(".topbar .tb-btn.icon[aria-label='设置']")
        page.wait_for_selector("#scrim.open .settings-shell", timeout=3000)
        page.click(".settings-nav-item:has-text('反馈')")
        page.wait_for_selector("#scrim.open .fb-seg", timeout=3000)
        check(page.query_selector_all(".fb-seg-i").__len__() == 3, "反馈弹窗有报错/建议/不顺手三类")
        check(page.is_checked("#fbLogs"), "默认勾选「附带日志」")
        # 这里只验证前端提交体验，避免 fixture 中的 GitHub PAT 把 E2E 文案投递到真实反馈仓。
        page.route("**/api/feedback", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body='{"ok":true,"id":"fb_e2e","forwarded":false,"queued":true,"delivery_ready":false}'))
        page.fill("#fbText", "删除确认弹窗很贴心，但希望能撤销")
        page.click("#fbSend")
        page.wait_for_function("() => { const t=document.querySelector('#toasts'); return t && t.textContent.includes('已提交'); }", timeout=4000)
        check("已提交" in page.inner_text("#toasts"), "反馈提交成功并致谢")
        check(page.query_selector("#scrim.open") is None, "提交后反馈弹窗关闭")
        # 版本端点可用（自更新基准）
        ver = page.evaluate("async () => (await (await fetch('/api/version')).json()).version")
        check(bool(ver) and ver.count(".") == 2, f"版本端点返回语义化版本: {ver}")
        # 实时能力快照：只读当前连接/引擎/产品边界，不返回任何密钥值。
        caps = page.evaluate("async () => await (await fetch('/api/capabilities')).json()")
        caps_blob = _json.dumps(caps, ensure_ascii=False).lower()
        check(caps.get("authoritative") is True and bool(caps.get("capability_version")),
              "能力快照带权威标记与版本")
        check((caps.get("engines") or {}).get("task_runtime") == "cloud_qca"
              and (caps.get("engines") or {}).get("supported_task_runtimes") == ["cloud_qca"]
              and "artifact_apply" in (caps.get("boundaries") or {}),
              "能力快照明确 QCA 任务运行时与产品边界")
        check("github_pat_" not in caps_blob and "pt-e2e" not in caps_blob and "authorization" not in caps_blob,
              "能力快照不包含 Token/Authorization")

        # 中英切换：设置里切 English → 顶栏/tab 变英文 → 切回中文
        page.goto(BASE, wait_until="networkidle")
        # 清掉前面测试留下的会话历史，让工作台问候语（空线程才显）能出现
        # （ADR-110 后服务端也存会话 → 一并 stub 成空，否则线程被服务端恢复、问候语不出现）
        page.route("**/api/chat*", lambda r: r.fulfill(
            status=200, content_type="application/json", body='{"messages": [], "ok": true}'))
        page.evaluate("() => { localStorage.setItem('operra_lang','en'); localStorage.removeItem('operra_xo_threads'); }")
        page.reload(wait_until="networkidle"); page.wait_for_timeout(400)
        check(page.get_attribute(".proj-add", "title") == "New project", "切英文后首页「＋」提示 → New project")
        check("whole team" in page.inner_text(".brand .slogan"), "英文模式 slogan 仍是英文")
        # Oopz 交互浮窗内容也跟随切换：打开后问候语为英文
        page.evaluate("() => toggleXo()"); page.wait_for_timeout(300)
        check("Ask me about progress" in page.inner_text("#xoScroll"), "交互浮窗问候语切英文")
        # 开着浮窗切回中文 → 问候语即时变中文（不残留旧语言）
        page.evaluate("() => setLang('zh')"); page.wait_for_timeout(300)
        check("跟我说就行" in page.inner_text("#xoScroll"), "交互浮窗开着时切回中文，问候语即时重译")
        check("whole team" in page.inner_text(".brand .slogan"), "中文模式 slogan 仍固化英文")
        page.evaluate("() => setLang('en')"); page.wait_for_timeout(200)
        # 进项目看 tab 英文（卷轴展开→进入项目）
        page.wait_for_selector(".project-tile", timeout=8000)
        page.query_selector(".project-tile").click()
        page.wait_for_selector(".tabs", timeout=5000)
        tabs_en = page.inner_text(".tabs")
        check("Work" in tabs_en and "Automation" in tabs_en and "任务" not in tabs_en, "切英文后项目导航全英文")
        # 切回中文
        page.evaluate("() => { localStorage.setItem('operra_lang','zh'); }")
        page.goto(BASE, wait_until="networkidle"); page.wait_for_timeout(300)
        page.wait_for_selector(".proj-add", timeout=4000)
        check(page.get_attribute(".proj-add", "title") == "新建项目", "切回中文")

        # 竖屏/紧凑窗口：结构必须重排，不得把桌面双栏压窄。
        portrait = browser.new_page(viewport={"width": 900, "height": 1400})
        portrait_errors = []
        portrait.on("console", lambda m: portrait_errors.append(m.text) if m.type == "error" else None)
        portrait.on("pageerror", lambda e: portrait_errors.append(str(e)))
        portrait.add_init_script("localStorage.setItem('operra_theme','light')")
        portrait.goto(BASE, wait_until="networkidle")
        portrait.wait_for_selector(".project-grid", timeout=5000)
        responsive_projects = portrait.evaluate(
            "async () => await (await fetch('/api/projects?workspace_id=ws_default')).json()")
        responsive_project = next(x for x in responsive_projects if x["name"] == "咖啡店")
        responsive_project_id = responsive_project["id"]
        check(not portrait.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1"),
              "900px 竖屏首页无水平溢出")
        portrait.goto(BASE + "/#/p/" + responsive_project_id, wait_until="networkidle")
        portrait.wait_for_selector(".work-columns", timeout=5000)
        check(portrait.evaluate("() => { const c=[...document.querySelectorAll('.work-disclosure')];"
                                " return c.length === 3 && c.every(x => !x.open)"
                                " && c[1].getBoundingClientRect().top > c[0].getBoundingClientRect().bottom; }"),
              "900px 竖屏项目页信息区纵向排列且默认折叠")
        responsive_detail = portrait.evaluate(
            f"async () => await (await fetch('/api/projects/{responsive_project_id}')).json()")
        responsive_task = next(x for x in responsive_detail["tasks"] if "落地页" in x["title"])
        portrait.goto(BASE + "/#/t/" + responsive_task["id"], wait_until="networkidle")
        portrait.wait_for_selector("#taskSplit", timeout=5000)
        check(portrait.get_attribute("#taskSplit", "data-layout") == "chat"
              and portrait.is_visible(".task-view-switch"),
              "900px 竖屏任务页默认单对话面板")
        check(portrait.evaluate("() => getComputedStyle(document.getElementById('taskChatCol')).display !== 'none'"
                                " && getComputedStyle(document.getElementById('taskFilesCol')).display === 'none'"),
              "竖屏不同时挤压对话与文件栏")
        portrait.click("[data-task-view='files']")
        portrait.wait_for_function(
            "() => document.getElementById('taskSplit').dataset.layout === 'files'", timeout=3000)
        check(portrait.evaluate("() => getComputedStyle(document.getElementById('taskFilesCol')).display !== 'none'"
                                " && getComputedStyle(document.getElementById('taskChatCol')).display === 'none'"),
              "竖屏可在文件与对话之间切换")
        check(not portrait.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1"),
              "900px 竖屏任务页无水平溢出")
        check(not portrait_errors, f"竖屏响应式回归无控制台错误: {portrait_errors}")
        portrait.close()

        compact = browser.new_page(viewport={"width": 390, "height": 844})
        compact.goto(BASE, wait_until="networkidle")
        compact.wait_for_selector(".project-grid", timeout=5000)
        compact_cards = compact.query_selector_all(".project-tile")
        check(len(compact_cards) >= 2
              and compact_cards[1].bounding_box()["y"] > compact_cards[0].bounding_box()["y"],
              "390px 紧凑屏首页项目收为单列")
        check(not compact.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1"),
              "390px 紧凑屏无水平溢出")
        compact.click('button[aria-label="设置"]')
        compact.wait_for_selector(".settings-shell", timeout=4000)
        check(compact.evaluate("() => { const m=document.querySelector('.settings-mode .modal').getBoundingClientRect(); const n=document.querySelector('.settings-nav').getBoundingClientRect(); const d=document.querySelector('.settings-detail').getBoundingClientRect(); return Math.abs(m.width-innerWidth)<1 && Math.abs(n.right-d.left)<1 && d.width>0; }"),
              "390px 设置保持贴边双栏且二级内容位于旁侧")
        check(not compact.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1"),
              "390px 设置无水平溢出")
        compact.close()

        browser.close()
finally:
    srv.terminate()
    try:
        srv.wait(timeout=5)
    except Exception:
        srv.kill()
    try:
        os.remove(E2E_DB)
    except Exception:
        pass

print("\n" + ("🎉 全部通过" if not errors else f"⚠️ {len(errors)} 项失败: {errors}"))
sys.exit(1 if errors else 0)
