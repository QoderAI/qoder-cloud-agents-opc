/* Artifact history + project-brain learning audit.
 * Kept outside app.js so file evidence concerns can evolve independently of
 * navigation and Task conversation code. All sections remain collapsed until
 * the user explicitly asks to inspect them.
 */
function artifactHistoryRows(pid, path, rows) {
  if (!rows || !rows.length) return emptyBox(tr('还没有版本记录'));
  return `<div class="version-list">${rows.map(row => {
    const label = row.current ? tr('当前文件') : (row.message || tr('保存的版本'));
    const meta = row.current ? tr('工作副本') : row.short_revision;
    return `<button type="button" class="version-row" onclick="viewFileVersion('${esc(pid)}','${esc(path)}','${esc(row.revision)}')">
      <span><b>${esc(label)}</b><small>${esc(meta)} · ${esc(tfmt(row.date))}</small></span>${ic('arrow-right', 12)}
    </button>`;
  }).join('')}</div>`;
}

async function openFileHistory(pid, path) {
  openModal(tr('版本历史 · ') + path, loadingBox(tr('加载版本…')));
  const rows = await getJSON(`/api/projects/${encodeURIComponent(pid)}/files/history?path=${encodeURIComponent(path)}`);
  if (!Array.isArray(rows)) {
    $('#modalBody').innerHTML = `<div class="muted">${esc((rows || {}).message || tr('无法读取版本历史'))}</div>`;
    return;
  }
  $('#modalBody').innerHTML = `<div class="version-intro">${tr('版本来自项目仓库；当前文件始终排在最前。')}</div>${artifactHistoryRows(pid, path, rows)}`;
}

async function viewFileVersion(pid, path, revision) {
  openModal(tr(revision === 'current' ? '当前文件 · ' : '历史版本 · ') + path, loadingBox(tr('加载版本…')));
  const row = await getJSON(`/api/projects/${encodeURIComponent(pid)}/file/version?path=${encodeURIComponent(path)}&revision=${encodeURIComponent(revision)}`);
  if (!row || row.error) {
    $('#modalBody').innerHTML = `<div class="muted">${esc((row || {}).message || tr('无法读取这个版本'))}</div>`;
    return;
  }
  const content = row.binary
    ? `<div class="muted version-unavailable">${esc(row.message || tr('这个版本无法在线预览'))}</div>`
    : `<pre class="version-preview">${esc(row.content || '')}</pre>`;
  $('#modalBody').innerHTML = `<div class="version-actions">
    <button type="button" class="btn btn-sm" onclick="openFileHistory('${esc(pid)}','${esc(path)}')">${tr('返回版本历史')}</button>
    ${revision === 'current' ? '' : `<button type="button" class="btn btn-sm" onclick="viewFile('${esc(pid)}','${esc(path)}')">${tr('打开当前文件')}</button>`}
  </div>${content}`;
}

function learningAuditSectionHtml(pid, rows) {
  const applied = (rows || []).filter(row => row.status === 'applied').length;
  const body = rows && rows.length ? `<div class="learning-list">${rows.map(row => {
    const rolled = row.status === 'rolled_back';
    const source = row.task_id
      ? `<button type="button" class="learning-source" onclick="go('#/t/${esc(row.task_id)}')">${tr('来源任务')} · ${esc(row.task_title || row.task_id)}</button>`
      : `<span class="learning-source">${tr('系统自动沉淀')}</span>`;
    return `<article class="learning-row">
      <div class="learning-main"><b>${esc(row.title || row.path)}</b><p>${esc(row.content || '')}</p><small>${esc(row.path || '')} · ${esc(tfmt(row.applied_at || row.created_at))}</small>${source}</div>
      <span class="learning-status ${rolled ? 'rolled' : ''}">${tr(rolled ? '已撤销' : '使用中')}</span>
      ${rolled ? '' : `<button type="button" class="btn btn-sm" onclick="rollbackLearning('${esc(pid)}','${esc(row.id)}','${esc(row.title || row.path)}')">${tr('撤销这次学习')}</button>`}
    </article>`;
  }).join('')}</div>` : `<div class="cap-empty">${tr('还没有自动沉淀记录')}</div>`;
  return `<details class="cap-section cap-learning"${projectDisclosureAttrs(pid, 'cap:learning')}>
    <summary class="cap-head"><div><b>${tr('项目大脑变更')}</b><span>${tr('查看 Operra 自动学到了什么，并可安全撤销')}</span></div><em>${applied}</em></summary>
    <div class="cap-body">${body}</div>
  </details>`;
}

function rollbackLearning(pid, learningId, label) {
  confirmDanger(tr('撤销这次学习'), `${tr('撤销')}「<b>${esc(label)}</b>」？<br>${tr('只会恢复这次写入前的内容；如果文件后来又被修改，Operra 会停止操作。')}`,
    `doRollbackLearning('${esc(pid)}','${esc(learningId)}')`, tr('撤销'));
}

async function doRollbackLearning(pid, learningId) {
  const result = await postJSON(`/api/projects/${encodeURIComponent(pid)}/learning-audit/${encodeURIComponent(learningId)}/rollback`, {});
  if (!result || result.error) return toast(trApi((result || {}).message) || tr('撤销失败'));
  closeModal();
  toast(tr('已撤销这次学习'));
  renderProject(pid);
}
