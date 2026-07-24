/* Operra 前端 —— 原生 JS、零构建。三层下钻：项目墙 → 项目 → 任务。Oopz 永久浮窗。 */
const $ = (s, r = document) => r.querySelector(s);
const app = $('#app');
const WS = 'ws_default';

/* ---------- i18n（中英切换）：默认中文；t('中文') 在英文下查表，查不到回退中文 ---------- */
let LANG = localStorage.getItem('operra_lang') || 'zh';
const THEME_KEY = 'operra_theme';
const THEME_MODES = ['system', 'light', 'dark'];
const _themeMedia = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
function themeMode() {
  const saved = localStorage.getItem(THEME_KEY) || document.documentElement.dataset.themeMode || 'system';
  return THEME_MODES.includes(saved) ? saved : 'system';
}
function resolvedTheme(mode = themeMode()) {
  return mode === 'system' ? ((_themeMedia && _themeMedia.matches) ? 'dark' : 'light') : mode;
}
function applyThemeMode(mode, persist = true) {
  const next = THEME_MODES.includes(mode) ? mode : 'system';
  if (persist) localStorage.setItem(THEME_KEY, next);
  document.documentElement.dataset.themeMode = next;
  document.documentElement.dataset.theme = resolvedTheme(next);
  document.querySelectorAll('[data-theme-choice]').forEach(btn => {
    const on = btn.dataset.themeChoice === next;
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-pressed', String(on));
  });
  const appearanceLabel = `${tr(next === 'system' ? '跟随系统' : next === 'light' ? '浅色' : '深色')} · ${LANG === 'en' ? 'EN' : '中文'}`;
  document.querySelectorAll('[data-settings-status="appearance"]').forEach(status => { status.textContent = appearanceLabel; });
}
function chooseTheme(mode) {
  applyThemeMode(mode);
  toast(tr('外观已更新'));
}
const I18N_EN = {
  // 顶栏 / 品牌
  '一个人，像一支团队。': 'Operate like a team of many.',
  '＋ 新建项目': '+ New project', '新建项目': 'New project', '呼出 Oopz': 'Open Oopz', '设置': 'Settings',
  'Operra 如何运作': 'How Operra works', '关于 Operra': 'About Operra',
  '有更新': 'Update', '有新版本可用': 'A new version is available',
  '版本与更新': 'Version & updates', '当前版本': 'Current version', '检查更新': 'Check for updates',
  '已经是最新版': 'You are up to date', '发现新版本': 'New version available',
  '开源源码版': 'Open-source edition', '从官方 GitHub 仓库获取更新': 'Get updates from the official GitHub repository',
  '打开官方仓库': 'Open official repository',
  '暂时无法检查更新': 'Could not check for updates',
  '了解产品价值、运行方式与 File-System-Based 理念。': 'Learn the product value, operating model, and File-System-Based philosophy.',
  '打开产品说明': 'Open product guide', '产品说明': 'Product guide', '目录': 'Contents',
  '回首页': 'Home', '设置（GitHub）': 'Settings (GitHub)', '关闭': 'Close',
  '帮你把活儿张罗明白': 'Keeping things moving for you',
  '对 Oopz 说…': 'Talk to Oopz…', '说下一步怎么做…': 'Tell it what to do next…',
  '发送': 'Send', '收起': 'Collapse', '换头像': 'Change avatar', '点击换头像': 'Click to change avatar',
  // 通用
  '项目': 'Projects', '任务': 'Tasks', '文件': 'Files', '定时': 'Schedules', '对话': 'Conversation', '任务视图': 'Task view',
  '连接器': 'Connectors', '技能': 'Skills', '凭证': 'Credentials',
  '工作台': 'Work', '自动化': 'Automation', '项目能力': 'Project capabilities',
  '所有项目': 'All projects', '继续工作': 'Continue', '成果时间线': 'Outcome timeline',
  '最近成果': 'Latest outcome', '可拿走的成果': 'Deliverables', '项目沉淀': 'Project memory',
  '云端自动化': 'Cloud automation', '添加计划': 'Add schedule', '下次云端运行': 'Next cloud run',
  '正在进行': 'In progress', '成果已就绪': 'Outcome ready', '成果待确认': 'Outcome needs verification',
  '交付物未登记': 'Deliverable not registered', '打开交付物': 'Open deliverable', '继续迭代': 'Continue iterating',
  '找到了本任务文件，但尚未登记为交付物': 'Files from this task were found, but none is registered as a deliverable',
  '项目文件已经刷新。请检查文件，并让任务明确登记最终交付物。': 'Project files are up to date. Review them and ask the task to register the final deliverable explicitly.',
  '还没有可验证的交付物': 'No verifiable deliverable yet',
  '右侧仓库的“已同步”只表示文件列表已刷新，不代表本任务的交付物已登记。': '“Synced” in the repository pane only means the file list is up to date; it does not mean this task has a registered deliverable.',
  '当前一轮': 'Current run', '较早的运行记录': 'Earlier runs', '按需展开': 'Expand when needed',
  '添加': 'Add', '+ 添加': '+ Add', '删除': 'Delete', '保存': 'Save', '取消': 'Cancel',
  '绑定': 'Bind', '同步': 'Sync', '暂停': 'Pause', '启用': 'Enable', '立即': 'Run now',
  '已添加': 'Added', '已删除': 'Deleted', '已更新': 'Updated', '删除失败': 'Delete failed',
  '添加失败': 'Add failed', '保存失败': 'Save failed', '操作失败': 'Action failed',
  // 项目页
  '项目不存在': 'Project not found', '任务不存在': 'Task not found',
  '未绑定 GitHub 仓库（任务在仓库里跑，需先绑定）': 'No GitHub repo bound (tasks run in the repo — bind one first)',
  '新建任务': 'New task',
  '执行模型': 'Model',
  '创建后不可更换': 'Locked after creation',
  '模型': 'Model',
  '还没有任务': 'No tasks yet', '新建一个，让任务运行时在这个项目文件夹里干活。': 'Create one — it runs in this project folder.',
  '项目文件夹还是空的': 'Project folder is empty', '任务跑完后产物会出现在这里。': 'Deliverables show up here after tasks finish.',
  // 资源/技能/凭证
  '连接外部工具或数据源，任务执行时自动接入': 'Connect external tools / data sources, auto-attached at run time',
  '还没有连接器': 'No connectors yet',
  '点「添加」或跟 Oopz 说「给这个项目加 xxx 连接器」。': 'Click Add, or tell Oopz “add an xxx connector to this project”.',
  '可复用的做事方法，任务会按需取用；点名字可编辑': 'Reusable know-how, used on demand; click a name to edit',
  '还没有技能': 'No skills yet',
  '点「添加」或跟 Oopz 说「给这个项目加一个技能」。': 'Click Add, or tell Oopz “add a skill to this project”.',
  'API key / token，脱敏存本地，任务执行时安全注入': 'API key / token, masked & stored locally, injected at run time',
  '还没有凭证': 'No credentials yet',
  // 定时任务
  '让这个项目按时自动派任务（如每天出日报、每周一出周报）': 'Auto-dispatch tasks on a schedule (daily report, weekly report, …)',
  '由 QCA 云端调度；Operra 关闭时仍会运行，打开后自动同步记录。': 'Scheduled by QCA Cloud; runs continue while Operra is closed and sync when it opens.',
  '云端运行': 'Cloud run', '同步异常': 'Sync issue',
  '还没有定时任务': 'No schedules yet', '点「添加」让它按时自动跑，比如每周一早上出一份周报。': 'Click Add to run it on a schedule, e.g. a weekly report every Monday.',
  '添加定时任务': 'Add schedule', '每次要做什么': 'What to do each time', '多久一次': 'How often',
  '每天': 'Daily', '每周': 'Weekly', '每隔一段': 'Interval', '星期几': 'Weekday', '时间': 'Time',
  '间隔（分钟）': 'Interval (minutes)', '定时任务已设': 'Schedule set', '已立即派出一次': 'Dispatched once now',
  '已启用': 'Enabled', '已暂停': 'Paused',
  '运行方式': 'Run mode', '每次新建 Task': 'Create a new Task each run', '持续同一成果': 'Maintain one outcome continuously',
  '目标交付物路径': 'Target deliverable path', '如：reports/weekly.md': 'e.g. reports/weekly.md',
  '持续模式会围绕同一成果和路径迭代；每次云端运行从仓库项目大脑恢复上下文。': 'Continuous mode evolves the same deliverable and path; each cloud run restores context from the repository brain.',
  '每次新任务': 'New Task each run', '运行记录': 'Run history', '新建': 'Created', '续跑': 'Continued',
  '已排入当前轮次之后': 'Queued after current run', '已跳过（等待用户）': 'Skipped (waiting for user)', '失败': 'Failed',
  '本轮已跳过：Task 正在等待用户': 'Skipped: the Task is waiting for you',
  '设为自动运行': 'Automate this Task',
  '最近成果': 'Latest outcome', '还没有成果': 'No outcome yet',
  // 任务页
  '目标': 'Goal', '进展': 'Progress', '产物': 'Deliverables', '追加指令': 'Add instruction',
  '继续给这个任务追加指令 / 反馈…': 'Add an instruction / feedback to this task…',
  '还没有执行记录。': 'No activity yet.', '还没有产物。': 'No deliverables yet.',
  'GitHub 已通过环境变量连接（开发模式）': 'GitHub connected via environment variable (dev mode).',
  '运行 Token 已通过环境变量连接（开发模式）': 'Run token connected via environment variable (dev mode).',
  '打断': 'Stop', '正在停下…': 'Stopping…', '未能打断': "Couldn't stop",
  '已排队 · 本轮结束后执行': 'Queued · runs after this turn', ' 个文件到项目仓库': ' file(s) to the repo',
  '（我刚上传了文件到仓库 inputs/ 目录：': '(I just uploaded files to the repo inputs/ directory: ',
  '下载': 'Download', '大文件产物': 'Large artifacts',
  '（我刚上传了文件到项目仓库：': '(I just uploaded files to the project repo: ',
  '（inputs/ 目录）': ' (inputs/ directory)',
  // 弹窗 / 新建
  '项目名': 'Project name', '目标（一句话）': 'Goal (one line)', '创建并绑定': 'Create & bind',
  '换个头像': 'Change avatar', '头像（一个 emoji 或颜文字）': 'Avatar (an emoji or kaomoji)',
  '头像已更新': 'Avatar updated', '已恢复默认': 'Reset to default',
  '下次': 'Next', '立即跑一次': 'Run once now',
  '点「添加」接一个外部工具/数据源（远程 MCP 地址）。': 'Click Add to connect an external tool/data source (a remote MCP URL).',
  '点「添加」写一个做事方法，之后的任务会自动带上它。': 'Click Add to write a how-to; future tasks will pick it up automatically.',
  '点「添加」存一个 API key，任务里就能用（如 OPENAI_API_KEY）。': 'Click Add to store an API key (e.g. OPENAI_API_KEY) for tasks to use.',
  '未配置 PAT': 'No PAT set', '去填': 'Set it', '去设置': 'Open Settings',
  'GitHub 未连接': 'GitHub not connected', '去连接': 'Connect',
  '请先在设置中配置运行 Token': 'Please set the cloud run Token in Settings first',
  '请先在设置中配置运行 Token。': 'Please set the cloud run Token in Settings first.',
  '新建项目需要先连接 GitHub': 'Connect GitHub before creating a project',
  '去申请运行 Token': 'Get a run token', '查看申请步骤': 'How to apply',
  '（OAuth，推荐）': ' (OAuth, recommended)', '点「用 GitHub 一键连接」': 'click Connect with GitHub',
  '到': 'Go to', '还没连接 GitHub': 'GitHub is not connected yet',
  '高级：手动填 GitHub PAT': 'Advanced: paste a GitHub PAT',
  '粘贴 pt- 开头的 Token': 'Paste token starting with pt-',
  // 通用 / 加载 / 错误
  '加载…': 'Loading…', '加载项目…': 'Loading project…', '加载任务…': 'Loading task…', '加载中': 'Loading',
  '同步文件…': 'Syncing files…',
  '加载失败': 'Load failed', '网络异常，请稍后重试': 'Network error, please retry', '网络异常，请重试': 'Network error, retry',
  '刚刚': 'just now', ' 分钟前': ' min ago', ' 小时前': ' h ago', ' 天前': ' d ago',
  '项目不存在': 'Project not found', '还没有项目': 'No projects yet',
  '新建一个，或让右下角的Oopz 帮你建。': 'Create one, or ask Oopz (bottom-right) for help.',
  // 设置
  '云端执行': 'Cloud execution', '任务在云端执行，按用量计费。填入你的运行 Token。': 'Tasks run in the cloud, billed by usage. Enter your run token.',
  '云端运行 Token': 'Cloud run token', '粘贴你的运行 Token': 'Paste your run token', '已保存 ': 'Saved ', '（重填覆盖）': ' (re-enter to replace)',
  '更新运行 Token': 'Update run token', '保存运行 Token': 'Save run token', '运行 Token 已保存': 'Run token saved',
  '代码仓库 · GitHub': 'Code repo · GitHub', '用 GitHub 一键连接': 'Connect with GitHub', '— 或手动填 PAT —': '— or enter a PAT manually —',
  'GitHub PAT（工作区默认）': 'GitHub PAT (workspace default)', '更新 PAT': 'Update PAT', '保存 PAT': 'Save PAT',
  'GitHub PAT 已保存': 'GitHub PAT saved', '粘贴一个 PAT': 'Paste a PAT', 'GitHub 已连接 ✓': 'GitHub connected ✓', '启动失败': 'Failed to start',
  '语言已切换': 'Language switched',
  // 新建项目 / 绑定
  '项目名': 'Project name', '如：我的咖啡店': 'e.g. My coffee shop', '如：把单店做成线上能下单的小品牌': 'e.g. turn the shop into an online-ordering brand',
  '链接已有仓库': 'Link existing repo', 'Operra 帮我建': 'Let Operra create one', 'GitHub 仓库地址': 'GitHub repo URL',
  '项目级 GitHub PAT（可留空）': 'Project-level GitHub PAT (optional)', '可留空': 'optional',
  '高级：本项目单独用一个 PAT（默认用设置里的）': 'Advanced: use a separate PAT for this project',
  '请填项目名': 'Enter a project name', '创建失败': 'Create failed', '项目已创建并绑定仓库': 'Project created & repo bound', '项目已创建': 'Project created',
  '绑定 GitHub 仓库': 'Bind GitHub repo', '填一个 remote URL': 'Enter a remote URL', '绑定失败': 'Bind failed', '已建仓库并绑定': 'Repo created & bound', '已绑定': 'Bound',
  '同步中…': 'Syncing…', '已同步': 'Synced', '同步失败': 'Sync failed',
  '同步异常': 'Sync issue', '上次执行被服务重启打断，已自动收口。在下方输入框追加指令即可续跑。': 'Last run was interrupted by a restart. Add a follow-up in the box below to resume.',
  // 新建任务
  '要做什么': 'What to do', '先说个大概就行，下一步 AI 会帮你把需求理清': 'A rough idea is fine — next, AI helps clarify',
  '参考文件（可选 · ≤1MB · 文本类）': 'Reference file (optional · ≤1MB · text)', '下一步：让 AI 帮你理清': 'Next: let AI clarify',
  '你的回答 / 补充': 'Your answer / details', '回答上面的问题，帮 AI 把需求对齐…': 'Answer the questions above to align the request…',
  '创建并开始': 'Create & start', '说一下要做什么': 'Say what to do',
  '任务已创建，开始执行': 'Task created, starting', '文件超过 1MB': 'File over 1MB', '只支持文本类文件': 'Text files only',
  // 资源弹窗
  '名称': 'Name', '如：context7': 'e.g. context7', 'URL（远程 MCP 端点）': 'URL (remote MCP endpoint)',
  'Authorization 头（可选，鉴权用）': 'Authorization header (optional)', 'Bearer xxx 或留空': 'Bearer xxx or leave empty',
  '名称和 URL 都要填': 'Name and URL are required', '内容（怎么做这件事）': 'Content (how to do it)',
  '如：周报': 'e.g. Weekly report', '如：按公司模板汇总本周进展、风险、下周计划': "e.g. summarize this week's progress, risks, next-week plan",
  '手动填写': 'Write manually', '上传 zip 包': 'Upload zip', '技能包（.zip）': 'Skill package (.zip)',
  '选一个 .zip 技能包': 'Pick a .zip package', '只接受 .zip 文件': '.zip files only', '技能包超过 5MB': 'Package over 5MB', '上传失败': 'Upload failed', '已上传：': 'Uploaded: ',
  '名称和内容都要填': 'Name and content are required', '内容不能为空': 'Content cannot be empty',
  '名称（环境变量名）': 'Name (env var)', '值（脱敏存储）': 'Value (masked)', '如：OPENAI_API_KEY': 'e.g. OPENAI_API_KEY', '名称和值都要填': 'Name and value are required',
  '周一': 'Mon', '周二': 'Tue', '周三': 'Wed', '周四': 'Thu', '周五': 'Fri', '周六': 'Sat', '周日': 'Sun',
  '如：汇总本周运营数据，生成一份周报 weekly.md': 'e.g. summarize this week and write weekly.md', '填一下每次要做什么': 'Say what to do each time', '触发失败': 'Trigger failed',
  // 任务页 / Oopz
  '打开任务': 'Open task', '打开任务继续看': 'Open task to continue', '有未读进展': 'Unread updates',
  '已转给任务「': 'Handed off to task "', '」。后续回复在任务页查看。': '". Replies will appear on the task page.',
  '任务对话请在任务页进行': 'Chat about a task on its task page',
  '任务已结束，如需继续请新建任务': 'Task ended — create a new task to continue', '已收到': 'Got it', '未处理': 'Not handled',
  '复制': 'Copy', '已复制': 'Copied', '复制失败': 'Copy failed', '文件不存在': 'File not found', '路径不允许': 'Path not allowed', '无法读取': 'Cannot read',
  '我是Oopz。要查进度、建/取消任务、看项目，跟我说就行。': "I'm Oopz. Ask me about progress, create/cancel tasks, or browse projects.",
  '（没有返回）': '(no response)', '出错了：': 'Error: ', '请重试': 'please retry',
  // GitHub 连接 / 处理中 / 新建任务流程
  '正在向 GitHub 申请…': 'Requesting from GitHub…', '等待你在 GitHub 授权…': 'Waiting for your GitHub authorization…',
  '等待你在 GitHub 授权…可以关闭本页，Operra 重启后会继续等待。': 'Waiting for GitHub authorization… You may close this page; Operra will resume after restart.',
  '连接失败：': 'Connection failed: ', '处理中…': 'Processing…', '创建中…': 'Creating…', 'AI 正在理解…': 'AI is understanding…',
  '不补充，直接建': 'Create without details', '跳过，直接创建': 'Skip, create now', '创建中': 'Creating',
  '已选 ': 'Selected ', '文件 · ': 'File · ', '实时': 'Live', '重连中': 'Reconnecting',
  '加载失败（': 'Load failed (', '请求失败（': 'Request failed (', '如 ^-^ 或 😀': 'e.g. ^-^ or 😀',
  '留空 = 恢复成程序自动挑的表情': 'Leave empty = restore the auto-picked emoji', '有未查看的新进度': 'Has unseen progress',
  '项目级 PAT': 'project-level PAT', '思考中…': 'Thinking…',
  '打不开这个文件': "Can't open this file", '打开项目': 'Open project',
  '编辑 ': 'Edit ', '删除 ': 'Delete ', '查看文件 ': 'View file ', '打开任务 ': 'Open task ', '查看/编辑 ': 'View / edit ',
  '编辑连接器': 'Edit connector', '编辑凭证': 'Edit credential', '已设置 ••••（留空＝不改）': 'Set •••• (leave empty = keep)',
  '清除鉴权头': 'Clear auth header', '技能（zip 包）': 'Skill (zip package)', '重新上传覆盖': 'Re-upload to replace',
  '这是上传的 zip 技能包，正文在包内、按需加载。要更新就重新上传同名 zip 覆盖。': 'This is an uploaded zip skill package; its body lives in the package and loads on demand. To update, re-upload a zip with the same name to replace it.',
  '删除项目': 'Delete project', '删除任务': 'Delete task', '项目已删除': 'Project moved to Trash', '任务已删除': 'Task moved to Trash',
  '回收站': 'Trash', '恢复': 'Restore', '已恢复': 'Restored', '暂无已删除内容': 'Trash is empty',
  '反馈': 'Feedback', '反馈 / 报告问题': 'Feedback / report a problem', '报错': 'Bug', '建议': 'Idea', '不顺手': 'Friction',
  '说说遇到了什么；越具体越好': 'Tell us what happened — the more specific the better',
  '附带最近运行日志（帮助诊断，密钥已自动打码）': 'Attach recent run logs (helps diagnosis; secrets auto-redacted)',
  '提交': 'Submit', '已提交，谢谢！': 'Submitted — thank you!', '说点什么再提交吧': 'Write something first', '提交失败': 'Submit failed',
  '已提交并安全保存在本机，正在转达维护者': 'Submitted and saved safely on this Mac; sending to the maintainer',
  '已提交并安全保存在本机；无需 GitHub 登录，连接恢复后会自动转达': 'Submitted and saved safely on this Mac; no GitHub login is required now, and it will be sent after the connection recovers',
  '无需 GitHub 登录：反馈会先安全保存在本机，网络或授权恢复后自动转达。': 'No GitHub login required: feedback is saved locally first and sent automatically when connectivity or authorization recovers.',
  '授权已结束，请重新发起 GitHub 连接。': 'Authorization ended. Please start GitHub connection again.',
  'Qoder 中国站': 'Qoder CN', 'Qoder 国际站': 'Qoder International',
  '反馈这个问题': 'Report this', '任务「': 'Task “', '」': '”', '报错：': 'error: ', '执行报错': 'execution error',
  '执行未成功': 'Task did not succeed', '执行被打断': 'Run interrupted', '提示': 'Notice',
  '需要你确认这一步': 'This step needs your confirmation', '在下方输入框回复即可继续。': 'Reply in the box below to continue.',
  '来自仓库 skills/ 文件': 'From the repo skills/ folder',
  // 后端动态 note/message 的精确映射（UX-10，配合 trApi）
  '收到，继续执行。': 'Got it — continuing.', '收到，按你的反馈继续。': 'Got it — continuing with your feedback.',
  '正在执行中，已记下，本轮完成后接着执行。': "It's running — noted; will pick this up after the current round.",
  '收到，接着这个任务继续干。': 'Got it — continuing this task.',
  '当前没有在执行，无需打断。': 'Nothing is running — no need to stop.',
  '未绑定仓库': 'No repository bound', '未配置 GitHub PAT（去设置填）': 'GitHub PAT not set (add it in Settings)',
  '已与远端同步': 'Synced with remote', '资源不存在': 'Resource not found',
  '请先在设置中配置 QCA PAT': 'Please set the cloud run Token in Settings first',
  '请先在设置中配置运行 Token': 'Please set the cloud run Token in Settings first',
  '定时任务要做什么？填个目标': 'What should the scheduled task do? Add a goal',
  '已提交并转达维护者，谢谢！': 'Submitted and forwarded to the maintainers — thank you!',
  '已提交并安全保存，正在尝试转达维护者': 'Submitted and saved safely; attempting to forward it to the maintainers',
  '项目文件在右侧图标栏——点文件夹图标即可展开。': 'Project files are in the icon rail on the right — click the folder icon to expand.',
  '已提交（已存本地，暂未能转达云端，之后会随日志一起带上）': 'Submitted (saved locally; could not forward to the cloud right now — it will be included with logs later)',
  '还没连接 GitHub：项目必须绑定仓库。可在下方直接粘贴 PAT，或先去': 'GitHub is not connected yet — every project is backed by a repo. Paste a PAT below, or open',
  '连接后再来。': 'to connect first.',
  '同步中…': 'Syncing…', '已同步': 'Synced', '已同步（缓存）': 'Synced (cached)',
  '2 分钟内已同步过，读缓存': 'Synced within the last 2 minutes; using cache', '同步失败': 'Sync failed',
  '提交中…': 'Submitting…',
  '删除资源': 'Delete resource', '删除后这个项目的任务里就用不到它了。': "After deletion this project's tasks can no longer use it.",
  '删除定时任务': 'Delete schedule', '删除后不再自动派这个任务。': 'It will no longer dispatch this task automatically.',
  '已配置': 'Configured', '未配置': 'Not set', '已连接': 'Connected', '未连接': 'Not connected',
  '已验证': 'Verified', '待验证': 'Not verified', '正在验证…': 'Verifying…',
  '凭证验证失败': 'Credential verification failed', '账号': 'Account', '个可用模型': ' available models',
  '工作台': 'Workspace', '打开文件': 'Open file', '没有打开的文件': 'No file open', '没有可预览的文件': 'No files to preview',
  '文件': 'Files', '文件目录': 'File directory', '双击文件打开预览': 'Double-click a file to preview', '预览': 'Preview', '源码': 'Source', '双击打开': 'Double-click to open',
  '交付物': 'Deliverables', '项目文件': 'Project files', '项目大脑 · 高级': 'Project brain · Advanced',
  '来自任务': 'From task', '项目仓库': 'Project repository', '任务已登记': 'Registered by task',
  '任务结果中提及': 'Mentioned in task result',
  '批注修改': 'Annotate change', '选中内容后批注': 'Select content, then annotate',
  '修改意见': 'Change request', '送回来源任务': 'Send to source task',
  '先在预览里选中一段内容': 'Select a passage in the preview first',
  '这个文件还没有可追溯的来源任务': 'This file has no traceable source task yet',
  '批注已送回任务': 'Annotation sent back to task',
  '说清楚希望这段怎么改，其他部分会保持不动': 'Describe how this passage should change; everything else stays untouched',
  '请填写修改意见': 'Add a change request', '提交失败': 'Could not submit',
  '新会话': 'New chat', '新建会话': 'New chat', '搜索会话': 'Search chats', '归档': 'Archive', '已归档': 'Archived',
  '查看归档': 'View archived', '返回当前会话': 'Back to active chats', '恢复': 'Restore', '重命名': 'Rename',
  '会话记忆': 'Chat memory', '编辑会话记忆': 'Edit chat memory', '保存记忆': 'Save memory',
  '这段记忆会在长会话压缩或新一轮对话时提供给Oopz，你可以随时修改。': 'This memory is provided to Oopz after long-chat compaction and on later turns. You can edit it anytime.',
  '已在交付目录': 'In deliverables folder', '已在项目仓库': 'In project repository',
  '还没有交付物': 'No deliverables yet', '任务完成后，可拿走的成果会集中出现在这里。': 'Usable outcomes will appear here when tasks finish.',
  '收起文件栏': 'Collapse files panel', '收起对话栏': 'Collapse chat panel', '点击展开': 'Click to expand',
  '任务产出文件后会出现在这里。': 'Files produced by the task will show up here.',
  '展开': 'Expand', '收起': 'Collapse', '这个格式不方便在浏览器里预览。': 'This format is not easy to preview in the browser.',
  '图片加载失败': 'Image failed to load', '仅显示前 500 行': 'Showing first 500 rows only',
  '进入项目': 'Open project', '执行中': 'Running', '已完成未读': 'Done, unread',
  '当前：': 'now: ', '正在执行中': 'running', '排队中': 'queued', '正在分诊': 'triaging',
  '待验收了，有结果可以看看': 'ready for review — there are results to look at', '在等你回应': 'waiting for you', '已完成': 'done', '出错了': 'errored',
  '有结果了，详情看任务进展': 'results are in — see Task progress for details', '已完成，详情看任务进展': 'done — see Task progress for details',
  '上传文件：': 'Uploaded: ', '当前没有可上传的项目': 'No project to upload to right now',
  '已上传 ': 'Uploaded ', ' 个文件到当前': ' file(s) to this ', '移除': 'Remove', '读取失败': 'Read failed',
  '想继续就在下方输入框直接说，让它换个做法。': 'To continue, just say so in the box below and have it try another approach.',
  '在「': 'In "', '」里跟我说，建任务 / 查进度 / 配工具都行。': '" — ask me to create tasks, check progress, or set up tools.',
  '项目、任务和产物会移到本地回收站，可从设置中恢复（GitHub 远程仓库不受影响）。': 'The project, tasks, and artifacts will move to local Trash and can be restored in Settings (the GitHub remote is unaffected).',
  '任务的执行记录与产物会移到本地回收站，可从设置中恢复。': "The task's execution records and artifacts will move to local Trash and can be restored in Settings.",
  '（有新进度）': ' (new progress)',
  '给这个任务追加指令，会接到它的连续会话上。': 'Add an instruction to this task; it continues the same session.',
  '执行中追加→本轮跑完接着执行；待验收时=改稿；需要你时=回答它的问题。': 'Add while running → it picks it up after this round; for review = revise; when it needs you = answer its question.',
  // 外观 / 语言
  '语言': 'Language', '外观与语言': 'Appearance & language', '外观': 'Appearance',
  '跟随系统': 'System', '浅色': 'Light', '深色': 'Dark', '外观已更新': 'Appearance updated',
  '查看全部历史': 'View all history',
  '版本历史': 'Version history', '版本历史 · ': 'Version history · ', '历史版本 · ': 'Past version · ',
  '当前文件 · ': 'Current file · ', '当前文件': 'Current file', '工作副本': 'Working copy',
  '保存的版本': 'Saved version', '加载版本…': 'Loading versions…', '还没有版本记录': 'No version history yet',
  '版本来自项目仓库；当前文件始终排在最前。': 'Versions come from the project repository; the current file is always first.',
  '无法读取版本历史': 'Could not read version history', '无法读取这个版本': 'Could not read this version',
  '这个版本无法在线预览': 'This version cannot be previewed here', '返回版本历史': 'Back to version history',
  '打开当前文件': 'Open current file', '项目大脑变更': 'Project brain changes',
  '查看 Operra 自动学到了什么，并可安全撤销': 'See what Operra learned automatically and safely undo it',
  '来源任务': 'Source Task', '系统自动沉淀': 'Saved automatically', '已撤销': 'Undone', '使用中': 'In use',
  '撤销这次学习': 'Undo this learning', '还没有自动沉淀记录': 'No automatic learning yet',
  '撤销': 'Undo', '只会恢复这次写入前的内容；如果文件后来又被修改，Operra 会停止操作。': 'Only this write is reverted. If the file changed later, Operra will stop safely.',
  '撤销失败': 'Undo failed', '已撤销这次学习': 'Learning undone',
};
function tr(s) { return LANG === 'en' ? (I18N_EN[s] || s) : s; }
// 后端动态 message/note 的英文映射（UX-10）：先精确命中字典，再按前缀匹配常见错误文案；没命中原样显示
const API_MSG_EN = [
  [/^GitHub 权限不足/, 'GitHub permission denied: the PAT needs read/write access to this repo (fine-grained PATs must select it).'],
  [/^GitHub 需要 SSO/, 'GitHub SSO authorization required — open the PAT in GitHub Settings and authorize the organization.'],
  [/^GitHub 凭证无效/, 'GitHub credentials are invalid or expired — reconnect or update the PAT in Settings.'],
  [/^本地与远端有冲突/, 'Local and remote have conflicts that cannot be auto-merged. Resolve the repo conflicts, then sync again.'],
  [/^远端有比你更新的提交/, 'The remote has newer commits; auto-merge still could not push. Sync from the project page first.'],
  [/^派活前无法与 GitHub 同步/, 'Could not sync with GitHub before dispatch — use Sync on the project page, then add an instruction to continue.'],
  [/^网络连接 GitHub 失败/, 'Could not reach GitHub — please try again later.'],
  [/^找不到该仓库/, 'Repository not found: check the URL, or whether the PAT can access it.'],
  [/^GitHub 拒绝了该操作/, 'GitHub rejected the operation (403) — check PAT permissions or OAuth scope.'],
  [/^该仓库名已被占用/, 'That repository name is already taken — try another English hyphenated name.'],
  [/^任务看起来结束了/, 'The task appears to have finished without a usable result (the cloud may be temporarily unavailable). Add an instruction to retry, or expand the files panel to check the repo for new files.'],
  [/^模型回复异常/, 'The model reply was corrupted and automatic retries failed. Add an instruction to continue with a different approach.'],
  [/^云端执行被意外中断/, 'Cloud execution was interrupted unexpectedly and retries failed. Add an instruction to resume.'],
  [/^执行后端多次重试仍不可用/, 'The execution backend stayed unavailable after retries; the task is on hold. Add an instruction later to retry.'],
  [/^自动建仓库失败/, 'Automatic repo creation failed — check the PAT and try again.'],
];
function trApi(s) {
  if (!s) return '';
  if (LANG !== 'en') return s;
  if (I18N_EN[s]) return I18N_EN[s];
  const hit = API_MSG_EN.find(([re]) => re.test(s));
  return hit ? hit[1] : s;
}
function setLang(l) {
  LANG = l; localStorage.setItem('operra_lang', l);
  document.documentElement.lang = (l === 'en' ? 'en' : 'zh');
  applyStaticI18n();
  if (typeof route === 'function') route();
  if (typeof _xoOpen !== 'undefined' && _xoOpen && typeof renderXo === 'function') renderXo();  // 交互浮窗开着时也跟着切语言
}
function applyStaticI18n() {
  document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = tr(el.getAttribute('data-i18n')); });
  document.querySelectorAll('[data-i18n-ph]').forEach(el => { el.setAttribute('placeholder', tr(el.getAttribute('data-i18n-ph'))); });
}

