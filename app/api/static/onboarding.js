/* Operra 首次使用说明：真实 QCA + GitHub 门禁，独立于主路由。 */
const RUN_TOKEN_APPLY_URL = 'https://qoder.com/account/integrations';
const RUN_TOKEN_DOCS_URL = 'https://docs.qoder.com/cloud-agents/api/conventions/authentication';
const RUN_TOKEN_CN_DOCS_URL = 'https://help.aliyun.com/zh/lingma/cloud-agents-cn/api-authentication';

function extLink(url, label) {
  return `<a href="${url}" target="_blank" rel="noopener" style="color:var(--accent)">${esc(tr(label))}</a>`;
}
function runTokenApplyLink() {
  return extLink(RUN_TOKEN_APPLY_URL, LANG === 'en' ? 'Qoder International' : 'Qoder 国际站') + ' · ' +
    extLink(RUN_TOKEN_CN_DOCS_URL, LANG === 'en' ? 'Qoder CN' : 'Qoder 中国站');
}

function onboardMoreHtml(whyHtml, teaser) {
  const lbl = teaser || (LANG === 'en' ? 'Learn more' : '了解详情');
  return `<details class="onboard-q"><summary class="onboard-more">${esc(lbl)}</summary><div class="onboard-why">${whyHtml}</div></details>`;
}
function onboardStep1Html(done) {
  const why = LANG === 'en'
    ? `<p>Tasks run on Qoder Cloud under your account. Operra needs your run token to start agents on your behalf.</p>
       <p>Without it, you cannot create or run tasks, and the model list will remain empty.</p>
       <p>Available models, concurrency limits, and billing are determined by the Qoder account tied to this token. Changing the token changes the account and quota; Operra cannot exceed what your account allows.</p>`
    : `<p>任务在 Qoder 云端执行，且归属你的账号。Operra 需要运行 Token，才能代你启动云端 Agent。</p>
       <p>未配置时，无法新建或运行任务，模型列表也会保持为空。</p>
       <p>可用模型、并发上限与用量计费，均取决于该 Token 所属 Qoder 账号的权益；更换 Token 即更换账号与配额，Operra 无法超出账号本身的限制。</p>`;
  const docs = extLink(RUN_TOKEN_DOCS_URL, LANG === 'en' ? 'Application guide' : '申请说明');
  const doLine = LANG === 'en'
    ? `Apply a <span class="mono">pt-</span> run token in the Qoder Console, then save it under <b>Settings → Cloud execution</b>.`
    : `在 Qoder 国际站或中国站控制台申请以 <span class="mono">pt-</span> 开头的运行 Token，并在<b>设置 → 云端执行</b>中保存；Operra 会自动识别站点。`;
  const ttl = LANG === 'en' ? 'Configure run token' : '配置运行 Token';
  const tag = LANG === 'en' ? 'Step 1' : '第一步';
  const setBtn = `<button type="button" class="btn-link" onclick="openSettings('qca')">${LANG === 'en' ? 'Go to Settings' : '前往设置'}</button>`;
  const doneNote = LANG === 'en' ? 'Run token configured' : '运行 Token 已配置';
  const moreTeaser = LANG === 'en' ? 'Why is this required?' : '为何需要这一步';
  return `<div class="onboard-step${done ? ' done' : ''}">
    <span class="onboard-state" aria-hidden="true">${done ? '✓' : '○'}</span>
    <div class="onboard-body">
      <div class="onboard-ttl-row"><span class="onboard-tag">${tag}</span><span class="onboard-ttl">${done ? doneNote : ttl}</span>${done ? '' : onboardMoreHtml(why, moreTeaser)}</div>
      ${done ? '' : `<div class="onboard-do">${doLine}</div>
      <div class="onboard-cta">${runTokenApplyLink()} · ${docs} · ${setBtn}</div>`}
    </div></div>`;
}
function onboardStep2Html(done) {
  const oauth = _info.github_oauth_available !== false;
  const why = oauth
    ? (LANG === 'en'
      ? `<p>Each project is backed by a GitHub repository where code, outputs, and sync operations live.</p>
       <p>Without GitHub access, you cannot create projects or push files to the remote.</p>
       <p><b>OAuth (recommended):</b> GitHub's <code>repo</code> authorization covers repositories in your account; it is not a per-repository selection. Operra only operates on repositories you bind or ask it to create, but the authorization itself is broader.</p>
       <p><b>Manual PAT:</b> Access is limited to the repositories and scopes selected when the token was created. Too narrow — sync or auto-create may fail; too broad — greater exposure if the token is leaked.</p>`
      : `<p>每个项目对应一个 GitHub 仓库，代码、任务产出与同步均在此进行。</p>
       <p>未连接 GitHub 时，无法创建项目，也无法向远端同步或提交文件。</p>
       <p><b>OAuth 一键连接（推荐）：</b>GitHub 的 <code>repo</code> 授权覆盖你账号下的仓库，并非逐仓库勾选。Operra 只会操作你主动绑定或让它创建的仓库，但授权本身范围更广。</p>
       <p><b>手动填写 PAT：</b>仅可访问签发时勾选的仓库与权限；范围过窄可能导致同步或建仓失败，范围过宽则增加 Token 泄露后的风险。</p>`)
    : (LANG === 'en'
      ? `<p>Projects require a GitHub repository for code and file operations.</p>
       <p>Without connection, projects cannot be created.</p>
       <p>A fine-grained PAT needs Contents read/write; auto-creating repositories also requires Administration. Scope too narrow causes failures; too broad increases leak risk.</p>`
      : `<p>项目须绑定 GitHub 仓库，方可存放代码并完成文件操作。</p>
       <p>未连接时，无法创建项目。</p>
       <p>细粒度 PAT 须具备 Contents 读写权限；若需自动建仓，还须 Administration。权限过窄会导致操作失败，过宽则增加泄露风险。</p>`);
  const doLine = oauth
    ? (LANG === 'en'
      ? `Open <b>Settings → Code repo · GitHub</b> and click <b>Connect with GitHub</b>. You may also enter a PAT under Advanced.`
      : `打开<b>设置 → 代码仓库 · GitHub</b>，点击「<b>用 GitHub 一键连接</b>」；也可在「高级」中手动填写 PAT。`)
    : (LANG === 'en'
      ? `Enter a PAT under <b>Settings → Code repo · GitHub</b> (Contents read/write; Administration if auto-creating repos).`
      : `在<b>设置 → 代码仓库 · GitHub</b>中填写 PAT（Contents 读写；自动建仓须含 Administration）。`);
  const ttl = LANG === 'en' ? 'Connect GitHub' : '连接 GitHub';
  const tag = LANG === 'en' ? 'Step 2' : '第二步';
  const setBtn = `<button type="button" class="btn-link" onclick="openSettings('github')">${LANG === 'en' ? 'Go to Settings' : '前往设置'}</button>`;
  const oauthBtn = oauth && !done
    ? `<button type="button" class="btn btn-sm" onclick="openSettings('github');setTimeout(connectGithub,400)">${tr('用 GitHub 一键连接')}</button>`
    : '';
  const doneNote = LANG === 'en' ? 'GitHub connected' : 'GitHub 已连接';
  const moreTeaser = LANG === 'en' ? 'About repository access' : '关于仓库权限';
  return `<div class="onboard-step${done ? ' done' : ''}">
    <span class="onboard-state" aria-hidden="true">${done ? '✓' : '○'}</span>
    <div class="onboard-body">
      <div class="onboard-ttl-row"><span class="onboard-tag">${tag}</span><span class="onboard-ttl">${done ? doneNote : ttl}</span>${done ? '' : onboardMoreHtml(why, moreTeaser)}</div>
      ${done ? '' : `<div class="onboard-do">${doLine}</div>
      <div class="onboard-cta">${oauthBtn}${oauthBtn ? ' · ' : ''}${setBtn}</div>`}
    </div></div>`;
}

