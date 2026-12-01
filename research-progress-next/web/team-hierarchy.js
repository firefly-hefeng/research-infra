'use strict';

const teamHierarchy = (() => {
  const board = document.getElementById('hierarchy-board');
  const highlights = document.getElementById('team-highlights');
  const status = document.getElementById('hierarchy-status');
  let current, digest, request = 0, pending = false, levelId = '', selectedSection = '', selectedStage = '';
  let query = '', recent, recentRequest = 0;
  let filtersOpen = window.matchMedia('(min-width: 851px)').matches, recentOpen = filtersOpen;
  let briefs, briefsRequest = 0, inventory, inventoryRequest = 0, books, booksRequest = 0;
  let visibleProjects = [], selectedStory = '';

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
    const project = story?.project || visibleProjects.find(p=>p.next);
    if (project) {
      const kind = story ? (story.lead.complete ? '成员报告原文' : '成员报告摘录') : '飞书登记的下一步';
      const projectHeading = node('h3');
      const showCard = node('button',project.name,'reading-project-link');
      showCard.type='button';
      showCard.title='查看项目背景、限制与下一步';
      showCard.setAttribute('aria-label','查看项目详情 · '+project.name);
      showCard.dataset.readingControl='project';
      showCard.onclick=()=>{
        const card=[...board.querySelectorAll('.manual-project')].find(el=>el.dataset.project===project.id);
        if (card) { card.open=true; card.querySelector('summary').focus(); }
      };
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
  function fillDigest(container) {
    const opened = new Set([...container.querySelectorAll('details[open][data-digest-key]')].map(el=>el.dataset.digestKey));
    const focused = container.contains(document.activeElement) ? document.activeElement : null;
    const key = focused?.closest('[data-digest-key]')?.dataset.digestKey;
    container.replaceChildren();
    if (!current?.revision || digest?.framework_revision !== current.revision) return;
    const notes = progressDigest.projectNotes(digest, container.dataset.project);
    if (notes) {
      container.append(notes);
      for (const part of container.querySelectorAll('[data-digest-key]')) {
        if (opened.has(part.dataset.digestKey)) part.open = true;
        if (key && part.dataset.digestKey===key) {
          const link=[...part.querySelectorAll('a')].find(a=>a.href===focused.href);
          (link || part.firstElementChild)?.focus({preventScroll:true});
        }
      }
    }
  }
  function updateDigest(document) {
    digest = document;
    board.querySelectorAll('.manual-digest').forEach(fillDigest);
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

  function appendFacts(list, fields) {
    for (const [label, raw] of fields) {
      const value = Array.isArray(raw) ? raw.join('、') : raw;
      if (value) list.append(node('dt', label), node('dd', value));
    }
  }

  function sourceButton(row, sheetIndex) {
    const button = node('button', '原表第 ' + row + ' 行', 'inventory-row-link');
    button.type = 'button';
    button.onclick = () => window.teamInventory.showRow(sheetIndex, row);
    return button;
  }

  function fillSourceLinks(card) {
    const box = card.querySelector('.project-source-books');
    const links = projectNotebooks.sourceLinks(card.dataset.project, inventory, books);
    box.replaceChildren();
    if (links) box.append(links);
  }

  async function readBooks(refresh) {
    const serial = ++booksRequest;
    try {
      const data = await projectNotebooks.index(refresh);
      if (serial !== booksRequest) return;
      books = data;
    } catch {
      if (serial !== booksRequest) return;
      books = undefined;
    }
    board.querySelectorAll('.manual-project').forEach(fillSourceLinks);
  }

  function fillInventory(card) {
    fillSourceLinks(card);
    const pid = card.dataset.project;
    const records = inventory?.projects?.[pid] || [];
    const materials = inventory?.materials?.[pid] || [];
    const section = card.querySelector('.project-inventory');
    section.replaceChildren();
    if (!records.length && !materials.length) return;
    section.append(node('h4', '成果盘点'));
    if (materials.length) {
      const files = new Map();
      for (const material of materials) {
        const key = JSON.stringify([material.name, material.purpose]);
        if (!files.has(key)) files.set(key, []);
        files.get(key).push(material);
      }
      for (const copies of files.values()) {
        const material = copies[0];
        const group = node('div', undefined, 'inventory-record');
        group.append(node('strong', material.name));
        if (material.purpose) group.append(node('p', material.purpose));
        const sources = node('div', undefined, 'inventory-origins');
        for (const copy of copies) {
          const source = node('span');
          if (copy.host) source.append(node('span', copy.host + ' · '));
          source.append(sourceButton(copy.row, copy.sheet));
          sources.append(source);
        }
        group.append(sources);
        section.append(group);
      }
    }
    for (const record of records) {
      const group = node('details', undefined, 'inventory-record');
      group.append(node('summary', [record.id, record.name].filter(Boolean).join(' · ')));
      const facts = node('dl', undefined, 'inventory-facts');
      appendFacts(facts, [['盘点负责人',record.owner],['研究问题',record.question],['进展',record.progress],['已记录成果',record.result],
        ['限制',record.limitation],['下一步',record.next_step],['来源目录',[record.host,record.directory].filter(Boolean).join(' · ')],
        ['关联依据',record.match]]);
      group.append(facts, sourceButton(record.row, inventory.sheets.find(item => item.name === '项目总表')?.index ?? 0));
      section.append(group);
    }
  }

  function updateInventory(data) {
    if (data === inventory) return;
    inventory = data;
    board.querySelectorAll('.manual-project').forEach(fillInventory);
  }

  window.addEventListener('team-inventory-loaded', event => updateInventory(event.detail));

  async function readInventory(refresh) {
    const serial = ++inventoryRequest;
    try {
      const data = await window.teamInventory.load(refresh);
      if (serial === inventoryRequest) updateInventory(data);
    } catch {
      if (serial === inventoryRequest) updateInventory(undefined);
    }
  }

  function fillExperiment(card, project) {
    const brief = briefs?.projects?.[project.id];
    const preview = card.querySelector('.project-experiment');
    const edition = card.querySelector('.project-edition');
    preview.replaceChildren();
    edition.replaceChildren();
    const intro = brief?.description || project.purpose;
    if (intro) preview.append(previewLine('实验介绍', intro, 'project-purpose'));
    if (brief?.method || brief?.models?.length) {
      const method = previewLine('关键算法与方法', brief.method || '', 'project-method');
      if (brief.models.length) method.append(node('span', brief.models.join('、'), 'project-models'));
      preview.append(method);
    } else {
      preview.append(previewLine('关键算法与方法', '暂无方法记录', 'project-unreported'));
    }
    const conclusion = brief?.conclusion || project.result;
    if (conclusion) preview.append(previewLine(brief?.conclusion ? '实验结果' : '登记进展', conclusion, 'project-result'));
    if (brief) {
      if (brief.scope) edition.append(node('p', brief.scope));
      const source = node('a', '查看成果及实验依据', 'text-link');
      source.href = '#research?' + new URLSearchParams({project: project.id});
      const experiments = node('a', '打开项目实验记录本', 'text-link');
      experiments.href = '#notebooks?' + new URLSearchParams({project: project.id, view: 'project'});
      const provenance = briefs.review_status === 'automatic' ? '自动整理' : '人工审阅';
      edition.append(source, experiments, node('small', [provenance, briefs.as_of].filter(Boolean).join(' · ')));
    }
  }

  async function readBriefs() {
    const serial = ++briefsRequest;
    try {
      const data = await api('/api/research-results/project-briefs');
      if (serial !== briefsRequest) return;
      briefs = data;
    } catch {
      if (serial !== briefsRequest) return;
      briefs = undefined;
    }
    if (!current) return;
    if (query) { draw(); return; }
    for (const project of visibleProjects) {
      const card = board.querySelector('.manual-project[data-project="' + CSS.escape(project.id) + '"]');
      if (card) fillExperiment(card, project);
    }
  }

  function projectRow(project) {
    const item = node('details', undefined, 'manual-project');
    item.dataset.project = project.id;
    const summary = node('summary');
    const identity = node('span', undefined, 'project-identity');
    identity.append(node('small', project.id), node('b', project.name));
    const tags = node('span', undefined, 'project-tags');
    if (project.section) tags.append(node('span', project.section, 'project-section-name'));
    const stage = node('span', project.stage || '阶段未填', 'project-stage');
    stage.dataset.stage = /^\s*(\d+)/.exec(project.stage || '')?.[1] || '';
    tags.append(stage);
    const footer = node('span', undefined, 'project-card-footer');
    footer.append(tags);
    if (project.members?.length) footer.append(node('span', '主力成员 · ' + project.members.join('、'), 'project-contributors'));
    summary.append(identity, node('span', undefined, 'project-experiment'), footer);
    const info = node('dl', undefined, 'project-facts');
    appendFacts(info, [['当前限制', project.limit], ['进入下一步的条件', project.next], ['产研流程去向', project.route],
      ['对应产品 / 场景', project.products], ['当前上线版本', project.version]]);
    const figures = node('div', undefined, 'project-figures');
    const notes = node('div', undefined, 'manual-digest');
    notes.dataset.project = project.id;
    fillDigest(notes);
    const book = node('a', '查看成员运行与服务器日志', 'text-link');
    book.href = '#notebooks?' + new URLSearchParams({project: project.id});
    item.append(summary, node('div', undefined, 'project-edition'));
    if (info.childElementCount) item.append(info);
    item.append(figures, node('section', undefined, 'project-inventory'), notes, node('div', undefined, 'project-source-books'), book);
    item.addEventListener('toggle', () => {
      if (item.open && !figures.hasChildNodes()) {
        const content = window.TeamProjectFigures?.render(project.id);
        if (content) figures.append(content);
      }
    });
    fillInventory(item);
    fillExperiment(item, project);
    return item;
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
    const openProjects = new Set([...board.querySelectorAll('.manual-project[open]')].map(el=>el.dataset.project));
    const levels = current.levels;
    const all = levels.flatMap(level => level.projects);
    if (!all.length) {
      status.textContent = '当前飞书视图没有项目记录。'; board.replaceChildren(); highlights.replaceChildren(); return;
    }
    const stages = [...new Set(all.map(p=>p.stage).filter(Boolean))];
    const stageNumber = label => Number(/^\s*(\d+)/.exec(label)?.[1] ?? Infinity);
    stages.sort((a,b)=>stageNumber(a)-stageNumber(b));
    const sections = current.sections.map(section=>section.label);
    if (!levels.some(level=>level.id===levelId)) levelId='';
    if (!sections.includes(selectedSection)) selectedSection='';
    if (!stages.includes(selectedStage)) selectedStage='';
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matches = project => {
      const brief = briefs?.projects?.[project.id];
      const searchable = [project.id,project.name,project.section,project.stage,project.purpose,project.result,
        brief?.description,brief?.method,brief?.conclusion,...(brief?.models || []),...(project.members || [])].join(' ').toLowerCase();
      return (!selectedSection || project.section === selectedSection) && (!selectedStage || project.stage === selectedStage)
        && words.every(word=>searchable.includes(word));
    };
    const overview = node('div',undefined,'manual-levels');
    overview.setAttribute('role','group'); overview.setAttribute('aria-label','按落地层级筛选');
    function levelButton(label,id,count) {
      const btn = node('button',undefined,'manual-level'); btn.type='button';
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
    visibleProjects=shown;
    const brief=node('section',undefined,'reading-brief');
    const chart = node('section',undefined,'stage-chart');
    const counts = new Map();
    for (const project of shown) {
      const key = project.stage || '阶段未填'; counts.set(key,(counts.get(key)||0)+1);
    }
    const chartTitle=node('header',undefined,'stage-heading');
    chartTitle.append(node('h2','项目阶段分布'),node('span','飞书项目表','stage-origin'));
    const scope=node('p',undefined,'stage-scope');
    scope.append(node('strong',shown.length),node('span',(shown.length === all.length ? '个在册项目' : '个筛选项目，共 '+all.length+' 个在册')));
    chart.append(chartTitle,scope);
    if (counts.size) {
      const list = node('ul',undefined,'stage-bars');
      const scale = window.d3?.scaleLinear().domain([0, Math.max(...counts.values())]).range([0, 100]);
      for (const stage of [...stages, '阶段未填'].filter(name=>counts.has(name))) {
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
    results.append(title);
    for (const level of filtered) {
      const group = node('section',undefined,'manual-group');
      group.append(node('h3',level.label + ' · ' + level.projects.length + ' 项'));
      for (const project of level.projects) {
        const card=projectRow(project);
        card.open=openProjects.has(project.id);
        group.append(card);
      }
      results.append(group);
    }
    status.textContent = shown.length === all.length ? '' : '已筛选 ' + shown.length + ' / ' + all.length + ' 项。';
    if (!shown.length) results.append(node('p','当前筛选下没有项目。','muted'));
    const side = node('aside',undefined,'hub-library-sidebar');
    const controls = node('details',undefined,'hub-filter-details');
    controls.open = filtersOpen;
    controls.append(node('summary','筛选项目'),node('h3','落地层级'),overview,filters);
    controls.ontoggle = () => { if (controls.isConnected) filtersOpen = controls.open; };
    side.append(controls);
    const latest = node('details',undefined,'hub-recent');
    latest.open = recentOpen;
    latest.ontoggle = () => { if (latest.isConnected) recentOpen = latest.open; };
    latest.append(node('summary','最近实验'),node('div',undefined,'hub-recent-body'));
    const notice=node('span',undefined,'reading-notice');
    notice.setAttribute('role','status');
    highlights.replaceChildren(brief,chart,notice);
    board.replaceChildren(side,results,latest);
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
    if (changed && current) draw();
    if (refresh || !recentRequest) readRecent();
    if (refresh || !briefsRequest) readBriefs();
    if (refresh || !inventoryRequest) readInventory(refresh);
    if (refresh || !booksRequest) readBooks(refresh);
    if (!refresh && (current || pending)) return;
    const serial = ++request; pending=true; status.textContent='正在读取人工分类与项目进展…';
    try {
      const data = await api('/api/team/framework');
      if (serial !== request) return;
      if (data.state !== 'ready') throw new Error('人工分类快照暂不可用。');
      current=data;
      const date = dayLabel(data.observed_at);
      document.getElementById('hierarchy-date').textContent = [data.view_name ? '飞书「'+data.view_name+'」' : '飞书项目表',
        date ? '分类快照 ' + date : ''].filter(Boolean).join(' · ');
      draw();
    } catch (error) {
      if (serial === request) status.textContent = (current ? '仍显示上次读取的快照。' : '') + error.message;
    } finally { if (serial === request) pending=false; }
  }
  document.getElementById('hierarchy-refresh').onclick=()=>open(true);
  return {open, updateDigest};
})();