async function getJSON(u) {
  let r;
  try { r = await fetch(u); } catch (_) { throw new Error(tr('网络异常，请稍后重试')); }
  let data = null;
  try { data = await r.json(); } catch (_) {}
  if (!r.ok) {
    if (data && data.error) return data;          // 带 {error} 的响应体交回调用方处理（如 任务/项目不存在）
    throw new Error(tr('加载失败（') + r.status + '）');
  }
  return data;
}
async function postJSON(u, b) {
  // 永不抛出、永不假成功：HTTP 非 2xx 或网络异常都归一成 {error, message}，调用方统一查 r.error
  try {
    const r = await fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
    let data = {};
    try { data = await r.json(); } catch (_) { data = {}; }
    if (!r.ok && !(data && data.error)) data = { error: true, message: (data && data.message) || (tr('请求失败（') + r.status + '）') };
    return data;
  } catch (_) {
    return { error: true, message: tr('网络异常，请重试') };
  }
}
async function putJSON(u, b) {   // 二次更新资源（PUT），归一化同 postJSON
  try {
    const r = await fetch(u, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
    let data = {};
    try { data = await r.json(); } catch (_) { data = {}; }
    if (!r.ok && !(data && data.error)) data = { error: true, message: (data && data.message) || (tr('请求失败（') + r.status + '）') };
    return data;
  } catch (_) {
    return { error: true, message: tr('网络异常，请重试') };
  }
}
async function patchJSON(u, b) {
  try {
    const r = await fetch(u, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
    let data = {}; try { data = await r.json(); } catch (_) {}
    if (!r.ok && !(data && data.error)) data = { error: true, message: tr('请求失败（') + r.status + '）' };
    return data;
  } catch (_) { return { error: true, message: tr('网络异常，请重试') }; }
}
function esc(s) { return (s == null ? '' : String(s)).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
/* 空态：克制的排版块（无 emoji 装饰，Zen Flow 纸面留白）。title 已是可信 HTML/文本，hint 同。 */
function emptyBox(title, hint = '', attr = '') { return `<div class="empty"${attr}><div class="et">${title}</div>${hint ? `<div class="muted" style="margin-top:6px">${hint}</div>` : ''}</div>`; }
// 加载态：role="status"（隐含 live region）让读屏器播报"加载中"，spinner 仅装饰
function loadingBox(label = '') {
  const al = label ? '' : ` aria-label="${tr('加载中')}"`;
  return `<div class="loading" role="status"${al}><span class="spin"></span>${label ? ' ' + esc(label) : ''}</div>`;
}
function toast(m) {
  const t = document.createElement('div'); t.className = 'toast'; t.textContent = m;
  $('#toasts').appendChild(t); setTimeout(() => t.remove(), 2600);
}
function _toDate(ts) {
  if (!ts) return null;
  const d = (typeof ts === 'number') ? new Date(ts * (ts < 1e12 ? 1000 : 1)) : new Date(ts);
  return isNaN(d.getTime()) ? null : d;
}
function tfmt(ts) {
  const d = _toDate(ts);
  return d ? d.toLocaleString(LANG === 'en' ? 'en-US' : 'zh-CN', { hour12: false, month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
}
// 相对时间，更易扫读；超过 7 天回退绝对日期。绝对时间保留在 title 提示里
function tago(ts) {
  const d = _toDate(ts); if (!d) return '';
  const s = Math.floor((Date.now() - d.getTime()) / 1000);
  if (s < 0) return tfmt(ts);
  if (s < 60) return tr('刚刚');
  if (s < 3600) return Math.floor(s / 60) + tr(' 分钟前');
  if (s < 86400) return Math.floor(s / 3600) + tr(' 小时前');
  if (s < 604800) return Math.floor(s / 86400) + tr(' 天前');
  return tfmt(ts);
}
// 人类可读文件大小
function fmtBytes(n) {
  n = +n || 0;
  if (n < 1024) return n + ' B';
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1048576).toFixed(1) + ' MB';
}

/* 外观由语义色 Token 驱动，支持跟随系统 / 浅色 / 深色。 */

function ctotal(counts) { return Object.values(counts || {}).reduce((a, b) => a + b, 0); }   // counts = bucket→n

/* ---------- router ---------- */
let stream = null;
let _streamReconnectTimer = null;
function clearStreamReconnect() {
  if (_streamReconnectTimer) { clearTimeout(_streamReconnectTimer); _streamReconnectTimer = null; }
}
function go(h) { location.hash = h; }
function closeStream() { clearStreamReconnect(); if (stream) { stream.close(); stream = null; } }
window.addEventListener('hashchange', route);
window.addEventListener('DOMContentLoaded', () => {
  document.documentElement.lang = (LANG === 'en' ? 'en' : 'zh');
  applyThemeMode(themeMode(), false);
  if (_themeMedia) {
    const syncTheme = () => { if (themeMode() === 'system') applyThemeMode('system', false); };
    if (_themeMedia.addEventListener) _themeMedia.addEventListener('change', syncTheme);
    else if (_themeMedia.addListener) _themeMedia.addListener(syncTheme);
  }
  applyStaticI18n();
  _xoMigrate118();      // ADR-118：清 localStorage 里的任务线程 + 伪项目项
  _xoLoadThreads();     // 还原会话历史（本地缓存秒开）
  _xoReconcileProjects(); // 对照服务端项目列表剔除脏 ctx
  _xoPullServer(_xoCtx);  // 服务端为真：缓存空则从 .operra/chat.json 恢复（ADR-110）
  _xoApplyFab();          // 还原 FAB 位置（夹在屏内，拖丢也能回来）
  makeFabDraggable();     // FAB 可拖；没拖动＝点击开浮窗
  makeHeadDraggable();    // 浮窗头可拖（按钮照常点）
  const xoFi = $('#xoFileInput'); if (xoFi) xoFi.accept = XO_ACCEPT;   // 文本参考 + 技能 zip

  window.addEventListener('resize', () => { _xoApplyFab(); if (_xoOpen) positionXoPanel(); syncTaskLayoutToViewport(); });
  loadAssistant(); loadInfo(); _ghOauthResumeIfPending(); route();
});

async function route() {
  closeStream();
  const h = location.hash || '#/';
  const onTask = h.startsWith('#/t/');
  if (!onTask) app.classList.remove('task-route');   // 离开任务页→还原普通布局
  // 任务页本身就是对话 → 隐藏右下角浮窗，避免两个对话入口重复；离开任务页恢复
  document.body.classList.toggle('route-task', onTask);
  if (onTask && _xoOpen) toggleXo();
  try {
    if (h === '#/about') return await renderAbout();
    if (h.startsWith('#/p/')) return await renderProject(decodeURIComponent(h.slice(4)));
    if (h.startsWith('#/t/')) return await renderTask(decodeURIComponent(h.slice(4)));
    return await renderHome();
  } catch (e) { app.innerHTML = emptyBox(tr('加载失败'), esc(e.message)); }
}

/* ---------- ABOUT：仓库文档是单一内容源，应用只负责阅读体验 ---------- */
function _aboutWithoutMaintainedToc(src) {
  // 仓库文档保留可在 GitHub 使用的目录；应用侧生成 sticky 目录，避免同一份目录展示两遍。
  return String(src || '').replace(/\n## 目录\s*\n[\s\S]*?\n---\s*\n/, '\n');
}
function aboutJump(id) {
  const el = document.getElementById(id);
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
async function renderAbout() {
  setCrumbs([{ label: tr('关于 Operra'), href: '#/about' }]);
  setTitle(tr('关于 Operra'));
  if (typeof setXoContext === 'function') setXoContext({ type: 'workspace' });
  app.innerHTML = loadingBox(tr('加载…'));
  const r = await getJSON('/api/about');
  if (!r || r.error) { app.innerHTML = emptyBox(tr('加载失败'), esc((r || {}).message || '')); return; }
  app.innerHTML = `<div class="about-layout"><aside class="about-nav" aria-label="${tr('目录')}">
      <div class="about-nav-kicker">${tr('产品说明')}</div><nav id="aboutToc"></nav>
    </aside><article class="about-doc md-view" id="aboutDoc"></article></div>`;
  const doc = $('#aboutDoc');
  doc.innerHTML = mdToHtml(_aboutWithoutMaintainedToc(r.content || ''));
  const headings = [...doc.querySelectorAll('h2')];
  headings.forEach((h, i) => { h.id = 'about-section-' + i; });
  $('#aboutToc').innerHTML = headings.map((h, i) =>
    `<button type="button" onclick="aboutJump('about-section-${i}')">${esc(h.textContent)}</button>`).join('');
}
function setCrumbs(parts) {
  $('#crumbs').innerHTML = parts.map((p, i) =>
    i === parts.length - 1
      ? `<span class="sep">/</span><span class="cur">${esc(p.label)}</span>`
      : `<span class="sep">/</span><a onclick="go('${p.href}')">${esc(p.label)}</a>`
  ).join('');
}
// 浏览器标签/历史/书签可辨识当前页面
const _TITLE_BASE = 'Operra';
function setTitle(label) { document.title = label ? label + ' · Operra' : _TITLE_BASE; }

/* 首页互动区：白色聊天气泡 + 颜文字头像（程序按心情挑，可点击自定义）。只夸成果、不催促 */
const KAOMOJI = {
  huge: ['^o^', '>w<', '•◡•', '^▽^'],
  high: ['^_^', '^o^', '•‿•'],
  two:  ['^-^', '•‿•'],
  one:  ['^-^', '^_^'],
  running: ['·ᴗ·', '-‿-'],
  idle: ['˘ᴗ˘', '·_·', '-_-'],
};
function encTier(h) {
  const n = h.done_today || 0;
  return n >= 6 ? 'huge' : n >= 3 ? 'high' : n === 2 ? 'two' : n === 1 ? 'one' : (h.running > 0 ? 'running' : 'idle');
}
function encAvatar(h) {
  const custom = localStorage.getItem('operra_avatar');
  if (custom) return esc(custom);
  const pool = KAOMOJI[encTier(h)] || ['^-^'];
  return esc(pool[((h.done_today || 0) + (h.running || 0)) % pool.length]);
}
function encourageHtml(h) {
  if (!h || !h.headline) return '';
  const n = h.done_today || 0;
  const stat = n > 0
    ? (LANG === 'en' ? `<b>${n}</b> done today` : `今天完成 <b>${n}</b> 件`)
    : (h.running ? (LANG === 'en' ? `<b>${h.running}</b> running` : `<b>${h.running}</b> 件正在跑`) : '');
  return `<div class="enc">
    <button class="enc-ava" onclick="changeAvatar()" title="${tr('点击换头像')}" aria-label="${tr('换头像')}">${encAvatar(h)}</button>
    <div class="enc-bubble">
      <div class="enc-head">${esc(h.headline)}</div>
      <div class="enc-sub">${esc(h.subline || '')}</div>
      ${stat ? `<div class="enc-stat">${stat}</div>` : ''}
    </div>
  </div>`;
}
function changeAvatar() {
  const cur = localStorage.getItem('operra_avatar') || '';
  openModal(tr('换个头像'), `
    <label for="avInput">${tr('头像（一个 emoji 或颜文字）')}</label>
    <input id="avInput" maxlength="12" placeholder="${tr('如 ^-^ 或 😀')}" value="${esc(cur)}"/>
    <div class="restab-hint" style="margin-top:6px">${tr('留空 = 恢复成程序自动挑的表情')}</div>
    <button class="btn btn-primary" onclick="saveAvatar()">${tr('保存')}</button>`);
  setTimeout(() => { const i = $('#avInput'); if (i) { i.focus(); i.select(); } }, 50);
}
function saveAvatar() {
  const v = $('#avInput').value.trim();
  if (v) localStorage.setItem('operra_avatar', v); else localStorage.removeItem('operra_avatar');
  closeModal(); toast(v ? tr('头像已更新') : tr('已恢复默认')); renderHome();
}
// 红点：未查看最新进度（唯一的状态指示，替代所有复杂状态）
function reddot(on) { return on ? `<span class="reddot" aria-label="${tr('有未查看的新进度')}"></span>` : ''; }

/* ---------- HOME：鼓励 + 项目墙 ---------- */
async function renderHome() {
  setCrumbs([]); setTitle('');
  if (typeof setXoContext === 'function') setXoContext({ type: 'workspace' });   // 浮窗切回工作台会话
  app.innerHTML = loadingBox(tr('加载…'));
  const [projects, hi, info] = await Promise.all([
    getJSON('/api/projects?workspace_id=' + WS),
    getJSON('/api/home?workspace_id=' + WS + '&lang=' + LANG).catch(() => ({})),
    getJSON('/api/info?workspace_id=' + WS).catch(() => ({})),
  ]);
  if (info && Object.keys(info).length) _info = info;
  applySetupGate();
  window._homeProjects = projects;
  const newest = projects.map(d => d.pulse).filter(Boolean).sort((a, b) => (_toDate(b.updated_at) || 0) - (_toDate(a.updated_at) || 0))[0];
  const focus = newest ? `<section class="home-focus" aria-label="${tr('最近成果')}">
    <div class="home-focus-kicker">${tr('最近成果')}</div>
    <button class="home-focus-main" onclick="go('#/t/${esc(newest.task_id)}')">
      <span class="home-focus-copy"><b>${esc(newest.result)}</b><small>${esc(newest.title)} · ${tago(newest.updated_at)}</small></span>
      <span class="home-focus-go">${tr('继续工作')} ${ic('arrow-right', 14)}</span>
    </button>
  </section>` : '';
  const rows = projects.map(p => `<article class="project-tile" tabindex="0" role="link" onclick="go('#/p/${esc(p.id)}')" onkeydown="if(event.key==='Enter')go('#/p/${esc(p.id)}')">
    <button class="scroll-del" aria-label="${tr('删除项目')}" title="${tr('删除项目')}" onclick="event.stopPropagation();delProject('${esc(p.id)}')">${ic('close', 12)}</button>
    <div class="project-tile-top"><span>${reddot(p.has_unseen)}${esc(p.name)}</span><small>${ctotal(p.counts || {})} ${tr('任务')}</small></div>
    <p>${esc(p.goal || tr('还没有项目目标'))}</p>
    ${p.pulse ? `<div class="project-tile-pulse"><span>${tr('最近成果')}</span><b>${esc(p.pulse.result)}</b><time>${esc(p.pulse.title)} · ${tago(p.pulse.updated_at)}</time></div>` : `<div class="project-tile-empty">${tr('还没有成果')}</div>`}
  </article>`).join('');
  if (!projects.length) {
    const hint = (!qcaReady() || !githubReady())
      ? onboardGuideHtml({ foot: true })
      : tr('新建一个，或让右下角的Oopz 帮你建。');
    const starters = qcaReady() && githubReady() ? `<div class="starter-grid">
      ${[['调研并生成一份报告','研究一个主题，给出可引用的结论和报告'],['持续维护一份周报','每周汇总变化并更新 reports/weekly.md'],['搭建并预览一个网站','根据目标完成可直接预览的网站']].map(([n,g]) => `<button onclick="openNewProject('${esc(n)}','${esc(g)}')"><b>${tr(n)}</b><span>${tr(g)}</span></button>`).join('')}
    </div>` : '';
    app.innerHTML = `${encourageHtml(hi)}${emptyBox(tr('还没有项目'), hint)}${starters}
      ${projAddBtnHtml()}`;
    return;
  }
  app.innerHTML = `<div class="home-stage">${encourageHtml(hi)}${focus}</div><div class="home-section-head"><b>${tr('所有项目')}</b><span>${projects.length}</span></div><div class="project-grid">${rows}</div>
    ${projAddBtnHtml()}`;
}
// 卷轴展开时按需拉最近一次成果；不在首页重建任务列表/简报/催办。
async function onScrollToggle(d) {
  if (!d.open) return;
  const box = d.querySelector('.scroll-tasks'); if (!box || box.dataset.loaded === '1') return;
  box.dataset.loaded = '1';
  const pid = d.dataset.pid;
  const detail = await getJSON('/api/projects/' + pid).catch(() => ({}));
  const pulse = detail.pulse;
  if (!pulse) { box.innerHTML = `<div class="muted scroll-empty">${tr('还没有成果')}</div>`; }
  else box.innerHTML = `<div class="project-pulse" role="link" tabindex="0" onclick="go('#/t/${esc(pulse.task_id)}')" aria-label="${tr('打开任务 ')}${esc(pulse.title)}">
    <div class="pulse-kicker">${tr('最近成果')}</div>
    <div class="pulse-result">${esc(pulse.result)}</div>
    <div class="pulse-meta"><span>${esc(pulse.title)}</span><time title="${tfmt(pulse.updated_at)}">${tago(pulse.updated_at)}</time></div>
  </div>`;
  box.insertAdjacentHTML('beforeend', `<a class="scroll-open" onclick="go('#/p/${esc(pid)}')">${tr('进入项目')} ${ic('arrow-right', 12)}</a>`);
}
// 任务状态点：执行中=旋转圆环（同 Oopz loader）；已完成未读=红点；已读=无
function taskStatusIcon(t) {
  let inner = '';
  if (t.bucket === 'running') inner = `<span class="st-spin" title="${tr('执行中')}" aria-label="${tr('执行中')}"></span>`;
  else if (t.unseen) inner = `<span class="reddot" aria-label="${tr('已完成未读')}"></span>`;
  return `<span class="st-icon">${inner}</span>`;
}

/* ---------- PROJECT：文件 / Connectors / Skills / 任务卡片 ---------- */
let _projTab = 'work';
let _projRenderGeneration = 0;
async function renderProject(pid) {
  const generation = ++_projRenderGeneration;
  app.innerHTML = loadingBox(tr('加载项目…'));
  const [detail, files, resources, git, schedules, outcomes, learningAudit] = await Promise.all([
    getJSON('/api/projects/' + pid),
    getJSON('/api/projects/' + pid + '/files').catch(() => []),
    getJSON('/api/resources?workspace_id=' + WS + '&project_id=' + encodeURIComponent(pid)).catch(() => []),
    getJSON('/api/projects/' + pid + '/git').catch(() => ({})),
    getJSON('/api/projects/' + pid + '/schedules').catch(() => []),
    getJSON('/api/projects/' + pid + '/outcomes').catch(() => []),
    getJSON('/api/projects/' + pid + '/learning-audit').catch(() => []),
  ]);
  // A slower, older refresh must never overwrite a newer mutation snapshot.
  if (generation !== _projRenderGeneration) return;
  if (detail.error) {   // 区分「真不存在」和「服务器出错」——别把 500 误报成不存在（否则排查跑偏）
    const nf = detail.error === 'not_found';
    app.innerHTML = emptyBox(tr(nf ? '项目不存在' : '加载失败'), nf ? '' : esc(detail.message || ''));
    setTitle(tr(nf ? '项目不存在' : '加载失败')); return;
  }
  setCrumbs([]); setTitle(detail.name);   // 项目页不要面包屑（项目名已是 h1，左上 logo 回首页）
  if (typeof setXoContext === 'function') setXoContext({ type: 'project', id: pid, label: detail.name, pid });   // 浮窗切到这个项目的会话
  const c = detail.counts || {};
  const connectors = resources.filter(r => r.type === 'mcp');
  const skills = resources.filter(r => r.type === 'skill');
  const creds = resources.filter(r => r.type === 'env_var');
  window._projData = { pid, detail, files, connectors, skills, creds, schedules, outcomes, learningAudit };

  let remoteLine;
  if (git && git.remote) {
    const ghConnected = !!(git.github_connected || git.pat_set || githubReady());
    let syncHint = '';
    if (ghConnected && git.sync_ok === false && git.sync_message) {
      const syncNote = trApi(git.sync_message);
      const syncShort = syncNote.length > 56 ? syncNote.slice(0, 56) + '…' : syncNote;
      syncHint = `<span class="meta-chip sync-warn" title="${esc(syncNote)}">${ic('warning', 13)} ${tr('同步异常')}${syncShort ? ' · ' + esc(syncShort) : ''}</span>`;
    } else if (ghConnected && git.sync_ok === true) {
      syncHint = `<span class="meta-chip sync-ok">${tr('已同步')}</span>`;
    }
    remoteLine = `<div class="meta">
      <span class="mono meta-chip" style="color:var(--ink-3)">${ic('git-branch', 13)} ${esc(git.remote.replace(/^https?:\/\//, ''))}${git.pat_set ? ' · ' + tr('项目级 PAT') : ''}</span>
      <button class="btn btn-sm sync-btn" onclick="syncProject('${esc(pid)}')">${ic('sync', 13)} ${tr('同步')}</button>
      ${syncHint}
      ${!ghConnected ? `<span class="meta-chip meta-warn">${ic('warning', 13)} ${tr('GitHub 未连接')}，<a onclick="openSettings('github')" style="color:var(--accent);cursor:pointer">${tr('去连接')}</a></span>` : ''}
    </div>`;
  } else {
    remoteLine = `<div class="meta meta-warn" style="margin-top:8px;font-size:12px;color:var(--action)">${ic('warning', 13)} ${tr('未绑定 GitHub 仓库（任务在仓库里跑，需先绑定）')}<button class="btn btn-sm" style="margin-left:8px" onclick="bindRepo('${esc(pid)}')">${tr('绑定')}</button></div>`;
  }
  const head = `<div class="proj-head">
    <button class="btn-danger-link" onclick="delProject('${esc(pid)}')" title="${tr('删除项目')}">${tr('删除项目')}</button>
    <h1>${esc(detail.name)}</h1>
    <div class="goal">${esc(detail.goal || '—')}</div>
    ${remoteLine}
    <div class="stats">
      <div class="stat"><b>${ctotal(c)}</b><span>${tr('任务')}</span></div>
    </div></div>`;
  if (['tasks', 'files'].includes(_projTab)) _projTab = 'work';
  if (_projTab === 'schedules') _projTab = 'automation';
  if (['connectors', 'skills', 'creds'].includes(_projTab)) _projTab = 'capabilities';
  const tabs = `<div class="tabs project-nav" role="tablist">
    ${['work:工作台', 'automation:自动化', 'capabilities:项目能力'].map(t => {
      const [k, l] = t.split(':'); const on = _projTab === k;
      const ico = { work: 'tab-tasks', automation: 'tab-schedule', capabilities: 'tab-skill' }[k];
      return `<button class="tab ${on ? 'on' : ''}" role="tab" data-tab="${k}" aria-selected="${on}" onclick="switchTab('${k}')" title="${tr(l)}">${ic(ico, 15, 'tab-ico')}<span class="tab-lbl">${tr(l)}</span></button>`;
    }).join('')}
  </div>`;
  app.innerHTML = head + tabs + `<div id="tabBody" role="tabpanel"></div>`;
  renderTab();
}
function switchTab(k) {   // 不依赖全局 event.target（若被键盘/程序调用会抛错）；按 k 统一更新选中态
  k = ({ tasks: 'work', files: 'work', schedules: 'automation', connectors: 'capabilities', skills: 'capabilities', creds: 'capabilities' })[k] || k;
  _projTab = k;
  document.querySelectorAll('.tab').forEach(t => {
    const on = t.dataset.tab === k;
    t.classList.toggle('on', on);
    t.setAttribute('aria-selected', String(on));
  });
  renderTab();
}
function resChips(items, kind) {  // 资源芯片 + 删除按钮（项目级）；点名字可预览/二次更新
  return `<div class="reschips">${items.map(r => {
    // 每类资源点名字都能打开「预览/编辑」：技能(内联→编辑/zip→预览)、连接器→改 URL/鉴权、凭证→改值
    const opener = kind === 'skill'
      ? ((r.payload && r.payload.instructions) ? `editSkill('${esc(r.id)}')` : `previewSkill('${esc(r.id)}')`)
      : kind === 'mcp' ? `editConnector('${esc(r.id)}')`
      : kind === 'env_var' ? `editCredential('${esc(r.id)}')`
      : '';
    const nameHtml = opener
      ? `<button class="chip-name" onclick="${opener}" aria-label="${tr('查看/编辑 ')}${esc(r.name)}">${esc(r.name)}</button>`
      : esc(r.name);
    // 纯文件技能（UX-8）：来自仓库 skills/*.md、未经 UI 登记，也在列表里可见可管
    const srcBadge = r.source === 'file' ? `<span class="chip-src" title="${tr('来自仓库 skills/ 文件')}">md</span>` : '';
    return `<span class="chip">${nameHtml}${srcBadge}` +
      `<button class="chip-x" aria-label="${tr('删除 ')}${esc(r.name)}" onclick="delResource('${esc(r.id)}','${esc(r.name)}')">${ic('close', 11)}</button></span>`;
  }).join('')}</div>`;
}
function inboxGroups(files) {
  const groups = { deliverable: [], project: [], brain: [] };
  (files || []).forEach(f => (groups[f.bucket] || groups.project).push(f));
  return groups;
}
function inboxSourceHtml(f) {
  const s = f.source || {}, v = f.verification || {};
  const source = s.task_id
    ? `<button type="button" class="inbox-task" onclick="event.stopPropagation();go('#/t/${esc(s.task_id)}')">${tr('来自任务')} · ${esc(s.task_title || s.task_id)}</button>`
    : `<span>${tr('项目仓库')}</span>`;
  return `<span class="inbox-source">${source}<span class="inbox-check">${tr(v.label || '已在项目仓库')}</span></span>`;
}
function inboxFileRow(pid, f, taskMode) {
  const open = taskMode ? `openFtab('${esc(f.path)}')` : `viewFile('${esc(pid)}','${esc(f.path)}')`;
  return `<div class="frow inbox-file" tabindex="0" role="link" aria-label="${tr('查看文件 ')}${esc(f.path)}" onclick="${open}" onkeydown="if(event.key==='Enter')${open}">
    <span class="frow-ic">${ic('file', 13)}</span><span class="inbox-main"><span class="fp">${esc(f.path)}</span>${inboxSourceHtml(f)}</span>
    <span class="fz">${fmtBytes(f.size)}</span><a class="inbox-download" href="/api/projects/${encodeURIComponent(pid)}/download?path=${encodeURIComponent(f.path)}" download onclick="event.stopPropagation()">${tr('下载')}</a>
  </div>`;
}
function inboxSection(pid, title, files, taskMode, empty) {
  const rows = files.map(f => inboxFileRow(pid, f, taskMode)).join('');
  return `<section class="inbox-section"><h3>${tr(title)} <span>${files.length}</span></h3>${rows || (empty || '')}</section>`;
}
function rememberInboxDisclosure(el, section) {
  const open = window._inboxOpen || (window._inboxOpen = new Set());
  if (el && el.open) open.add(section); else open.delete(section);
}
function inboxTreeSection(title, files, empty) {
  const tree = files.length ? `<div class="ftree inbox-tree">${ftreeHtml(ftreeBuild(files), 0, '')}</div>` : (empty || '');
  const isOpen = window._inboxOpen && window._inboxOpen.has(title);
  return `<details class="inbox-section inbox-disclosure" data-inbox-section="${esc(title)}"${isOpen ? ' open' : ''} ontoggle="rememberInboxDisclosure(this,'${esc(title)}')"><summary><h3>${tr(title)} <span>${files.length}</span></h3><small>${tr('点击展开')}</small></summary><div class="inbox-disclosure-body">${tree}</div></details>`;
}
function deliverableInboxHtml(pid, files, taskMode) {
  const g = inboxGroups(files);
  const empty = `<div class="inbox-empty"><b>${tr('还没有交付物')}</b><span>${tr('任务完成后，可拿走的成果会集中出现在这里。')}</span></div>`;
  if (taskMode) {
    return `<div class="deliverable-inbox">
      ${inboxTreeSection('交付物', g.deliverable, empty)}
      ${inboxTreeSection('项目文件', g.project, '')}
      ${g.brain.length ? `<details class="inbox-brain"><summary>${tr('项目大脑 · 高级')} <span>${g.brain.length}</span></summary><div class="ftree inbox-tree">${ftreeHtml(ftreeBuild(g.brain), 0, '')}</div></details>` : ''}
    </div>`;
  }
  return `<div class="deliverable-inbox">
    ${inboxSection(pid, '交付物', g.deliverable, taskMode, empty)}
    ${inboxSection(pid, '项目文件', g.project, taskMode, '')}
    ${g.brain.length ? `<details class="inbox-brain"><summary>${tr('项目大脑 · 高级')} <span>${g.brain.length}</span></summary>${g.brain.map(f => inboxFileRow(pid, f, taskMode)).join('')}</details>` : ''}
  </div>`;
}
const _projectDisclosureOpen = new Set();
function projectDisclosureKey(pid, section) { return `${pid}:${section}`; }
function rememberProjectDisclosure(el, pid, section) {
  const key = projectDisclosureKey(pid, section);
  if (el && el.open) _projectDisclosureOpen.add(key); else _projectDisclosureOpen.delete(key);
}
function projectDisclosureAttrs(pid, section) {
  return `${_projectDisclosureOpen.has(projectDisclosureKey(pid, section)) ? ' open' : ''} ontoggle="rememberProjectDisclosure(this,'${esc(pid)}','${esc(section)}')"`;
}
function workDisclosure(pid, section, title, count, body, cls = '') {
  return `<details class="work-disclosure ${cls}" data-work-section="${section}"${projectDisclosureAttrs(pid, 'work:' + section)}>
    <summary><span><b>${tr(title)}</b><small>${tr('点击展开')}</small></span><em>${count}</em></summary>
    <div class="work-disclosure-body">${body}</div>
  </details>`;
}
function renderTab() {
  const { pid, detail, files, connectors, skills, creds, schedules, outcomes, learningAudit } = window._projData;
  const body = $('#tabBody');
  if (_projTab === 'work') {
    const tasks = detail.tasks || [];
    const running = tasks.filter(t => t.bucket === 'running');
    const next = (schedules || []).filter(s => s.enabled && s.next_run).sort((a,b) => (_toDate(a.next_run)||0)-(_toDate(b.next_run)||0))[0];
    const pulse = detail.pulse;
    const snapshot = `<div class="project-snapshot">
      <button class="snapshot-primary" ${pulse ? `onclick="go('#/t/${esc(pulse.task_id)}')"` : ''}><span>${tr('最近成果')}</span><b>${pulse ? esc(pulse.result) : tr('还没有成果')}</b><small>${pulse ? esc(pulse.title) + ' · ' + tago(pulse.updated_at) : tr('完成第一个任务后会出现在这里')}</small></button>
      <div class="snapshot-side"><span>${tr('正在进行')}</span><b>${running.length}</b><small>${running.length ? esc(running[0].title) : tr('当前没有运行中的任务')}</small></div>
      <div class="snapshot-side"><span>${tr('下次云端运行')}</span><b>${next ? tfmt(next.next_run) : '—'}</b><small>${next ? esc(next.goal) : tr('尚未设置自动化')}</small></div>
    </div>`;
    const timelineRow = o => `<button onclick="go('#/t/${esc(o.task_id)}')"><i></i><span><b>${esc(o.result)}</b><small>${esc(o.title)} · ${tfmt(o.updated_at)}</small></span>${o.artifact ? `<em>${esc(o.artifact.name)}</em>` : ''}</button>`;
    const recentOutcomes = (outcomes || []).slice(0, 3);
    const olderOutcomes = (outcomes || []).slice(3);
    const taskBody = `<div class="grid">
      ${tasks.map(t => `<div class="card" tabindex="0" role="link" aria-label="${tr('打开任务 ')}${esc(t.title)}${t.unseen ? tr('（有新进度）') : ''}" onclick="go('#/t/${esc(t.id)}')">
        <button class="card-del" aria-label="${tr('删除任务')}" title="${tr('删除任务')}" onclick="event.stopPropagation();delTask('${esc(t.id)}')">${ic('close', 12)}</button>
        <div class="ttl">${taskStatusIcon(t)}${esc(t.title)}</div>
        <div class="meta"><span title="${tfmt(t.updated_at)}">${tago(t.updated_at)}</span><span>${t.bucket === 'running' ? tr('执行中') : t.bucket === 'error' ? tr('需要处理') : tr('可继续')}</span></div>
      </div>`).join('')}
      <div class="card card-new" tabindex="0" role="button" onclick="openNewTask('${esc(pid)}')"><div class="plus">${ic('plus', 20)}</div><div>${tr('新建任务')}</div></div>
    </div>${tasks.length ? '' : emptyBox(tr('还没有任务'), tr('新建一个，让任务运行时在这个项目文件夹里干活。'))}`;
    const deliverableCount = inboxGroups(files).deliverable.length;
    const timelineBody = recentOutcomes.length ? `<section class="outcome-timeline">${recentOutcomes.map(timelineRow).join('')}${olderOutcomes.length ? `<details class="outcome-more"><summary>${tr('查看全部历史')} · ${outcomes.length}</summary><div>${olderOutcomes.map(timelineRow).join('')}</div></details>` : ''}</section>` : '';
    body.innerHTML = snapshot + `<div class="work-columns work-disclosures">
      ${workDisclosure(pid, 'tasks', '任务', ctotal(detail.counts || {}), taskBody)}
      ${workDisclosure(pid, 'deliverables', '可拿走的成果', deliverableCount, deliverableInboxHtml(pid, files, false), 'work-deliverables')}
      ${timelineBody ? workDisclosure(pid, 'outcomes', '成果时间线', outcomes.length, timelineBody, 'work-outcomes') : ''}
    </div>`;
  } else if (_projTab === 'automation') {
    const runLabel = { created: tr('新建'), continued: tr('续跑'), queued_followup: tr('已排入当前轮次之后'), skipped: tr('已跳过（等待用户）'), running: tr('运行中'), review: tr('待验收'), needs_input: tr('需要你'), failed: tr('失败') };
    const rows = (schedules || []).map(s => `<div class="sitem ${s.enabled ? '' : 'off'}"><div class="srow ${s.enabled ? '' : 'off'}">
      <div class="sgoal">${esc(s.goal)}</div>
      <div class="smeta"><span class="schip">${esc(s.summary)}</span><span class="schip">${s.run_mode === 'continue_task' ? tr('持续同一成果') : tr('每次新任务')}</span>${s.provider === 'qca_deployment' ? `<span class="schip">${tr('云端运行')}</span>` : ''}${s.target_artifact ? `<code class="starget">${esc(s.target_artifact)}</code>` : ''}${s.next_run ? `<span class="snext">${tr('下次')} ${tago(s.next_run)}</span>` : ''}${s.sync_error ? `<span class="snext" title="${esc(s.sync_error)}">${tr('同步异常')}</span>` : ''}</div>
      <div class="sacts">
        <button class="btn btn-sm" onclick="runScheduleNow('${esc(s.id)}')" title="${tr('立即跑一次')}">${ic('play', 11)} ${tr('立即')}</button>
        <button class="btn btn-sm" onclick="toggleSchedule('${esc(s.id)}')">${s.enabled ? tr('暂停') : tr('启用')}</button>
        <button class="chip-x" aria-label="${tr('删除')}" onclick="delSchedule('${esc(s.id)}','${esc(s.goal)}')">${ic('close', 11)}</button>
      </div></div>${(s.runs || []).length ? `<details class="shistory"><summary>${tr('运行记录')} · ${s.runs.length}</summary><div>${[...s.runs].reverse().map(r => `<a href="#/t/${esc(r.task_id)}" onclick="go('#/t/${esc(r.task_id)}')"><span>${esc(runLabel[r.status] || r.status)}</span><time>${tfmt(r.fired_at)}</time></a>`).join('')}</div></details>` : ''}</div>`).join('');
    const upcoming = (schedules || []).filter(s => s.enabled && s.next_run).sort((a,b) => (_toDate(a.next_run)||0)-(_toDate(b.next_run)||0));
    body.innerHTML = `<div class="automation-hero"><div><span>${tr('云端自动化')}</span><b>${upcoming.length ? tr('下一次运行 ') + tfmt(upcoming[0].next_run) : tr('没有待运行计划')}</b><small>${tr('Operra 关闭或电脑休眠时仍会执行；启动后自动取回日志与成果。')}</small></div><button class="btn btn-primary" onclick="addSchedule('${esc(pid)}')">${tr('添加计划')}</button></div><div class="restab"><div class="restab-bar"><span class="restab-hint">${tr('计划、运行记录与结果在同一处。')}</span>` +
      `<button class="btn btn-sm" onclick="addSchedule('${esc(pid)}')">${tr('+ 添加')}</button></div>` +
      (rows ? `<div class="slist">${rows}</div>` : emptyBox(tr('还没有定时任务'), tr('点「添加」让它按时自动跑，比如每周一早上出一份周报。'))) + '</div>';
  } else {
    const brain = inboxGroups(files).brain;
    const capSection = (key, title, desc, action, content, count) => `<details class="cap-section" data-cap="${key}"${projectDisclosureAttrs(pid, 'cap:' + key)}><summary class="cap-head"><div><b>${tr(title)}</b><span>${tr(desc)}</span></div><em>${count}</em></summary><div class="cap-body"><button class="btn btn-sm" onclick="${action}">${tr('+ 添加')}</button>${content}</div></details>`;
    body.innerHTML = `<div class="brain-hero"><div class="brain-orbit"><span>${brain.length}</span></div><div><span>${tr('项目沉淀')}</span><b>${brain.length + skills.length + connectors.length} ${tr('项可复用上下文')}</b><small>${tr('知识、做事方法和外部能力会随项目长期保留，并被后续任务按需使用。')}</small></div></div><div class="cap-grid">
      ${capSection('connectors','连接器','连接外部工具或数据源',`addConnector('${esc(pid)}')`,connectors.length ? resChips(connectors,'mcp') : `<div class="cap-empty">${tr('还没有连接器')}</div>`,connectors.length)}
      ${capSection('skills','技能','可复用的做事方法',`addSkill('${esc(pid)}')`,skills.length ? resChips(skills,'skill') : `<div class="cap-empty">${tr('还没有技能')}</div>`,skills.length)}
      ${capSection('creds','凭证','脱敏保存在本机，执行时注入',`addCredential('${esc(pid)}')`,creds.length ? resChips(creds,'env_var') : `<div class="cap-empty">${tr('还没有项目凭证')}</div>`,creds.length)}
      <details class="cap-section cap-files"${projectDisclosureAttrs(pid, 'cap:files')}><summary class="cap-head"><div><b>${tr('项目文件与大脑')}</b><span>${tr('成果默认靠前，内部上下文按需展开')}</span></div><em>${files.length}</em></summary><div class="cap-body">${deliverableInboxHtml(pid,files,false)}</div></details>
      ${learningAuditSectionHtml(pid, learningAudit)}
    </div>`;
  }
}
function delResource(id, name) {
  confirmDanger(tr('删除资源'), `${tr('删除')}「<b>${esc(name || '')}</b>」？<br>${tr('删除后这个项目的任务里就用不到它了。')}`, `doDelResource('${esc(id)}')`);
}
async function doDelResource(id) {
  const r = await fetch('/api/resources/' + id, { method: 'DELETE' }).then(x => x.json()).catch(() => ({}));
  if (!r.deleted) return toast(tr('删除失败'));
  closeModal(); toast(tr('已删除')); renderProject(window._projData.pid);
}
function addConnector(pid) {
  openModal(tr('添加连接器（远程 MCP）'), `
    <label for="mcName">${tr('名称')}</label><input id="mcName" placeholder="${tr('如：context7')}" autofocus/>
    <label for="mcUrl">${tr('URL（远程 MCP 端点）')}</label><input id="mcUrl" placeholder="https://…/mcp"/>
    <label for="mcAuth">${tr('Authorization 头（可选，鉴权用）')}</label><input id="mcAuth" placeholder="${tr('Bearer xxx 或留空')}"/>
    <button class="btn btn-primary" onclick="submitConnector('${esc(pid)}')">${tr('添加')}</button>`);
}
async function submitConnector(pid) {
  const name = $('#mcName').value.trim(), url = $('#mcUrl').value.trim(), auth = $('#mcAuth').value.trim();
  if (!name || !url) return toast(tr('名称和 URL 都要填'));
  const payload = { url }; if (auth) payload.headers = { Authorization: auth };
  const r = await postJSON('/api/resources', { type: 'mcp', name, payload, project_id: pid });
  if (r.error) return toast(trApi(r.message) || tr('添加失败'));
  closeModal(); toast(tr('已添加')); renderProject(pid);
}
// 连接器预览 + 二次更新：改 URL / 改或清鉴权头（名字固定，鉴权脱敏、留空＝不改）
function editConnector(id) {
  const c = (window._projData.connectors || []).find(x => x.id === id);
  if (!c) return;
  const pid = window._projData.pid;
  const url = (c.payload && c.payload.url) || '';
  const hasAuth = !!c.has_auth;
  openModal(tr('编辑连接器'), `
    <label>${tr('名称')}</label><input value="${esc(c.name)}" disabled/>
    <label for="mcUrl">${tr('URL（远程 MCP 端点）')}</label><input id="mcUrl" value="${esc(url)}"/>
    <label for="mcAuth">${tr('Authorization 头（可选，鉴权用）')}</label>
    <input id="mcAuth" type="password" placeholder="${hasAuth ? tr('已设置 ••••（留空＝不改）') : tr('Bearer xxx 或留空')}"/>
    ${hasAuth ? `<label class="ckline"><input type="checkbox" id="mcClear"/> ${tr('清除鉴权头')}</label>` : ''}
    <button class="btn btn-primary" onclick="submitEditConnector('${esc(pid)}','${esc(id)}')">${tr('保存')}</button>`);
  setTimeout(() => { const u = $('#mcUrl'); if (u) u.focus(); }, 50);
}
async function submitEditConnector(pid, id) {
  const url = $('#mcUrl').value.trim(), auth = $('#mcAuth').value.trim();
  if (!url) return toast(tr('名称和 URL 都要填'));
  const clear = $('#mcClear') && $('#mcClear').checked;
  const payload = { url }; if (auth) payload.headers = { Authorization: auth };
  const r = await putJSON('/api/resources/' + id, { payload, clear_auth: !!clear });
  if (r.error) return toast(trApi(r.message) || tr('保存失败'));
  closeModal(); toast(tr('已更新')); renderProject(pid);
}
let _skMode = 'inline';
function addSkill(pid) {
  _skMode = 'inline';
  openModal(tr('添加技能'), `
    <div style="display:flex;gap:8px;margin-bottom:12px">
      <button type="button" class="btn btn-sm bind-tab on" data-m="inline" onclick="skMode('inline')">${tr('手动填写')}</button>
      <button type="button" class="btn btn-sm bind-tab" data-m="zip" onclick="skMode('zip')">${tr('上传 zip 包')}</button>
    </div>
    <div id="skInlineBox">
      <label for="skName">${tr('名称')}</label><input id="skName" placeholder="${tr('如：周报')}"/>
      <label for="skInst">${tr('内容（怎么做这件事）')}</label><textarea id="skInst" placeholder="${tr('如：按公司模板汇总本周进展、风险、下周计划')}"></textarea>
    </div>
    <div id="skZipBox" style="display:none">
      <label for="skZip">${tr('技能包（.zip）')}</label><input id="skZip" type="file" accept=".zip,application/zip"/>
      <div class="restab-hint" style="margin-top:6px">${LANG === 'en' ? 'Zip the whole skill folder: <code>SKILL.md</code> at root (name/desc + body) + optional scripts/templates. Name comes from SKILL.md.' : '完整技能目录打成 zip：根目录含 <code>SKILL.md</code>（名称/说明 + 正文）+ 可选脚本/模板/参考文件。名称取自包内 SKILL.md。'}</div>
    </div>
    <button class="btn btn-primary" onclick="submitSkill('${esc(pid)}')">${tr('添加')}</button>`);
  setTimeout(() => { const n = $('#skName'); if (n) n.focus(); }, 50);
}
function skMode(m) {
  _skMode = m;
  document.querySelectorAll('.bind-tab').forEach(b => b.classList.toggle('on', b.dataset.m === m));
  $('#skInlineBox').style.display = m === 'inline' ? '' : 'none';
  $('#skZipBox').style.display = m === 'zip' ? '' : 'none';
}
function fileToB64(file) {   // 读文件 → 纯 base64（去掉 dataURL 前缀）
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(',')[1] || '');
    r.onerror = rej; r.readAsDataURL(file);
  });
}
async function submitSkill(pid) {
  if (_skMode === 'zip') {
    const f = $('#skZip').files[0];
    if (!f) return toast(tr('选一个 .zip 技能包'));
    if (!/\.zip$/i.test(f.name)) return toast(tr('只接受 .zip 文件'));
    if (f.size > 5 * 1024 * 1024) return toast(tr('技能包超过 5MB'));
    const r = await postJSON('/api/skills/upload', { zip_b64: await fileToB64(f), project_id: pid });
    if (r.error) return toast(trApi(r.message) || tr('上传失败'));
    closeModal(); toast(tr('已上传：') + (r.name || tr('技能'))); renderProject(pid); return;
  }
  const name = $('#skName').value.trim(), instructions = $('#skInst').value.trim();
  if (!name || !instructions) return toast(tr('名称和内容都要填'));
  // 默认就把技能登记到云端（无需用户选择）；云端不可用时后端自动降级为纯本地
  const r = await postJSON('/api/skills/register', { name, instructions, project_id: pid });
  if (r.error) return toast(trApi(r.message) || tr('添加失败'));
  closeModal(); toast(tr('已添加')); renderProject(pid);
}
function editSkill(id) {
  const sk = (window._projData.skills || []).find(s => s.id === id);
  if (!sk) return;
  const pid = window._projData.pid;
  openModal(tr('编辑技能'), `
    <label>${tr('名称')}</label><input value="${esc(sk.name)}" disabled/>
    <label for="skInst">${tr('内容（怎么做这件事）')}</label><textarea id="skInst">${esc((sk.payload && sk.payload.instructions) || '')}</textarea>
    <button class="btn btn-primary" onclick="submitEditSkill('${esc(pid)}','${esc(sk.name)}')">${tr('保存')}</button>`);
  setTimeout(() => { const t = $('#skInst'); if (t) t.focus(); }, 50);
}
async function submitEditSkill(pid, name) {
  const instructions = $('#skInst').value.trim();
  if (!instructions) return toast(tr('内容不能为空'));
  // 同名 upsert：本地改了内容会同步更新到云端（重传 + 删旧）
  const r = await postJSON('/api/skills/register', { name, instructions, project_id: pid });
  if (r.error) return toast(trApi(r.message) || tr('保存失败'));
  closeModal(); toast(tr('已更新')); renderProject(pid);
}
// zip 技能包没有内联正文（正文在包里、按需加载）→ 只读预览 + 指明更新方式（重传同名 zip 覆盖）
function previewSkill(id) {
  const sk = (window._projData.skills || []).find(s => s.id === id);
  if (!sk) return;
  const pid = window._projData.pid;
  openModal(tr('技能（zip 包）'), `
    <label>${tr('名称')}</label><input value="${esc(sk.name)}" disabled/>
    <div class="muted" style="font-size:12.5px;margin-top:8px">${tr('这是上传的 zip 技能包，正文在包内、按需加载。要更新就重新上传同名 zip 覆盖。')}</div>
    <button class="btn btn-primary" style="margin-top:12px" onclick="closeModal();addSkill('${esc(pid)}')">${tr('重新上传覆盖')}</button>`);
}
function addCredential(pid) {
  openModal(tr('添加凭证'), `
    <label for="cdKey">${tr('名称（环境变量名）')}</label><input id="cdKey" placeholder="${tr('如：OPENAI_API_KEY')}" autofocus/>
    <label for="cdVal">${tr('值（脱敏存储）')}</label><input id="cdVal" type="password" placeholder="sk-…"/>
    <button class="btn btn-primary" onclick="submitCredential('${esc(pid)}')">${tr('添加')}</button>`);
  setTimeout(() => $('#cdKey').focus(), 50);
}
async function submitCredential(pid) {
  const name = $('#cdKey').value.trim(), value = $('#cdVal').value;
  if (!name || !value) return toast(tr('名称和值都要填'));
  const r = await postJSON('/api/resources', { type: 'env_var', name, payload: { value }, secret: true, project_id: pid });
  if (r.error) return toast(trApi(r.message) || tr('添加失败'));
  closeModal(); toast(tr('已添加')); renderProject(pid);
}
// 凭证预览 + 二次更新：名字固定，值脱敏存储、留空＝不改
function editCredential(id) {
  const c = (window._projData.creds || []).find(x => x.id === id);
  if (!c) return;
  const pid = window._projData.pid;
  openModal(tr('编辑凭证'), `
    <label>${tr('名称（环境变量名）')}</label><input value="${esc(c.name)}" disabled/>
    <label for="cdVal">${tr('值（脱敏存储）')}</label><input id="cdVal" type="password" placeholder="${tr('已设置 ••••（留空＝不改）')}" autofocus/>
    <button class="btn btn-primary" onclick="submitEditCredential('${esc(pid)}','${esc(id)}')">${tr('保存')}</button>`);
  setTimeout(() => { const v = $('#cdVal'); if (v) v.focus(); }, 50);
}
async function submitEditCredential(pid, id) {
  const value = $('#cdVal').value;
  if (!value) { closeModal(); return; }   // 留空＝不改
  const r = await putJSON('/api/resources/' + id, { payload: { value } });
  if (r.error) return toast(trApi(r.message) || tr('保存失败'));
  closeModal(); toast(tr('已更新')); renderProject(pid);
}

/* ---------- 定时任务 ---------- */
async function addSchedule(pid, preset = {}) {
  window._scheduleReturnToAutomation = !!preset.fromTask;
  const wdName = LANG === 'en' ? ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'] : ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  // 模型选择（UX-7）：与手动建任务同能力，每次触发建的任务沿用所选模型
  const md = await getJSON('/api/qca/models').catch(() => ({ models: [], default: '' }));
  const mlist = md.models || [];
  const mdef = preset.qcaModel || md.default || (mlist[0] && mlist[0].id) || '';
  const mopts = mlist.length
    ? mlist.map(m => `<option value="${esc(m.id)}"${m.id === mdef ? ' selected' : ''}>${esc(m.display_name || m.id)}</option>`).join('')
    : `<option value="">${tr('请先在设置中配置运行 Token')}</option>`;
  openModal(tr('添加定时任务'), `
    <label for="scGoal">${tr('每次要做什么')}</label>
    <textarea id="scGoal" placeholder="${tr('如：汇总本周运营数据，生成一份周报 weekly.md')}">${esc(preset.goal || '')}</textarea>
    <label for="scModel">${tr('执行模型')}</label>
    <select id="scModel" class="nt-model"${mlist.length ? '' : ' disabled'}>${mopts}</select>
    <label for="scMode">${tr('运行方式')}</label>
    <select id="scMode" onchange="scModeChange()">
      <option value="new_task"${preset.targetArtifact ? '' : ' selected'}>${tr('每次新建 Task')}</option>
      <option value="continue_task"${preset.targetArtifact ? ' selected' : ''}>${tr('持续同一成果')}</option>
    </select>
    <div id="scTargetBox" style="display:${preset.targetArtifact ? '' : 'none'}">
      <label for="scTarget">${tr('目标交付物路径')}</label>
      <input id="scTarget" placeholder="${tr('如：reports/weekly.md')}" value="${esc(preset.targetArtifact || '')}"/>
      <div class="muted" style="font-size:12px;margin-top:4px">${tr('持续模式会围绕同一成果和路径迭代；每次云端运行从仓库项目大脑恢复上下文。')}</div>
    </div>
    <label for="scKind">${tr('多久一次')}</label>
    <select id="scKind" onchange="scKindChange()">
      <option value="daily">${tr('每天')}</option>
      <option value="weekly">${tr('每周')}</option>
      <option value="interval">${tr('每隔一段')}</option>
    </select>
    <div id="scAtBox">
      <label id="scWdLbl" for="scWeekday" style="display:none">${tr('星期几')}</label>
      <select id="scWeekday" style="display:none">
        ${wdName.map((w, i) => `<option value="${i}">${w}</option>`).join('')}
      </select>
      <label for="scAt">${tr('时间')}</label><input id="scAt" type="time" value="09:00"/>
    </div>
    <div id="scIntBox" style="display:none">
      <label for="scMin">${tr('间隔（分钟）')}</label><input id="scMin" type="number" min="1" value="60"/>
    </div>
    <button class="btn btn-primary" onclick="submitSchedule('${esc(pid)}')">${tr('添加')}</button>`);
  setTimeout(() => { const g = $('#scGoal'); if (g) g.focus(); }, 50);
}
function scKindChange() {
  const k = $('#scKind').value;
  $('#scAtBox').style.display = k === 'interval' ? 'none' : '';
  $('#scIntBox').style.display = k === 'interval' ? '' : 'none';
  const wd = k === 'weekly';
  $('#scWeekday').style.display = wd ? '' : 'none';
  $('#scWdLbl').style.display = wd ? '' : 'none';
}
function scModeChange() {
  const continuous = $('#scMode').value === 'continue_task';
  $('#scTargetBox').style.display = continuous ? '' : 'none';
}
async function submitSchedule(pid) {
  const goal = $('#scGoal').value.trim();
  if (!goal) return toast(tr('填一下每次要做什么'));
  const kind = $('#scKind').value;
  const body = { goal, kind, at: $('#scAt').value || '09:00',
                 weekday: parseInt($('#scWeekday').value || '0', 10),
                 minutes: parseInt($('#scMin').value || '60', 10),
                 run_mode: $('#scMode').value,
                 target_artifact: $('#scTarget').value.trim() };
  if (body.run_mode === 'continue_task' && !body.target_artifact) return toast(tr('持续维护模式需要填写目标交付物路径'));
  const msel = $('#scModel');
  if (msel && msel.value) body.qca_model = msel.value;
  const r = await postJSON('/api/projects/' + pid + '/schedules', body);
  if (r.error) return toast(trApi(r.message) || tr('添加失败'));
  closeModal(); toast(tr('定时任务已设'));
  if (window._scheduleReturnToAutomation) {
    window._scheduleReturnToAutomation = false;
    _projTab = 'automation';
    go('#/p/' + pid);
  } else renderProject(pid);
}
async function toggleSchedule(sid) {
  const r = await postJSON('/api/schedules/' + sid + '/toggle', {});
  if (r.error) return toast(tr('操作失败'));
  toast(r.enabled ? tr('已启用') : tr('已暂停')); renderProject(window._projData.pid);
}
async function runScheduleNow(sid) {
  const r = await postJSON('/api/schedules/' + sid + '/run-now', {});
  if (r.error || !r.ok) return toast(tr('触发失败'));
  if (r.run && r.run.status === 'skipped') { toast(tr('本轮已跳过：Task 正在等待用户')); renderProject(window._projData.pid); return; }
  toast(tr('已立即派出一次')); renderProject(window._projData.pid);
}
function delSchedule(sid, label) {
  confirmDanger(tr('删除定时任务'), `${tr('删除定时任务')}「<b>${esc(label || '')}</b>」？<br>${tr('删除后不再自动派这个任务。')}`, `doDelSchedule('${esc(sid)}')`);
}
async function doDelSchedule(sid) {
  const r = await fetch('/api/schedules/' + sid, { method: 'DELETE' }).then(x => x.json()).catch(() => ({}));
  if (!r.deleted) return toast(tr('删除失败'));
  closeModal(); toast(tr('已删除')); renderProject(window._projData.pid);
}
async function viewFile(pid, path) {
  openModal(tr('文件 · ') + path, loadingBox());   // 原来误用 . 拼接，标题显示成 undefined
  let r;
  try { r = await getJSON('/api/projects/' + pid + '/file?path=' + encodeURIComponent(path)); }
  catch (e) { r = { error: true, message: e.message }; }
  if (r && r.error) {
    const why = r.message || ({ not_found: tr('文件不存在'), bad_path: tr('路径不允许') }[r.error] || tr('无法读取'));
    $('#modalBody').innerHTML = `<div class="muted" style="padding:8px 0">${tr('打不开这个文件')}（${esc(why)}）</div>`;
    return;
  }
  window._modalFileRaw = r.content || '';
  const meta = ((window._projData || {}).files || []).find(f => f.path === path) || {};
  window._activeProjectFileMeta = meta;
  const ext = fileExt(path), annotatable = FK_HTML.has(ext) || FK_MD.has(ext);
  let preview = `<pre id="filePre" style="margin:0;max-height:60vh;overflow:auto;font-family:var(--font-mono);font-size:12.5px;white-space:pre-wrap">${esc(r.content)}</pre>`;
  if (FK_HTML.has(ext)) preview = ftabHtmlView(pid, path, r.content || '', ext, 0);
  else if (FK_MD.has(ext)) preview = `<div class="md-view artifact-annotatable">${mdToHtml(r.content || '')}</div>`;
  $('#modalBody').innerHTML = `
    <div style="display:flex;flex-wrap:wrap;justify-content:flex-end;gap:8px;margin-bottom:8px">
      ${annotatable ? `<button class="btn btn-sm" onclick="openArtifactAnnotation('${esc(pid)}','${esc(path)}')">${tr('批注修改')}</button>` : ''}
      <button class="btn btn-sm" onclick="openFileHistory('${esc(pid)}','${esc(path)}')">${tr('版本历史')}</button>
      <button class="btn btn-sm" onclick="copyPre()">${tr('复制')}</button>
      <a class="btn btn-sm" href="/api/projects/${encodeURIComponent(pid)}/download?path=${encodeURIComponent(path)}" download>${tr('下载')}</a></div>
    ${preview}`;
}
function copyPre() {
  const pre = $('#filePre'); const text = pre ? pre.textContent : (window._modalFileRaw || ''); if (!text) return;
  navigator.clipboard.writeText(text).then(() => toast(tr('已复制'))).catch(() => toast(tr('复制失败')));
}

window.addEventListener('message', event => {
  const data = event.data || {};
  if (data.type !== 'operra.preview.selection' || typeof data.text !== 'string') return;
  for (const id of ['ftabHtmlFrame', 'fileHtmlFrame']) {
    const frame = document.getElementById(id);
    if (frame && frame.contentWindow === event.source) {
      frame.dataset.annotationSelection = data.text.trim().slice(0, 3000);
      break;
    }
  }
});

function artifactSelection() {
  for (const id of ['ftabHtmlFrame', 'fileHtmlFrame']) {
    const frame = document.getElementById(id);
    const text = frame && !frame.hidden && (frame.dataset.annotationSelection || '').trim();
    if (text) return text;
  }
  const sel = window.getSelection();
  if (!sel || sel.rangeCount < 1 || !sel.toString().trim()) return '';
  const node = sel.getRangeAt(0).commonAncestorContainer;
  const el = node.nodeType === 1 ? node : node.parentElement;
  if (!el || !el.closest('.md-view, #filePre, .code-body')) return '';
  return sel.toString().trim();
}
async function openArtifactAnnotation(pid, path) {
  const selected = artifactSelection().slice(0, 3000);
  if (!selected) return toast(tr('先在预览里选中一段内容'));
  let meta = (window._fileInboxByPath || {})[path] || window._activeProjectFileMeta || null;
  if (!meta || meta.path !== path) {
    const files = await getJSON('/api/projects/' + pid + '/files').catch(() => []);
    meta = files.find(f => f.path === path) || null;
  }
  const taskId = (meta && meta.source && meta.source.task_id) || window._taskId || '';
  if (!taskId) return toast(tr('这个文件还没有可追溯的来源任务'));
  window._annotationDraft = { pid, path, taskId, selected };
  openModal(tr('批注修改'), `<div class="annotation-target"><span class="mono">${esc(path)}</span><span>${tr('来自任务')} · ${esc((meta.source || {}).task_title || taskId)}</span></div>
    <blockquote class="annotation-quote">${esc(selected)}</blockquote>
    <label for="annotationNote">${tr('修改意见')}</label><textarea id="annotationNote" autofocus placeholder="${tr('说清楚希望这段怎么改，其他部分会保持不动')}"></textarea>
    <button class="btn btn-primary" onclick="submitArtifactAnnotation()">${tr('送回来源任务')}</button>`);
  setTimeout(() => $('#annotationNote') && $('#annotationNote').focus(), 50);
}
async function submitArtifactAnnotation() {
  const d = window._annotationDraft, note = ($('#annotationNote') || {}).value?.trim();
  if (!d || !note) return toast(tr('请填写修改意见'));
  const text = `请按下面的局部批注修改仓库内交付物；只改与批注相关的部分，保留其他内容。\n\n文件：${d.path}\n\n选中内容：\n> ${d.selected.replace(/\n/g, '\n> ')}\n\n修改意见：${note}`;
  const r = await postJSON('/api/tasks/' + d.taskId + '/message', { text }).catch(() => ({}));
  if (!r.ok) return toast(trApi(r.note) || tr('提交失败'));
  closeModal(); toast(tr('批注已送回任务'));
  if (window._taskId === d.taskId) {
    appendTaskMsg({ role: 'user', text, ts: Date.now() });
    appendTaskMsg({ role: 'sys', text: trApi(r.note) || tr('收到，按你的反馈继续。') });
  }
}

/* ---------- TASK：左=整页对话 右=文件；施工对话只在任务页（ADR-107/118） ---------- */
function failBannerDismissKey(tid) { return 'failBannerDismissed:' + tid; }
function isFailBannerDismissed(tid) {
  if (!tid) return false;
  try { return !!sessionStorage.getItem(failBannerDismissKey(tid)); } catch { return false; }
}
function dismissFailBanner(btn) {
  const el = btn && btn.closest('.fail-banner');
  if (el) el.remove();
  const tid = window._taskId;
  if (tid) try { sessionStorage.setItem(failBannerDismissKey(tid), '1'); } catch {}
}
function failBannerHtml({ tid, title, body, variant }) {
  if (!body || (tid && isFailBannerDismissed(tid))) return '';
  const cls = variant === 'warn' ? ' fail-banner--warn' : '';
  const style = variant === 'warn' ? ' style="border-color:var(--accent-soft,#635bff33)"' : '';
  return `<div class="fail-banner${cls}"${style}>
    <div class="fail-banner-head">
      <span class="fail-banner-ttl">${esc(title || tr('提示'))}</span>
      <button type="button" class="icon-btn fail-banner-close" onclick="dismissFailBanner(this)" aria-label="${tr('关闭')}">${ic('close', 14)}</button>
    </div>
    <div class="fb-b">${body}</div>
  </div>`;
}
const TAB_IC = { tasks: 'tab-tasks', files: 'tab-files', schedules: 'tab-schedule', connectors: 'tab-connector', skills: 'tab-skill', creds: 'tab-credential' };
const TASK_FILE_SYNC_COOLDOWN_MS = 120000;
const _taskFileSyncInFlight = {};

function updateTaskLayoutToggles() {
  const layout = ($('#taskSplit') || {}).dataset?.layout || 'chat';
  const map = { taskHideChat: layout === 'split', taskHideFiles: layout === 'split' };
  Object.entries(map).forEach(([id, on]) => { const el = $('#' + id); if (el) el.hidden = !on; });
  const active = layout === 'files' ? 'files' : 'chat';
  document.querySelectorAll('.task-view-switch [data-task-view]').forEach(btn => {
    const on = btn.dataset.taskView === active;
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-selected', String(on));
  });
}
function taskPanelTitleClick(panel) {
  const layout = ($('#taskSplit') || {}).dataset?.layout || 'chat';
  if (!taskSupportsSplit()) { if (layout !== panel) setTaskLayout(panel); return; }
  if ((panel === 'chat' && layout === 'files') || (panel === 'files' && layout === 'chat')) setTaskLayout('split');
}
function taskSupportsSplit() {
  return !!(window.matchMedia && window.matchMedia('(min-width: 1200px) and (orientation: landscape)').matches);
}
function taskLayoutForViewport(layout) {
  if (taskSupportsSplit()) return ['chat', 'split', 'files'].includes(layout) ? layout : 'chat';
  return layout === 'files' ? 'files' : 'chat';
}
function taskInitialLayout() {
  return 'chat';
}
function syncTaskLayoutToViewport() {
  const split = $('#taskSplit');
  if (!split) return;
  const next = taskLayoutForViewport(split.dataset.layout || 'chat');
  if (next !== split.dataset.layout) split.dataset.layout = next;
  updateTaskLayoutToggles();
  if (next === 'files') ensureFileTabsReady();
}
async function setTaskLayout(layout) {
  const split = $('#taskSplit');
  const next = taskLayoutForViewport(layout);
  if (!split || split.dataset.layout === next) return;
  split.dataset.layout = next;
  updateTaskLayoutToggles();
  if (next === 'split' || next === 'files') await ensureFileTabsReady();
}
function taskFileSyncKey(tid) { return 'taskFileSyncAt:' + tid; }
// 同步状态芯片（UX-4）：目录页顶部显示 已同步/已跳过(冷却)/同步失败，不再静默
function taskSyncChipHtml() {
  const s = window._taskSyncStatus;
  if (!s) return '';
  if (s.state === 'syncing') return `<span class="fsync">${tr('同步中…')}</span>`;
  if (s.state === 'ok') return `<span class="fsync fsync-ok">${tr('已同步')}</span>`;
  if (s.state === 'skip') return `<span class="fsync" title="${tr('2 分钟内已同步过，读缓存')}">${tr('已同步（缓存）')}</span>`;
  return `<span class="fsync fsync-bad" title="${esc(trApi(s.note) || '')}">${tr('同步失败')}${s.note ? ' · ' + esc(trApi(s.note)) : ''}</span>`;
}
function refreshSyncChip() {
  const el = document.querySelector('#ftabBody .ftree-hint');
  if (el) el.innerHTML = tr('双击文件打开预览') + taskSyncChipHtml();
}
function syncTaskFilesOnEntry(tid, pid) {
  if (!tid || !pid) return Promise.resolve({ synced: false, skipped: true });
  const now = Date.now();
  let last = 0;
  try { last = Number(sessionStorage.getItem(taskFileSyncKey(tid)) || 0); } catch { /* ignore */ }
  if (last && now - last < TASK_FILE_SYNC_COOLDOWN_MS) {
    window._taskSyncStatus = { state: 'skip' };
    return Promise.resolve({ synced: false, skipped: true });
  }
  if (_taskFileSyncInFlight[tid]) return _taskFileSyncInFlight[tid];
  window._taskSyncStatus = { state: 'syncing' };
  _taskFileSyncInFlight[tid] = syncProjectFiles(pid).then(r => {
    window._taskSyncStatus = (r && r.synced) ? { state: 'ok' }
      : (r && r.note === '未绑定仓库') ? null   // 无远端可同步 → 不摆状态芯片
      : { state: 'fail', note: (r && r.note) || '' };
    return r;
  }).finally(() => {
    try { sessionStorage.setItem(taskFileSyncKey(tid), String(Date.now())); } catch { /* ignore */ }
    delete _taskFileSyncInFlight[tid];
    refreshSyncChip();
  });
  return _taskFileSyncInFlight[tid];
}
async function ensureFileTabsReady() {
  if (!window._ftabs || window._ftabsReady) return;
  window._ftabsReady = true;
  const body = $('#ftabBody');
  if (window._taskFileEntrySync && body) body.innerHTML = loadingBox(tr('同步文件…'));
  if (window._taskFileEntrySync) await window._taskFileEntrySync.catch(() => ({}));
  const ft = window._ftabs;
  if (ft.active && ft.active !== FTAB_DIR) loadFtab(ft.active);
  else renderFtabDir();
  if (window._filesDirty) { window._filesDirty = false; if (ft.active === FTAB_DIR) renderFtabDir(); else if (ft.active) loadFtab(ft.active); }
}

function taskResultText(t) {
  const conv = (t.conversation || []).filter(m => m.role === 'bot' && m.deliverable && (m.text || '').trim());
  const raw = conv.length ? conv[conv.length - 1].text : '';
  const projected = raw.split('\n').map(x => x.replace(/^#+\s*/, '').trim()).find(x => x && !/^(结论|完成项|交付物|验证|风险)[：:]?$/.test(x));
  return projected || '';
}
function taskOwnedFiles(t, files) {
  const refs = new Set((t.artifacts || []).filter(a => a.kind === 'file').map(a => a.ref || a.name).filter(Boolean));
  return (files || []).filter(f => ((f.source || {}).task_id === t.id) || refs.has(f.path));
}
function dismissTaskOutcome(btn) {
  const el = btn && btn.closest('.task-outcome');
  if (el) el.remove();
}
function taskOutcomeHtml(t, files) {
  // 文件栏展示整个项目，但任务成果区只能认本 Task 的来源/Artifact，避免拿别人的成果冒充完成。
  const g = inboxGroups(taskOwnedFiles(t, files)), result = taskResultText(t);
  const settled = ['ready', 'done'].includes(t.bucket);
  let state = 'working', label = tr('正在形成成果'), title = result || tr('任务正在执行'), note = tr('过程会安静地收在下方，正式结果将在这里更新。');
  if (t.bucket === 'error') { state = 'error'; label = tr('需要处理'); title = trApi(t.fail_reason) || tr('这次执行没有成功'); note = tr('可以查看已同步文件，或在下方告诉它换一种做法。'); }
  else if (settled && g.deliverable.length) { state = 'ready'; label = tr('成果已就绪'); title = result || tr('任务已经完成'); note = tr('交付物已登记并可追溯到本任务。'); }
  else if (settled && g.project.length) { state = 'verify'; label = tr('成果待确认'); title = tr('找到了本任务文件，但尚未登记为交付物'); note = tr('项目文件已经刷新。请检查文件，并让任务明确登记最终交付物。'); }
  else if (settled) { state = 'missing'; label = tr('交付物未登记'); title = tr('还没有可验证的交付物'); note = tr('右侧仓库的“已同步”只表示文件列表已刷新，不代表本任务的交付物已登记。'); }
  const covers = g.deliverable.slice(0, 4).map(f => {
    const ext = (f.path.split('.').pop() || 'file').slice(0, 6).toUpperCase();
    return `<button class="artifact-cover" onclick="openTaskArtifact('${esc(f.path)}')"><span>${esc(ext)}</span><b>${esc(f.path.split('/').pop())}</b><small>${tr((f.verification || {}).label || '已在项目仓库')}</small></button>`;
  }).join('');
  return `<section class="task-outcome ${state}"><button type="button" class="icon-btn outcome-close" onclick="dismissTaskOutcome(this)" aria-label="${tr('关闭')}" title="${tr('关闭')}">${ic('close', 14)}</button><div class="outcome-copy"><span class="outcome-state"><i></i>${label}</span><h2>${esc(title)}</h2><p>${esc(note)}</p><div class="outcome-actions">${g.deliverable.length ? `<button class="btn btn-primary" onclick="openTaskArtifact('${esc(g.deliverable[0].path)}')">${tr('打开交付物')}</button>` : ''}<button class="btn btn-sm" onclick="focusTaskComposer()">${state === 'ready' ? tr('继续迭代') : tr('补充指令')}</button>${settled ? `<button class="btn btn-sm" onclick="scheduleCurrentTask()">${tr('设为自动运行')}</button>` : ''}</div></div>${covers ? `<details class="outcome-artifacts"><summary><span>${tr('交付物')}</span><em>${g.deliverable.length}</em><small>${tr('点击展开')}</small></summary><div class="artifact-covers">${covers}</div></details>` : ''}</section>`;
}
function focusTaskComposer() { const i = $('#taskInput'); if (i) { i.focus(); i.scrollIntoView({ block: 'center' }); } }
async function openTaskArtifact(path) { await setTaskLayout('files'); openFtab(path); }
function scheduleCurrentTask() {
  const t = window._taskDetail;
  if (!t || !t.project_id) return toast(tr('项目不存在'));
  const grouped = inboxGroups(taskOwnedFiles(t, window._taskFilesSnapshot || []));
  const target = grouped.deliverable.length ? grouped.deliverable[0].path : '';
  addSchedule(t.project_id, { goal: t.goal || t.title, targetArtifact: target,
    qcaModel: t.qca_model || '', fromTask: true });
}

async function renderTask(tid) {
  app.innerHTML = loadingBox(tr('加载任务…'));
  const t = await getJSON('/api/tasks/' + tid);
  if (t.error) {   // 同上：500 别显示成「任务不存在」
    const nf = t.error === 'not_found';
    app.innerHTML = emptyBox(tr(nf ? '任务不存在' : '加载失败'), nf ? '' : esc(t.message || ''));
    setTitle(tr(nf ? '任务不存在' : '加载失败')); return;
  }
  let projName = tr('项目');
  if (t.project_id) { try { projName = (await getJSON('/api/projects/' + t.project_id)).name || tr('项目'); } catch {} }
  const taskFiles = t.project_id ? await getJSON('/api/projects/' + t.project_id + '/files').catch(() => []) : [];
  const projHref = t.project_id ? '#/p/' + t.project_id : '#/';
  setCrumbs([{ href: projHref, label: projName }, { label: t.title }]); setTitle(t.title);   // 去掉第一级「项目」，直接从项目名开始

  // 整页对话：把「进展(Oopz) + 你的追加指令」合成一条正序会话（旧→新，新在底部，就跟工作台一样）
  window._taskConv = (t.conversation || []).map(m => ({
    role: m.role, text: m.text, ts: m.ts ? new Date(m.ts).getTime() : 0, seq: m.seq || 0,
    process: !!m.process, deliverable: !!m.deliverable,
  }));
  window._taskConvSeq = window._taskConv.reduce((mx, m) => Math.max(mx, m.seq || 0), 0);
  window._taskId = t.id;
  window._taskDetail = t;
  window._taskFilesSnapshot = taskFiles;
  // 文件视图：只准备可打开的任务产物引用，不在进入页面时预开标签。
  const fileArts = (t.artifacts || []).filter(a => a.kind === 'file' && (a.ref || a.name) && t.project_id).map(a => a.ref || a.name);
  // 大文件产物（GitHub Release 指针，ADR-108）：不在仓库正文里，单独给一条可点的下载入口
  const relArts = (t.artifacts || []).filter(a => a.kind === 'release_asset' && a.name);
  const initialTaskLayout = taskInitialLayout();

  window._taskCtx = { id: t.id, title: t.title, pid: t.project_id, fail_reason: t.fail_reason || '' };   // 供删除后导航 + 取标题 + 反馈预填
  app.classList.add('task-route');   // 任务页填满可视区、内部滚动（CSS 见 #app.task-route）
  app.innerHTML = `
    <div class="task-head">
      <h1>${esc(t.title)}</h1>
      <div class="task-head-meta">${t.qca_model ? `<span class="task-model-tag" title="${tr('创建后不可更换')}">${tr('模型')} · ${esc(t.qca_model)}</span>` : ''}</div>
      <div class="task-head-acts">
        <button class="btn-danger-link" onclick="delTask('${esc(t.id)}')" title="${tr('删除任务')}">${tr('删除任务')}</button>
      </div>
    </div>
    ${taskOutcomeHtml(t, taskFiles)}
    ${t.interrupted && t.bucket !== 'error' ? failBannerHtml({ tid: t.id, title: tr('执行被打断'), variant: 'warn',
      body: tr('上次执行被服务重启打断，已自动收口。在下方输入框追加指令即可续跑。') }) : ''}
    ${t.bucket === 'error' && t.fail_reason ? failBannerHtml({ tid: t.id, title: tr('执行未成功'),
      body: `${esc(trApi(t.fail_reason))}<br><span class="muted">${tr('想继续就在下方输入框直接说，让它换个做法。')}</span> <button class="btn btn-sm" onclick="reportTaskError()">${tr('反馈这个问题')}</button>` }) : ''}
    <div class="task-view-switch" role="tablist" aria-label="${tr('任务视图')}">
      <button type="button" role="tab" data-task-view="chat" onclick="setTaskLayout('chat')">${ic('chat', 15)}<span>${tr('对话')}</span></button>
      <button type="button" role="tab" data-task-view="files" onclick="setTaskLayout('files')">${ic('folder', 15)}<span>${tr('文件')}</span></button>
    </div>
    <div class="task-split" id="taskSplit" data-layout="${initialTaskLayout}">
      <section class="t-col t-chat-col" id="taskChatCol">
        <div class="t-col-h">
          <button type="button" class="t-panel-toggle" onclick="taskPanelTitleClick('chat')" title="${tr('对话')}" aria-label="${tr('对话')}">
            ${ic('chat', 18, 't-panel-ico')}<span id="liveTag" class="t-live-tag"></span>
          </button>
          <div class="t-col-acts">
            <button type="button" class="icon-btn t-layout-btn" id="taskHideChat" onclick="setTaskLayout('files')" title="${tr('收起对话栏')}" aria-label="${tr('收起对话栏')}" hidden>${ic('panel-collapse-left', 14)}</button>
          </div>
        </div>
        <div class="zen-river" id="zenRiver"><i class="zr-line"></i></div>
        <div class="task-convo" id="taskConvo"></div>
        <div class="task-composer">
          <div class="task-attach" id="taskAttach"></div>
          <div class="task-composer-row">
            <button class="xo-attach-btn" onclick="document.getElementById('taskFileInput').click()" title="${tr('上传文件（可多选）')}" aria-label="${tr('上传文件')}">${ic('attach', 16)}</button>
            <input type="file" id="taskFileInput" multiple accept="${NT_ACCEPT}" style="display:none" onchange="taskPickFiles(event)"/>
            <textarea id="taskInput" rows="1" data-i18n-ph="说下一步怎么做…" placeholder="${tr('说下一步怎么做…')}"
              oninput="autosize(this)" onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();taskSay()}"></textarea>
            <button class="stop-btn" id="taskStop" onclick="taskInterrupt()" title="${tr('打断')}" aria-label="${tr('打断')}"
              style="display:${t.bucket === 'running' ? 'grid' : 'none'}">${ic('stop', 14)}</button>
            <button class="send-btn" id="taskSend" onclick="taskSay()" aria-label="${tr('发送')}">${ic('send', 18)}</button>
          </div>
        </div>
      </section>
      <section class="t-col t-files-col" id="taskFilesCol">
        <div class="t-col-h">
          <button type="button" class="t-panel-toggle" onclick="taskPanelTitleClick('files')" title="${tr('文件')}" aria-label="${tr('文件')}">
            ${ic('folder', 18, 't-panel-ico')}
          </button>
          <div class="t-col-acts">
            <button type="button" class="icon-btn t-layout-btn" id="taskHideFiles" onclick="setTaskLayout('chat')" title="${tr('收起文件栏')}" aria-label="${tr('收起文件栏')}" hidden>${ic('panel-collapse-right', 14)}</button>
          </div>
        </div>
        <div class="ftab-bar" id="ftabBar"></div>
        ${relArts.length ? `<div class="rel-arts"><span class="rel-arts-l">${tr('大文件产物')}</span>${relArts.map(a => a.url
          ? `<a class="rel-art" href="${esc(a.url)}" target="_blank" rel="noopener" title="${esc(a.preview || '')}">${esc(a.name)}${ic('external', 11)}</a>`
          : `<button type="button" class="rel-art" onclick="openFtab('artifacts/manifest.json')" title="${esc(a.preview || '')}">${esc(a.name)}</button>`).join('')}</div>` : ''}
        <div class="t-col-b" id="ftabBody"></div>
      </section>
    </div>`;
  renderTaskConvo();
  updateTaskLayoutToggles();
  await initFileTabs(t.project_id, fileArts);
  window._taskFileEntrySync = syncTaskFilesOnEntry(t.id, t.project_id);
  if (t.status === 'running' || t.status === 'queued' || t.status === 'triage') openTaskStream(tid);
  // 看过即清红点（记录用户已查看最新进度）
  postJSON('/api/tasks/' + tid + '/seen', {}).catch(() => {});
  // 任务页隐藏浮窗；浮窗上下文归到所属项目（ADR-118 下线任务线程）
  if (typeof setXoContext === 'function' && t.project_id) {
    setXoContext({ type: 'project', id: t.project_id, label: projName, pid: t.project_id });
  }
  try {   // handoff 深链：预填 composer（若从 Oopz 带话跳转过来）
    const pf = JSON.parse(sessionStorage.getItem('operra_handoff_prefill') || 'null');
    if (pf && pf.taskId === tid && pf.text) {
      sessionStorage.removeItem('operra_handoff_prefill');
      setTimeout(() => { const inp = $('#taskInput'); if (inp) { inp.value = pf.text; autosize(inp); inp.focus(); } }, 50);
    }
  } catch { /* ignore */ }
}

// 任务整页对话：渲染 / 追加 / 发送 —— 复用 Oopz 的消息气泡样式（xoMsgHtml），观感与工作台一致。
// 过程类叙述（工具调用/思考中/正在…）折叠成「执行过程 · N 步」块，默认收起——只透出实质结果，
// 聊天记录不被过程刷屏；点开可看全部（ADR-112）。分类与 app/engine/resilience.is_process_narration 对齐。
function looksLikeDeliverable(t) {
  t = (t || '').trim();
  if (!t) return false;
  if (t.length > 240) return true;
  if (/^#{1,3}\s/m.test(t)) return true;
  if (/\*\*[^*]+\*\*/.test(t) && t.length > 80) return true;
  return /^(搞定|完成|结论|报告|结果|以下是|更新：|已完成|好了[，,]|总结|交付)/.test(t);
}
function isProcNoiseOnly(t) {
  t = (t || '').trim();
  if (!t) return true;
  return /^(请求)?使用工具\s/i.test(t) || /^(Running|Using|Calling)\s/i.test(t)
    || /^（思考中/.test(t) || t === '继续执行'
    || (/^正在/.test(t) && t.length <= 40) || /(重试|派发执行)…$/.test(t)
    || /^`\s*标签/.test(t) || /<parameter/.test(t)
    || /^(Bash|Read|Write|Edit|Grep|Glob|WebFetch|WebSearch|TodoWrite)\b/i.test(t);
}
function isProcMsg(m) {
  if (!m || m.role !== 'bot') return false;
  if (m.deliverable || m.ask) return false;
  if (m.process) return true;
  const t = (m.text || '').trim();
  if (!t) return true;
  if (isProcNoiseOnly(t)) return true;
  if (looksLikeDeliverable(t)) return false;
  if (t.length <= 200) return true;
  return false;
}
function procPreviewText(text) {
  const t = (text || '').trim();
  if (!t || isProcNoiseOnly(t)) return '';
  return t.length > 80 ? t.slice(0, 77) + '…' : t;
}
function procSummaryLast(msgs) {
  for (let i = msgs.length - 1; i >= 0; i--) {
    const p = procPreviewText(msgs[i].text);
    if (p) return p;
  }
  return '';
}
function finalizeProcBlock(el) {
  if (!el || !el.classList.contains('convo-proc-live')) return;
  el.classList.replace('convo-proc-live', 'convo-proc-done');
  const dots = el.querySelector('.cp-dots');
  if (dots) dots.outerHTML = '<span class="cp-check" aria-hidden="true">✓</span>';
  const texts = [...el.querySelectorAll('.cp-body .bubble')].map(b => (b.textContent || '').trim());
  let summary = '';
  for (let i = texts.length - 1; i >= 0; i--) {
    summary = procPreviewText(texts[i]);
    if (summary) break;
  }
  const cp = el.querySelector('.cp-last');
  if (cp) {
    if (summary) cp.textContent = summary;
    else cp.remove();
  }
}
function finalizeAllProcBlocks(box) {
  if (!box) return;
  box.querySelectorAll('.convo-proc-live').forEach(finalizeProcBlock);
}
function procGroupHtml(msgs, live) {
  const isLive = live === true;
  const inner = msgs.map(m => xoMsgHtml(m, { role: 'bot' })).join('');   // prev=bot → 紧凑无头像
  const preview = isLive
    ? procPreviewText(msgs.length ? (msgs[msgs.length - 1].text || '') : '')
    : procSummaryLast(msgs);
  const lastLine = preview
    ? `<span class="cp-last">${esc(preview)}</span>`
    : (isLive ? `<span class="cp-last cp-muted">${tr('执行中…')}</span>` : '');
  const cls = isLive ? 'convo-proc convo-proc-live' : 'convo-proc convo-proc-done';
  const lead = isLive
    ? '<span class="cp-dots"><i></i><i></i><i></i></span>'
    : '<span class="cp-check" aria-hidden="true">✓</span>';
  return `<details class="${cls}"><summary>
      ${lead}<span class="cp-n">${tr('执行过程')} · ${msgs.length} ${tr('步')}</span>
      ${lastLine}</summary>
    <div class="cp-body">${inner}</div></details>`;
}
function taskConvChunk(conv) {
  let html = '', proc = [], prev = null;
  const flush = () => { if (proc.length) { html += procGroupHtml(proc, false); proc = []; prev = null; } };
  for (const m of conv) {
    if (isProcMsg(m)) { proc.push(m); continue; }
    flush(); html += xoMsgHtml(m, prev); prev = m;
  }
  flush(); return html;
}
function renderTaskConvo() {
  const box = $('#taskConvo'); if (!box) return;
  const conv = window._taskConv || [];
  if (!conv.length) { box.innerHTML = `<div class="convo-empty">${tr('还没有执行记录。')}</div>`; return; }
  const userIdx = conv.map((m, i) => m.role === 'user' ? i : -1).filter(i => i >= 0);
  const cut = userIdx.length > 1 ? userIdx[userIdx.length - 1] : 0;
  const older = cut > 0 ? conv.slice(0, cut) : [];
  const latest = cut > 0 ? conv.slice(cut) : conv;
  const history = older.length ? `<details class="convo-history"><summary><span>${tr('较早的运行记录')}</span><small>${older.length} ${tr('条消息')} · ${tr('按需展开')}</small></summary><div class="convo-history-body">${taskConvChunk(older)}</div></details>` : '';
  box.innerHTML = history + `<div class="convo-latest"><div class="convo-latest-label">${tr('当前一轮')}</div>${taskConvChunk(latest)}</div>`;
  box.scrollTop = box.scrollHeight;
}
function appendTaskMsg(m) {
  const box = $('#taskConvo'); if (!box) return;
  const conv = window._taskConv || (window._taskConv = []);
  if (m.seq && conv.some(x => x.seq === m.seq)) return;   // seq 为权威去重键；不按全文挡新轮同文案
  const ph = box.querySelector('.convo-empty'); if (ph) ph.remove();
  if (!m.ts) m.ts = Date.now();
  const stick = convoNearBottom(box);   // 智能滚动：只有本来就贴底才跟随（不打断回看）
  if (m.role === 'bot') zenDrop(isProcMsg(m) ? 'zen' : 'sage');   // 时间之河：过程=赭石，成果=苔绿
  if (m.role === 'bot') {
    renderTaskPartial('');              // 实质消息落地 → 打字中气泡退场
    // 新一轮活动到达 = 排队的指令已被消化 → 摘掉「排队中」标记
    box.querySelectorAll('.msg-user.queued').forEach(el => { el.classList.remove('queued'); const b = el.querySelector('.q-badge'); if (b) b.remove(); });
  }
  const partial = document.getElementById('taskPartial');   // 打字中气泡始终保持在最后
  const prev = conv[conv.length - 1];
  if (isProcMsg(m)) {
    // 实时过程 → 并进末尾的过程块（没有就新开一个，保持收起）；摘要行实时刷步数+最新一步
    let d = partial ? partial.previousElementSibling : box.lastElementChild;
    if (!(d && d.classList && d.classList.contains('convo-proc'))) {
      (partial || null) ? partial.insertAdjacentHTML('beforebegin', procGroupHtml([], true))
                        : box.insertAdjacentHTML('beforeend', procGroupHtml([], true));
      d = partial ? partial.previousElementSibling : box.lastElementChild;
    }
    d.querySelector('.cp-body').insertAdjacentHTML('beforeend', xoMsgHtml(m, { role: 'bot' }));
    const n = d.querySelectorAll('.cp-body > .msg').length;
    d.querySelector('.cp-n').textContent = `${tr('执行过程')} · ${n} ${tr('步')}`;
    const preview = procPreviewText(m.text || '');
    let cp = d.querySelector('.cp-last');
    if (preview) {
      if (!cp) {
        d.querySelector('summary').insertAdjacentHTML('beforeend', `<span class="cp-last">${esc(preview)}</span>`);
      } else {
        cp.textContent = preview;
        cp.classList.remove('cp-muted');
      }
    } else if (cp) {
      cp.textContent = tr('执行中…');
      cp.classList.add('cp-muted');
    }
  } else {
    finalizeAllProcBlocks(box);   // 实质消息落地 → 前面的过程块停动画、摘要不再「思考中」
    // 上一条是过程（进了折叠块）→ 本条别按「连续 bot」省略头像
    const html = xoMsgHtml(m, isProcMsg(prev) ? null : prev);
    partial ? partial.insertAdjacentHTML('beforebegin', html) : box.insertAdjacentHTML('beforeend', html);
  }
  conv.push(m);
  if (stick) box.scrollTop = box.scrollHeight;
}
// 任务页附件（ADR-114）：文本文件落项目仓库 inputs/ 目录，发送时在消息里告知 agent 文件在哪
const _taskFiles = [];
function taskPickFiles(e) {
  (async () => {
    for (const f of e.target.files) {
      if (f.size > 1048576) { toast(tr('文件超过 1MB')); continue; }
      if (!extOk(f.name)) { toast(tr('只支持文本类文件')); continue; }
      try { _taskFiles.push({ name: f.name, content: await f.text() }); } catch { toast(tr('读取失败')); }
    }
    e.target.value = ''; renderTaskAttach();
  })();
}
function renderTaskAttach() {
  const box = $('#taskAttach'); if (!box) return;
  box.innerHTML = _taskFiles.map((f, i) =>
    `<span class="xo-chip" title="${esc(f.name)}"><span class="xo-chip-n">${esc(f.name)}</span><button onclick="_taskFiles.splice(${i},1);renderTaskAttach()" aria-label="${tr('移除')}">${ic('close', 10)}</button></span>`).join('');
  box.style.display = _taskFiles.length ? 'flex' : 'none';
}
async function taskSay() {
  const inp = $('#taskInput'); if (!inp) return;
  const text = inp.value.trim();
  const files = _taskFiles.slice();
  if (!text && !files.length) return;
  inp.value = ''; autosize(inp);
  const btn = $('#taskSend'); if (btn) btn.disabled = true;
  let sendText = text;
  if (files.length) {   // 先落仓库，再把「文件在哪」带进消息（agent 在仓库里能直接读）
    _taskFiles.length = 0; renderTaskAttach();
    const pid = (window._taskCtx || {}).pid;
    let ok = 0;
    for (const f of files) { const r = await postJSON('/api/projects/' + pid + '/files', { name: f.name, content: f.content }).catch(() => ({})); if (r && r.ok) ok++; }
    if (ok) scheduleFilesRefresh(pid);
    appendTaskMsg({ role: 'sys', text: tr('已上传 ') + ok + tr(' 个文件到项目仓库') });
    const paths = files.map(f => 'inputs/' + f.name).join('、');
    sendText = `${tr('（我刚上传了文件到仓库 inputs/ 目录：')}${paths}${tr('）')}${text ? '\n' + text : ''}`;
  }
  if (text) appendTaskMsg({ role: 'user', text });
  const tid = window._taskId;
  const r = await postJSON('/api/tasks/' + tid + '/message', { text: sendText }).catch(() => ({}));
  if (btn) btn.disabled = false;
  const sys = trApi(r.note) || (typeof r.error === 'string' ? r.error : trApi(r.message)) || (r.ok ? tr('已收到') : tr('未处理'));
  appendTaskMsg({ role: 'sys', text: sys });
  if (r.ok && (r.note || '').includes('已记下')) {   // 执行中追加 → 排队可见（一线工具惯例）
    const us = document.querySelectorAll('#taskConvo > .msg-user');
    const last = us[us.length - 1];
    if (last) { last.classList.add('queued'); last.insertAdjacentHTML('beforeend', `<span class="q-badge">${tr('已排队 · 本轮结束后执行')}</span>`); }
  }
  if (r.ok) { setStopVisible(true); openTaskStream(tid); }   // 接上实时进展 + 可打断（回执气泡已确认，不再弹 toast）
  inp.focus();
}
// 打字机（ADR-114）：正在生成中的消息实时渲染成「打字中」气泡；完整消息落地(ACTIVITY)时移除。
// 智能滚动：用户在回看历史（不在底部附近）时不打断，只有贴近底部才跟随滚动。
function convoNearBottom(box) { return box.scrollHeight - box.scrollTop - box.clientHeight < 90; }
function renderTaskPartial(text) {
  const box = $('#taskConvo'); if (!box) return;
  let d = document.getElementById('taskPartial');
  if (!text) { if (d) d.remove(); return; }
  const stick = convoNearBottom(box);
  if (!d) {
    box.insertAdjacentHTML('beforeend',
      `<div class="msg msg-bot" id="taskPartial"><span class="xo-ava sm msg-ava"></span>` +
      `<div class="msg-body"><div class="bubble b-bot b-md typing-live"></div></div></div>`);
    d = document.getElementById('taskPartial');
  }
  d.querySelector('.bubble').innerHTML = mdToHtml(text, { breaks: true });
  if (stick) box.scrollTop = box.scrollHeight;
}
// 打断（ADR-113）：停下当前执行，任务回到歇脚态；会话保留，直接说下一步即继续
function setStopVisible(on) { const b = $('#taskStop'); if (b) b.style.display = on ? 'grid' : 'none'; }
async function taskInterrupt() {
  const b = $('#taskStop'); if (b) b.disabled = true;
  const r = await postJSON('/api/tasks/' + window._taskId + '/interrupt', {}).catch(() => ({}));
  appendTaskMsg({ role: 'sys', text: trApi(r.note) || (r.ok ? tr('正在停下…') : tr('未能打断')) });
  if (b) b.disabled = false;
  if (!r.ok) setStopVisible(false);
}

/* ---------- 任务右栏：常驻「文件」目录页（双击打开）+ 多标签文件预览 ---------- */
const FTAB_DIR = '__operra_file_directory__';   // 目录页这个特殊「标签」始终在最左、默认打开
async function syncProjectFiles(pid) {
  if (!pid) return { synced: false };
  return await postJSON('/api/projects/' + pid + '/sync', {}).catch(() => ({}));
}
async function pullProjectFiles(pid) {
  if (!pid) return { pulled: false };
  return await postJSON('/api/projects/' + pid + '/pull', {}).catch(() => ({}));
}
async function initFileTabs(pid, paths) {
  window._ftabs = { pid, open: [], active: FTAB_DIR };
  window._ftabsReady = false;
  window._inboxOpen = new Set();
  window._ftreeExpanded = new Set();   // 每次进入任务都从收起的目录开始；用户可按需展开。
  renderFtabs();
}
function renderFtabs() {
  const bar = $('#ftabBar'); if (!bar) return;
  const ft = window._ftabs;
  const dir = `<span class="ftab ftab-dir ${ft.active === FTAB_DIR ? 'on' : ''}" role="tab" tabindex="0" onclick="openFtabDir()" onkeydown="if(event.key==='Enter')openFtabDir()" title="${tr('文件目录')}" aria-label="${tr('文件目录')}">${ic('folder', 13)}</span>`;
  const files = ft.open.map(p =>
    `<span class="ftab ${p === ft.active ? 'on' : ''}" role="tab" tabindex="0" onclick="openFtab('${esc(p)}')" title="${esc(p)}">
      <span class="ftab-n">${esc(p.split('/').pop())}</span>
      <span class="ftab-x" onclick="event.stopPropagation();closeFtab('${esc(p)}')" aria-label="${tr('关闭')}">${ic('close', 10)}</span></span>`).join('');
  bar.innerHTML = dir + files;
}
function openFtabDir() {
  const ft = window._ftabs; if (!ft) return;
  ft.active = FTAB_DIR; renderFtabs();
  window._filesDirty = false;
  renderFtabDir();
}
function openFtab(path) {
  const ft = window._ftabs; if (!ft) return;
  if (!ft.open.includes(path)) ft.open.push(path);
  ft.active = path; renderFtabs(); loadFtab(path);
}
function closeFtab(path) {
  const ft = window._ftabs; if (!ft) return;
  const i = ft.open.indexOf(path); if (i < 0) return;
  ft.open.splice(i, 1);
  if (ft.active === path) {                       // 关掉当前页：落到相邻文件，没有就回目录页
    const next = ft.open[Math.max(0, i - 1)] || null;
    ft.active = next || FTAB_DIR; renderFtabs();
    if (next) loadFtab(next); else renderFtabDir();
  } else { renderFtabs(); }
}
// 文件目录页：项目文件按文件夹组织成目录树，文件夹可折叠/展开，双击文件打开预览
let _filesRefreshTimer = null;
let _filesCacheBust = 0;
function scheduleFilesRefresh(pid, opts = {}) {
  if (!pid || !window._ftabs || window._ftabs.pid !== pid) return;
  clearTimeout(_filesRefreshTimer);
  const run = () => {
    if (!window._ftabsReady) { window._filesDirty = true; return; }
    const ft = window._ftabs;
    if (!ft || ft.pid !== pid) return;
    if (ft.active === FTAB_DIR) renderFtabDir();
    else if (ft.active) loadFtab(ft.active, { bust: true });
  };
  if (opts.immediate) run();
  else _filesRefreshTimer = setTimeout(run, 300);
}
async function refreshTaskFilesAfterRun(pid) {
  if (!pid || !window._ftabs || window._ftabs.pid !== pid) return;
  await pullProjectFiles(pid);
  _filesCacheBust = Date.now();
  scheduleFilesRefresh(pid, { immediate: true });
  refreshSyncChip();
}
async function renderFtabDir() {
  const body = $('#ftabBody'); const ft = window._ftabs; if (!body || !ft) return;
  body.innerHTML = loadingBox();
  const files = await getJSON('/api/projects/' + ft.pid + '/files').catch(() => []);
  if (!window._ftabs || window._ftabs.active !== FTAB_DIR || $('#ftabBody') !== body) return;   // 已切走
  if (!files.length) { body.innerHTML = emptyBox(tr('项目文件夹还是空的'), tr('任务产出文件后会出现在这里。')); return; }
  window._fileInboxByPath = Object.fromEntries(files.map(f => [f.path, f]));
  window._ftree = ftreeBuild(files);   // 仍缓存完整树，供后续预览/刷新保持兼容
  body.innerHTML = `<div class="ftree-hint muted">${tr('双击文件打开预览')}${taskSyncChipHtml()}</div>${deliverableInboxHtml(ft.pid, files, true)}`;
}
function ftreeBuild(files) {
  const root = {};
  files.forEach(f => {
    const parts = (f.path || '').split('/'); let node = root;
    parts.forEach((seg, i) => {
      if (i === parts.length - 1) { node[seg] = { __file: f }; }
      else { node[seg] = (node[seg] && !node[seg].__file) ? node[seg] : {}; node = node[seg]; }
    });
  });
  return root;
}
function ftreeToggle(dir) {
  const s = window._ftreeExpanded || (window._ftreeExpanded = new Set());
  if (s.has(dir)) s.delete(dir); else s.add(dir);
  const box = $('#ftreeBox'); if (box && window._ftree) box.innerHTML = ftreeHtml(window._ftree, 0, '');
  else renderFtabDir();   // 交付物收件箱按分组渲染多个 tree，统一重新投影即可
}
function ftreeHtml(node, depth, prefix) {
  const expanded = window._ftreeExpanded || (window._ftreeExpanded = new Set());
  const names = Object.keys(node).sort((a, b) => {
    const af = !!node[a].__file, bf = !!node[b].__file;
    if (af !== bf) return af ? 1 : -1;   // 文件夹在前，文件在后
    return a.localeCompare(b);
  });
  return names.map(name => {
    const ch = node[name]; const pad = `padding-left:${depth * 14 + 10}px`;
    if (ch.__file) {
      const f = ch.__file;
      return `<div class="ftree-f" style="${pad}" tabindex="0" role="button" title="${tr('双击打开')}：${esc(f.path)}"
        ondblclick="openFtab('${esc(f.path)}')" onkeydown="if(event.key==='Enter')openFtab('${esc(f.path)}')">
        <span class="ftree-ic">${ic('file', 12)}</span><span class="ftree-n">${esc(name)}</span><span class="ftree-z">${fmtBytes(f.size)}</span>
        ${f.source ? `<span class="ftree-source">${inboxSourceHtml(f)}</span><a class="inbox-download" href="/api/projects/${encodeURIComponent((window._ftabs || {}).pid || '')}/download?path=${encodeURIComponent(f.path)}" download onclick="event.stopPropagation()">${tr('下载')}</a>` : ''}</div>`;
    }
    const full = prefix ? prefix + '/' + name : name;
    const col = !expanded.has(full);
    const head = `<div class="ftree-d" style="${pad}" tabindex="0" role="button" aria-expanded="${!col}" title="${col ? tr('展开') : tr('收起')}"
      onclick="ftreeToggle('${esc(full)}')" onkeydown="if(event.key==='Enter')ftreeToggle('${esc(full)}')">
      <span class="ftree-ic ftree-caret">${ic(col ? 'chevron-right' : 'chevron-down', 11)}</span><span class="ftree-n">${esc(name)}</span></div>`;
    return head + (col ? '' : ftreeHtml(ch, depth + 1, full));
  }).join('');
}
/* ---------- 按文件格式选不同预览：图片/Markdown/CSV/代码/纯文本，打不开的就不预览 ---------- */
function fileExt(p) { const m = /\.([a-z0-9]+)$/i.exec(p || ''); return m ? m[1].toLowerCase() : ''; }
const FK_IMG = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'ico', 'avif']);
const FK_HTML = new Set(['html', 'htm']);
const FK_MD = new Set(['md', 'markdown', 'mdown']);
const FK_CSV = new Set(['csv', 'tsv']);
const FK_CODE = new Set(['js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx', 'py', 'json', 'jsonc', 'css', 'scss', 'less',
  'xml', 'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf', 'sh', 'bash', 'zsh', 'sql', 'go', 'rs', 'rb', 'php', 'java', 'kt',
  'c', 'h', 'cpp', 'cc', 'hpp', 'swift', 'vue', 'svelte', 'lua', 'r', 'pl', 'dart', 'gradle', 'env']);
const FK_NOPREVIEW = new Set(['pdf', 'zip', 'tar', 'gz', 'tgz', 'rar', '7z', 'exe', 'dll', 'bin', 'so', 'dylib', 'wasm', 'class', 'o',
  'woff', 'woff2', 'ttf', 'otf', 'eot', 'mp4', 'mov', 'avi', 'mkv', 'webm', 'mp3', 'wav', 'flac', 'ogg',
  'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'psd', 'sketch']);
function ftabHead(path, copyable, annotatable) {
  const pid = window._ftabs && window._ftabs.pid;
  const dl = pid ? `<a class="btn btn-sm" href="/api/projects/${encodeURIComponent(pid)}/download?path=${encodeURIComponent(path)}" download>${tr('下载')}</a>` : '';
  const history = pid ? `<button class="btn btn-sm" onclick="openFileHistory('${esc(pid)}','${esc(path)}')">${tr('版本历史')}</button>` : '';
  return `<div class="ftab-tools"><span class="mono ftab-path" title="${esc(path)}">${esc(path)}</span>${annotatable ? `<button class="btn btn-sm" onclick="openArtifactAnnotation('${esc(pid)}','${esc(path)}')">${tr('批注修改')}</button>` : ''}${history}${copyable ? `<button class="btn btn-sm" onclick="copyFtab()">${tr('复制')}</button>` : ''}${dl}</div>`;
}
function ftabNoPreview(ext) {
  return `<div class="ftab-nopreview"><div class="np-ext">${esc((ext || '?').toUpperCase().slice(0, 5))}</div>
    <div class="muted">${tr('这个格式不方便在浏览器里预览。')}</div></div>`;
}
function ftabImgErr(img) { try { img.parentElement.innerHTML = `<div class="muted" style="padding:12px">${tr('图片加载失败')}</div>`; } catch {} }
function ftabHtmlMode(mode) {
  const frame = $('#ftabHtmlFrame'), src = $('#ftabHtmlSource');
  const tabs = document.querySelectorAll('.ftab-html-tabs .btn');
  if (!frame || !src) return;
  const preview = mode === 'preview';
  frame.hidden = !preview; src.hidden = preview;
  tabs.forEach((b, i) => b.classList.toggle('on', preview ? i === 0 : i === 1));
}
function ftabHtmlView(pid, path, content, ext, bust) {
  const q = bust ? `?v=${encodeURIComponent(bust)}` : '';
  const browse = `/api/projects/${encodeURIComponent(pid)}/browse/${path.split('/').map(encodeURIComponent).join('/')}${q}`;
  return `<div class="ftab-html-tabs">
      <button type="button" class="btn btn-sm on" onclick="ftabHtmlMode('preview')">${tr('预览')}</button>
      <button type="button" class="btn btn-sm" onclick="ftabHtmlMode('source')">${tr('源码')}</button>
    </div>
    <iframe class="ftab-html-frame" id="ftabHtmlFrame" src="${browse}" sandbox="allow-scripts" referrerpolicy="no-referrer" title="${esc(path)}"></iframe>
    <div id="ftabHtmlSource" hidden>${codeHtml(content, ext)}</div>`;
}
async function loadFtab(path, opts = {}) {
  const body = $('#ftabBody'); const ft = window._ftabs; if (!body || !ft) return;
  const bust = opts.bust ? (_filesCacheBust || Date.now()) : 0;
  const ext = fileExt(path);
  if (FK_IMG.has(ext)) {   // 图片：用原始字节端点直接渲染
    const vq = bust ? `&v=${bust}` : '';
    body.innerHTML = ftabHead(path, false) +
      `<div class="ftab-img"><img src="/api/projects/${encodeURIComponent(ft.pid)}/raw?path=${encodeURIComponent(path)}${vq}" alt="${esc(path)}" onerror="ftabImgErr(this)"></div>`;
    return;
  }
  if (FK_NOPREVIEW.has(ext)) { body.innerHTML = ftabHead(path, false) + ftabNoPreview(ext); return; }   // 浏览器里不方便打开的
  body.innerHTML = loadingBox();
  let r;
  try { r = await getJSON('/api/projects/' + ft.pid + '/file?path=' + encodeURIComponent(path)); }
  catch (e) { r = { error: true, message: e.message }; }
  if (!window._ftabs || window._ftabs.active !== path || $('#ftabBody') !== body) return;   // 已切走
  if (r && r.error) {
    const why = r.message || ({ not_found: tr('文件不存在'), bad_path: tr('路径不允许') }[r.error] || tr('无法读取'));
    body.innerHTML = `<div class="muted" style="padding:12px">${tr('打不开这个文件')}（${esc(why)}）</div>`; return;
  }
  const content = r.content || '';
  if (content === '（二进制或无法以文本读取）') { body.innerHTML = ftabHead(path, false) + ftabNoPreview(ext); return; }
  window._ftabRaw = content;   // 供「复制」用（各视图统一从这里取）
  let view;
  if (FK_HTML.has(ext)) view = ftabHtmlView(ft.pid, path, content, ext, bust);
  else if (FK_MD.has(ext)) view = `<div class="md-view">${mdToHtml(content)}</div>`;
  else if (FK_CSV.has(ext)) view = csvToTable(content, ext === 'tsv' ? '\t' : ',');
  else if (FK_CODE.has(ext)) view = codeHtml(content, ext);
  else view = `<pre id="ftabPre" class="txt-view">${esc(content)}</pre>`;
  body.innerHTML = ftabHead(path, true, FK_HTML.has(ext) || FK_MD.has(ext)) + view;
}
function copyFtab() {
  const txt = (window._ftabRaw != null) ? window._ftabRaw : (($('#ftabPre') && $('#ftabPre').textContent) || '');
  if (!txt) return;
  navigator.clipboard.writeText(txt).then(() => toast(tr('已复制'))).catch(() => toast(tr('复制失败')));
}
// 代码：行号 + 轻量高亮（注释/字符串/数字/常见关键字）
function codeHtml(src, ext) {
  const n = (src.match(/\n/g) || []).length + 1;
  const gutter = Array.from({ length: n }, (_, i) => i + 1).join('\n');
  return `<div class="code-wrap"><pre class="code-gutter" aria-hidden="true">${gutter}</pre><pre class="code-body">${highlightCode(src, ext)}</pre></div>`;
}
function highlightCode(src, ext) {
  const hash = ['py', 'sh', 'bash', 'zsh', 'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf', 'r', 'pl', 'rb', 'env', 'gradle'].includes(ext);
  const cLike = ['js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx', 'json', 'jsonc', 'css', 'scss', 'less', 'go', 'rs', 'java', 'kt',
    'c', 'h', 'cpp', 'cc', 'hpp', 'swift', 'php', 'sql', 'lua', 'dart', 'vue', 'svelte'].includes(ext);
  const xml = ['html', 'htm', 'xml', 'vue', 'svelte'].includes(ext);
  const parts = [];
  if (cLike) parts.push('\\/\\/[^\\n]*', '\\/\\*[\\s\\S]*?\\*\\/');
  if (hash) parts.push('#[^\\n]*');
  if (xml) parts.push('<!--[\\s\\S]*?-->');
  const comment = parts.length ? parts.join('|') : '\\u0000nevermatch';
  const re = new RegExp(
    '(' + comment + ')' +
    '|("(?:\\\\.|[^"\\\\\\n])*"|\'(?:\\\\.|[^\'\\\\\\n])*\'|`(?:\\\\.|[^`\\\\])*`)' +
    '|(\\b0[xX][0-9a-fA-F]+\\b|\\b\\d[\\d_]*(?:\\.\\d+)?(?:[eE][+-]?\\d+)?\\b)' +
    '|\\b(const|let|var|function|return|if|else|elif|for|while|do|switch|case|break|continue|class|new|this|self|import|from|export|default|async|await|try|catch|except|finally|raise|throw|typeof|instanceof|def|lambda|None|null|nil|true|false|True|False|public|private|protected|static|void|struct|enum|interface|type|package|func|fn|use|impl|pub|mut|match|where|end|then|begin|with|as|in|of|and|or|not|is)\\b',
    'g');
  let out = '', last = 0, m;
  while ((m = re.exec(src))) {
    out += esc(src.slice(last, m.index));
    if (m[1]) out += `<span class="tk-c">${esc(m[1])}</span>`;
    else if (m[2]) out += `<span class="tk-s">${esc(m[2])}</span>`;
    else if (m[3]) out += `<span class="tk-n">${esc(m[3])}</span>`;
    else out += `<span class="tk-k">${esc(m[0])}</span>`;
    last = m.index + m[0].length;
    if (m.index === re.lastIndex) re.lastIndex++;   // 零长匹配保护
  }
  out += esc(src.slice(last));
  return out;
}
// Markdown → HTML（轻量：标题/列表/引用/代码块/行内格式/链接/图片；URL 仅放行安全协议）
function mdToHtml(src, opts) {
  const breaks = !!(opts && opts.breaks);   // 聊天气泡：段内单换行 = <br>（聊天惯例）；文件预览保持标准 md
  // 同一转义函数同时覆盖正文与属性上下文；agent/仓库 Markdown 一律视为不可信输入（ADR-144）。
  const e = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const safe = u => /^(https?:|mailto:|\/|\.|#)/i.test(u) ? encodeURI(u) : '#';
  const inline = s => e(s)
    .replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`)
    .replace(/!\[([^\]]*)\]\(([^)\s]+)[^)]*\)/g, (_, a, u) => `<img alt="${a}" src="${e(safe(u))}">`)
    .replace(/\[([^\]]+)\]\(([^)\s]+)[^)]*\)/g, (_, t, u) => `<a href="${e(safe(u))}" target="_blank" rel="noopener">${t}</a>`)
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/__([^_]+)__/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>');
  const lines = src.replace(/\r\n/g, '\n').split('\n');
  let html = '', i = 0, ul = false, ol = false;
  const closeL = () => { if (ul) { html += '</ul>'; ul = false; } if (ol) { html += '</ol>'; ol = false; } };
  const special = l => /^(#{1,6})\s|^```|^\s*>|^\s*[-*+]\s|^\s*\d+\.\s|^\s*(?:-{3,}|\*{3,}|_{3,})\s*$|^\s*\|.*\|\s*$/.test(l);
  while (i < lines.length) {
    const line = lines[i];
    // 表格：| a | b | 行 + 紧跟 |---|---| 分隔行（agent 回复里表格极常见）
    if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      closeL();
      const cells = l => l.trim().replace(/^\||\|$/g, '').split('|').map(c => inline(c.trim()));
      html += '<table><thead><tr>' + cells(line).map(c => `<th>${c}</th>`).join('') + '</tr></thead><tbody>';
      i += 2;
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
        html += '<tr>' + cells(lines[i]).map(c => `<td>${c}</td>`).join('') + '</tr>';
        i++;
      }
      html += '</tbody></table>';
      continue;
    }
    const fence = /^```(\w*)\s*$/.exec(line);
    if (fence) { closeL(); const buf = []; i++; while (i < lines.length && !/^```\s*$/.test(lines[i])) { buf.push(lines[i]); i++; } i++; html += `<pre class="md-code">${e(buf.join('\n'))}</pre>`; continue; }
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    if (h) { closeL(); const lv = h[1].length; html += `<h${lv}>${inline(h[2])}</h${lv}>`; i++; continue; }
    if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { closeL(); html += '<hr>'; i++; continue; }
    const bq = /^\s*>\s?(.*)$/.exec(line);
    if (bq) { closeL(); html += `<blockquote>${inline(bq[1])}</blockquote>`; i++; continue; }
    const mul = /^\s*[-*+]\s+(.*)$/.exec(line);
    if (mul) { if (ol) { html += '</ol>'; ol = false; } if (!ul) { html += '<ul>'; ul = true; } html += `<li>${inline(mul[1])}</li>`; i++; continue; }
    const mol = /^\s*\d+\.\s+(.*)$/.exec(line);
    if (mol) { if (ul) { html += '</ul>'; ul = false; } if (!ol) { html += '<ol>'; ol = true; } html += `<li>${inline(mol[1])}</li>`; i++; continue; }
    if (/^\s*$/.test(line)) { closeL(); i++; continue; }
    closeL(); const para = [line]; i++;
    while (i < lines.length && !/^\s*$/.test(lines[i]) && !special(lines[i])) { para.push(lines[i]); i++; }
    html += `<p>${para.map(inline).join(breaks ? '<br>' : ' ')}</p>`;
  }
  closeL();
  return html;
}
// CSV/TSV → 表格（简单分隔，不处理引号内分隔符；超大截断）
function csvToTable(src, delim) {
  const rows = src.replace(/\r\n/g, '\n').split('\n').filter(l => l.length);
  if (!rows.length) return `<pre class="txt-view"></pre>`;
  const cap = rows.slice(0, 500).map(r => r.split(delim));
  const head = cap[0] || [];
  return `<div class="csv-wrap"><table class="csv-table"><thead><tr>${head.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead>` +
    `<tbody>${cap.slice(1).map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>` +
    (rows.length > 500 ? `<div class="muted" style="padding:8px">${tr('仅显示前 500 行')}</div>` : '') + `</div>`;
}
async function syncTaskConvoFromServer(tid) {
  const t = await getJSON('/api/tasks/' + tid).catch(() => ({}));
  if (t.error) return;
  const conv = window._taskConv || (window._taskConv = []);
  for (const m of (t.conversation || [])) {
    const seq = m.seq || 0;
    if (seq && conv.some(x => x.seq === seq)) continue;
    if (m.role === 'user' && seq) {   // 乐观用户气泡（无 seq）→ 对齐服务端 seq，避免重影
      const loose = [...conv].reverse().find(x => x.role === 'user' && !x.seq && x.text === m.text);
      if (loose) {
        loose.seq = seq;
        if (m.ts) loose.ts = new Date(m.ts).getTime();
        window._taskConvSeq = Math.max(window._taskConvSeq || 0, seq);
        continue;
      }
    }
    appendTaskMsg({ role: m.role, text: m.text, ts: m.ts ? new Date(m.ts).getTime() : Date.now(), seq,
      process: !!m.process, deliverable: !!m.deliverable, ask: !!m.ask });
  }
}
function setTaskLive(on) {
  const t = $('#liveTag'); if (!t) return;
  if (on === 'reconnecting') t.innerHTML = `<span class="breath" title="${tr('重连中')}"></span>`;
  else if (on) t.innerHTML = `<span class="breath" title="${tr('实时')}"></span>`;
  else t.innerHTML = '';
}
async function scheduleStreamReconnect(tid, afterSeq) {
  if (location.hash !== '#/t/' + tid) { setTaskLive(false); return; }
  const t = await getJSON('/api/tasks/' + tid).catch(() => ({}));
  if (t.bucket !== 'running') { setTaskLive(false); return; }
  setTaskLive('reconnecting');
  clearStreamReconnect();
  _streamReconnectTimer = setTimeout(() => openTaskStream(tid, { afterSeq }), 1500);
}
async function refreshTaskChrome(tid) {
  const t = await getJSON('/api/tasks/' + tid).catch(() => ({}));
  if (t.error) return;
  setStopVisible(t.bucket === 'running');
  window._taskCtx = { ...(window._taskCtx || {}), fail_reason: t.fail_reason || '' };
}
// 时间之河（Zen Flow，ADR-117）：每步执行放一颗光点顺流而下——赭石=过程，苔绿=成果
let _lastDrop = 0;
function zenDrop(kind) {
  const r = document.getElementById('zenRiver'); if (!r) return;
  const now = Date.now(); if (now - _lastDrop < 500) return;   // 节流：密集事件不刷成流星雨
  _lastDrop = now;
  const d = document.createElement('i');
  d.className = 'zr-drop' + (kind === 'sage' ? ' sage' : '');
  r.appendChild(d);
  setTimeout(() => d.remove(), 6300);
}
function openTaskStream(tid, opts = {}) {
  clearStreamReconnect();
  closeStream();
  setTaskLive(true);
  let maxSeq = opts.afterSeq ?? window._taskConvSeq ?? 0;
  let sawNew = false;
  stream = new EventSource('/api/tasks/' + tid + '/stream?after_seq=' + maxSeq);
  stream.onmessage = async (ev) => {
    let f; try { f = JSON.parse(ev.data); } catch { return; }
    if (f.type === 'stream.end') {
      closeStream(); setTaskLive(false); setStopVisible(false); renderTaskPartial('');
      finalizeAllProcBlocks($('#taskConvo'));
      if (location.hash === '#/t/' + tid) {
        if (f.files_rev) _filesCacheBust = f.files_rev;
        await syncTaskConvoFromServer(tid); refreshTaskChrome(tid);
        await refreshTaskFilesAfterRun(window._ftabs && window._ftabs.pid);
      }
      return;
    }
    if (f.type === 'stream.timeout') {
      closeStream();
      scheduleStreamReconnect(tid, maxSeq);
      return;
    }
    if (f.type === 'project.files_changed') {
      if (f.rev) _filesCacheBust = f.rev;
      scheduleFilesRefresh(f.project_id, { immediate: false });
      return;
    }
    if (f.type === 'task.partial') { renderTaskPartial(f.text || ''); return; }
    if (f.type === 'task.input_requested') {   // HITL 卡点：把问题+选项亮进对话（UX-1）
      if (!f.seq || f.seq <= maxSeq) return;
      maxSeq = f.seq; window._taskConvSeq = maxSeq; sawNew = true;
      const p = f.payload || {};
      const opts = (p.options || []).map(o => '· ' + o).join('\n');
      renderTaskPartial('');
      appendTaskMsg({ role: 'bot', text: (p.question || tr('需要你确认这一步')) + (opts ? '\n' + opts : ''),
        ts: f.ts ? new Date(f.ts).getTime() : Date.now(), seq: f.seq, deliverable: true });
      appendTaskMsg({ role: 'sys', text: tr('在下方输入框回复即可继续。') });
      return;
    }
    if (f.type !== 'task.activity') return;
    if (!f.seq || f.seq <= maxSeq) return;
    maxSeq = f.seq; window._taskConvSeq = maxSeq; sawNew = true;
    const txt = (f.payload || {}).text || ''; if (!txt) return;
    const p = f.payload || {};
    appendTaskMsg({ role: 'bot', text: txt, ts: f.ts ? new Date(f.ts).getTime() : Date.now(), seq: f.seq,
      process: !!p.process, deliverable: !!p.deliverable });
  };
  stream.onerror = () => {
    closeStream();
    scheduleStreamReconnect(tid, maxSeq);
  };
}

/* ---------- Oopz 浮窗：工作台 / 项目 会话（ADR-118 下线任务线程），可拖拽 ---------- */
let _xoOpen = false;
let _xoCtx = { type: 'workspace', id: null, label: '工作台', pid: null };
const _xoThreads = {};                 // key → [messages]
const _xoSessionLists = {};            // ctx key → thread summaries
const _xoActiveSessions = {};          // ctx key → active thread id
let _xoCtxList = [{ type: 'workspace', id: null, label: '工作台' }];   // 切换菜单（工作台常驻首位 + 最近访问）
const XO_GREETING = '我是Oopz。要查进度、建/取消任务、看项目，跟我说就行。';
async function loadAssistant() { try { const a = await getJSON('/api/assistant?workspace_id=' + WS); if (a.name) $('#xoName').textContent = a.name; } catch {} }
let _info = {};
let _wasOopzReady = false;
let _wasSetupReady = false;
function qcaReady() { return !!_info.qca_connected; }
function githubReady() { return !!_info.github_connected; }
function setupReady() { return qcaReady() && githubReady(); }
function applySetupGate() {
  const oopz = qcaReady();
  const full = setupReady();
  document.body.classList.toggle('oopz-ready', oopz);
  document.body.classList.toggle('setup-ready', full);
  if (!oopz) {
    if (_xoOpen) {
      _xoOpen = false;
      const panel = $('#xoPanel'), fab = $('#xoFab');
      if (panel) { panel.classList.remove('open'); panel.setAttribute('aria-hidden', 'true'); }
      if (fab) { fab.setAttribute('aria-expanded', 'false'); fab.style.display = ''; }
      _xoCtxMenuOpen = false;
      const m = $('#xoCtxMenu'); if (m) m.style.display = 'none';
    }
  }
  if (oopz !== _wasOopzReady || full !== _wasSetupReady) {
    _wasOopzReady = oopz;
    _wasSetupReady = full;
    const onHome = !location.hash || location.hash === '#/';
    if (onHome) renderHome();
  }
}
async function loadInfo() {
  try { _info = await getJSON('/api/info?workspace_id=' + WS); } catch { _info = {}; }
  applySetupGate();
  if (!_updateChecked) {
    _updateChecked = true;
    setTimeout(() => checkAppUpdate(false), 900);
  }
}

let _updateInfo = null;
let _updateChecked = false;
function renderUpdateBadge() {
  const badge = $('#updateBadge');
  if (!badge) return;
  const show = !!(_updateInfo && _updateInfo.update_available);
  badge.hidden = !show;
  badge.innerHTML = `<span>${tr('有更新')}</span>${show && _updateInfo.latest ? `<small>${esc(_updateInfo.latest)}</small>` : ''}`;
  badge.setAttribute('aria-label', tr('有新版本可用'));
}
async function checkAppUpdate(notify = false) {
  const result = await getJSON('/api/update/check').catch(() => ({ error: 'check_failed', message: tr('暂时无法检查更新') }));
  _updateInfo = result || {};
  renderUpdateBadge();
  if (notify) {
    openUpdateCenter(_updateInfo);
  }
  return _updateInfo;
}
function updateCenterHtml(info) {
  const current = esc(info.current || _info.version || '—');
  return `<div class="update-center">
    <div class="update-version"><span>${tr('当前版本')}</span><b>${current}</b><small>${tr('开源源码版')}</small></div>
    <div class="muted">${tr('从官方 GitHub 仓库获取更新')}</div>
    <a class="btn btn-primary" href="${esc(info.source_url || 'https://github.com/QoderAI/oder-cloud-agents-opc')}" target="_blank" rel="noopener">${tr('打开官方仓库')}</a></div>`;
}
async function openUpdateCenter(info = null) {
  openModal(tr('版本与更新'), loadingBox(tr('检查更新')));
  const result = info || _updateInfo || await checkAppUpdate(false);
  $('#modalBody').innerHTML = updateCenterHtml(result || {});
}
function projAddBtnHtml() {
  if (!qcaReady()) return '';
  return `<button class="proj-add" onclick="openNewProject()" title="${tr('新建项目')}" aria-label="${tr('新建项目')}">${ic('plus', 14)}</button>`;
}
function _xoIsTaskLikeId(id) { return !!id && String(id).startsWith('task_'); }
function _xoValidCtxEntry(c) {
  if (!c || c.type === 'task') return false;
  if (c.type === 'workspace') return true;
  if (c.type === 'project') {
    const pid = c.pid || c.id;
    return !!pid && String(pid).startsWith('proj_') && !_xoIsTaskLikeId(pid);
  }
  return false;
}
function xoKey(c) {
  if (!c || c.type === 'task' || (c.type === 'project' && _xoIsTaskLikeId(c.pid || c.id))) return 'ws';
  return c.type === 'workspace' ? 'ws' : c.type[0] + ':' + c.id;
}
function xoThread() { const k = xoKey(_xoCtx); return _xoThreads[k] = _xoThreads[k] || []; }
function xoGreeting() {
  if (_xoCtx.type === 'project') return tr('在「') + _xoCtx.label + tr('」里跟我说，建任务 / 查进度 / 配工具都行。');
  return tr(XO_GREETING);
}
function _xoNormalizeCtx(ctx) {
  if (!ctx || ctx.type === 'workspace') return { type: 'workspace', id: null, label: tr('工作台'), pid: null };
  if (ctx.type === 'task') {   // ADR-118：任务对话只在任务页，浮窗不再承载
    if (ctx.pid && !_xoIsTaskLikeId(ctx.pid)) return { type: 'project', id: ctx.pid, label: ctx.label, pid: ctx.pid };
    return { type: 'workspace', id: null, label: tr('工作台'), pid: null, _fromTask: true };
  }
  if (ctx.type === 'project' && ctx.id) {
    const pid = ctx.pid || ctx.id;
    if (_xoIsTaskLikeId(pid)) return { type: 'workspace', id: null, label: tr('工作台'), pid: null, _fromTask: true };
    return { type: 'project', id: pid, label: ctx.label, pid };
  }
  return { type: 'workspace', id: null, label: tr('工作台'), pid: null };
}
// 进项目/首页时自动切到对应会话；手动切仅限工作台/项目（ADR-118）
function setXoContext(ctx) {
  const norm = _xoNormalizeCtx(ctx);
  if (norm._fromTask) toast(tr('任务对话请在任务页进行'));
  _xoCtx = norm;
  const k = xoKey(_xoCtx);
  _xoCtxList = _xoCtxList.filter(c => _xoValidCtxEntry(c) && c.type !== 'workspace' && xoKey(c) !== k);
  _xoCtxList.unshift({ type: 'workspace', id: null, label: tr('工作台') });
  if (_xoCtx.type !== 'workspace') _xoCtxList.splice(1, 0, _xoCtx);
  _xoCtxList = _xoCtxList.slice(0, 8);
  _xoPullServer(_xoCtx);
  if (_xoOpen) { renderXoHead(); renderXo(); }
}
function renderXoHead() {
  const lbl = $('#xoCtxLabel'); if (lbl) lbl.textContent = _xoCtx.label;
  const key = xoKey(_xoCtx), sid = _xoActiveSessions[key];
  const row = (_xoSessionLists[key] || []).find(x => x.id === sid);
  const session = $('#xoSessionBtn'); if (session) session.textContent = (row && row.title || tr('新会话')) + ' ▾';
}
// 会话历史持久化（ADR-110 Phase C）：**服务端为真**（工作台/项目线程落 .operra/chat.json），
// localStorage 降级为本浏览器缓存（仅 ws / p:*，无任务线程）。
function _xoPurgeBadThreadKeys(store) {
  const out = store || _xoThreads;
  for (const key of Object.keys(out)) {
    if (key.startsWith('t:') || key.startsWith('p:task_')) delete out[key];
  }
}
function _xoSanitizeCtxList(cl) {
  return Array.isArray(cl) ? cl.filter(c => _xoValidCtxEntry(c) && c.type !== 'workspace') : [];
}
function _xoMigrate118() {
  // ADR-118 迁移：删任务线程 t:*、旧 bug 留下的伪项目 p:task_*、ctxlist 里 type=task 或 id=task_*
  try {
    const raw = localStorage.getItem('operra_xo_threads');
    if (raw) {
      const t = JSON.parse(raw);
      if (t && typeof t === 'object') {
        _xoPurgeBadThreadKeys(t);
        localStorage.setItem('operra_xo_threads', JSON.stringify(t));
      }
    }
    const cl = JSON.parse(localStorage.getItem('operra_xo_ctxlist') || '[]');
    const cleaned = _xoSanitizeCtxList(cl);
    if (cleaned.length !== (Array.isArray(cl) ? cl.length : 0)) {
      localStorage.setItem('operra_xo_ctxlist', JSON.stringify(cleaned));
    }
    localStorage.setItem('operra_xo_m118', '2');   // v2：含伪项目清理
  } catch { /* 忽略坏数据 / 隐私模式 */ }
}
async function _xoReconcileProjects() {
  try {
    const projs = await getJSON('/api/projects?workspace_id=' + WS);
    const ids = new Set((projs || []).map(p => p.id));
    const before = _xoCtxList.length;
    _xoCtxList = [{ type: 'workspace', id: null, label: tr('工作台') },
      ..._xoSanitizeCtxList(_xoCtxList).filter(c => c.type === 'project' && ids.has(c.id))].slice(0, 8);
    _xoPurgeBadThreadKeys();
    if (_xoCtx.type === 'project' && !ids.has(_xoCtx.id)) {
      _xoCtx = { type: 'workspace', id: null, label: tr('工作台'), pid: null };
      if (_xoOpen) { renderXoHead(); renderXo(); }
    } else {
      _xoCtx = _xoNormalizeCtx(_xoCtx);
    }
    if (_xoCtxList.length !== before) _xoSaveThreads();
    else {
      try {
        localStorage.setItem('operra_xo_ctxlist', JSON.stringify(_xoSanitizeCtxList(_xoCtxList)));
      } catch { /* ignore */ }
    }
  } catch { /* 离线 / 未登录 */ }
}
function _xoServerCtx(key) { return key === 'ws' ? 'ws' : (key.startsWith('p:') ? key : null); }
function _xoPushServer(key) {
  const ctx = _xoServerCtx(key); if (!ctx) return Promise.resolve();
  const sid = _xoActiveSessions[key]; if (!sid) return Promise.resolve();
  const msgs = (_xoThreads[key] || []).filter(m => !m.loading && !m.summary).slice(-200);
  // fire-and-forget：失败就靠 localStorage 缓存兜着，下次保存再试
  return putJSON('/api/chat-threads/' + sid + '/messages', { workspace_id: WS, ctx, messages: msgs }).then(row => {
    if (!row || row.error) return;
    const rows = _xoSessionLists[key] || []; const i = rows.findIndex(x => x.id === sid);
    if (i >= 0) rows[i] = row; else if (!row.archived) rows.unshift(row);
    if (key === xoKey(_xoCtx)) renderXoHead();
  }).catch(() => {});
}
async function _xoPullServer(ctxObj) {
  const key = xoKey(ctxObj); const ctx = _xoServerCtx(key); if (!ctx) return;
  let rows = await getJSON('/api/chat-threads?workspace_id=' + WS + '&ctx=' + encodeURIComponent(ctx)).catch(() => []);
  if (!Array.isArray(rows)) rows = [];
  if (!rows.length) {
    const made = await postJSON('/api/chat-threads', { workspace_id: WS, ctx }).catch(() => null);
    if (made && !made.error) rows = [made];
  }
  _xoSessionLists[key] = rows;
  let sid = _xoActiveSessions[key]; if (!rows.some(r => r.id === sid)) sid = rows[0] && rows[0].id;
  if (!sid) return;
  _xoActiveSessions[key] = sid; _xoSaveActiveSessions();
  const r = await getJSON('/api/chat-threads/' + sid + '?workspace_id=' + WS + '&ctx=' + encodeURIComponent(ctx)).catch(() => null);
  if (r && Array.isArray(r.messages)) {
    _xoThreads[key] = r.messages;
    const i = rows.findIndex(x => x.id === sid); if (i >= 0) rows[i] = { ...rows[i], ...r, messages: undefined };
    if (key === xoKey(_xoCtx)) { renderXoHead(); renderXoIf(ctxObj); }
  }
}
function _xoSaveActiveSessions() { try { localStorage.setItem('operra_xo_active_sessions', JSON.stringify(_xoActiveSessions)); } catch {} }
function _xoSaveThreads() {
  try {
    _xoPurgeBadThreadKeys();
    const out = {};
    for (const key of Object.keys(_xoThreads)) {
      if (key.startsWith('t:') || key.startsWith('p:task_')) continue;
      const t = _xoThreads[key].filter(m => !m.loading && !m.summary);
      if (t.length) out[key] = t.slice(-50);
    }
    localStorage.setItem('operra_xo_threads', JSON.stringify(out));
    localStorage.setItem('operra_xo_ctxlist', JSON.stringify(_xoSanitizeCtxList(_xoCtxList)));
  } catch { /* localStorage 满/禁用 → 忽略 */ }
  return _xoPushServer(xoKey(_xoCtx));
}
function _xoLoadThreads() {
  try {
    const t = JSON.parse(localStorage.getItem('operra_xo_threads') || '{}');
    if (t && typeof t === 'object') Object.assign(_xoThreads, t);
    const active = JSON.parse(localStorage.getItem('operra_xo_active_sessions') || '{}');
    if (active && typeof active === 'object') Object.assign(_xoActiveSessions, active);
    _xoPurgeBadThreadKeys();
    const cl = JSON.parse(localStorage.getItem('operra_xo_ctxlist') || '[]');
    _xoCtxList = [{ type: 'workspace', id: null, label: tr('工作台') },
      ..._xoSanitizeCtxList(cl)].slice(0, 8);
    _xoCtx = _xoNormalizeCtx(_xoCtx);
  } catch { /* 忽略坏数据 */ }
}
function toggleXo() {
  if (!qcaReady()) return;
  _xoOpen = !_xoOpen;
  if (_xoOpen) positionXoPanel();   // 先按 FAB 位置自适应摆好，再显示
  $('#xoPanel').classList.toggle('open', _xoOpen);
  $('#xoPanel').setAttribute('aria-hidden', String(!_xoOpen));
  $('#xoFab').setAttribute('aria-expanded', String(_xoOpen));
  $('#xoFab').style.display = _xoOpen ? 'none' : 'grid';
  if (_xoOpen) { renderXoHead(); renderXo(); setTimeout(() => { const i = $('#xoInput'); if (i) i.focus(); }, 50); }
  else {
    _xoCtxMenuOpen = false; _xoSessionMenuOpen = false;
    const m = $('#xoCtxMenu'); if (m) m.style.display = 'none';
    const sm = $('#xoSessionMenu'); if (sm) sm.style.display = 'none';
  }
}
function xoTime(ts) {
  if (!ts) return '';
  const d = new Date(ts);
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
}
// 单条消息 → 主流 agent 聊天样式：用户右侧气泡；Oopz 左侧带头像+名字，连续消息归组；系统提示居中浅色
// 任务快照 / 代投卡片（ADR-118 Layer 1 + R2 handoff）
function xoTaskCardHtml(card) {
  const d = (card && card.data) || {};
  if (card.type === 'task_snapshot') {
    const dot = d.unseen ? `<span class="xo-card-dot" title="${tr('有未读进展')}"></span>` : '';
    return `<div class="xo-task-card">
      <div class="xo-card-head">${dot}<span class="xo-card-ttl">${esc(d.title || '')}</span><span class="xo-card-st">${esc(d.status_label || d.bucket || '')}</span></div>
      <div class="xo-card-body">${esc(d.one_liner || '')}</div>
      <button type="button" class="btn btn-sm xo-card-go" onclick="xoOpenTask('${esc(d.id)}')">${tr('打开任务')}</button>
    </div>`;
  }
  if (card.type === 'task_handoff' && d.ok) {
    return `<div class="xo-task-card handoff">
      <div class="xo-card-head"><span class="xo-card-ttl">${esc(d.title || '')}</span></div>
      <div class="xo-card-body muted">${esc(d.note || '')}</div>
      <button type="button" class="btn btn-sm xo-card-go" onclick="xoOpenTask('${esc(d.task_id || d.id)}')">${tr('打开任务继续看')}</button>
    </div>`;
  }
  return '';
}
function xoOpenTask(tid, prefill) {
  if (prefill) try { sessionStorage.setItem('operra_handoff_prefill', JSON.stringify({ taskId: tid, text: prefill })); } catch { /* ignore */ }
  go('#/t/' + tid);
}
function clientRecovery() {
  const en = LANG === 'en';
  return {
    category: 'network',
    title: en ? 'Cannot reach Operra right now' : '暂时无法连接 Operra',
    message: en ? 'This response did not finish normally.' : '这次回复没有正常收口。',
    next_step: en ? 'Check the connection and try again in a moment.' : '请检查网络或稍后重试。',
    retryable: true, may_have_changed: false, action: 'retry',
    action_label: en ? 'Try Again' : '重试',
  };
}
function xoRetryLast() {
  const msgs = xoThread();
  for (let i = msgs.length - 1; i >= 0; i--) {
    if (msgs[i].role === 'user' && msgs[i].text) {
      const inp = $('#xoInput'); if (!inp) return;
      inp.value = msgs[i].text; autosize(inp); xoSend(); return;
    }
  }
}
function xoRecoveryHtml(r) {
  r = r || clientRecovery();
  let action = '';
  if (r.action === 'settings') action = `<button type="button" class="btn btn-sm" onclick="openSettings()">${esc(r.action_label || tr('前往设置'))}</button>`;
  else if (r.action === 'retry' && r.retryable && !r.may_have_changed) action = `<button type="button" class="btn btn-sm" onclick="xoRetryLast()">${esc(r.action_label || tr('重试'))}</button>`;
  return `<div class="xo-recovery" data-category="${esc(r.category || 'unknown')}">
    <div class="xo-recovery-title">${esc(r.title || '')}</div>
    <div class="xo-recovery-msg">${esc(r.message || '')}</div>
    <div class="xo-recovery-next">${esc(r.next_step || '')}</div>
    ${action ? `<div class="xo-recovery-act">${action}</div>` : ''}
  </div>`;
}
function xoMsgHtml(m, prev) {
  if (m.role === 'sys') {
    let html = `<div class="msg msg-sys"><span class="b-sys">${esc(m.text)}</span>`;
    if (m.card) html += xoTaskCardHtml(m.card);
    return html + '</div>';
  }
  if (m.role === 'user') return `<div class="msg msg-user"><div class="bubble b-user">${esc(m.text)}</div></div>`;
  const grouped = prev && prev.role === 'bot';   // 连续 Oopz 消息：第二条起省略头像/名字，贴紧上一条
  let body;
  if (m.loading && !m.text) {
    body = m.status
      ? `<div class="bubble b-bot"><span class="spin"></span> ${esc(m.status)}</div>`
      : `<div class="bubble b-bot typing"><span></span><span></span><span></span></div>`;
  } else {
    if (m.recovery) {
      body = xoRecoveryHtml(m.recovery);
    } else {
      // Oopz 消息按 Markdown 渲染（一线工具惯例；mdToHtml 先转义再解析，XSS 安全）+ hover 复制
      let t = mdToHtml(m.text || '', { breaks: true });
      if (m.status) t += ` <span class="xo-status muted"><span class="spin"></span> ${esc(m.status)}</span>`;
      const live = m.streaming && m.text ? ' typing-live' : '';
      body = `<div class="bubble b-bot b-md${live}">${t}</div>`
           + `<button class="msg-copy" data-raw="${esc(m.text || '')}" title="${tr('复制')}" aria-label="${tr('复制')}">${ic('copy', 12)}</button>`;
    }
    if (m.cards && m.cards.length) body += m.cards.map(c => xoTaskCardHtml(c)).join('');
  }
  const name = ($('#xoName') && $('#xoName').textContent) || 'Oopz';
  const head = grouped ? '' : `<div class="msg-name">${esc(name)}${m.ts ? `<span class="msg-t">${xoTime(m.ts)}</span>` : ''}</div>`;
  return `<div class="msg msg-bot${grouped ? ' grouped' : ''}"><span class="xo-ava sm msg-ava"></span><div class="msg-body">${head}${body}</div></div>`;
}
function renderXo() {
  const box = $('#xoScroll'); if (!box) return;
  const msgs = xoThread();
  if (!msgs.length) { box.innerHTML = xoMsgHtml({ role: 'bot', text: xoGreeting() }, null); return; }
  box.innerHTML = msgs.map((m, i) => {
    if (!m.ts && !m.loading) m.ts = Date.now();   // 首次渲染补时间戳（随会话持久化）
    return xoMsgHtml(m, msgs[i - 1]);
  }).join('');
  box.scrollTop = box.scrollHeight;
}
function renderXoIf(ctx) { if (_xoOpen && xoKey(_xoCtx) === xoKey(ctx)) renderXo(); }
// 浮窗附件：多选文本参考或技能 zip，发送时按当前上下文落到对应项目
const _xoFiles = [];
async function xoPickFiles(e) {
  for (const f of e.target.files) {
    const isZip = /\.zip$/i.test(f.name);
    if (!xoFileOk(f.name)) { toast(tr('不支持的文件类型') + `: ${f.name}`); continue; }
    if (isZip) {
      if (f.size > XO_ZIP_MAX) { toast(tr('技能包超过 5MB') + `: ${f.name}`); continue; }
      try { _xoFiles.push({ name: f.name, kind: 'skill_zip', zip_b64: await fileToB64(f) }); }
      catch { toast(tr('读取失败') + `: ${f.name}`); }
    } else {
      if (f.size > 1048576) { toast(tr('文件超过 1MB') + `: ${f.name}`); continue; }
      try { _xoFiles.push({ name: f.name, kind: 'text', content: await f.text() }); }
      catch { toast(tr('读取失败') + `: ${f.name}`); }
    }
  }
  e.target.value = ''; renderXoAttach();
}
function renderXoAttach() {
  const box = $('#xoAttach'); if (!box) return;
  box.innerHTML = _xoFiles.map((f, i) => {
    const tag = f.kind === 'skill_zip' ? `<span class="xo-chip-tag">${tr('技能')}</span>` : '';
    return `<span class="xo-chip${f.kind === 'skill_zip' ? ' xo-chip-skill' : ''}" title="${esc(f.name)}">${tag}<span class="xo-chip-n">${esc(f.name)}</span><button onclick="xoRmFile(${i})" aria-label="${tr('移除')}">${ic('close', 10)}</button></span>`;
  }).join('');
  box.style.display = _xoFiles.length ? 'flex' : 'none';
}
function xoRmFile(i) { _xoFiles.splice(i, 1); renderXoAttach(); }
async function xoResolveTargetPid(ctx) {
  if (ctx.type === 'project') return ctx.pid || ctx.id;
  const r = await getJSON('/api/workspace').catch(() => ({}));
  return r.project_id || null;
}
async function xoUpload(ctx, thread, files) {
  thread.push({ role: 'user', text: tr('上传文件：') + files.map(f => f.name).join('、') }); renderXoIf(ctx);
  const pid = await xoResolveTargetPid(ctx);
  if (!pid) { thread.push({ role: 'sys', text: tr('当前没有可上传的项目') }); renderXoIf(ctx); return { paths: [], skills: [] }; }
  const textFiles = files.filter(f => f.kind !== 'skill_zip');
  const zipFiles = files.filter(f => f.kind === 'skill_zip');
  const paths = [];
  for (const f of textFiles) {
    const r = await postJSON('/api/projects/' + pid + '/files', { name: f.name, content: f.content });
    if (r && r.ok) paths.push(r.path || ('inputs/' + f.name));
    else if (r && r.error) toast(trApi(r.message) || tr('上传失败') + ': ' + f.name);
  }
  const skills = [];
  for (const f of zipFiles) {
    const r = await postJSON('/api/skills/upload', { zip_b64: f.zip_b64, project_id: pid });
    if (r.error) { toast(trApi(r.message) || tr('技能包上传失败') + ': ' + f.name); continue; }
    skills.push({ file: f.name, name: r.name || f.name });
  }
  const where = ctx.type === 'project' ? tr('项目') : tr('工作台');
  if (paths.length) thread.push({ role: 'sys', text: tr('已上传 ') + paths.length + tr(' 个文件到当前') + where + tr('（inputs/ 目录）') + '。' });
  if (skills.length) thread.push({ role: 'sys', text: tr('已注册 ') + skills.length + tr(' 个技能包到当前') + where + '。' });
  renderXoIf(ctx);
  return { paths, skills };
}
async function xoSend() {
  const inp = $('#xoInput'); const text = inp.value.trim();
  const files = _xoFiles.slice();
  if (!text && !files.length) return;
  const norm = _xoNormalizeCtx(_xoCtx);
  if (norm._fromTask) { toast(tr('任务对话请在任务页进行')); _xoCtx = norm; renderXoHead(); return; }
  _xoCtx = norm;
  const ctx = _xoCtx, thread = xoThread();
  for (let i = thread.length - 1; i >= 0; i--) if (thread[i].summary) thread.splice(i, 1);   // 状态汇总不夹在对话中间，下次进场再重算
  inp.value = ''; autosize(inp);
  let uploadNote = '';
  if (files.length) {
    _xoFiles.length = 0; renderXoAttach();
    const { paths, skills } = await xoUpload(ctx, thread, files);
    // 把「文件在哪 / 技能已注册」带给 agent（否则 Oopz 不知道有新资源）
    const notes = [];
    if (paths.length) notes.push(`${tr('（我刚上传了文件到项目仓库：')}${paths.join('、')}${tr('）')}`);
    for (const s of skills) notes.push(`${tr('（我刚上传技能包 ')}${s.file}${tr('，已注册为技能「')}${s.name}${tr('」）')}`);
    uploadNote = notes.join('\n');
  }
  if (!text && !uploadNote) { _xoSaveThreads(); return; }
  if (text) { thread.push({ role: 'user', text }); renderXoIf(ctx); }
  $('#xoSend').disabled = true;
  await xoSendAgent(ctx, thread, uploadNote ? (uploadNote + (text ? '\n' + text : '')) : text);
  await _xoSaveThreads();   // 先落盘，避免 route 重拉时覆盖刚完成的新会话
  await route();
  const sb = $('#xoSend'); if (sb) sb.disabled = false;
}
// 工作台/项目上下文：跟 Oopz 流式对话（项目上下文带一句「当前在看哪个项目」）
async function xoSendAgent(ctx, thread, text) {
  const bot = { role: 'bot', text: '', status: '', loading: true, cards: [] };
  thread.push(bot); renderXoIf(ctx);
  const key = xoKey(ctx), sid = _xoActiveSessions[key] || '';
  const session = (_xoSessionLists[key] || []).find(x => x.id === sid) || {};
  const memory = session.memory ? `<operra_conversation_memory>\n${session.memory}\n</operra_conversation_memory>\n\n` : '';
  const sendText = memory + (ctx.type === 'project' ? `（我现在在看「${ctx.label}」这个项目）${text}` : text);
  let streamed = false;
  try {
    const resp = await fetch('/api/message/stream', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: sendText, workspace_id: WS, lang: LANG, conversation_id: sid }) });
    if (!resp.ok || !resp.body) throw new Error('no-stream');
    streamed = true;
    const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = '';
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true }); let i;
      while ((i = buf.indexOf('\n\n')) >= 0) {
        const block = buf.slice(0, i); buf = buf.slice(i + 2);
        const dl = block.split('\n').find(l => l.startsWith('data:')); if (!dl) continue;
        let ev; try { ev = JSON.parse(dl.slice(5).trim()); } catch { continue; }
        if (ev.type === 'status') bot.status = ev.text;
        else if (ev.type === 'partial') { bot.text = ev.text || ''; bot.streaming = true; bot.loading = false; bot.status = ''; }
        else if (ev.type === 'message') { bot.text = ev.text; bot.streaming = false; bot.loading = false; bot.status = ''; }
        else if (ev.type === 'final') { bot.text = ev.text || bot.text; bot.streaming = false; bot.loading = false; bot.status = ''; }
        else if (ev.type === 'error') { bot.text = ev.text; bot.recovery = ev.recovery || clientRecovery(); bot.loading = false; bot.status = ''; }
        else if (ev.type === 'card' && ev.card && ev.data) {
          bot.cards.push({ type: ev.card, data: ev.data });
          if (ev.card === 'task_handoff' && ev.data.ok) {
            thread.push({ role: 'sys',
              text: tr('已转给任务「') + (ev.data.title || '') + tr('」。后续回复在任务页查看。'),
              card: { type: ev.card, data: ev.data } });
          }
        }
        renderXoIf(ctx);
      }
    }
  } catch (e) {
    if (!streamed) {
      try { const r = await postJSON('/api/message', { text: sendText, workspace_id: WS, conversation_id: sid });
        bot.recovery = r.recovery || (r.error ? clientRecovery() : null);
        bot.text = r.reply || (bot.recovery ? bot.recovery.title : tr('（没有返回）'));
      } catch (e2) { bot.recovery = clientRecovery(); bot.text = bot.recovery.title; }
    } else if (!bot.text) { bot.recovery = clientRecovery(); bot.text = bot.recovery.title; }
  }
  bot.loading = false; bot.status = ''; bot.streaming = false; if (!bot.text) bot.text = tr('（没有返回）');
  renderXoIf(ctx);
}
// 手动切换会话
let _xoCtxMenuOpen = false;
let _xoSessionMenuOpen = false;
let _xoSessionArchived = false;
function _xoThreadUrl(id) {
  const ctx = _xoServerCtx(xoKey(_xoCtx));
  return '/api/chat-threads/' + (id || '') + (id ? '' : '') + '?workspace_id=' + encodeURIComponent(WS) + '&ctx=' + encodeURIComponent(ctx || 'ws');
}
async function toggleXoSessionMenu(e) {
  if (e) e.stopPropagation();
  _xoSessionMenuOpen = !_xoSessionMenuOpen; _xoCtxMenuOpen = false;
  const cm = $('#xoCtxMenu'); if (cm) cm.style.display = 'none';
  const m = $('#xoSessionMenu'); if (!m) return;
  if (!_xoSessionMenuOpen) { m.style.display = 'none'; return; }
  _xoSessionArchived = false;
  await searchXoSessions('');
}
function renderXoSessionMenu(rows, query) {
  const m = $('#xoSessionMenu'); if (!m) return;
  const key = xoKey(_xoCtx), active = _xoActiveSessions[key];
  const items = (rows || []).map(r => `<div class="xo-session-row ${r.id === active ? 'on' : ''}">
    <button class="xo-session-pick" onclick="pickXoSession('${esc(r.id)}')"><b>${esc(r.title || tr('新会话'))}</b><span>${esc(r.snippet || '')}</span></button>
    <button class="xo-session-act" onclick="renameXoSession('${esc(r.id)}')" title="${tr('重命名')}">✎</button>
    <button class="xo-session-act" onclick="${_xoSessionArchived ? `restoreXoSession('${esc(r.id)}')` : `archiveXoSession('${esc(r.id)}')`}" title="${tr(_xoSessionArchived ? '恢复' : '归档')}">${_xoSessionArchived ? '↩' : '⌁'}</button>
  </div>`).join('');
  m.innerHTML = `<div class="xo-session-tools"><input id="xoSessionSearch" value="${esc(query || '')}" placeholder="${tr('搜索会话')}" oninput="searchXoSessions(this.value)"/>
    <button class="icon-btn" onclick="newXoSession(event)" aria-label="${tr('新建会话')}">＋</button></div>
    <div class="xo-session-list">${items || `<div class="muted xo-session-empty">${tr(_xoSessionArchived ? '还没有归档会话' : '还没有会话')}</div>`}</div>
    <div class="xo-session-foot"><button onclick="openXoMemory()">${tr('会话记忆')}</button><button onclick="toggleXoArchived()">${tr(_xoSessionArchived ? '返回当前会话' : '查看归档')}</button></div>`;
  m.style.display = 'block';
}
async function searchXoSessions(q) {
  const key = xoKey(_xoCtx), ctx = _xoServerCtx(key); if (!ctx) return;
  const rows = await getJSON('/api/chat-threads?workspace_id=' + WS + '&ctx=' + encodeURIComponent(ctx)
    + '&archived=' + String(_xoSessionArchived) + '&q=' + encodeURIComponent(q || '')).catch(() => []);
  if (!_xoSessionArchived && !q) _xoSessionLists[key] = rows;
  renderXoSessionMenu(rows, q);
}
function toggleXoArchived() { _xoSessionArchived = !_xoSessionArchived; searchXoSessions(''); }
async function newXoSession(e) {
  if (e) e.stopPropagation();
  if (window._xoCreatingSession) return;
  window._xoCreatingSession = true;
  const input = $('#xoInput'); if (input) input.disabled = true;
  const key = xoKey(_xoCtx), ctx = _xoServerCtx(key); if (!ctx) return;
  await _xoPushServer(key);
  const row = await postJSON('/api/chat-threads', { workspace_id: WS, ctx }).catch(() => ({}));
  window._xoCreatingSession = false; if (input) input.disabled = false;
  if (row.error) return toast(tr('创建失败'));
  _xoSessionLists[key] = [row, ...(_xoSessionLists[key] || []).filter(x => x.id !== row.id)];
  _xoActiveSessions[key] = row.id; _xoThreads[key] = []; _xoSaveActiveSessions();
  _xoSessionMenuOpen = false; const m = $('#xoSessionMenu'); if (m) m.style.display = 'none';
  renderXoHead(); renderXo(); if (input) input.focus();
}
async function pickXoSession(id) {
  const key = xoKey(_xoCtx), ctx = _xoServerCtx(key); if (!ctx) return;
  await _xoPushServer(key);
  const row = await getJSON('/api/chat-threads/' + id + '?workspace_id=' + WS + '&ctx=' + encodeURIComponent(ctx)).catch(() => null);
  if (!row || row.error) return toast(tr('加载失败'));
  _xoActiveSessions[key] = id; _xoThreads[key] = row.messages || []; _xoSaveActiveSessions();
  const list = _xoSessionLists[key] || []; const i = list.findIndex(x => x.id === id); if (i >= 0) list[i] = { ...list[i], ...row, messages: undefined };
  _xoSessionMenuOpen = false; $('#xoSessionMenu').style.display = 'none'; renderXoHead(); renderXo();
}
async function archiveXoSession(id) {
  const key = xoKey(_xoCtx), ctx = _xoServerCtx(key);
  if (_xoActiveSessions[key] === id) await _xoPushServer(key);
  const r = await patchJSON('/api/chat-threads/' + id, { workspace_id: WS, ctx, archived: true });
  if (r.error) return toast(tr('操作失败'));
  _xoSessionLists[key] = (_xoSessionLists[key] || []).filter(x => x.id !== id);
  if (_xoActiveSessions[key] === id) {
    const next = _xoSessionLists[key][0]; if (next) await pickXoSession(next.id); else await newXoSession();
  } else await searchXoSessions('');
}
async function restoreXoSession(id) {
  const ctx = _xoServerCtx(xoKey(_xoCtx));
  const r = await patchJSON('/api/chat-threads/' + id, { workspace_id: WS, ctx, archived: false });
  if (r.error) return toast(tr('操作失败')); _xoSessionArchived = false; await _xoPullServer(_xoCtx); await searchXoSessions('');
}
function renameXoSession(id) {
  const row = [...(_xoSessionLists[xoKey(_xoCtx)] || [])].find(x => x.id === id) || {};
  window._renameSessionId = id;
  _xoSessionMenuOpen = false; const sm = $('#xoSessionMenu'); if (sm) sm.style.display = 'none';
  openModal(tr('重命名'), `<label for="xoRename">${tr('会话标题')}</label><input id="xoRename" value="${esc(row.title || '')}" autofocus/><button class="btn btn-primary" onclick="saveXoSessionTitle()">${tr('保存')}</button>`);
}
async function saveXoSessionTitle() {
  const id = window._renameSessionId, title = ($('#xoRename') || {}).value?.trim(); if (!id || !title) return;
  const key = xoKey(_xoCtx), ctx = _xoServerCtx(key);
  const row = await patchJSON('/api/chat-threads/' + id, { workspace_id: WS, ctx, title });
  if (row.error) return toast(tr('操作失败'));
  const list = _xoSessionLists[key] || []; const i = list.findIndex(x => x.id === id); if (i >= 0) list[i] = row;
  closeModal(); renderXoHead();
}
function openXoMemory() {
  const key = xoKey(_xoCtx), id = _xoActiveSessions[key];
  const row = (_xoSessionLists[key] || []).find(x => x.id === id) || {};
  _xoSessionMenuOpen = false; const sm = $('#xoSessionMenu'); if (sm) sm.style.display = 'none';
  openModal(tr('编辑会话记忆'), `<div class="muted" style="font-size:11px;margin-bottom:8px">${tr('这段记忆会在长会话压缩或新一轮对话时提供给Oopz，你可以随时修改。')}</div>
    <textarea id="xoMemory" rows="10">${esc(row.memory || '')}</textarea><button class="btn btn-primary" onclick="saveXoMemory()">${tr('保存记忆')}</button>`);
}
async function saveXoMemory() {
  const key = xoKey(_xoCtx), id = _xoActiveSessions[key], ctx = _xoServerCtx(key);
  const memory = ($('#xoMemory') || {}).value || '';
  const row = await patchJSON('/api/chat-threads/' + id, { workspace_id: WS, ctx, memory });
  if (row.error) return toast(tr('操作失败'));
  const list = _xoSessionLists[key] || []; const i = list.findIndex(x => x.id === id); if (i >= 0) list[i] = row;
  closeModal(); toast(tr('已保存'));
}
function toggleXoCtxMenu(e) {
  if (e) e.stopPropagation();
  const m = $('#xoCtxMenu'); if (!m) return;
  _xoCtxMenuOpen = !_xoCtxMenuOpen;
  _xoSessionMenuOpen = false; const sm = $('#xoSessionMenu'); if (sm) sm.style.display = 'none';
  if (!_xoCtxMenuOpen) { m.style.display = 'none'; return; }
  _xoPurgeBadThreadKeys();
  _xoCtxList = [{ type: 'workspace', id: null, label: tr('工作台') },
    ..._xoSanitizeCtxList(_xoCtxList)].slice(0, 8);
  m.innerHTML = _xoCtxList.filter(_xoValidCtxEntry).map(c => {
    const on = xoKey(c) === xoKey(_xoCtx);
    const sub = c.type === 'project' ? tr('项目') : '';
    return `<button class="xo-ctx-item ${on ? 'on' : ''}" onclick="pickXoCtx('${esc(c.type)}','${esc(c.id || '')}')">
      <span class="xo-ctx-i-l">${esc(c.label)}</span>${sub ? `<span class="xo-ctx-i-s">${sub}</span>` : ''}</button>`;
  }).join('');
  m.style.display = 'block';
}
function pickXoCtx(type, id) {
  _xoCtxMenuOpen = false; const m = $('#xoCtxMenu'); if (m) m.style.display = 'none';
  if (type === 'task' || _xoIsTaskLikeId(id)) { toast(tr('任务对话请在任务页进行')); return; }
  const c = _xoCtxList.find(x => x.type === type && String(x.id || '') === String(id || ''));
  if (c) setXoContext(c);
}
// 拖拽：FAB 用 left/top 存位置、始终夹在屏内（不会拖丢）；浮窗每次按 FAB 位置**自适应**弹在有空间的方向。
const _XO_FAB = 56;
function _xoClampFab(l, t) {
  return { left: Math.max(8, Math.min(window.innerWidth - _XO_FAB - 8, l)),
           top: Math.max(8, Math.min(window.innerHeight - _XO_FAB - 8, t)) };
}
function _xoApplyFab() {
  const fab = $('#xoFab'); if (!fab) return;
  let p; try { p = JSON.parse(localStorage.getItem('operra_xo_pos') || 'null'); } catch { p = null; }
  if (!p || p.left == null) p = { left: window.innerWidth - _XO_FAB - 28, top: window.innerHeight - _XO_FAB - 28 };
  const c = _xoClampFab(p.left, p.top);
  fab.style.left = c.left + 'px'; fab.style.top = c.top + 'px'; fab.style.right = 'auto'; fab.style.bottom = 'auto';
}
// 自适应：FAB 在右/下半屏 → 浮窗贴右/向上展开；左/上半屏 → 贴左/向下展开；并整体夹进屏内
function positionXoPanel() {
  const panel = $('#xoPanel'), fab = $('#xoFab'); if (!panel || !fab) return;
  const fr = fab.getBoundingClientRect();
  const pw = Math.min(360, window.innerWidth - 24), ph = Math.min(500, window.innerHeight - 24);
  let left = (fr.left + fr.width / 2 > window.innerWidth / 2) ? fr.right - pw : fr.left;
  let top = (fr.top + fr.height / 2 > window.innerHeight / 2) ? fr.bottom - ph : fr.top;
  left = Math.max(12, Math.min(window.innerWidth - pw - 12, left));
  top = Math.max(12, Math.min(window.innerHeight - ph - 12, top));
  Object.assign(panel.style, { left: left + 'px', top: top + 'px', right: 'auto', bottom: 'auto', width: pw + 'px', height: ph + 'px' });
}
function makeFabDraggable() {
  const fab = $('#xoFab'); if (!fab) return;
  fab.addEventListener('mousedown', (e) => {
    if (e.button !== 0) return; e.preventDefault();
    const r = fab.getBoundingClientRect(); const ox = e.clientX - r.left, oy = e.clientY - r.top;
    let moved = false, last = null;
    const mv = (ev) => {
      if (Math.abs(ev.clientX - e.clientX) + Math.abs(ev.clientY - e.clientY) > 4) moved = true;
      last = _xoClampFab(ev.clientX - ox, ev.clientY - oy);
      fab.style.left = last.left + 'px'; fab.style.top = last.top + 'px';
    };
    const up = () => {
      window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up);
      if (moved && last) localStorage.setItem('operra_xo_pos', JSON.stringify(last));
      else toggleXo();   // 没拖动＝点击
    };
    window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up);
  });
}
function makeHeadDraggable() {
  const head = $('#xoHead'), panel = $('#xoPanel'); if (!head) return;
  head.addEventListener('mousedown', (e) => {
    if (e.button !== 0 || e.target.closest('button, a, input, textarea')) return; e.preventDefault();
    const r = panel.getBoundingClientRect(); const ox = e.clientX - r.left, oy = e.clientY - r.top, pw = r.width, ph = r.height;
    const mv = (ev) => {
      const l = Math.max(8, Math.min(window.innerWidth - pw - 8, ev.clientX - ox));
      const t = Math.max(8, Math.min(window.innerHeight - ph - 8, ev.clientY - oy));
      panel.style.left = l + 'px'; panel.style.top = t + 'px';
    };
    const up = () => { window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up); };
    window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up);
  });
}

