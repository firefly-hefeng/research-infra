'use strict';

// Team-visible member summaries only. Private report drafts remain in the report editor.
const memberProgress = (() => {
  const find = id => document.getElementById('member-progress-' + id);
  const panel = document.getElementById('member-progress');
  const switcher = document.getElementById('progress-view-switch');
  const projectLink = document.getElementById('progress-view-projects');
  const memberLink = document.getElementById('progress-view-members');
  const cache = new Map();
  let roster = [], currentWeek = '', week = '', member = '', serial = 0, controller;
  let active = false, projectRoute = '#team?section=overview';

  const text = value => typeof value === 'string' ? value.trim() : '';
  const list = value => Array.isArray(value) ? value : [];
  const stateOf = value => text(typeof value === 'object' && value ? value.status || value.state : value);
  function el(tag, value, className) {
    const result = document.createElement(tag);
    if (value !== undefined) result.textContent = value;
    if (className) result.className = className;
    return result;
  }
  function isoWeek(date) {
    const day = new Date(date);
    day.setUTCDate(day.getUTCDate() + 3 - (day.getUTCDay() + 6) % 7);
    const year = day.getUTCFullYear();
    return year + '-W' + String(Math.ceil(((day - Date.UTC(year, 0, 1)) / 86400000 + 1) / 7)).padStart(2, '0');
  }
  function weekDate(value) {
    const match = /^(\d{4})-W(\d{2})$/.exec(value || '');
    if (!match || Number(match[1]) < 2000 || Number(match[1]) > 2100) return null;
    const date = new Date(Date.UTC(Number(match[1]), 0, 4));
    date.setUTCDate(date.getUTCDate() - (date.getUTCDay() + 6) % 7 + (Number(match[2]) - 1) * 7);
    return isoWeek(date) === value ? date : null;
  }
  function todayWeek() {
    const day = new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Shanghai', year:'numeric', month:'2-digit', day:'2-digit'}).format(new Date());
    return isoWeek(new Date(day + 'T00:00:00Z'));
  }
  function route(selectedWeek = week || currentWeek || todayWeek(), selectedMember = member) {
    const params = new URLSearchParams({view:'members', week:selectedWeek});
    if (selectedMember) params.set('member', selectedMember);
    return '#team?' + params;
  }
  function navigate(selectedWeek, selectedMember = member) {
    if (weekDate(selectedWeek)) setProgressHash(route(selectedWeek, selectedMember));
  }
  function safeHref(value) {
    if (typeof value !== 'string' || !value || /[\u0000-\u0020\u007f\\]/.test(value)) return null;
    try {
      const target = new URL(value, location.href);
      if (!['https:', 'http:'].includes(target.protocol) || target.username || target.password) return null;
      if (target.origin !== location.origin) return target.protocol === 'https:' ? target.href : null;
      if (target.hash && /^(?:\/progress)?\/$/.test(target.pathname)) {
        return target.hash.startsWith('#progress/') ? '#' + target.hash.slice(10) : target.hash;
      }
      return target.pathname + target.search + target.hash;
    } catch { return null; }
  }
  function link(label, href, className = 'text-link') {
    const safe = safeHref(href);
    if (!safe) return null;
    const result = el('a', label, className);
    result.href = safe;
    if (/^https:\/\//.test(safe) && new URL(safe).origin !== location.origin) {
      result.target = '_blank'; result.rel = 'noopener noreferrer';
    }
    return result;
  }
  function dateLabel(value) {
    if (!text(value)) return '';
    if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toLocaleString('zh-CN', {timeZone:'Asia/Shanghai', hour12:false}) : '';
  }
  function paragraphs(value) {
    const values = Array.isArray(value) ? value : [value];
    return values.flatMap(item => text(typeof item === 'object' && item ? item.text : item).split(/\n\s*\n/)).filter(Boolean);
  }
  function appendParagraphs(area, parts, limit, moreLabel, className) {
    for (const part of parts.slice(0, limit)) area.append(el('p', part, className));
    if (parts.length > limit) {
      const more = el('details', undefined, 'member-progress-sources member-progress-more');
      more.append(el('summary', moreLabel));
      for (const part of parts.slice(limit)) more.append(el('p', part, className));
      area.append(more);
    }
  }
  function section(card, title, value, limit, moreLabel) {
    const parts = paragraphs(value);
    if (!parts.length) return false;
    const area = el('section', undefined, 'member-progress-section');
    area.append(el('h4', title));
    appendParagraphs(area, parts, limit, moreLabel);
    card.append(area);
    return true;
  }
  function generationLabel(generation) {
    const status = stateOf(generation);
    const labels = {
      generated:'Agent 整理 · 待确认', ready:'Agent 整理', completed:'Agent 整理',
      draft:'Agent 草稿 · 待确认', agent_draft:'Agent 草稿 · 待确认',
      published:'已发布记录', manual:'成员记录', record:'记录汇集',
      fallback:'依据记录汇集', degraded:'依据记录汇集', cached:'上次生成',
      pending:'等待生成', queued:'等待生成', running:'正在生成', processing:'正在生成',
      failed:'生成未完成', stale:'待更新', last_good:'保留上次通过的内容',
      factual_fallback:'原始事实摘录', no_evidence:'本周暂无记录', not_generated:'记录汇集 · 尚未生成'
    };
    const label = labels[status] || '记录汇集';
    const model = text(generation?.model);
    return label + (model && ['generated','ready','completed','draft','agent_draft','cached'].includes(status) ? ' · ' + model : '');
  }
  function mappingDetails(person) {
    const details = el('details', undefined, 'member-progress-sources member-progress-mapping-details');
    details.append(el('summary', '查看当前项目归属'));
    const content = el('div'); details.append(content);
    let loading = false, loaded = false;

    function normName(value) {
      return typeof value === 'string' ? value.replace(/[\u200b-\u200f\u2060\ufeff]/g, '').normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase() : '';
    }
    function memberMatches(a, b) {
      const na = normName(a), nb = normName(b);
      if (!na || !nb) return false;
      if (na === nb) return true;
      const strip = s => s.replace(/\s*\(\s*[a-z][a-z0-9 ._/-]*\s*\)$/, '').trim();
      const inner = s => {
        const m = /^[a-z][a-z0-9 ._/-]*\s*\(\s*([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]*)\s*\)$/.exec(s);
        return m ? m[1].trim() : s;
      };
      const compact = s => s.replace(/(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])/g, '');
      const keys = s => new Set([s, compact(s), strip(s), compact(strip(s)), inner(s), compact(inner(s))]);
      const ka = keys(na);
      for (const k of keys(nb)) if (ka.has(k)) return true;
      return false;
    }

    function renderMappings(data) {
      const rows = data.rows.filter(row => row.member_id === person.id);
      content.replaceChildren();
      if (data.sync?.status === 'cached') content.append(el('p', '飞书尚未同步成功，当前沿用 ' + (text(data.sync.observed_at)?.slice(0, 10) || '上次') + ' 的项目表。', 'member-progress-mapping'));
      if (data.stale) content.append(el('p', '当前显示上次归并记录，等待重新匹配。', 'member-progress-mapping'));
      const warnings = list(data.framework?.warnings);
      if (warnings.length) content.append(el('p', '飞书主表跳过 ' + warnings.length + ' 条草稿/冲突行。', 'member-progress-mapping'));
      const statusMsg = el('p', '', 'mapping-feedback');
      if (data.can_manage) content.append(statusMsg);
      if (!rows.length) {
        content.append(el('p', '当前暂无属于该成员的项目扫描记录。'));
        return;
      }
      const items = el('ul', undefined, 'member-mapping-rows');
      const statuses = {confirmed:'已确认', pending:'待确认', conflict:'归属冲突', unavailable:'来源暂不可用'};
      let busy = false;
      async function decideRow(rootId, projectId, note) {
        if (busy) return;
        busy = true;
        const buttons = [...content.querySelectorAll('.mapping-row-actions button')];
        for (const btn of buttons) btn.disabled = true;
        statusMsg.textContent = '正在保存归并决定…';
        statusMsg.classList.remove('error');
        try {
          const updated = await api('/api/team/project-mappings', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-Requested-With': 'ResearchWeekly'},
            body: JSON.stringify({root_id: rootId, project_id: projectId, expected_revision: data.revision, note}),
          });
          renderMappings(updated);
          const feedback = content.querySelector('.mapping-feedback');
          if (feedback) feedback.textContent = projectId ? '已确认归并到 ' + projectId + '。' : '已解除人工归并。';
        } catch (err) {
          if (err.status === 409) {
            try {
              const latest = await api('/api/team/project-mappings');
              renderMappings(latest);
              const feedback = content.querySelector('.mapping-feedback');
              if (feedback) {
                feedback.textContent = '对应关系刚被其他操作更新（HTTP 409），已自动刷新为最新状态，请核对后再操作。';
                feedback.classList.add('error');
              }
              return;
            } catch { /* fall through to original conflict error */ }
          }
          statusMsg.textContent = '保存失败：' + err.message;
          statusMsg.classList.add('error');
        } finally {
          busy = false;
          for (const btn of buttons) if (btn.isConnected) btn.disabled = false;
        }
      }
      for (const row of rows) {
        const item = el('li');
        item.append(el('strong', text(row.source_project_id) || '扫描记录'));
        item.append(el('span', ' → ' + (text(row.project_name) || text(row.project_id) || '尚未归属正式项目')));
        item.append(el('span', ' · ' + (statuses[row.status] || '待确认'), 'muted'));
        if (text(row.reason)) item.append(el('p', row.reason));
        const original = link('飞书项目条目 ↗', row.feishu?.source_url);
        if (original) item.append(original);
        if (data.can_manage && row.root_id) {
          const actions = el('div', undefined, 'mapping-row-actions');
          const suggestions = list(row.suggestions);
          if (row.status !== 'confirmed') {
            for (const s of suggestions) {
              const btn = el('button', '采纳推荐：' + s.project_id + ' · ' + s.name, 'secondary mapping-suggest-btn');
              btn.type = 'button';
              btn.onclick = () => decideRow(row.root_id, s.project_id, '采纳候选推荐');
              actions.append(btn);
            }
          }
          const eligible = list(data.projects).filter(p => list(p.members).some(n => memberMatches(person.name, n)));
          if (eligible.length) {
            const select = el('select', undefined, 'mapping-project-select');
            select.append(new Option('选择飞书方向…', ''));
            for (const p of eligible) select.append(new Option(p.id + ' · ' + p.name, p.id));
            if (row.status === 'confirmed' && eligible.some(p => p.id === row.project_id)) select.value = row.project_id;
            else if (suggestions.length && eligible.some(p => p.id === suggestions[0].project_id)) select.value = suggestions[0].project_id;
            const confirmBtn = el('button', row.status === 'confirmed' ? '改绑方向' : '确认归并', 'primary mapping-confirm-btn');
            confirmBtn.type = 'button';
            confirmBtn.onclick = () => { if (select.value) decideRow(row.root_id, select.value, '管理员确认归并'); };
            actions.append(select, confirmBtn);
          }
          if (row.manual) {
            const unbind = el('button', '解除人工归并', 'secondary mapping-unbind-btn');
            unbind.type = 'button';
            unbind.onclick = () => decideRow(row.root_id, null, '管理员解除人工归并');
            actions.append(unbind);
          }
          if (actions.childElementCount) item.append(actions);
        }
        items.append(item);
      }
      content.append(items);
    }

    details.ontoggle = async () => {
      if (!details.open || loading || loaded) return;
      loading = true; content.textContent = '正在读取项目归属…';
      try {
        const data = await api('/api/team/project-mappings');
        if (!Array.isArray(data.rows)) throw new Error('项目归属格式异常。');
        renderMappings(data);
        loaded = true;
      } catch (error) {
        content.textContent = '暂时无法读取项目归属。' + error.message + ' 请收起后重新展开。';
      } finally { loading = false; }
    };
    return details;
  }
  function memberCard(person) {
    const card = el('article', undefined, 'member-progress-card');
    card.dataset.member = text(person.id);
    const header = el('header', undefined, 'member-progress-card-heading');
    const heading = el('h3');
    heading.append(link(text(person.name) || text(person.id) || '成员', route(week, text(person.id))) || el('span', '成员'));
    const meta = el('p', undefined, 'member-progress-meta');
    const updated = dateLabel(person.updated_at);
    meta.textContent = [generationLabel(person.generation), updated ? '更新于 ' + updated : ''].filter(Boolean).join(' · ');
    header.append(heading, meta);
    card.append(header);
    const projects = list(person.projects).filter(project => project && (text(project.id) || text(project.name)));
    if (projects.length) {
      const area = el('div', undefined, 'member-progress-projects');
      area.append(el('span', '参与项目', 'member-progress-label'));
      for (const project of projects) {
        const row = el('span', undefined, 'member-progress-project');
        const projectUrl = project.project_url || (project.id ? '#project?' + new URLSearchParams({id:project.id}) : '');
        row.append(link(text(project.name) || text(project.id), projectUrl) || el('span', text(project.name) || text(project.id)));
        if (['pending','unmapped','conflict'].includes(project.mapping_status)) row.append(el('span', '（归属待确认）', 'muted'));
        const notebook = link('实验记录', project.notebook_url);
        if (notebook) row.append(notebook);
        area.append(row);
      }
      card.append(area);
    }
    const summary = paragraphs(person.summary);
    appendParagraphs(card, summary, 2, '展开其余进展', 'member-progress-summary');
    const results = section(card, '主要结果', person.results, 2, '展开其余结果');
    const next = section(card, '后续计划', person.next, 1, '展开其余计划');
    if (!summary.length && !results && !next) card.append(el('p', '本周暂无可展示的研究进展记录。', 'member-progress-empty'));
    const mapping = person.mapping || {};
    const pending = Number.isInteger(mapping.pending) && mapping.pending > 0 ? mapping.pending : 0;
    const conflict = Number.isInteger(mapping.conflict) && mapping.conflict > 0 ? mapping.conflict : 0;
    if (pending || conflict) {
      const parts = [pending ? pending + ' 条扫描记录待确认项目归属' : '', conflict ? conflict + ' 条记录的项目归属存在冲突' : ''].filter(Boolean);
      card.append(el('p', parts.join('；') + '，暂未计入已确认成果。', 'member-progress-mapping'));
    }
    if (projects.length || pending || conflict) card.append(mappingDetails(person));
    const sources = list(person.sources).filter(source => source && safeHref(source.href));
    if (sources.length) {
      const details = el('details', undefined, 'member-progress-sources');
      details.append(el('summary', '查看内容依据（' + sources.length + '）'));
      const items = el('ul');
      for (const source of sources) { const item = el('li'); item.append(link(text(source.label) || '原始记录', source.href)); items.append(item); }
      details.append(items); card.append(details);
    }
    const reports = el('footer', undefined, 'member-progress-reports');
    for (const [key, label] of [['daily','查看日报'], ['weekly','查看周报']]) {
      const item = link(label, person.report_links?.[key]);
      if (item) reports.append(item);
    }
    if (reports.childElementCount) card.append(reports);
    return card;
  }
  function populateMembers(extra = []) {
    const select = find('filter'), entries = new Map();
    for (const person of [...roster, ...extra]) if (text(person?.id)) entries.set(person.id, text(person.name) || person.id);
    select.replaceChildren(new Option('全部成员', ''));
    for (const [id, name] of entries) select.add(new Option(name, id));
    if (member && !entries.has(member)) select.add(new Option('当前成员（' + member + '）', member));
    select.value = member;
  }
  function render(data) {
    const people = list(data.members).filter(person => person && text(person.id) && (!member || person.id === member));
    populateMembers(data.members);
    find('list').replaceChildren(...people.map(memberCard));
    if (!people.length) find('list').append(el('p', '所选周次' + (member ? '的成员' : '') + '暂无可展示的研究进展记录。', 'member-progress-empty'));
    const status = stateOf(data.status), updated = dateLabel(data.generated_at);
    const notices = {stale:'当前为上次生成的内容，等待更新。', cached:'当前为上次生成的内容。',
      pending:'成员内容尚在等待生成。', queued:'成员内容尚在等待生成。', running:'正在更新成员内容。',
      processing:'正在更新成员内容。', failed:'本次生成未完成，保留已有记录。',
      fallback:'本次依据已有记录汇集内容。', degraded:'本次依据已有记录汇集内容。',
      last_good:'本次生成未完成，保留上次通过的内容。', factual_fallback:'本次使用原始事实摘录。',
      not_generated:'正在展示已归属记录，尚未生成成员摘要。', no_evidence:'所选周次暂无可用记录。',
      empty:'所选周次暂无已归属的研究记录。'};
    find('status').textContent = [week, updated ? '汇集于 ' + updated : '', notices[status] || '', text(data.status_detail)].filter(Boolean).join(' · ');
    find('status').dataset.state = status || 'ready';
  }
  function configure(data) {
    roster = list(data.members);
    currentWeek = weekDate(data.week) ? data.week : todayWeek();
    if (active) populateMembers();
  }
  function show(page, params) {
    const selected = page === 'overview' && params.get('view') === 'members';
    switcher.hidden = page !== 'overview';
    panel.hidden = !selected;
    if (page === 'overview' && !selected) projectRoute = '#team' + (params.size ? '?' + params : '');
    projectLink.href = projectRoute;
    memberLink.href = route();
    for (const [item, isCurrent] of [[projectLink, !selected], [memberLink, selected]]) {
      if (isCurrent) item.setAttribute('aria-current', 'page'); else item.removeAttribute('aria-current');
    }
    if (!selected) leave();
    return selected;
  }
  async function open(params) {
    controller?.abort(); controller = new AbortController();
    const request = ++serial;
    active = true;
    const requestedWeek = params.get('week');
    week = weekDate(requestedWeek) ? requestedWeek : currentWeek || todayWeek();
    member = text(params.get('member'));
    find('week').value = week;
    populateMembers();
    memberLink.href = route();
    const key = week + ':' + member;
    const previous = cache.get(key);
    if (previous) render(previous); else find('list').replaceChildren();
    find('status').textContent = (requestedWeek && !weekDate(requestedWeek) ? '周次无效，已切换到本周。' : '') + (previous ? '正在刷新，暂显示上次读取的内容…' : '正在读取成员研究进展…');
    panel.setAttribute('aria-busy', 'true');
    try {
      const query = new URLSearchParams({week});
      if (member) query.set('member', member);
      const data = await api('/api/team/member-progress?' + query, {signal:controller.signal});
      if (request !== serial || !active) return;
      if (!Array.isArray(data.members) || (data.week && data.week !== week)) throw new Error('成员进展的周次或格式异常。');
      cache.set(key, data);
      if (cache.size > 12) cache.delete(cache.keys().next().value);
      render(data);
    } catch (error) {
      if (request !== serial || !active || error.name === 'AbortError') return;
      if ([401,403].includes(error.status)) { cache.clear(); find('list').replaceChildren(); }
      find('status').dataset.state = 'error';
      find('status').textContent = (previous && ![401,403].includes(error.status) ? '读取失败，仍显示上次读取的内容。' : '暂时无法读取成员进展。') + error.message + ' 可点击“刷新记录”重试。';
    } finally { if (request === serial) panel.removeAttribute('aria-busy'); }
  }
  function leave() { active = false; serial++; controller?.abort(); panel.removeAttribute('aria-busy'); }
  find('filter').onchange = () => navigate(week, find('filter').value);
  find('week').onchange = () => {
    if (weekDate(find('week').value)) navigate(find('week').value);
    else { find('week').value = week; find('status').textContent = '请选择有效周次。'; }
  };
  for (const [id, offset] of [['prev', -1], ['next', 1]]) find(id).onclick = () => {
    const date = weekDate(week); if (!date) return;
    date.setUTCDate(date.getUTCDate() + offset * 7); navigate(isoWeek(date));
  };
  find('current').onclick = () => navigate(currentWeek || todayWeek());
  find('refresh').onclick = () => open(new URLSearchParams({week, member}));
  for (const anchor of [projectLink, memberLink]) anchor.onclick = event => {
    if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault(); setProgressHash(anchor.hash);
  };
  return {configure, show, open, leave};
})();
