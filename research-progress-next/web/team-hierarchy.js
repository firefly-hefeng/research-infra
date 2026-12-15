'use strict';

const teamHierarchy = (() => {
  const board = document.getElementById('hierarchy-board');
  const highlights = document.getElementById('team-highlights');
  const status = document.getElementById('hierarchy-status');
  const mappingPanel = document.getElementById('project-mapping-panel');
  let current, digest, request = 0, pending = false, levelId = '', selectedSection = '', selectedStage = '';
  let query = '', recent, recentRequest = 0, mappingData = null, mappingBusy = false;
  let filtersOpen = window.matchMedia('(min-width: 851px)').matches, recentOpen = false;
  let workbook, cardError = '';
  let visibleProjects = [], selectedStory = '';
  let directoryExpanded = false;
  const previewLimit = 6;

  function safeFeishuUrl(value) {
    if (typeof value !== 'string' || !value) return null;
    try {
      const target = new URL(value);
      if (target.protocol === 'https:' && /(?:^|\.)feishu\.cn$/i.test(target.hostname)
          && /^\/base\/[A-Za-z0-9]+$/.test(target.pathname) && !target.hash) {
        return target.href;
      }
    } catch { /* ignore invalid url */ }
    return null;
  }

  function normMemberName(value) {
    if (typeof value !== 'string') return '';
    return value.replace(/[\u200b-\u200f\u2060\ufeff]/g, '').normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();
  }

  function memberNameMatches(rosterName, feishuName) {
    const a = normMemberName(rosterName), b = normMemberName(feishuName);
    if (!a || !b) return false;
    if (a === b) return true;
    const stripLatinParen = s => s.replace(/\s*\(\s*[a-z][a-z0-9 ._/-]*\s*\)$/, '').trim();
    const extractInnerCjk = s => {
      const m = /^[a-z][a-z0-9 ._/-]*\s*\(\s*([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]*)\s*\)$/.exec(s);
      return m ? m[1].trim() : s;
    };
    const compact = s => s.replace(/(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])/g, '');
    const keys = s => new Set([s, compact(s), stripLatinParen(s), compact(stripLatinParen(s)),
      extractInnerCjk(s), compact(extractInnerCjk(s))]);
    const ka = keys(a);
    for (const k of keys(b)) if (ka.has(k)) return true;
    return false;
  }

  function eligibleProjectsFor(row, projects) {
    const allowed = new Map();
    for (const s of row.suggestions || []) {
      const proj = (projects || []).find(p => p.id === s.project_id);
      if (proj) allowed.set(proj.id, proj);
    }
    for (const proj of projects || []) {
      if ((proj.members || []).some(name => memberNameMatches(row.member_name, name))) {
        allowed.set(proj.id, proj);
      }
    }
    if (row.project_id) {
      const existing = (projects || []).find(p => p.id === row.project_id);
      if (existing && (existing.members || []).some(name => memberNameMatches(row.member_name, name))) {
        allowed.set(existing.id, existing);
      }
    }
    return [...allowed.values()];
  }

  function renderMappingPanel() {
    if (!mappingPanel) return;
    const rows = mappingData?.rows || [];
    const projects = mappingData?.projects || [];
    const warnings = mappingData?.framework?.warnings || [];
    const showFrameworkList = !(workbook?.projects?.length) && projects.length > 0;
    if (!rows.length && !warnings.length && !showFrameworkList) {
      mappingPanel.hidden = true;
      mappingPanel.replaceChildren();
      return;
    }
    mappingPanel.hidden = false;
    mappingPanel.replaceChildren();
    const header = node('header', undefined, 'mapping-panel-header');
    const titleWrap = node('div');
    const heading = node('h2', '飞书方向与扫盘目录归并');
    heading.id = 'project-mapping-heading';
    const counts = mappingData?.counts || {};
    const summaryParts = [];
    if (projects.length) summaryParts.push('飞书有效方向 ' + projects.length + ' 项');
    if (rows.length) {
      summaryParts.push('已确认 ' + (counts.confirmed || 0));
      summaryParts.push('待确认 ' + (counts.pending || 0));
      if (counts.conflict) summaryParts.push('冲突 ' + counts.conflict);
      if (counts.unavailable) summaryParts.push('暂不可用 ' + counts.unavailable);
    }
    if (mappingData?.framework?.observed_at) {
      summaryParts.push('快照于 ' + dayLabel(mappingData.framework.observed_at));
    }
    titleWrap.append(heading, node('p', summaryParts.join(' · '), 'muted'));
    header.append(titleWrap);
    mappingPanel.append(header);

    const feedback = node('p', '', 'mapping-feedback');
    feedback.setAttribute('role', 'status');
    feedback.setAttribute('aria-live', 'polite');
    mappingPanel.append(feedback);

    if (warnings.length) {
      const warnBox = node('div', undefined, 'mapping-warnings');
      warnBox.append(node('strong', '飞书主表存在 ' + warnings.length + ' 条已跳过的草稿/冲突行（其余合法方向已正常同步）：'));
      const wlist = node('ul');
      for (const w of warnings) wlist.append(node('li', w));
      warnBox.append(wlist);
      mappingPanel.append(warnBox);
    }
    if (mappingData?.stale) {
      mappingPanel.append(node('p', '当前飞书项目表暂不可用，保留历史对应关系。', 'member-progress-mapping'));
    }

    if (showFrameworkList) {
      const fwBox = node('div', undefined, 'mapping-framework-list');
      fwBox.append(node('h3', '飞书模型能力主表方向'));
      const grid = node('ul', undefined, 'mapping-framework-grid');
      for (const p of projects) {
        const li = node('li', undefined, 'mapping-framework-item');
        li.dataset.projectId = p.id;
        const head = node('div', undefined, 'mapping-framework-item-head');
        head.append(node('code', p.id), node('strong', p.name));
        li.append(head);
        const meta = [p.level, p.section, p.stage, (p.members || []).length ? '主力：' + p.members.join('、') : ''].filter(Boolean).join(' · ');
        if (meta) li.append(node('p', meta, 'muted'));
        grid.append(li);
      }
      fwBox.append(grid);
      mappingPanel.append(fwBox);
    }

    if (rows.length) {
      const statusLabels = {confirmed: '已确认', pending: '待确认', conflict: '归属冲突', unavailable: '暂不可用'};
      const list = node('ul', undefined, 'mapping-row-list');
      const canManage = Boolean(mappingData?.can_manage);

      async function submitDecision(rootId, projectId, note) {
        if (mappingBusy) return;
        mappingBusy = true;
        const buttons = [...mappingPanel.querySelectorAll('.mapping-row-actions button')];
        for (const btn of buttons) btn.disabled = true;
        feedback.textContent = '正在保存归并决定…';
        feedback.classList.remove('error');
        try {
          const updated = await api('/api/team/project-mappings', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-Requested-With': 'ResearchWeekly'},
            body: JSON.stringify({
              root_id: rootId,
              project_id: projectId,
              expected_revision: mappingData.revision,
              note: note || (projectId ? '管理员页面确认归并' : '管理员页面解除归并'),
            }),
          });
          mappingData = updated;
          renderMappingPanel();
          const box = mappingPanel.querySelector('.mapping-feedback');
          if (box) box.textContent = projectId ? '已确认归并到 ' + projectId + '。' : '已解除人工归并，恢复自动解析。';
        } catch (err) {
          if (err.status === 409) {
            try {
              mappingData = await api('/api/team/project-mappings');
              renderMappingPanel();
              const box = mappingPanel.querySelector('.mapping-feedback');
              if (box) {
                box.textContent = '对应关系刚被其他操作更新（HTTP 409），已自动刷新为最新状态，请核对后再操作。';
                box.classList.add('error');
              }
              return;
            } catch { /* fall through to original conflict error */ }
          }
          feedback.textContent = '保存失败：' + err.message;
          feedback.classList.add('error');
        } finally {
          mappingBusy = false;
          for (const btn of buttons) if (btn.isConnected) btn.disabled = false;
        }
      }

      for (const row of rows) {
        const li = node('li', undefined, 'mapping-row');
        li.dataset.rootId = row.root_id;
        li.dataset.status = row.status;
        const top = node('div', undefined, 'mapping-row-top');
        const badge = node('span', statusLabels[row.status] || row.status, 'mapping-badge mapping-badge-' + row.status);
        top.append(
          badge,
          node('strong', row.source_project_id || row.root_id),
          node('span', ' → ' + (row.project_name ? (row.project_id + ' · ' + row.project_name) : (row.project_id || '尚未归属'))),
          node('span', [row.member_name || row.member_id, row.node ? '节点 ' + row.node : ''].filter(Boolean).join(' · '), 'muted')
        );
        li.append(top);
        if (row.reason) li.append(node('p', row.reason, 'mapping-row-reason'));
        if (canManage) {
          const actions = node('div', undefined, 'mapping-row-actions');
          const suggestions = row.suggestions || [];
          if (row.status !== 'confirmed' && suggestions.length) {
            for (const s of suggestions) {
              const btn = node('button', '采纳推荐：' + s.project_id + ' · ' + s.name + ' (' + Math.round(s.score * 100) + '%)', 'secondary mapping-suggest-btn');
              btn.type = 'button';
              btn.dataset.rootId = row.root_id;
              btn.dataset.projectId = s.project_id;
              btn.onclick = () => submitDecision(row.root_id, s.project_id, '采纳候选推荐');
              actions.append(btn);
            }
          }
          const eligible = eligibleProjectsFor(row, projects);
          if (eligible.length) {
            const select = node('select', undefined, 'mapping-project-select');
            select.setAttribute('aria-label', '选择 ' + (row.source_project_id || row.root_id) + ' 的飞书方向');
            select.append(new Option('选择飞书方向…', ''));
            for (const p of eligible) select.append(new Option(p.id + ' · ' + p.name, p.id));
            if (row.status === 'confirmed' && eligible.some(p => p.id === row.project_id)) {
              select.value = row.project_id;
            } else if (suggestions.length && eligible.some(p => p.id === suggestions[0].project_id)) {
              select.value = suggestions[0].project_id;
            }
            const confirmBtn = node('button', row.status === 'confirmed' ? '改绑方向' : '确认归并', 'primary mapping-confirm-btn');
            confirmBtn.type = 'button';
            confirmBtn.onclick = () => {
              if (!select.value) {
                feedback.textContent = '请先选择一个目标飞书方向。';
                feedback.classList.add('error');
                return;
              }
              submitDecision(row.root_id, select.value, '管理员确认归并');
            };
            actions.append(select, confirmBtn);
          }
          if (row.manual) {
            const unbindBtn = node('button', '解除人工归并', 'secondary mapping-unbind-btn');
            unbindBtn.type = 'button';
            unbindBtn.onclick = () => submitDecision(row.root_id, null, '管理员解除人工归并');
            actions.append(unbindBtn);
          }
          if (actions.childElementCount) li.append(actions);
        } else if (row.status !== 'confirmed' && (row.suggestions || []).length) {
          const hint = '候选建议：' + row.suggestions.map(s => s.project_id + ' · ' + s.name + ' (' + Math.round(s.score * 100) + '%)').join('；');
          li.append(node('p', hint, 'muted'));
        }
        list.append(li);
      }
      mappingPanel.append(list);
    }
  }

  async function readMappings(serial) {
    if (!mappingPanel) return;
    try {
      const data = await api('/api/team/project-mappings');
      if (serial !== request) return;
      mappingData = data;
      renderMappingPanel();
    } catch {
      if (serial === request) {
        mappingData = null;
        renderMappingPanel();
      }
    }
  }

  function dayLabel(value) {
    if (!value) return '';
    if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
    const day = new Date(value);
    return Number.isFinite(day.getTime()) ? day.toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'}) : '';
  }

  function reportTime(source, periodEnd) {
    if (source.kind === 'daily') return Date.parse(source.date) || 0;
    const week = /^(\d{4})-W(\d{2})$/.exec(source.week || '');
    if (source.kind !== 'weekly' || !week) return 0;
    // Week reports cover an interval. Use its last in-scope day for sorting only.
    const jan4 = Date.UTC(Number(week[1]), 0, 4);
    const monday = jan4 - ((new Date(jan4).getUTCDay() + 6) % 7) * 86400000;
    return Math.min(monday + ((Number(week[2]) - 1) * 7 + 6) * 86400000, Date.parse(periodEnd) || Infinity);
  }

  const listMarker = /^[（(]?(?:\d+|[一二三四五六七八九十]+|[A-Za-z])[）)、.．。]$/;
  function leadExcerpt(item, refs, reports) {
    let fallback;
    for (const evidence of item.evidence) {
      if (!reports.has(evidence.source_id) || !refs.some(s=>s.id===evidence.source_id)) continue;
      const text = typeof evidence.quote==='string' ? evidence.quote.trim() : '';
      if (!/\p{L}/u.test(text) || /^#|[：:]$/.test(text) || listMarker.test(text)) continue;
      if (/[。！？.!?][”’」』）》)\]"']*$/.test(text)) return {...evidence,complete:true};
      if (!fallback) fallback=evidence;
    }
    return fallback;
  }

  function reportStories(projects) {
    if (!current?.revision || digest?.framework_revision !== current.revision) return [];
    const sources = new Map((digest.sources || []).map(s=>[s.id, s]));
    const reports = new Map();
    for (const source of sources.values()) {
      const href = progressDigest.sourceUrl(source.url);
      if (!source.member_id || !href?.startsWith('#team?')) continue;
      const params = new URLSearchParams(href.slice(6));
      if (source.kind === 'daily') {
        const member = params.get('daily_member') ?? params.get('member');
        if (member !== source.member_id || !source.date || params.get('date') !== source.date) continue;
      } else if (source.kind === 'weekly') {
        if (params.get('report') !== 'weekly' || params.get('member') !== source.member_id ||
            !source.week || params.get('week') !== source.week) continue;
      } else continue;
      reports.set(source.id, source);
    }
    const entries = new Map((digest.directions || []).map(e=>[e.id, e]));
    function newest(entry, fields) {
      let best;
      for (const [field, label] of fields) {
        for (const item of entry?.[field] || []) {
          const refs = [...new Set(item.source_ids || [])].map(id=>sources.get(id));
          if (!item.text || !refs.length || !refs.every(s=>s && progressDigest.sourceUrl(s.url)
              && item.evidence?.some(e=>e.source_id === s.id && e.quote))) continue;
          const lead = leadExcerpt(item,refs,reports);
          if (!lead) continue;
          const latest = Math.max(...refs.filter(s=>reports.has(s.id)).map(s=>reportTime(s,digest.period?.to)));
          if (latest && (!best || latest > best.latest)) {
            best = {label,text:item.text,refs,latest,evidence:item.evidence,lead,authorReport:reports.get(lead.source_id)};
          }
        }
      }
      return best;
    }
    const stories = [];
    for (const project of projects) {
      const entry = entries.get(project.id);
      const result = newest(entry,[['results','报告归纳 · 结果'],['done','报告归纳 · 进展']]);
      if (result) stories.push({...result,project,follow:newest(entry,[['next','报告中的下一步'],['blockers','报告中待核对的问题']])});
    }
    return stories.sort((a,b)=>b.latest-a.latest);
  }

  function sourcesFor(refs, scope) {
    const links = node('div',undefined,'reading-sources');
    for (const source of refs) {
      const link = node('a',source.title || [source.member_name || source.member_id,source.date || source.week].filter(Boolean).join(' · ') || '查看原始资料');
      link.href = progressDigest.sourceUrl(source.url);
      link.dataset.readingControl = scope + ':' + source.id;
      links.append(link);
    }
    return links;
  }

  function claimDetails(item, className, displayed) {
    const group = node('section',undefined,className);
    group.append(node('h4',item.label),node('p',item.text,'reading-summary-text'),sourcesFor(item.refs,className));
    for (const source of item.refs) {
      const quotes = node('blockquote');
      for (const evidence of item.evidence) {
        if (evidence.source_id !== source.id || !evidence.quote || listMarker.test(evidence.quote.trim())) continue;
        const key = JSON.stringify([source.id,evidence.quote]);
        if (displayed.has(key)) continue;
        displayed.add(key);
        quotes.append(node('p',evidence.quote));
      }
      if (quotes.childElementCount) {
        quotes.append(node('cite',source.title || '来源原文'));
        group.append(quotes);
      }
    }
    return group;
  }

  function renderBrief() {
    const box = highlights.querySelector('.reading-brief');
    if (!box) return;
    const focused = box.contains(document.activeElement) ? document.activeElement : null;
    const control = focused?.dataset.readingControl, href = focused?.getAttribute('href');
    const openContext = box.querySelector('.reading-context[open]')?.dataset.project;
    const stories = reportStories(visibleProjects);
    const matched = current?.revision && digest?.framework_revision === current.revision;
    const period = matched && digest.period?.from && digest.period?.to ? digest.period.from + ' — ' + digest.period.to : '';
    const heading = node('header',undefined,'reading-kicker');
    heading.append(node('h2','近期项目进展'));
    if (stories.length && period) heading.append(node('span',period,'reading-period'));
    box.replaceChildren(heading);
    if (!visibleProjects.length) { box.append(node('p','当前筛选下没有可展示的项目。','reading-empty')); return; }
    const body = node('div',undefined,'reading-story');
    box.append(body);
    const at = Math.max(0,stories.findIndex(s=>s.project.id===selectedStory));
    const story = stories[at];
    const project = story?.project || (current && visibleProjects.find(p=>p.next));
    if (project) {
      const kind = story ? (story.lead.complete ? '成员报告原文' : '成员报告摘录') : '飞书登记的下一步';
      const projectHeading = node('h3');
      const card=workbook?.projects.some(item=>item.id===project.id);
      const showCard=node(card ? 'a' : 'span',project.name,card ? 'reading-project-link' : undefined);
      if (card) {
        showCard.href='#project?'+new URLSearchParams({id:project.id});
        showCard.title='查看项目背景、限制与下一步';
        showCard.setAttribute('aria-label','查看项目详情 · '+project.name);
        showCard.dataset.readingControl='project';
      }
      projectHeading.append(showCard);
      body.append(node('span',kind,'reading-type'),projectHeading);
      if (story) {
        body.append(node('blockquote',story.lead.quote,'reading-statement'),sourcesFor([story.authorReport],'lead'));
        const detail=node('details',undefined,'reading-context');
        detail.dataset.project=project.id;
        detail.open=openContext===project.id;
        const toggle=node('summary',story.follow ? '项目归纳、后续工作与依据' : '项目归纳与依据');
        toggle.dataset.readingControl='evidence'; detail.append(toggle);
        const displayed = new Set([JSON.stringify([story.lead.source_id,story.lead.quote])]);
        detail.append(claimDetails(story,'reading-summary',displayed));
        if (story.follow) {
          detail.append(claimDetails(story.follow,'reading-follow',displayed));
        }
        body.append(detail);
      } else {
        body.append(node('p',project.next,'reading-statement'));
        const source = document.getElementById('framework-source');
        const line = node('div',undefined,'reading-sources');
        if (source) {
          const link = node('a','飞书项目表' + (current.observed_at ? ' · '+dayLabel(current.observed_at) : ''));
          link.href = source.href; link.target='_blank'; link.rel='noopener noreferrer'; line.append(link);
        }
        line.append(node('span',matched ? '当前项目暂无带原文的进展摘录。' : '当前分类暂未取得对应的报告摘录。'));
        body.append(line);
      }
    } else {
      body.append(node('p','当前项目暂无可引用的报告摘录，可在项目卡中查阅飞书登记的进展。','reading-empty'));
    }
    if (stories.length > 1) {
      const controls = node('div',undefined,'reading-controls');
      const picker = node('select',undefined,'reading-picker');
      picker.dataset.readingControl='choose'; picker.setAttribute('aria-label','按项目选择进展');
      const prompt = new Option('切换项目（'+stories.length+'）','');
      prompt.disabled=true; picker.append(prompt);
      for (const option of stories) picker.append(new Option(option.project.name,option.project.id));
      picker.value='';
      function pick(id) {
        selectedStory=id;
        renderBrief();
        const notice = highlights.querySelector('.reading-notice');
        if (notice) notice.textContent = box.querySelector('.reading-story h3').textContent + '。' + box.querySelector('.reading-statement').textContent;
      }
      picker.onchange=()=>pick(picker.value);
      controls.append(picker,node('span',(at+1) + ' / ' + stories.length,'reading-position'));
      for (const [dir, label, symbol] of [[-1,'上一条项目进展','←'],[1,'下一条项目进展','→']]) {
        const btn = node('button',symbol);
        btn.type='button'; btn.dataset.readingControl=String(dir); btn.setAttribute('aria-label',label); btn.title=label;
        btn.onclick=()=>pick(stories[(at+dir+stories.length)%stories.length].project.id);
        controls.append(btn);
      }
      box.append(controls);
    }
    if (focused) {
      const next = [...box.querySelectorAll('a,button,select,summary')].find(el=>
        control ? el.dataset.readingControl === control : href && el.getAttribute('href') === href);
      next?.focus({preventScroll:true});
    }
  }
  function updateDigest(document) {
    digest = document;
    renderBrief();
  }
  function selectField(label, names, value, change) {
    const wrapper = node('label',label);
    const select = node('select'); select.append(new Option('全部', ''));
    for (const name of names) select.append(new Option(name,name));
    select.value = value;
    select.onchange = () => { change(select.value); draw(label); };
    wrapper.append(select);
    return wrapper;
  }
  function previewLine(label, value, kind) {
    const line = node('span', undefined, 'project-preview ' + kind);
    line.append(node('span', label, 'project-preview-label'), node('span', value, 'project-preview-value'));
    return line;
  }

  const experimentTypes = {training:'训练类', exploration:'探索类', unknown:'类型待核实'};

  function experimentList(experiments) {
    const section = node('section', undefined, 'card-experiments');
    section.append(node('h4', '全部实验 · ' + experiments.length));
    if (!experiments.length) {
      section.append(node('p','本次盘点尚无可确认归属的实验。','muted'));
      return section;
    }
    for (const [type,label] of Object.entries(experimentTypes)) {
      const entries = experiments.filter(experiment => (experimentTypes[experiment.type] ? experiment.type : 'unknown') === type);
      if (!entries.length) continue;
      const group=node('section',undefined,'experiment-group');
      group.append(node('h5',label+' · '+entries.length));
      const items=node('div');
      const more=node('button',undefined,'text-link');
      more.type='button';
      let rendered=0;
      function nextPage() {
        const page=entries.slice(rendered,rendered+8);
        for (const e of page) {
          const row=node('details',undefined,'workbook-experiment');
          row.open=true;
          const header=node('summary');
          const name=node('strong',e.name || e.id,'experiment-title');
          const state=node('span',e.status || '状态待核实','experiment-status');
          const meta=node('span',undefined,'experiment-meta');
          meta.append(state);
          if (e.date) meta.append(node('time',dayLabel(e.date) || e.date));
          header.append(name,meta);
          const info=node('dl',undefined,'card-facts');
          appendFacts(info,[['验证问题',e.question],['结果',e.result],['评测条件',e.protocol],['数据',e.dataset],
            ['方法',e.method],['适用范围与限制',e.limitation],['对应版本',e.version],['实验编号',e.id]]);
          row.append(header,info); items.append(row);
        }
        rendered+=page.length;
        more.hidden=rendered>=entries.length;
        more.textContent='继续显示'+label+'实验（'+rendered+'/'+entries.length+'）';
      }
      more.onclick=nextPage;
      nextPage(); group.append(items,more); section.append(group);
    }
    return section;
  }

  function appendFacts(list, fields) {
    for (const [label, raw] of fields) {
      const value=Array.isArray(raw) ? raw.join('、') : raw;
      if (value != null && value !== '') list.append(node('dt',label),node('dd',value));
    }
  }

  function statements(title, items, className) {
    const section=node('section',undefined,className);
    const list=node('ul');
    items.forEach(text=>list.append(node('li',text)));
    section.append(node('h4',title),list);
    return section;
  }

  function folderSize(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return '未测量';
    const units=['B','KiB','MiB','GiB','TiB'];
    let value=bytes, index=0;
    while (value>=1024 && index<units.length-1) { value/=1024; index++; }
    return value.toLocaleString('zh-CN',{maximumFractionDigits:2})+' '+units[index];
  }

  function resourcePreview(project) {
    const area=node('span',undefined,'card-resource-preview');
    area.append(node('strong','登记目录占用'));
    const summaries=project.resources?.nodes || [];
    const amounts=node('span',undefined,'card-resource-amounts');
    for (const summary of summaries) {
      const measured=Number.isFinite(summary.disk_bytes) && summary.disk_bytes>=0;
      const value=(measured && summary.partial ? '至少 ' : '')+folderSize(summary.disk_bytes);
      const item=node('span');
      item.append(node('span','节点 '+summary.node+' · '),node('b',value));
      if (Number.isInteger(summary.measured_roots) && Number.isInteger(summary.registered_roots)) {
        item.append(node('small','已读 '+summary.measured_roots+'/'+summary.registered_roots+' 个目录'));
      }
      amounts.append(item);
    }
    if (!summaries.length) amounts.append(node('span','未测量'));
    area.append(amounts);
    const observed=dayLabel(project.storage?.observed_at);
    const note=[observed ? '观测于 '+observed+'（北京时间）' : '观测日期未登记'];
    if (summaries.length) note.push('仅登记目录；共享挂载可能重叠，各节点不相加');
    else note.push('尚无可核实的目录容量');
    area.append(node('small',note.join(' · '),'card-resource-note'));
    return area;
  }

  function storageSection(storage, resources) {
    const section=node('section',undefined,'card-block card-storage');
    section.append(node('h4','项目文件与占用空间'));
    if (resources) {
      const totals=node('div',undefined,'resource-totals');
      for (const summary of resources.nodes || []) {
        const item=node('div'); item.append(node('span','节点 '+summary.node),node('strong',(summary.partial && summary.disk_bytes !== null ? '至少 ' : '')+folderSize(summary.disk_bytes)),node('small','已读取 '+summary.measured_roots+' / '+summary.registered_roots+' 个目录'));
        totals.append(item);
      }
      section.append(totals);
      const inputs=node('details',undefined,'resource-inputs'); inputs.append(node('summary','使用的数据与模型文件'));
      const datasets=resources.datasets || [], entries=resources.entries || [];
      if (!datasets.length && !entries.length) inputs.append(node('p','已登记材料中暂未找到数据或模型文件记录。'));
      for (const dataset of datasets) {
        const item=node('p'); item.append(node('strong','数据 · '+dataset.name),node('small','实验 '+dataset.experiment_id+' · '+(dataset.source || '实验登记'))); inputs.append(item);
      }
      const resourceList=node('div'); inputs.append(resourceList);
      const extra=node('details'); extra.append(node('summary','查看其余 '+Math.max(0,entries.length-12)+' 项文件'));
      for (const [resourceIndex,resource] of entries.entries()) {
        const item=node('div',undefined,'resource-entry');
        const kind={dataset:'数据',model:'模型',weight:'权重候选'}[resource.kind] || '文件';
        item.append(node('strong',kind+' · '+resource.name),node('code',resource.target || resource.path));
        item.append(node('small','节点 '+resource.node+' · '+(resource.logical_bytes === null ? '引用路径' : folderSize(resource.logical_bytes))));
        if (resource.kind !== 'dataset') item.append(node('small',resource.parameter_count == null ? '参数量待登记' : resource.parameter_count+' 个参数'));
        if (resource.referenced_by?.length > 1) item.append(node('p','共同引用 · '+resource.referenced_by.join('、')));
        if (resource.basis === 'file_extension') item.append(node('small','按文件扩展名找到，请结合实验配置确认用途。'));
        (resourceIndex < 12 ? resourceList : extra).append(item);
      }
      if (entries.length > 12) inputs.append(extra);
      section.append(inputs);
    }
    if (!storage?.roots?.length) {
      section.append(node('p',storage ? '尚无经核实的项目目录，容量未知。' : '暂无目录容量快照。'));
      return section;
    }
    const measured=new Set(['complete','partial','limited']);
    const labels={complete:'已统计',partial:'部分可读',limited:'达到扫描上限',link:'链接入口，未跟随',
      missing:'路径不存在',unreadable:'无法读取',not_directory:'非目录'};
    const at=new Date(storage.observed_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
    section.append(node('p','快照完成于 '+at+'（北京时间）。按磁盘占用排序；部分可读或达到上限的数值为已读下限。共享挂载和嵌套路径可能重叠，各行不相加。'));
    function table(roots) {
      const scroll=node('div',undefined,'card-table-scroll');
      const t=node('table'); t.setAttribute('aria-label','项目目录、磁盘占用与扫描范围');
      const header=t.createTHead().insertRow();
      const columns=['节点与目录','已分配空间','文件逻辑大小','读取情况'];
      for (const label of columns) {
        const th=node('th',label); th.scope='col'; header.append(th);
      }
      const tbody=t.createTBody();
      for (const r of roots) {
        const row=tbody.insertRow(), name=node('th'); name.scope='row';
        name.append(node('small','节点 '+r.node),node('code',r.path)); row.append(name);
        for (const [index,bytes] of [r.disk_bytes,r.logical_bytes].entries()) {
          const amount=row.insertCell(); amount.dataset.label=columns[index+1];
          amount.textContent=measured.has(r.status) ? folderSize(bytes) : '未测量';
        }
        const status=row.insertCell(); status.dataset.label=columns[3]; status.append(node('span',labels[r.status] || '待核实'));
        const started=new Date(r.observed_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
        status.append(node('small','采集开始 '+started));
        if (measured.has(r.status)) {
          status.append(node('small',r.files.toLocaleString('zh-CN')+' 个文件身份'));
          if (r.links || r.errors || r.mount_boundaries) status.append(node('small','跳过链接 '+r.links+' · 读取错误 '+r.errors+' · 跨挂载 '+r.mount_boundaries));
        }
        if (r.children?.length) {
          const detail=node('details'); detail.append(node('summary','占用较大的一级子目录'));
          const list=node('ul');
          const maximum=Math.max(...r.children.map(child=>child.disk_bytes),1);
          for (const child of r.children) {
            const entry=node('li',undefined,'folder-usage');
            entry.append(node('span',child.name),node('strong',folderSize(child.disk_bytes)));
            const bar=node('span',undefined,'folder-usage-bar'), fill=node('span'); fill.style.width=(Math.max(0,child.disk_bytes)/maximum*100)+'%'; bar.append(fill); entry.append(bar); list.append(entry);
          }
          name.append(detail); detail.append(list);
        }
      }
      scroll.append(t); return scroll;
    }
    section.append(table(storage.roots.slice(0,3)));
    if (storage.roots.length>3) {
      const rest=node('details'); rest.append(node('summary','其余 '+(storage.roots.length-3)+' 个目录入口'),table(storage.roots.slice(3))); section.append(rest);
    }
    return section;
  }

  function simpleText(text) {
    return String(text || '').replace(/逐位一致性校验/g,'逐个比较数值是否相同')
      .replace(/推理链路/g,'从输入到输出结果的流程').replace(/权重/g,'模型文件')
      .replace(/科研Review/gi,'科研审阅').replace(/消融实验/g,'逐项去掉组件、比较结果的实验');
  }

  function resultEvidence(project) {
    const section=node('section',undefined,'card-result-evidence');
    const entries=project.result_evidence || [];
    if (!entries.length) return section;
    section.append(node('h4','结果从哪里来'));
    for (const entry of entries) {
      const detail=node('details');
      detail.append(node('summary',simpleText(entry.text)));
      if (entry.metric) detail.append(node('p',entry.metric));
      const scope=[entry.dataset,entry.protocol].filter(Boolean).join(' · ');
      if (scope) detail.append(node('p','验证范围 · '+scope));
      if (entry.trace_status==='needs_review') detail.append(node('p','这条结果还缺原始记录，需要负责人补充。'));
      for (const evidence of entry.evidence || []) {
        detail.append(node('p',[evidence.title,evidence.locator].filter(Boolean).join(' · ')));
        if (evidence.quote) detail.append(node('blockquote',evidence.quote));
        detail.append(node('small','来源编号 '+evidence.id));
      }
      detail.append(node('small','结果编号 '+entry.id));
      section.append(detail);
    }
    return section;
  }

  function projectRow(project) {
    const plain=project.reading || {};
    const item=node('article',undefined,'manual-project workbook-card');
    item.dataset.project=project.id;
    const summary=node('a',undefined,'project-card-link');
    summary.href='#project?'+new URLSearchParams({id:project.id});
    summary.setAttribute('aria-label','查看项目详情 · '+project.name);
    const head=node('span',undefined,'card-heading');
    const identity=node('span',undefined,'card-reference');
    identity.append(node('small',project.id,'card-code'));
    if (project.section) identity.append(node('span',project.section,'project-section-name'));
    const stage=node('span',project.stage || '阶段待登记','project-stage');
    stage.dataset.stage=/^\s*(\d+)/.exec(project.stage || '')?.[1] || '';
    head.append(identity,stage);
    const introduction=node('span',undefined,'card-introduction');
    introduction.append(node('strong',project.name,'card-project-name'));
    const cover=node('span',undefined,'project-card-cover');
    cover.append(head,introduction);
    const reading=node('span',undefined,'project-experiment');
    if (project.abstract?.text) {
      reading.append(node('span','项目摘要','card-abstract-label'),node('span',project.abstract.text,'card-abstract'));
    } else {
      reading.append(node('span',plain.overview?.text || simpleText(project.overview) || '这个项目要解决的问题还待补充。','card-overview'));
      const results=project.results || [];
      const primary=plain.result?.text ? [plain.result.text] : results.filter(result => result !== project.progress && result !== project.overview).slice(0,1);
      const finding=node('span',undefined,'card-finding');
      if (primary.length) finding.append(previewLine('做到了什么',plain.result?.text || simpleText(primary[0]),'project-result'));
      if (project.progress && project.progress !== project.overview) {
        reading.append(previewLine('最近做了什么',plain.progress?.text || simpleText(project.progress),'project-progress'));
      }
      if ((plain.limitation || project.limitations?.length) && (primary.length || project.progress)) {
        const limit=previewLine('还差什么',plain.limitation?.text || simpleText(project.limitations?.[0]),'project-limit');
        (primary.length ? finding : reading).append(limit);
      }
      if (primary.length) reading.firstElementChild.after(finding);
    }
    const experiments=project.experiments || [];
    const footer=node('span',undefined,'project-card-footer');
    const counts=node('span',undefined,'card-experiment-count');
    counts.append(node('strong','实验 '+experiments.length+' 项'));
    const grouped=new Map();
    for (const experiment of experiments) {
      const type=experimentTypes[experiment.type] ? experiment.type : 'unknown';
      grouped.set(type,(grouped.get(type) || 0)+1);
    }
    const mix=Object.entries(experimentTypes).filter(([type])=>grouped.has(type))
      .map(([type,label])=>label+' '+grouped.get(type));
    if (mix.length) counts.append(node('span',mix.join(' · ')));
    const attribution=node('span',undefined,'card-attribution');
    const people=project.owners?.length ? '负责人 · '+project.owners.join('、') :
      project.members?.length ? '主力 · '+project.members.join('、') : '';
    if (people) attribution.append(node('span',people,'project-contributors'));
    if (project.version) attribution.append(node('span',project.version,'project-version'));
    if (project.as_of) {
      const date=node('time',dayLabel(project.as_of) || project.as_of,'card-date');
      date.dateTime=project.as_of;
      date.title='资料日期';
      attribution.append(date);
    }
    const action=node('span',undefined,'card-disclosure');
    action.setAttribute('aria-hidden','true');
    action.textContent='查看项目详情';
    if (attribution.childElementCount) footer.append(attribution);
    footer.append(counts,action);
    summary.append(cover,reading,resourcePreview(project),footer); item.append(summary);
    return item;
  }

  function overviewGroups(evaluation) {
    if (evaluation?.status!=='evaluated') return {groups:[],note:''};
    const all=evaluation.groups || [];
    const context=group=>{
      const projects=(group.values || []).filter(value=>value.role==='project' && Number.isFinite(value.value));
      const fields=[group.dataset,group.split,group.protocol,projects.length===1 ? projects[0].name : ''];
      return fields.every(value=>typeof value==='string' && value.trim()) ? JSON.stringify(fields.map(value=>value.trim())) : '';
    };
    const pending='多组评测按任务分别报告，完整指标见结果与图表。';
    let selected;
    if (Array.isArray(evaluation.overview_group_ids)) {
      const ids=evaluation.overview_group_ids;
      if (!ids.length) return {groups:[],note:pending};
      selected=ids.map(id=>all.find(group=>group.id===id));
      if (ids.length>4 || new Set(ids).size!==ids.length || selected.some(group=>!group)) return {groups:[],note:pending};
    } else {
      // Older editions have no reviewed selection. Only a single complete
      // evaluation context is unambiguous; never infer a primary arm by its score.
      if (!all.length || !context(all[0]) || all.some(group=>context(group)!==context(all[0]))) return {groups:[],note:pending};
      const metrics=new Set();
      selected=all.filter(group=>!metrics.has(group.metric) && metrics.add(group.metric)).slice(0,4);
    }
    if (!context(selected[0]) || selected.some(group=>context(group)!==context(selected[0]))) return {groups:[],note:pending};
    return {groups:selected,note:evaluation.overview_selection_note || '以下结果来自同一批数据、同一评测方案；完整记录保留在结果页。'};
  }

  function overviewResultLink(project,group,text) {
    const params=new URLSearchParams({id:project.id,tab:'results'});
    if (group) params.set('group',group.id);
    const link=node('a',text); link.href='#project?'+params;
    return link;
  }

  function overviewResults(project) {
    const section=node('section',undefined,'project-article-section project-overview-results');
    section.append(node('h2','主要结果'));
    const evaluation=project.evaluation, selection=overviewGroups(evaluation), groups=selection.groups;
    const format=(value,group)=>(value.approximate ? '约 ' : '')+value.value+(group.unit==='%' ? '%' : group.unit ? ' '+group.unit : '');
    if (groups.length) {
      if (selection.note) section.append(node('p',selection.note,'overview-selection-note'));
      const lead=groups[0], scheme=lead.values.find(value=>value.role==='project');
      const conditions=[scheme.name,lead.dataset,lead.split,lead.protocol,...new Set(groups.map(group=>group.scope).filter(Boolean))];
      section.append(node('p',[...new Set(conditions)].join(' · '),'overview-result-context'));
      const metrics=node('dl',undefined,'overview-metric-strip');
      for (const group of groups) {
        const value=group.values.find(value=>value.role==='project');
        const item=node('div'), name=node('dt');
        name.append(overviewResultLink(project,group,group.metric));
        item.append(name,node('dd',format(value,group))); metrics.append(item);
      }
      section.append(metrics);
      const comparisons=groups.filter(group=>group.comparison==='same_protocol' && group.values.some(value=>value.role==='baseline' && Number.isFinite(value.value)));
      if (comparisons.length) {
        const scroll=node('div',undefined,'overview-comparison-scroll');
        const table=node('table',undefined,'overview-comparison-table');
        table.setAttribute('aria-label','概览中的同条件基线对照');
        const header=table.createTHead().insertRow();
        for (const label of ['指标','项目方法','同条件基线']) { const th=node('th',label); th.scope='col'; header.append(th); }
        const body=table.createTBody();
        for (const group of comparisons) {
          const row=body.insertRow(), metric=node('th',group.metric);
          metric.scope='row'; row.append(metric);
          for (const role of ['project','baseline']) {
            const cell=row.insertCell();
            for (const value of group.values.filter(value=>value.role===role && Number.isFinite(value.value))) {
              const entry=node('div'); entry.append(node('strong',format(value,group)),node('small',value.name)); cell.append(entry);
            }
          }
        }
        scroll.append(table); section.append(scroll);
        const comparison=comparisons.find(group=>new Set(group.values.filter(value=>Number.isFinite(value.value)).map(value=>value.value)).size>1);
        if (comparison) {
          const chart=workbookFigures.evaluation(comparison);
          chart.classList.add('project-overview-chart');
          // The shared context is stated above; detailed quotations stay in the results tab.
          chart.querySelectorAll('.evaluation-context,.evaluation-evidence').forEach(element=>element.remove());
          chart.append(overviewResultLink(project,comparison,'查看该项完整评测 →'));
          section.append(chart);
        }
      }
    } else {
      const keyData=typeof evaluation?.key_data?.text==='string' ? evaluation.key_data.text.trim() : '';
      const message=keyData || (evaluation?.status==='evaluated' ? selection.note : '尚未登记可核对的项目训练与评测指标。');
      section.append(node('p',message,'overview-results-empty'));
      if (keyData && evaluation?.status==='evaluated') section.append(node('p',selection.note,'overview-selection-note'));
    }
    const more=overviewResultLink(project,null,'查看全部指标与图表');
    more.className='overview-results-link'; section.append(more);
    const evidence=node('a','查看原始依据');
    evidence.href='#project?'+new URLSearchParams({id:project.id,tab:'sources'});
    evidence.className='overview-results-link'; section.append(evidence);
    return section;
  }

  function projectIntroduction(project) {
    const plain=project.reading || {}, prose=project.article;
    const article=node('article',undefined,'project-article');
    const paragraphs=values=>[...new Set(values.filter(value=>typeof value==='string')
      .flatMap(value=>value.split(/\n\s*\n/)).map(value=>value.trim()).filter(Boolean))];
    // Choose one authored summary, even when short. Do not stitch metadata or
    // arbitrary method/result fields into a synthetic introduction.
    const overview=[prose?.overview?.text,project.abstract?.text,plain.overview?.text,simpleText(project.overview)]
      .find(value=>typeof value==='string' && value.trim());
    const opening=node('section',undefined,'project-article-section project-article-opening');
    opening.append(node('h2','项目摘要'));
    for (const text of paragraphs([overview || '暂无项目摘要。'])) opening.append(node('p',text));
    const judgment=node('section',undefined,'project-article-section project-overview-judgment');
    judgment.append(node('h2','当前判断与下一步'));
    const judgmentText=paragraphs(prose ? [prose.progress?.text,prose.next_step?.text] :
      [plain.progress?.text || simpleText(project.progress),plain.result?.text,
        plain.limitation?.text,...(plain.next_step?.text ? [plain.next_step.text] : project.next_steps || [])]);
    for (const text of judgmentText.length ? judgmentText : ['尚未登记当前判断与下一步。']) judgment.append(node('p',text));
    article.append(opening,overviewResults(project),judgment);
    return article;
  }

  function projectEvaluation(project) {
    const evaluation=project.evaluation;
    const section=node('section',undefined,'project-evaluation');
    const statusLabels={evaluated:'项目整体表现',engineering_only:'项目效果尚待评测',not_reported:'项目效果尚待评测'};
    section.append(node('h2',statusLabels[evaluation?.status] || '项目指标待整理'));
    section.append(node('p',evaluation?.summary || '现有记录尚未整理为项目级评测。下方保留已登记指标及其条件，暂不据此判断项目的整体效果。','evaluation-summary'));
    if (evaluation?.status==='evaluated' && evaluation.groups?.length) {
      const charts=node('div',undefined,'project-evaluation-grid');
      for (const group of evaluation.groups) {
        const figure=workbookFigures.evaluation(group);
        figure.dataset.evaluationGroup=group.id; figure.tabIndex=-1;
        charts.append(figure);
      }
      section.append(charts);
    } else if (evaluation) {
      section.append(node('p',evaluation.status==='engineering_only'
        ? '目前只有迁移、接口或流程等工程核对。准确率、AUC 等项目效果需要在明确的数据集与评测方案下补充。'
        : '尚未登记可核对的项目效果指标。需要补充评测数据、测试划分、指标数值和基线结果。','evaluation-gap'));
    }
    return section;
  }

  function publicReferences(evaluation) {
    const section=node('section',undefined,'project-public-references');
    section.append(node('h2','公开方法参考'));
    const references=evaluation?.references || [];
    if (!references.length) {
      section.append(node('p','尚未收录经过来源核对、与本项目相关的公开方法指标；当前不能判断与业界领先方法的差距。','muted'));
      return section;
    }
    section.append(node('p','以下结果来自公开论文，用于了解这一任务的已有方法。数据、划分或评测方式与本项目不同，不能据此排名，也不代表已完成与当前 SOTA 的同条件对比。','public-reference-intro'));
    const list=node('div',undefined,'public-reference-list');
    for (const reference of references) {
      const item=node('article',undefined,'public-reference');
      item.append(node('h3',reference.title || reference.method));
      if (reference.method && reference.title!==reference.method) item.append(node('p',reference.method,'public-reference-title'));
      const metric=node('div',undefined,'public-reference-metric');
      metric.append(node('span',reference.metric || '论文指标'),node('strong',Number.isFinite(reference.value)
        ? String(reference.value)+(reference.unit==='%' ? '%' : reference.unit ? ' '+reference.unit : '') : '未收录数值'));
      item.append(metric);
      const baseline=reference.published_baseline;
      if (baseline?.same_paper_protocol===true && baseline.metric===reference.metric &&
          (baseline.unit || '')===(reference.unit || '') && Number.isFinite(reference.value) && Number.isFinite(baseline.value)) {
        item.append(workbookFigures.evaluation({title:'论文内部对照',metric:reference.metric,unit:reference.unit,
          comparison:'same_protocol',higher_is_better:reference.higher_is_better,
          values:[{name:baseline.method || '论文所用基线',value:baseline.value,role:'baseline'},
            {name:reference.title || reference.method || '论文方法',value:reference.value,role:'project'}]}, {published:true}));
      }
      for (const [label,text] of [['数据',reference.dataset],['划分',reference.split],['评测方式',reference.protocol]]) {
        if (!text) continue;
        const line=node('p',undefined,'public-reference-context');
        line.append(node('span',label),document.createTextNode(text)); item.append(line);
      }
      if (reference.note) item.append(node('p',reference.note,'public-reference-note'));
      const source=node('footer');
      try {
        const url=new URL(reference.url);
        if (['https:','http:'].includes(url.protocol) && !url.username && !url.password) {
          const link=node('a','查看论文原文 ↗'); link.href=url.href; link.target='_blank'; link.rel='noopener noreferrer'; source.append(link);
        }
      } catch (_) { /* Keep a malformed citation as text, never as an executable link. */ }
      const dates=[reference.published && '发表 '+reference.published,reference.verified_at && '来源核对 '+reference.verified_at].filter(Boolean);
      if (dates.length) source.append(node('span',dates.join(' · ')));
      item.append(source); list.append(item);
    }
    section.append(list);
    return section;
  }

  function detailPanels(project) {
    const plain=project.reading || {}, results=project.results || [];
    const experiments=project.experiments || [], metrics=project.metrics || [];
    const panels=Object.fromEntries(['overview','experiments','results','resources','sources'].map(key=>[key,node('div',undefined,'workbook-body project-detail-panel')]));
    panels.overview.append(projectIntroduction(project));
    panels.experiments.append(experimentList(experiments));
    const figures=project.figures || [];
    const archive=node('details',undefined,'project-result-archive');
    archive.append(node('summary','实验原图、原始指标与逐条结果'));
    const gallery=node('section',undefined,'card-gallery');
    const experimentsById=new Map(experiments.map(e=>[e.id,e.name || e.id]));
    panels.results.append(projectEvaluation(project));
    if (figures.length) {
      const plots=node('div',undefined,'card-figure-grid');
      for (const figure of figures) plots.append(workbookFigures.render(figure,experimentsById.get(figure.experiment_id)));
      gallery.append(node('h4','实验原图与记录图表'),plots);
    }
    if (metrics.length) {
      const values=node('section',undefined,'card-metrics');
      values.append(node('h4','关键指标'));
      const scroll=node('div',undefined,'card-table-scroll');
      const table=node('table'), header=table.createTHead().insertRow();
      table.setAttribute('aria-label','关键指标及对应评测条件');
      ['指标','实测值','评测条件与实验'].forEach(label=>{
        const th=node('th',label); th.scope='col'; header.append(th);
      });
      const rows=table.createTBody();
      for (const m of metrics) {
        const row=rows.insertRow();
        const metric=node('th',m.name);
        metric.scope='row';
        row.append(metric);
        row.insertCell().textContent=m.value == null || m.value === '' ? '缺测' : [m.value,m.unit].filter(v=>v!=null && v!=='').join(' ');
        const context=row.insertCell();
        if (m.scope) context.append(node('span',m.scope));
        if (m.experiment_id) {
          const name=experimentsById.get(m.experiment_id);
          const source=node('small',name && name!==m.experiment_id ? name+' · '+m.experiment_id : m.experiment_id);
          context.append(source);
        }
        if (!context.childElementCount) context.textContent='未登记';
      }
      scroll.append(table); values.append(scroll); gallery.append(values);
      if (!project.evaluation) panels.results.append(values.cloneNode(true));
    }
    if (gallery.childElementCount) archive.append(gallery);
    if (results.length) archive.append(statements('已登记的结果',results,'card-block card-other-results'));
    if (gallery.childElementCount || results.length) {
      const sourceLink=node('a','核对实验原图与逐条结果 →','evaluation-source-link');
      sourceLink.href='#project?'+new URLSearchParams({id:project.id,tab:'sources'});
      panels.results.append(sourceLink);
      panels.sources.append(archive);
    }
    panels.results.append(publicReferences(project.evaluation));
    panels.resources.append(storageSection(project.storage,project.resources));
    panels.sources.append(resultEvidence(project));
    const explanation=[...Object.values(plain),...Object.values(project.article || {}),project.abstract,project.evaluation?.key_data,
      ...(project.evaluation?.groups || [])].filter(Boolean);
    if (explanation.length) {
      const original=node('details',undefined,'card-source-coverage');
      original.append(node('summary','查看这段说明的原始依据'));
      const quotes=new Set(explanation.flatMap(v=>(v?.evidence || []).map(e=>e.quote)).filter(Boolean));
      for (const quote of quotes) original.append(node('blockquote',quote));
      panels.sources.append(original);
    }
    if (project.coverage) {
      const coverage=node('section',undefined,'card-source-coverage');
      coverage.append(node('h4','资料来源与观测范围'),node('p',project.coverage));
      panels.sources.append(coverage);
    }
    return panels;
  }
  function recentContent() {
    const area = board.querySelector('.hub-recent-body');
    if (!area) return;
    area.replaceChildren();
    const stats=recent?.capture_summary;
    if (stats?.last_observed_at) area.append(node('p',Number(stats.observations).toLocaleString('zh-CN')+' 个输出目录，分布在 '+stats.books+' 本记录本中。','muted'));
    if (!recent || recent.error || !recent.items?.length) {
      area.append(node('p',recent?.error || (recent ? '尚无已采集的实验。' : '正在读取最近实验…'),'muted')); return;
    }
    const list = node('ul');
    for (const row of recent.items) {
      const params = new URLSearchParams({project:row.project_id,member:row.member_id});
      if (row.id) params.set('observation',row.id);
      const li = node('li'), link = node('a',row.title || row.project_name || row.project_id);
      link.href = '#notebooks?' + params;
      const summary = [row.project_name || row.project_id,row.member_name || row.member_id,
        dayLabel(row.updated_at || row.observed_at)].filter(Boolean).join(' · ');
      li.append(link,node('small',summary)); list.append(li);
    }
    area.append(list);
  }
  async function readRecent() {
    const serial = ++recentRequest;
    try {
      const data = await api('/api/notebooks/observed?limit=6');
      if (serial === recentRequest) recent = data;
    } catch (error) { if (serial === recentRequest) recent = {error:'实验采集记录暂不可用。'}; }
    if (serial === recentRequest) recentContent();
  }
  function draw(focusLabel) {
    const all = workbook?.projects || [];
    const grouped = new Map();
    for (const project of all) {
      const label=project.level || '层级待登记';
      if (!grouped.has(label)) grouped.set(label, {id:label,label,projects:[]});
      grouped.get(label).projects.push(project);
    }
    const levels=[...grouped.values()];
    const stages = [...new Set(all.map(p=>p.stage).filter(Boolean))];
    const stageNumber = label => Number(/^\s*(\d+)/.exec(label)?.[1] ?? Infinity);
    stages.sort((a,b)=>stageNumber(a)-stageNumber(b));
    const sections=[...new Set(all.map(p=>p.section).filter(Boolean))];
    if (!grouped.has(levelId)) levelId='';
    if (!sections.includes(selectedSection)) selectedSection='';
    if (!stages.includes(selectedStage)) selectedStage='';
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matches = project => {
      const searchable = [project.id,project.name,project.section,project.stage,project.overview,project.version,
        project.progress,project.abstract?.text,...(project.methods || []),...(project.results || []),...(project.owners || []),...(project.members || [])].join(' ').toLowerCase();
      return (!selectedSection || project.section === selectedSection) && (!selectedStage || project.stage === selectedStage)
        && words.every(word=>searchable.includes(word));
    };
    const overview = node('div',undefined,'manual-levels');
    overview.setAttribute('role','group'); overview.setAttribute('aria-label','按落地层级筛选');
    function levelButton(label,id,count) {
      const btn = node('button',undefined,'manual-level'); btn.type='button';
      if (id) btn.dataset.directionTone=String(levels.findIndex(level=>level.id===id)%5);
      btn.setAttribute('aria-pressed',String(levelId===id)); btn.setAttribute('aria-label',label);
      btn.append(node('span',label),node('strong', count));
      btn.onclick=()=>{levelId=id; draw(label);}; return btn;
    }
    overview.append(levelButton('全部项目','',all.filter(matches).length));
    for (const level of levels) overview.append(levelButton(level.label,level.id,level.projects.filter(matches).length));
    const filters = node('div',undefined,'manual-filters');
    filters.append(selectField('所属板块',sections,selectedSection, v=>{selectedSection=v;}),
      selectField('当前流程阶段',stages,selectedStage, v=>{selectedStage=v;}));
    const filtered = levels.filter(l=>!levelId || l.id===levelId)
      .map(level=>({...level,projects:level.projects.filter(matches)})).filter(l=>l.projects.length);
    const shown = filtered.flatMap(l=>l.projects);
    const frameworkProjects=new Map((current?.levels || []).flatMap(level=>level.projects.map(p=>[p.id,p])));
    const reportProjects=all.length ? shown : [...frameworkProjects.values()];
    const reportTotal=all.length || frameworkProjects.size;
    visibleProjects=reportProjects.map(project=>frameworkProjects.get(project.id) || project);
    const brief=node('section',undefined,'reading-brief');
    const chart = node('section',undefined,'stage-chart');
    const counts = new Map();
    for (const project of reportProjects) {
      const key = project.stage || '阶段未填'; counts.set(key,(counts.get(key)||0)+1);
    }
    const chartTitle=node('header',undefined,'stage-heading');
    chartTitle.append(node('h2','项目阶段分布'),node('span',all.length ? '项目盘点' : '飞书项目表','stage-origin'));
    const scope=node('p',undefined,'stage-scope');
    scope.append(node('strong',reportProjects.length),node('span',(reportProjects.length === reportTotal ? '个在册项目' : '个筛选项目，共 '+reportTotal+' 个在册')));
    chart.append(chartTitle,scope);
    if (counts.size) {
      const list = node('ul',undefined,'stage-bars');
      const scale = window.d3?.scaleLinear().domain([0, Math.max(...counts.values())]).range([0, 100]);
      for (const stage of [...counts.keys()].sort((a,b)=>stageNumber(a)-stageNumber(b))) {
        const count=counts.get(stage);
        const row=node('li'), track=node('span',undefined,'stage-track');
        track.setAttribute('aria-hidden','true');
        if (scale) {
          window.d3.select(track).append('svg').attr('viewBox','0 0 100 7')
            .attr('preserveAspectRatio','none').append('rect')
            .attr('width',scale(count)).attr('height',7);
        }
        row.append(node('span',stage),track,node('b',count+' 项')); list.append(row);
      }
      chart.append(list);
    } else chart.append(node('p','当前筛选下没有项目。','reading-empty'));
    const results = node('div',undefined,'manual-results');
    const title = node('div',undefined,'hub-results-title');
    title.append(node('h2','项目目录'),node('span',shown.length,'hub-count'));
    if (query) {
      const clear = node('a','清除搜索「'+query+'」','hub-clear');
      clear.href = '#team'; title.append(clear);
    }
    const list = node('div');
    list.id = 'directory-projects';
    const toggle = node('button', undefined, 'secondary project-list-toggle');
    const canCollapse = shown.length > previewLimit && !levelId && !selectedSection && !selectedStage && !words.length;
    function renderDirectory() {
      list.replaceChildren();
      const preview = canCollapse && !directoryExpanded;
      list.className = preview ? 'manual-group project-preview-grid' : '';
      const selected = new Set();
      if (preview) {
        // Reserve one place per direction before filling remaining places in directory order.
        for (const level of filtered.slice(0,previewLimit)) selected.add(level.projects[0]);
        for (const project of shown) {
          if (selected.size === previewLimit) break;
          selected.add(project);
        }
      }
      for (const level of filtered) {
        const tone = String(levels.findIndex(item=>item.id===level.id)%5);
        const group = preview ? list : node('section',undefined,'manual-group');
        if (!preview) {
          group.dataset.directionTone = tone;
          group.append(node('h3',level.label + ' · ' + level.projects.length + ' 项'));
          list.append(group);
        }
        for (const project of level.projects) {
          if (preview && !selected.has(project)) continue;
          const card = projectRow(project);
          if (preview) {
            card.dataset.directionTone = tone;
            card.querySelector('.project-card-cover').prepend(node('span',level.label,'preview-direction'));
          }
          group.append(card);
        }
      }
      if (canCollapse) {
        toggle.textContent = preview ? '展开全部 ' + shown.length + ' 个项目' : '收起项目';
        toggle.setAttribute('aria-expanded',String(!preview));
      }
    }
    if (canCollapse) {
      toggle.type = 'button';
      toggle.setAttribute('aria-controls',list.id);
      toggle.onclick = () => { directoryExpanded = !directoryExpanded; renderDirectory(); };
      title.append(toggle);
    }
    results.append(title,list);
    renderDirectory();
    status.textContent = cardError || (shown.length === all.length ? '' : '已筛选 ' + shown.length + ' / ' + all.length + ' 项。');
    if (!shown.length) {
      const empty=all.length ? '当前筛选下没有项目。' : workbook?.mode==='legacy'
        ? '尚无已归并到正式项目的盘点记录。' : workbook ? '本次盘点没有项目。' : '尚无可展示的项目卡片。';
      results.append(node('p',empty,'muted'));
      if (workbook?.mode==='legacy' && !all.length) {
        results.append(node('p','请联系盘点维护人确认记录归属并重新生成盘点表，完成后刷新总览。','muted'));
      }
    }
    const controls = node('details',undefined,'hub-filter-details');
    controls.open = filtersOpen;
    const levelField = node('div',undefined,'project-level-field');
    levelField.append(node('h3','落地层级'),overview);
    const fields = node('div',undefined,'project-filter-fields');
    fields.append(levelField,filters);
    controls.append(node('summary','筛选项目'),fields);
    controls.ontoggle = () => { if (controls.isConnected) filtersOpen = controls.open; };
    const latest = node('details',undefined,'hub-recent');
    latest.open = recentOpen;
    latest.ontoggle = () => { if (latest.isConnected) recentOpen = latest.open; };
    latest.append(node('summary','最近实验'),node('div',undefined,'hub-recent-body'));
    const notice=node('span',undefined,'reading-notice');
    notice.setAttribute('role','status');
    highlights.replaceChildren(brief,chart,notice);
    board.replaceChildren(controls,latest,results);
    renderBrief();
    recentContent();
    if (focusLabel) {
      const field=[...board.querySelectorAll('label')].find(label=>label.firstChild.textContent===focusLabel)?.querySelector('select');
      (field || [...overview.children].find(b=>b.getAttribute('aria-label')===focusLabel))?.focus({preventScroll:true});
    }
  }
  async function open(refresh = false, searchQuery = query) {
    const changed = searchQuery !== query;
    query = searchQuery;
    const find = document.querySelector('progress-sidebar input[type="search"]');
    if (find && find.value !== query) find.value = query;
    if (changed && workbook) draw();
    if (refresh || !recentRequest) readRecent();
    if (!refresh && (workbook || pending)) {
      return;
    }
    const serial=++request;
    pending=true;
    status.textContent='正在读取项目卡片…';
    // Report highlights can use the human framework independently of the card snapshot.
    api('/api/team/framework').then(data=>{
      if (serial !== request) return;
      current=data.state==='ready' ? data : undefined;
      const sourceLink = document.getElementById('framework-source');
      const liveUrl = safeFeishuUrl(data.source_url);
      if (sourceLink && liveUrl) sourceLink.href = liveUrl;
      if (!workbook?.projects.length) {
        if (!pending) draw();
      } else {
        const byId=new Map((current?.levels || []).flatMap(level=>level.projects.map(p=>[p.id,p])));
        visibleProjects=visibleProjects.map(p=>byId.get(p.id) || p);
        renderBrief();
      }
      renderMappingPanel();
    }).catch(()=>{ if (serial===request) { current=undefined; renderBrief(); } });
    readMappings(serial);
    try {
      const data=await api('/api/team/project-cards');
      if (serial !== request) return;
      if (!Array.isArray(data.projects)) throw new Error('项目卡片格式异常。');
      workbook=data; cardError='';
      document.getElementById('hierarchy-date').textContent =
        data.as_of ? '盘点更新于 '+dayLabel(data.as_of) : '';
      draw();
      renderMappingPanel();
    } catch (error) {
      if (serial !== request) return;
      if ([401,403,404].includes(error.status)) workbook=undefined;
      cardError=(workbook ? '仍显示上次读取的项目卡片。' : '')+
        (error.status===404 ? '尚未导入项目盘点工作簿。请联系盘点维护人生成或导入工作簿后刷新总览。' : error.message);
      draw();
      renderMappingPanel();
    } finally { if (serial===request) pending=false; }
  }
  document.getElementById('hierarchy-refresh').onclick=()=>open(true);
  return {open, updateDigest, detailPanels};
})();