/* ---------- 删除项目 / 任务（进入回收站，先确认）；卡片页与详情页共用 ---------- */
// 名字/标题从已有数据里查（卡片在首页墙/项目页拿不到 window._projData.detail），避免把任意字符串塞进 onclick
function _projName(pid) {
  if (window._projData && window._projData.detail && window._projData.detail.id === pid) return window._projData.detail.name || '';
  const p = (window._homeProjects || []).find(x => x.id === pid);
  return p ? (p.name || '') : '';
}
function _taskTitle(tid) {
  if (window._taskCtx && window._taskCtx.id === tid) return window._taskCtx.title || '';
  const tasks = (window._projData && window._projData.detail && window._projData.detail.tasks) || [];
  const t = tasks.find(x => x.id === tid);
  return t ? (t.title || '') : '';
}
// 危险操作统一二次确认弹窗：标题 + 警示文案 + [取消][删除]；删除按钮触发传入的 onclick
function confirmDanger(title, warnHtml, yesOnclick, yesLabel) {
  openModal(title, `
    <div class="del-warn">${warnHtml}</div>
    <div class="del-acts"><button class="btn" onclick="closeModal()">${tr('取消')}</button>
      <button class="btn btn-danger" onclick="${yesOnclick}">${yesLabel || tr('删除')}</button></div>`);
}
function delProject(pid) {
  confirmDanger(tr('删除项目'),
    `${tr('删除项目')}「<b>${esc(_projName(pid))}</b>」？<br>${tr('项目、任务和产物会移到本地回收站，可从设置中恢复（GitHub 远程仓库不受影响）。')}`,
    `doDelProject('${esc(pid)}')`);
}
async function doDelProject(pid) {
  const r = await fetch('/api/projects/' + pid, { method: 'DELETE' }).then(x => x.json()).catch(() => ({}));
  if (!r.deleted) return toast(trApi(r.message) || tr('删除失败'));
  closeModal(); toast(tr('项目已删除'));
  // 已在首页（卡片删）→ 原地重渲染；在项目详情页删→回首页
  if (location.hash === '#/' || location.hash === '') renderHome(); else go('#/');
}
function delTask(tid) {
  confirmDanger(tr('删除任务'),
    `${tr('删除任务')}「<b>${esc(_taskTitle(tid))}</b>」？<br>${tr('任务的执行记录与产物会移到本地回收站，可从设置中恢复。')}`,
    `doDelTask('${esc(tid)}')`);
}
async function doDelTask(tid) {
  const ctx = window._taskCtx || {};
  const r = await fetch('/api/tasks/' + tid, { method: 'DELETE' }).then(x => x.json()).catch(() => ({}));
  if (!r.deleted) return toast(trApi(r.message) || tr('删除失败'));   // 进行中→后端 409 带 message
  closeModal(); toast(tr('任务已删除'));
  const pid = r.project_id || ctx.pid;
  // 在项目页（卡片删）→ 原地重渲染那个项目；在任务详情页删→回项目页
  if (pid && location.hash === '#/p/' + pid) renderProject(pid);
  else go(pid ? '#/p/' + pid : '#/');
}

