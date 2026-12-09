/* Private review UI. Source text is always rendered with textContent. */
(() => {
  const endpoint = '/api/admin/resource-cards';
  const panel = () => document.getElementById('resource-review');
  const states = {queued:'等待生成',generating:'正在生成',pending:'待审核',published:'已发布',rejected:'已退回',failed:'生成失败',conflict:'来源已变化',superseded:'已有新版'};
  const actions = {queued:'加入生成队列',draft_generated:'生成待审草稿',generation_failed:'生成失败',
    published:'确认发布',rejected:'退回修改',retry_requested:'安排重新生成',stale_review_blocked:'来源已变化，阻止发布'};
  let session = null;
  let revision = 0;
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const button = (label, action, secondary = false) => {
    const el = node('button', label, 'button' + (secondary ? ' button-secondary' : ''));
    el.type = 'button'; el.addEventListener('click', action); return el;
  };
  const display = value => Array.isArray(value) ? value.join('、') : value || '未填写';
  const date = value => value ? new Date(value).toLocaleString('zh-CN', {hour12:false}) : '—';
  async function request(path = '', body) {
    const res = await fetch(endpoint + path, {credentials:'same-origin', cache:'no-store',
      ...(body ? {method:'POST',headers:{'Content-Type':'application/json','X-Review-CSRF':session?.csrf || ''},body:JSON.stringify(body)} : {})});
    const json = await res.json();
    if (!res.ok) throw new Error(json.error?.message || '请求失败，请稍后重试。');
    return json;
  }
  function heading() {
    panel().replaceChildren();
    const header = node('header', undefined, 'review-heading');
    const title = node('div');
    title.append(node('span', 'RESOURCE REVIEW', 'dataset-eyebrow'), node('h1', '资源审核'),
      node('p', 'Agent 整理资料并生成草稿。核对内容和依据后，再发布到资源卡片。'));
    header.append(title);
    if (session?.authenticated) {
      const actions = node('div', undefined, 'review-actions');
      actions.append(node('span', '审核人：' + session.reviewer), button('退出审核', async () => {
        try { await request('/logout', {}); session = null; await show(); } catch (e) { message(e.message); }
      }, true));
      header.append(actions);
    }
    panel().append(header);
    const status = node('p', '', 'review-notice'); status.id = 'review-notice'; status.setAttribute('role','status');
    panel().append(status);
  }
  function message(text) { const el = document.getElementById('review-notice'); if (el) el.textContent = text; }
  function login() {
    const form = node('form', undefined, 'review-login');
    const label = node('label', '审核令牌'); label.htmlFor = 'review-token';
    const input = node('input'); input.id = 'review-token'; input.type = 'password'; input.autocomplete = 'off'; input.required = true;
    const submit = node('button', '进入审核', 'button'); submit.type = 'submit';
    form.append(node('h2', '管理员入口'), node('p', '普通成员可以阅读已发布卡片。草稿和原始依据仅向指定审核人开放。'), label, input, submit);
    form.addEventListener('submit', async event => {
      event.preventDefault(); submit.disabled = true;
      try { session = await request('/session', {token:input.value}); input.value = ''; await show(); }
      catch (e) { input.value = ''; message(e.message); }
      finally { submit.disabled = false; }
    });
    panel().append(form);
  }
  async function show() {
    const current = ++revision;
    try {
      session = await request('/session');
      if (current !== revision) return;
      heading();
      if (!session.authenticated) {
        if (!session.configured) return message('尚未指定审核人，请维护人员配置后再使用。');
        return login();
      }
      const data = await request();
      if (current !== revision) return;
      const pending = data.pending_count;
      const bar = node('div', undefined, 'review-toolbar');
      bar.append(node('h2', `待审 ${pending} 项`), button('刷新列表', show, true));
      panel().append(bar);
      if (data.total > data.items.length) panel().append(node('p', '当前显示 200 条，优先展示待审草稿。处理后刷新可继续查看；完整历史保存在管理记录中。', 'review-meta'));
      if (!data.enabled) message('自动生成当前未启用；已有草稿仍可核对。');
      for (const row of data.observations.filter(v => v.error)) panel().append(node('p', `${row.card_id}：${row.error}`, 'review-notice'));
      if (!data.items.length) panel().append(node('p', '还没有草稿。配置资源范围后，定时任务会检查短元数据的变化。', 'review-empty'));
      const list = node('div', undefined, 'review-list');
      const ordered = [...data.items].sort((a,b) => (b.status === 'pending') - (a.status === 'pending'));
      for (const item of ordered) {
        const row = node('article', undefined, 'review-row');
        const info = node('div');
        info.append(node('h3', item.title), node('p', `${states[item.status] || item.status} · ${date(item.updated_at)}`));
        if (item.note || item.error) info.append(node('p', item.note || item.error));
        row.append(info, button(item.status === 'pending' ? '核对草稿' : '查看记录', () => open(item.id), true));
        list.append(row);
      }
      panel().append(list);
    } catch (e) { if (current === revision) { heading(); message(e.message); } }
  }
  async function open(id) {
    try {
      const data = await request('/' + id);
      heading();
      panel().append(button('← 返回列表', show, true), node('h2', data.title),
        node('p', `${states[data.status] || data.status} · ${date(data.updated_at)}`));
      if (data.note || data.error) panel().append(node('p', data.note || data.error, 'review-notice'));
      if (!data.bundle) return;
      const old = data.base.cards[data.card_id];
      const candidate = data.bundle.candidate.cards[data.card_id];
      const comparison = node('div', undefined, 'review-comparison');
      for (const field of data.bundle.fields) {
        const section = node('section');
        section.append(node('h3', data.labels[field] || field));
        const columns = node('div', undefined, 'review-columns');
        for (const [label, value] of [['当前内容', old[field]], ['待发布草稿 · 大模型生成', candidate[field]]]) {
          const col = node('div'); col.append(node('h4', label), node('p', display(value))); columns.append(col);
        }
        section.append(columns);
        const provenance = candidate.provenance[field];
        section.append(node('p', `生成模型：${provenance.model} · 依据：${data.proposal.fields[field].source_ids.join('、')}`, 'review-meta'));
        for (const quote of data.proposal.fields[field].quotes || []) section.append(node('blockquote', quote.source_id + '：“' + quote.text + '”'));
        comparison.append(section);
      }
      panel().append(comparison);
      const evidence = node('section', undefined, 'review-evidence'); evidence.append(node('h2', '原始依据'));
      for (const source of data.evidence.sources) {
        const details = node('details'); details.append(node('summary', `${source.id} · ${source.reference}`),
          node('p', `读取时间：${date(source.observed_at)} · SHA-256：${source.sha256}`, 'review-meta'), node('pre', source.text));
        evidence.append(details);
      }
      panel().append(evidence);
      if (data.status === 'pending') {
        const form = node('form', undefined, 'review-decision');
        const label = node('label', '审核意见（退回时必填）'); label.htmlFor = 'review-note';
        const note = node('textarea'); note.id = 'review-note'; note.maxLength = 2000; note.rows = 3;
        const confirm = node('input'); confirm.type = 'checkbox'; confirm.id = 'review-confirm';
        const check = node('label', undefined, 'review-confirm'); check.append(confirm, node('span', '我已核对内容与原始依据，同意发布到资源卡片。'));
        const actions = node('div', undefined, 'review-actions');
        const decide = async decision => {
          if (decision === 'publish' && !confirm.checked) return message('请先确认已核对内容和依据。');
          if (decision === 'reject' && !note.value.trim()) return message('请写明需要修改的内容。');
          for (const b of actions.querySelectorAll('button')) b.disabled = true;
          try {
            await request('/' + id + '/decision', {decision, note:note.value, candidate_sha256:data.bundle.candidate_sha256});
            await show(); message(decision === 'publish' ? '已发布。资源卡片已更新，继续保留“大模型生成”的来源标记。' : '已退回。本次内容不会对外展示。');
          } catch (e) { message(e.message); for (const b of actions.querySelectorAll('button')) b.disabled = false; }
        };
        actions.append(button('确认发布', () => decide('publish')), button('退回修改', () => decide('reject'), true));
        form.addEventListener('submit', event => event.preventDefault()); form.append(label,note,check,actions); panel().append(form);
      }
      const history = node('details'); history.append(node('summary', '操作记录'));
      for (const event of data.events) history.append(node('p', `${date(event.at)} · ${{worker:'自动整理任务',maintenance:'维护操作'}[event.actor] || event.actor} · ${actions[event.action] || event.action}${event.note ? ' · ' + event.note : ''}`));
      panel().append(history);
    } catch (e) { message(e.message); }
  }
  window.ResourceReview = {show};
})();