/** @param {{needQca?:boolean, needGh?:boolean, compact?:boolean, foot?:boolean}} o */
function onboardGuideHtml(o) {
  const showStep1 = o.needQca !== false;
  const showStep2 = o.needGh !== false;
  if (!showStep1 && !showStep2) return '';
  const qcaDone = qcaReady();
  const ghDone = githubReady();
  const pending1 = showStep1 && !qcaDone;
  const pending2 = showStep2 && !ghDone;
  if (!pending1 && !pending2) return '';
  const steps = [];
  if (showStep1) steps.push(onboardStep1Html(qcaDone));
  if (showStep2) steps.push(onboardStep2Html(ghDone));
  const lead = pending1 && pending2
    ? (LANG === 'en' ? 'Before your first project, please complete the two steps below. This usually takes only a few minutes.' : '开始使用前，请先完成以下两项配置。通常只需几分钟。')
    : pending1
    ? (LANG === 'en' ? 'One step remains before you can run tasks:' : '尚需完成一项配置，方可运行任务：')
    : (LANG === 'en' ? 'One step remains before you can create a project:' : '尚需完成一项配置，方可创建项目：');
  const foot = o.foot === false ? '' : (LANG === 'en'
    ? '<div class="onboard-foot">Complete both steps to create your first project.</div>'
    : '<div class="onboard-foot">两项均完成后，即可创建项目。</div>');
  const wrap = o.compact ? ' onboard-compact' : '';
  return `<div class="onboard-steps${wrap}"><div class="onboard-lead">${lead}</div>${steps.join('')}${foot}</div>`;
}
function runTokenGuideHtml() { return onboardGuideHtml({ needGh: false, compact: true, foot: false }); }
function ghOAuthGuideHtml() { return onboardGuideHtml({ needQca: false, compact: true, foot: false }); }