/* ---------- 一键反馈（支柱②）：报错/建议/不顺手，默认带日志助诊断 ---------- */
// 反馈表单主体（复用于「设置」里的一级项 + 任务报错就近入口）
function fbFormHtml(prefill) {
  return `
    <div class="fb-seg" role="radiogroup">
      <label class="fb-seg-i"><input type="radio" name="fbKind" value="bug" checked><span>${tr('报错')}</span></label>
      <label class="fb-seg-i"><input type="radio" name="fbKind" value="idea"><span>${tr('建议')}</span></label>
      <label class="fb-seg-i"><input type="radio" name="fbKind" value="annoyance"><span>${tr('不顺手')}</span></label>
    </div>
    <textarea id="fbText" class="fb-text" rows="5" placeholder="${tr('说说遇到了什么；越具体越好')}">${esc(prefill || '')}</textarea>
    <label class="fb-logs"><input type="checkbox" id="fbLogs" checked><span>${tr('附带最近运行日志（帮助诊断，密钥已自动打码）')}</span></label>`;
}
function fbContextHtml(prefill) {
  if (!prefill) return '';
  return `<div class="fb-ctx">${esc(prefill)}</div>`;
}
function fbActionsHtml(submitLabel) {
  return `<button type="button" class="btn btn-primary" id="fbSend" onclick="submitFeedback()">${esc(submitLabel || tr('提交'))}</button>`;
}
function openFeedback(prefill) {
  window._fbCtx = location.hash || '#/';
  openModal(tr('反馈 / 报告问题'), fbContextHtml(prefill) + fbFormHtml(''), fbActionsHtml(tr('提交')));
  setTimeout(() => { const t = $('#fbText'); if (t) { t.focus(); t.setSelectionRange(t.value.length, t.value.length); } }, 50);
}
// 任务报错时的就近入口：带上任务标题+失败原因预填，省得用户重打
function reportTaskError() {
  const c = window._taskCtx || {};
  const pre = (c.title ? tr('任务「') + c.title + tr('」') : '') + (c.fail_reason ? tr('报错：') + c.fail_reason : tr('执行报错'));
  openFeedback(pre);
}
async function submitFeedback() {
  const text = (($('#fbText') && $('#fbText').value) || '').trim();
  if (!text) { toast(tr('说点什么再提交吧')); return; }
  const kind = (document.querySelector('input[name=fbKind]:checked') || {}).value || 'bug';
  const include_logs = !!($('#fbLogs') && $('#fbLogs').checked);
  const btn = $('#fbSend');
  const submitLabel = btn ? btn.textContent : tr('提交');
  if (btn) { btn.disabled = true; btn.textContent = tr('提交中…'); }
  try {
    const r = await postJSON('/api/feedback', { kind, text, include_logs, context: window._fbCtx || location.hash, workspace_id: WS }).catch(() => ({}));
    if (r && r.ok) {   // 区分是否真转达到了维护侧（UX-11）：本地必存档，转发可能失败
      closeModal();
      toast(r.forwarded ? tr('已提交并转达维护者，谢谢！') :
        (r.delivery_ready ? tr('已提交并安全保存在本机，正在转达维护者') : tr('已提交并安全保存在本机；无需 GitHub 登录，连接恢复后会自动转达')));
      return;
    }
    toast(trApi(r && r.message) || tr('提交失败'));
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = submitLabel; }
  }
}

/* ---------- 弹窗 ---------- */
// 元素是否真的可 Tab 聚焦：排除折叠 <details> 里的非 summary 内容（Chromium 给它布局框、
// 但不纳入 Tab 序——若不排除，焦点陷阱的 last 会落在不可达元素上、焦点逃逸）+ 排除没渲染的。
function _focusable(el) {
  const d = el.closest('details');
  if (d && !d.open && el.tagName !== 'SUMMARY') return false;
  return el.getClientRects().length > 0;
}
let _modalReturnFocus = null;
function openModal(title, html, footHtml) {
  _modalReturnFocus = document.activeElement;   // 关闭后焦点归还触发元素（无障碍）
  $('#scrim').classList.remove('settings-mode');
  $('#modalTitle').textContent = title; $('#modalBody').innerHTML = html;
  const foot = $('#modalFoot');
  if (footHtml && foot) { foot.innerHTML = footHtml; foot.hidden = false; }
  else if (foot) { foot.innerHTML = ''; foot.hidden = true; }
  $('#scrim').classList.add('open');
  const m = $('#scrim .modal');
  const cands = m ? [...m.querySelectorAll('input, textarea, select, button, a[href], summary, [tabindex]:not([tabindex="-1"])')] : [];
  const f = cands.find(_focusable);
  if (f || m) (f || m).focus();
}
function closeModal() {
  $('#scrim').classList.remove('open', 'settings-mode');
  const foot = $('#modalFoot');
  if (foot) { foot.innerHTML = ''; foot.hidden = true; }
  if (_ghPoll) { clearInterval(_ghPoll); _ghPoll = null; }
  if (_modalReturnFocus && _modalReturnFocus.focus) { _modalReturnFocus.focus(); _modalReturnFocus = null; }
}
/* ---------- 设置：GitHub PAT（工作区默认） ---------- */
let _ghPoll = null;
function _ghOauthPendingHtml(p) {
  return `<div style="background:var(--surface-2);border:1px solid var(--border);border-radius:10px;padding:12px;text-align:center;margin:4px 0">
    ${LANG === 'en' ? 'Go to' : '去'} <a href="${esc(p.verification_uri)}" target="_blank" style="color:var(--accent)">${esc(p.verification_uri)}</a> ${LANG === 'en' ? 'and enter the code:' : '输入验证码：'}
    <div class="mono" style="font-size:22px;font-weight:700;letter-spacing:3px;margin:8px 0;color:var(--accent)">${esc(p.user_code)}</div>
    <div class="muted" style="font-size:12px"><span class="spin"></span> ${tr('等待你在 GitHub 授权…可以关闭本页，Operra 重启后会继续等待。')}</div></div>`;
}
async function _ghOauthPollOnce(box) {
  // GitHub token polling belongs to the local service, not this page. The UI
  // only observes status, so tab switching/background timer throttling cannot
  // interrupt an authorization that GitHub has already approved.
  const p = await getJSON('/api/settings/github/oauth_status?workspace_id=' + encodeURIComponent(WS)).catch(() => ({}));
  if (p.status === 'connected') {
    if (_ghPoll) { clearInterval(_ghPoll); _ghPoll = null; }
    const who = p.login ? ` (@${p.login})` : '';
    toast(tr('GitHub 已连接 ✓') + who);
    await loadInfo();
    if (box) box.innerHTML = `<div class="muted" style="font-size:12.5px;color:var(--accent)">${tr('已连接')}${esc(who)}</div>`;
    if (box) openSettings('github');
    return true;
  }
  if (p.status === 'error') {
    if (_ghPoll) { clearInterval(_ghPoll); _ghPoll = null; }
    if (box) box.innerHTML = `<div style="color:var(--action);font-size:12.5px">${tr('连接失败：')}${esc(trApi(p.message) || p.message || '')}</div>`;
    else toast(tr('连接失败：') + (trApi(p.message) || p.message || ''));
    return true;
  }
  if (p.status === 'idle') {
    if (_ghPoll) { clearInterval(_ghPoll); _ghPoll = null; }
    if (box) box.innerHTML = `<div style="color:var(--action);font-size:12.5px">${tr('授权已结束，请重新发起 GitHub 连接。')}</div>`;
    return true;
  }
  return false;
}
async function _ghOauthResumeIfPending(pending, box) {
  if (!pending) {
    const status = await getJSON('/api/settings/github/oauth_status?workspace_id=' + encodeURIComponent(WS)).catch(() => ({}));
    pending = status.pending;
  }
  if (!pending) return;
  box = box || $('#ghConnect');
  if (box) box.innerHTML = _ghOauthPendingHtml(pending);
  if (_ghPoll) return;
  if (await _ghOauthPollOnce(box)) return;
  _ghPoll = setInterval(async () => {
    const liveBox = $('#ghConnect');
    if (await _ghOauthPollOnce(liveBox)) return;
  }, Math.max(2, pending.interval || 5) * 1000);
}
function switchLang(l) {
  if (l === LANG) return;
  setLang(l);            // 保存 + 重渲染当前页 + 静态元素
  openSettings(_settingsSection);        // 让设置弹窗本身也按新语言重渲染
  toast(tr('语言已切换'));
}
let _settingsSection = '';
function selectSettings(key, focusPanel) {
  const shell = $('#settingsShell');
  if (!shell || !shell.querySelector(`[data-settings-key="${key}"]`)) return;
  _settingsSection = key;
  shell.querySelectorAll('.settings-nav-item').forEach(btn => {
    const on = btn.dataset.settingsKey === key;
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-selected', String(on));
    btn.tabIndex = on ? 0 : -1;
  });
  shell.querySelectorAll('.settings-panel').forEach(panel => {
    const on = panel.dataset.settingsPanel === key;
    panel.hidden = !on;
    if (on) {
      panel.style.animation = 'none';
      void panel.offsetWidth;
      panel.style.animation = '';
      if (focusPanel) panel.querySelector('h4')?.focus();
    }
  });
}
async function openSettings(section) {
  openModal(tr('设置'), loadingBox());
  $('#scrim').classList.add('settings-mode');
  const [s, oa, q, trash, update] = await Promise.all([
    getJSON('/api/settings/github?workspace_id=' + WS).catch(() => ({})),
    getJSON('/api/settings/github/oauth_status?workspace_id=' + encodeURIComponent(WS)).catch(() => ({})),
    getJSON('/api/settings/qca?workspace_id=' + WS).catch(() => ({})),
    getJSON('/api/trash').catch(() => ([])),
    getJSON('/api/update/check').catch(() => ({ error: 'check_failed', message: tr('暂时无法检查更新') })),
  ]);
  _updateInfo = update || {};
  renderUpdateBadge();
  const appearanceBody = `
    <div class="settings-group-label">${tr('外观')}</div>
    <div class="appearance-segment" role="group" aria-label="${tr('外观')}">
      ${[['system','跟随系统'],['light','浅色'],['dark','深色']].map(([mode,label]) => `<button type="button" class="btn btn-sm bind-tab ${themeMode() === mode ? 'on' : ''}" data-theme-choice="${mode}" aria-pressed="${themeMode() === mode}" onclick="chooseTheme('${mode}')">${tr(label)}</button>`).join('')}
    </div>
    <div class="settings-group-label">${tr('语言')}</div>
    <div class="appearance-segment">
      <button class="btn btn-sm bind-tab ${LANG === 'zh' ? 'on' : ''}" onclick="switchLang('zh')">中文</button>
      <button class="btn btn-sm bind-tab ${LANG === 'en' ? 'on' : ''}" onclick="switchLang('en')">English</button>
    </div>`;
  const verifyLine = (v, kind) => {
    const state = (v && v.status) || 'unchecked';
    if (state === 'verified') {
      const detail = kind === 'github' && v.identity ? `${tr('账号')} · ${esc(v.identity)}`
        : kind === 'qca' && Array.isArray(v.models) ? `${v.models.length}${tr('个可用模型')}` : '';
      return `<div class="muted" style="font-size:12.5px;color:var(--ready);margin-bottom:8px">${tr('已验证')}${detail ? ` · ${detail}` : ''}</div>`;
    }
    if (state === 'environment') return `<div class="muted" style="font-size:12.5px;color:var(--accent);margin-bottom:8px">${esc(v.message || '')}</div>`;
    return `<div class="muted" style="font-size:12.5px;color:var(--action);margin-bottom:8px">${tr('待验证')}</div>`;
  };
  const qcaBody = `
    ${!q.connected ? onboardGuideHtml({ needGh: false, compact: true, foot: false }) : ''}
    ${q.connected && q.via_env ? `<div class="muted" style="font-size:12.5px;color:var(--accent);margin-bottom:8px">${tr('运行 Token 已通过环境变量连接（开发模式）')}</div>` : ''}
    ${q.connected ? verifyLine(q.verification, 'qca') : ''}
    ${q.connected ? `<div class="muted" style="font-size:12px;margin-bottom:8px">${q.region === 'cn' ? tr('Qoder 中国站') : tr('Qoder 国际站')}</div>` : ''}
    <input id="setQcaPat" type="password" aria-label="${tr('云端运行 Token')}" placeholder="${q.connected ? tr('已保存 ') + esc(q.pat_masked) + tr('（重填覆盖）') : tr('粘贴 pt- 开头的 Token')}"/>
    <button class="btn" onclick="saveQca()">${q.connected ? tr('更新运行 Token') : tr('保存运行 Token')}</button>`;
  const connect = oa.client_id_set
    ? `<button class="btn btn-primary" style="width:100%" onclick="connectGithub()">${tr('用 GitHub 一键连接')}</button>
       <div id="ghConnect"></div>
       <div style="text-align:center;color:var(--ink-4);font-size:12px;margin:2px 0">${tr('— 或手动填 PAT —')}</div>`
    : `<div class="muted" style="font-size:12px">${LANG === 'en' ? 'GitHub OAuth is not configured on this server. Paste a PAT below, or ask the admin to set <span class="mono">OPERRA_GITHUB_CLIENT_ID</span>.' : '本机未配置 GitHub OAuth，请在下方手动填 PAT；或联系管理员配置 <span class="mono">OPERRA_GITHUB_CLIENT_ID</span>。'}</div>`;
  const ghPatBlock = oa.client_id_set
    ? `<details class="gh-pat-fallback"><summary class="muted" style="font-size:12.5px;cursor:pointer">${tr('高级：手动填 GitHub PAT')}</summary>
       <label for="setPat" style="margin-top:8px">${tr('GitHub PAT（工作区默认）')}</label>
       <input id="setPat" type="password" placeholder="${s.connected ? tr('已保存 ') + esc(s.pat_masked) + tr('（重填覆盖）') : 'ghp_… 或 github_pat_…'}"/>
       <div class="muted" style="font-size:12px">${LANG === 'en' ? 'Fine-grained PAT: read/write Contents on the target repo; auto-creating repos also needs Administration.' : '细粒度 PAT，目标仓库 Contents 读写即可；自动建仓库还需 Administration。'}
         <a href="https://github.com/settings/tokens?type=beta" target="_blank" style="color:var(--accent)">${LANG === 'en' ? 'Generate PAT →' : '生成 PAT →'}</a></div>
       <button class="btn" onclick="saveSettings()">${s.connected ? tr('更新 PAT') : tr('保存 PAT')}</button></details>`
    : `<label for="setPat">${tr('GitHub PAT（工作区默认）')}</label>
       <input id="setPat" type="password" placeholder="${s.connected ? tr('已保存 ') + esc(s.pat_masked) + tr('（重填覆盖）') : 'ghp_… 或 github_pat_…'}"/>
       <div class="muted" style="font-size:12px">${LANG === 'en' ? 'Fine-grained PAT: read/write Contents on the target repo; auto-creating repos also needs Administration.' : '细粒度 PAT，目标仓库 Contents 读写即可；自动建仓库还需 Administration。'}
         <a href="https://github.com/settings/tokens?type=beta" target="_blank" style="color:var(--accent)">${LANG === 'en' ? 'Generate PAT →' : '生成 PAT →'}</a></div>
       <button class="btn" onclick="saveSettings()">${s.connected ? tr('更新 PAT') : tr('保存 PAT')}</button>`;
  const ghBody = `
    ${!s.connected ? onboardGuideHtml({ needQca: false, compact: true, foot: false }) : ''}
    ${s.connected && s.via_env ? `<div class="muted" style="font-size:12.5px;color:var(--accent);margin-bottom:8px">${tr('GitHub 已通过环境变量连接（开发模式）')}</div>` : ''}
    ${s.connected ? verifyLine(s.verification, 'github') : ''}
    ${connect}
    ${ghPatBlock}`;
  window._fbCtx = location.hash || '#/';
  const fbBody = `<div class="muted" style="font-size:12.5px;margin-bottom:10px">${tr('无需 GitHub 登录：反馈会先安全保存在本机，网络或授权恢复后自动转达。')}</div>` + fbFormHtml('') + `<div class="del-acts fb-acts">${fbActionsHtml(tr('提交反馈'))}</div>`;
  const aboutBody = `<div class="muted" style="font-size:12.5px">${tr('了解产品价值、运行方式与 File-System-Based 理念。')}</div>
    <button class="btn" onclick="closeModal();go('#/about')">${tr('打开产品说明')}</button>`;
  const trashItems = Array.isArray(trash) ? trash : [];
  const trashBody = trashItems.length ? `<div class="trash-list">${trashItems.map(item => `
    <div class="trash-row"><div><b>${esc(item.name || item.project_id || item.task_id || '')}</b><small>${item.type === 'project' ? tr('项目') : tr('任务')} · ${tfmt(item.deleted_at)}</small></div>
      <button class="btn btn-sm" onclick="restoreTrash('${esc(item.id)}')">${tr('恢复')}</button></div>`).join('')}</div>`
    : `<div class="muted" style="font-size:12.5px">${tr('暂无已删除内容')}</div>`;
  const updateStatus = update.distribution === 'source'
    ? `${tr('开源源码版')} · ${esc(update.current || _info.version || '—')}`
    : update.update_available
    ? `${tr('发现新版本')} · ${esc(update.latest || '')}`
    : `${tr('当前版本')} · ${esc(update.current || _info.version || '—')}`;
  const updateBody = `<div class="update-settings">${updateCenterHtml(update)}</div>`;
  const sections = [
    { key: 'appearance', title: tr('外观与语言'), status: `${tr(themeMode() === 'system' ? '跟随系统' : themeMode() === 'light' ? '浅色' : '深色')} · ${LANG === 'en' ? 'EN' : '中文'}`, body: appearanceBody },
    { key: 'qca', title: tr('云端执行'), status: q.connected ? tr(q.verification && q.verification.status === 'verified' ? '已验证' : '待验证') : tr('未配置'), body: qcaBody },
    { key: 'github', title: tr('代码仓库 · GitHub'), status: s.connected ? tr(s.verification && s.verification.status === 'verified' ? '已验证' : '待验证') : tr('未连接'), body: ghBody },
    { key: 'update', title: tr('版本与更新'), status: updateStatus, body: updateBody },
    { key: 'trash', title: tr('回收站'), status: trashItems.length ? String(trashItems.length) : '', body: trashBody },
    { key: 'feedback', title: tr('反馈 / 报告问题'), status: '', body: fbBody },
    { key: 'about', title: tr('关于 Operra'), status: '', body: aboutBody },
  ];
  const requested = section || _settingsSection;
  const initial = sections.some(x => x.key === requested) ? requested : (!q.connected ? 'qca' : !s.connected ? 'github' : 'appearance');
  _settingsSection = initial;
  $('#modalBody').innerHTML = `<div class="settings-shell" id="settingsShell">
    <nav class="settings-nav" role="tablist" aria-label="${tr('设置')}">
      <div class="settings-nav-label">Operra</div>
      ${sections.map(x => `<button type="button" class="settings-nav-item${x.key === initial ? ' on' : ''}" data-settings-key="${x.key}" role="tab" aria-selected="${x.key === initial}" aria-controls="settings-${x.key}" tabindex="${x.key === initial ? '0' : '-1'}" onclick="selectSettings('${x.key}')"><span class="settings-nav-title">${x.title}</span><span class="settings-nav-status"${x.key === 'appearance' ? ' data-settings-status="appearance"' : ''}>${x.status}</span><span class="settings-nav-arrow" aria-hidden="true">›</span></button>`).join('')}
    </nav>
    <div class="settings-detail">
      ${sections.map(x => `<section class="settings-panel" id="settings-${x.key}" data-settings-panel="${x.key}" role="tabpanel"${x.key === initial ? '' : ' hidden'}><header class="settings-panel-head"><h4 tabindex="-1">${x.title}</h4>${x.status ? `<p${x.key === 'appearance' ? ' data-settings-status="appearance"' : ''}>${x.status}</p>` : ''}</header><div class="settings-panel-body">${x.body}</div></section>`).join('')}
    </div>
  </div>`;
  if (oa.pending) _ghOauthResumeIfPending(oa.pending, $('#ghConnect'));
}
async function restoreTrash(id) {
  const r = await postJSON('/api/trash/' + id + '/restore', {});
  if (r.error) return toast(trApi(r.message) || tr('恢复失败'));
  toast(tr('已恢复')); openSettings('trash');
}
async function connectGithub() {
  const box = $('#ghConnect'); box.innerHTML = `<div class="muted"><span class="spin"></span> ${tr('正在向 GitHub 申请…')}</div>`;
  const r = await postJSON('/api/settings/github/connect/start', { workspace_id: WS });
  if (r.error) { box.innerHTML = `<div style="color:var(--action);font-size:12.5px">${esc(trApi(r.message) || tr('启动失败'))}</div>`; return; }
  box.innerHTML = _ghOauthPendingHtml(r);
  window.open(r.verification_uri, '_blank');
  if (_ghPoll) clearInterval(_ghPoll);
  _ghPoll = null;
  _ghOauthResumeIfPending(r, box);
}
async function saveSettings() {
  const pat = $('#setPat').value.trim(); if (!pat) return toast(tr('粘贴一个 PAT'));
  toast(tr('正在验证…'));
  const r = await postJSON('/api/settings/github', { pat, workspace_id: WS });
  if (r.error) return toast(r.message || tr('凭证验证失败'));
  await loadInfo();
  closeModal(); toast(tr('GitHub PAT 已保存') + ' · ' + tr('已验证'));
}
async function saveQca() {
  const pat = $('#setQcaPat').value.trim(); if (!pat) return toast(tr('粘贴你的运行 Token'));
  toast(tr('正在验证…'));
  const r = await postJSON('/api/settings/qca', { pat, workspace_id: WS });
  if (r.error) return toast(r.message || tr('凭证验证失败'));
  await loadInfo(); toast(tr('运行 Token 已保存') + ' · ' + tr('已验证')); openSettings('qca');
}

/* ---------- 仓库绑定：两种模式（链接已有 / Operra 帮我建），新建项目 + 事后绑定共用 ---------- */
let _bindMode = 'link';      // 'link' 链接已有 | 'create' Operra 帮建
function bindSectionHtml(defaultMode) {
  const m = defaultMode || 'create';   // ADR-116：项目必绑仓库，默认「Operra 帮我建」
  return `<label>${LANG === 'en' ? 'GitHub repo (where everything lives)' : 'GitHub 仓库（项目的一切都存在这里）'}</label>
    <div style="display:flex;gap:6px">
      <button type="button" class="btn btn-sm bind-tab ${m === 'create' ? 'on' : ''}" data-m="create" onclick="bindMode('create')">${tr('Operra 帮我建')}</button>
      <button type="button" class="btn btn-sm bind-tab ${m === 'link' ? 'on' : ''}" data-m="link" onclick="bindMode('link')">${tr('链接已有仓库')}</button>
    </div>
    <div id="bindLink" ${m === 'link' ? '' : 'style="display:none"'}><input id="npRemote" aria-label="${tr('GitHub 仓库地址')}" placeholder="https://github.com/you/repo.git"/></div>
    <div id="bindCreate" ${m === 'create' ? '' : 'style="display:none"'}>
      <input id="npRepoName" aria-label="${tr('英文仓库名')}" placeholder="${LANG === 'en' ? 'repo name, e.g. market-research' : '英文仓库名，如 market-research'}" style="margin-bottom:4px"/>
      <div class="muted" style="font-size:12.5px">${LANG === 'en' ? 'Operra will auto-create a <b>private</b> repo under your account.' : '将在你的 GitHub 账号下自动建一个<b>私有</b>仓库。'}</div>
    </div>
    <details style="margin-top:2px"><summary class="muted" style="font-size:12.5px;cursor:pointer">${tr('高级：本项目单独用一个 PAT（默认用设置里的）')}</summary>
      <input id="npPat" type="password" aria-label="${tr('项目级 GitHub PAT（可留空）')}" placeholder="${tr('可留空')}" style="margin-top:8px"/></details>`;
}
function openNewProject(presetName = '', presetGoal = '') {
  if (!qcaReady()) return toast(tr('请先在设置中配置运行 Token。'));
  loadInfo().then(() => {
    _bindMode = 'create';   // ADR-116：默认 Operra 自动建仓（项目必绑仓库）
    // 前置校验提示（UX-6）：没连 GitHub 就先说清，别等提交才报错
    const ghWarn = !githubReady()
      ? `<div class="np-ghwarn">${onboardGuideHtml({ needQca: false, compact: true, foot: false })}</div>`
      : '';
    openModal(tr('新建项目'), `${ghWarn}
    <label for="npName">${tr('项目名')}</label><input id="npName" placeholder="${tr('如：我的咖啡店')}" value="${esc(presetName)}" autofocus/>
    <label for="npGoal">${tr('目标（一句话）')}</label><textarea id="npGoal" placeholder="${tr('如：把单店做成线上能下单的小品牌')}">${esc(presetGoal)}</textarea>
    ${bindSectionHtml()}
    <button class="btn btn-primary" onclick="submitNewProject()">${tr('创建并绑定')}</button>`);
    setTimeout(() => $('#npName').focus(), 50);
  });
}
async function syncProject(pid) {
  toast(tr('同步中…'));
  const r = await syncProjectFiles(pid);
  toast(trApi(r.note) || (r.synced ? tr('已同步') : tr('同步失败')));
  if (r.synced) renderProject(pid);
}
async function bindRepo(pid) {
  _bindMode = 'link';   // 事后绑定：多为链接已有仓库
  openModal(tr('绑定 GitHub 仓库'), `
    ${bindSectionHtml('link')}
    <button class="btn btn-primary" onclick="submitBindRepo('${esc(pid)}')">${tr('绑定')}</button>`);
  setTimeout(() => $('#npRemote') && $('#npRemote').focus(), 50);
}
async function submitBindRepo(pid) {
  const pat = $('#npPat') ? $('#npPat').value.trim() : '';
  const body = { workspace_id: WS, pat: pat || null };
  if (_bindMode === 'create') body.create_repo = true;
  else { const r = $('#npRemote').value.trim(); if (!r) return toast(tr('填一个 remote URL')); body.remote = r; }
  const btn = $('.modal-body .btn-primary'); if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${tr('处理中…')}`; }
  const r = await postJSON('/api/projects/' + pid + '/git', body);
  if (r.error) { toast(trApi(r.message) || tr('绑定失败')); if (btn) { btn.disabled = false; btn.textContent = tr('绑定'); } return; }
  closeModal(); toast(r.repo ? tr('已建仓库并绑定') : tr('已绑定')); renderProject(pid);
}
function bindMode(m) {
  _bindMode = m;
  document.querySelectorAll('.bind-tab').forEach(b => b.classList.toggle('on', b.dataset.m === m));
  $('#bindLink').style.display = m === 'link' ? '' : 'none';
  $('#bindCreate').style.display = m === 'create' ? '' : 'none';
}
async function submitNewProject() {
  if (!githubReady()) {
    toast(tr('新建项目需要先连接 GitHub'));
    openSettings('github');
    return;
  }
  const name = $('#npName').value.trim(); if (!name) return toast(tr('请填项目名'));
  const goal = $('#npGoal').value.trim();
  const pat = $('#npPat') ? $('#npPat').value.trim() : '';
  const body = { name, goal, workspace_id: WS, pat };
  if (_bindMode === 'create') {
    body.create_repo = true;
    const rn = $('#npRepoName') ? $('#npRepoName').value.trim() : '';
    if (rn) body.repo_name = rn;   // 英文仓库名（中文项目名别让仓库名变乱码 slug）
  } else { const r = $('#npRemote').value.trim(); if (!r) return toast(tr('请填仓库地址（或切到「Operra 帮我建」）')); body.remote = r; }
  const btn = $('.modal-body .btn-primary'); if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${tr('创建中…')}`; }
  const p = await postJSON('/api/projects', body);
  if (p.error) { toast(p.message || tr('创建失败')); if (btn) { btn.disabled = false; btn.textContent = tr('创建并绑定'); } return; }
  closeModal(); toast(p.remote ? tr('项目已创建并绑定仓库') : tr('项目已创建')); go('#/p/' + p.id);
}
/* 新建任务：第一步描述+可选文件 → AI 澄清一轮 → 创建并开始 */
const NT_ACCEPT = '.txt,.md,.markdown,.rst,.csv,.tsv,.json,.jsonl,.yaml,.yml,.xml,.html,.htm,.css,.scss,.js,.mjs,.ts,.tsx,.jsx,.vue,.py,.java,.go,.rs,.c,.cc,.cpp,.h,.hpp,.cs,.rb,.php,.kt,.swift,.r,.sh,.bash,.zsh,.sql,.toml,.ini,.cfg,.conf,.properties,.log,.tex,.srt,.vtt';
const XO_ACCEPT = NT_ACCEPT + ',.zip';   // Oopz 额外接受技能 zip 包
const XO_ZIP_MAX = 5 * 1024 * 1024;    // 与 /api/skills/upload 一致
function xoFileOk(name) { return extOk(name) || /\.zip$/i.test(name || ''); }
let _nt = {};   // {pid, goal, file:{name,content}, models, defaultModel}
async function openNewTask(pid) {
  _nt = { pid };
  const models = await getJSON('/api/qca/models').catch(() => ({ models: [], default: '' }));
  _nt.models = models.models || [];
  _nt.defaultModel = models.default || (_nt.models[0] && _nt.models[0].id) || '';
  const opts = _nt.models.length
    ? _nt.models.map(m => `<option value="${esc(m.id)}"${m.id === _nt.defaultModel ? ' selected' : ''}>${esc(m.display_name || m.id)}</option>`).join('')
    : `<option value="">${tr('请先在设置中配置运行 Token')}</option>`;
  const ntTokenHint = !_nt.models.length
    ? onboardGuideHtml({ needGh: false, compact: true, foot: false }) : '';
  openModal(tr('新建任务'), `
    <label for="ntGoal">${tr('要做什么')}</label><textarea id="ntGoal" placeholder="${tr('先说个大概就行，下一步 AI 会帮你把需求理清')}" autofocus></textarea>
    <label for="ntModel">${tr('执行模型')}</label>
    <select id="ntModel" class="nt-model"${_nt.models.length ? '' : ' disabled'}>${opts}</select>
    <div class="muted" style="font-size:12px;margin-top:4px">${tr('创建后不可更换')}</div>
    <label for="ntFile">${tr('参考文件（可选 · ≤1MB · 文本类）')}</label>
    <input id="ntFile" type="file" accept="${NT_ACCEPT}" onchange="ntPickFile(event)"/>
    <div id="ntFileInfo" class="muted" style="font-size:12px"></div>
    ${ntTokenHint}
    <div style="display:flex;gap:8px"><button class="btn btn-primary" style="flex:1" onclick="ntClarify()">${tr('下一步：让 AI 帮你理清')}</button>
      <button class="btn" onclick="ntCreate()">${LANG === 'en' ? 'Skip, create now' : '跳过，直接创建'}</button></div>`);
  setTimeout(() => $('#ntGoal').focus(), 50);
}
// 扩展名白名单校验：必须以 .<允许扩展名> 结尾（锚定小数点，避免 "cargo" 误匹配 "go" 等无扩展名文件被放行）
function extOk(name) {
  const exts = NT_ACCEPT.replace(/\./g, '').split(',').join('|');
  return new RegExp('\\.(' + exts + ')$', 'i').test(name || '');
}
function ntPickFile(e) {
  const f = e.target.files[0]; const info = $('#ntFileInfo');
  if (!f) { _nt.file = null; info.textContent = ''; return; }
  if (f.size > 1048576) { toast(tr('文件超过 1MB')); e.target.value = ''; _nt.file = null; return; }
  if (!extOk(f.name)) {
    toast(tr('只支持文本类文件')); e.target.value = ''; _nt.file = null; return;
  }
  const r = new FileReader();
  r.onload = () => { _nt.file = { name: f.name, content: r.result }; info.textContent = `${tr('已选 ')}${f.name}（${Math.round(f.size / 1024)} KB）`; };
  r.readAsText(f);
}
async function ntClarify() {
  const goal = $('#ntGoal').value.trim(); if (!goal) return toast(tr('说一下要做什么'));
  _nt.goal = goal;
  const sel = $('#ntModel');
  if (sel && sel.value) _nt.qca_model = sel.value;
  const btn = $('.modal-body .btn-primary'); btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${tr('AI 正在理解…')}`;
  const r = await postJSON('/api/tasks/clarify', { goal, project_id: _nt.pid }).catch(() => ({}));
  if (!r.question) { ntCreate(); return; }   // 已清楚 / 没配 PAT → 直接建
  $('#modalBody').innerHTML = `
    <div class="bubble b-bot" style="max-width:100%;align-self:stretch">${esc(r.question)}</div>
    <label for="ntClar">${tr('你的回答 / 补充')}</label><textarea id="ntClar" autofocus placeholder="${tr('回答上面的问题，帮 AI 把需求对齐…')}"></textarea>
    <div style="display:flex;gap:8px"><button class="btn btn-primary" style="flex:1" onclick="ntCreate()">${tr('创建并开始')}</button>
      <button class="btn" onclick="ntCreate(true)">${tr('不补充，直接建')}</button></div>`;
  setTimeout(() => $('#ntClar') && $('#ntClar').focus(), 50);
}
async function ntCreate(skip) {
  const goal = _nt.goal || ($('#ntGoal') ? $('#ntGoal').value.trim() : '');
  if (!goal) return toast(tr('说一下要做什么'));
  const body = { goal, project_id: _nt.pid, workspace_id: WS };
  if (!skip && $('#ntClar')) body.clarification = $('#ntClar').value.trim();
  const sel = $('#ntModel');
  if (sel && sel.value) body.qca_model = sel.value;
  else if (_nt.qca_model) body.qca_model = _nt.qca_model;
  if (_nt.file) { body.file_name = _nt.file.name; body.file_content = _nt.file.content; }
  const btn = $('.modal-body .btn-primary'); if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${tr('创建中…')}`; }
  const t = await postJSON('/api/tasks', body);
  if (t.error) { toast(t.message || tr('创建失败')); if (btn) { btn.disabled = false; btn.textContent = tr('创建并开始'); } return; }
  closeModal(); toast(tr('任务已创建，开始执行')); go('#/t/' + t.id);
}

/* ---------- utils ---------- */
function autosize(el) { if (!el) return; el.style.height = 'auto'; el.style.height = Math.min(el.scrollHeight, 120) + 'px'; }
document.addEventListener('input', e => { if (e.target.tagName === 'TEXTAREA') autosize(e.target); });
// 消息复制（hover 出现的 ⧉，任务页+悬浮窗通用）
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('.msg-copy');
  if (!b) return;
  navigator.clipboard.writeText(b.dataset.raw || '').then(() => toast(tr('已复制')), () => toast(tr('复制失败')));
});
document.addEventListener('keydown', e => {
  if (e.target.matches && e.target.matches('.settings-nav-item') && ['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) {
    const items = [...e.target.closest('.settings-nav').querySelectorAll('.settings-nav-item')];
    const current = items.indexOf(e.target);
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1
      : (current + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
    e.preventDefault();
    selectSettings(items[next].dataset.settingsKey);
    items[next].focus();
    return;
  }
  if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) {
    e.preventDefault();
    const ti = $('#taskInput');   // 任务页浮窗已隐藏 → ⌘K 直接聚焦本页对话输入框
    if (ti && document.body.classList.contains('route-task')) ti.focus();
    else if (qcaReady()) toggleXo();
    return;
  }
  if (e.key === 'Escape') {
    const hadModal = $('#scrim') && $('#scrim').classList.contains('open');
    closeModal();
    if (_xoOpen) { toggleXo(); return; }
    if (hadModal) return;
    // 任务页执行中：Esc = 打断（一线工具惯例，同 ⏹ 按钮）
    const sb = $('#taskStop');
    if (sb && sb.style.display !== 'none' && document.body.classList.contains('route-task')) taskInterrupt();
  }
  // 焦点陷阱：弹窗打开时 Tab 不逃到被遮挡的背景（WAI-ARIA dialog 要求）
  if (e.key === 'Tab') {
    const scrim = $('#scrim');
    if (scrim && scrim.classList.contains('open')) {
      // 含 summary（折叠分区头），且只取真正可 Tab 聚焦的（见 _focusable：折叠 details 内容要排除）
      const f = [...scrim.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), summary, [tabindex]:not([tabindex="-1"])')]
        .filter(_focusable);
      if (f.length) {
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        else if (!scrim.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      }
    }
  }
  if (e.key === 'Enter' && !e.shiftKey) {
    if (e.target.id === 'xoInput') { e.preventDefault(); xoSend(); }
  }
  // 自定义可点元素（卡片/简报行/产物等 role=link|button 的 div）键盘操作：聚焦其本身时 Enter/空格 = 点击。
  // 真 <button> 原生处理 Enter，排除以免重复触发；行内按钮聚焦时 e.target 是按钮、也不会命中外层。
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches
      && e.target.tagName !== 'BUTTON'
      && e.target.matches('[role="link"][onclick], [role="button"][onclick]')) {
    e.preventDefault(); e.target.click();
  }
});
