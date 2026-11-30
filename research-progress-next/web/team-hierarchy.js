'use strict';

const teamHierarchy = (() => {
  const board = document.getElementById('hierarchy-board');
  const status = document.getElementById('hierarchy-status');
  let current, digest, request = 0, pending = false, levelId = '', selectedSection = '', selectedStage = '';
  let query = '', recent, recentRequest = 0;
  let filtersOpen = window.matchMedia('(min-width: 851px)').matches, recentOpen = filtersOpen;
  let inventory, books, booksRequest = 0;
  let inventoryRequest = 0;

  function dayLabel(value) {
    if (!value) return '';
    if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
    const day = new Date(value);
    return Number.isFinite(day.getTime()) ? day.toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'}) : '';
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
  const symbols = {
    project: 'M3 7.5h6l2 2h10v8.75a1.75 1.75 0 0 1-1.75 1.75H4.75A1.75 1.75 0 0 1 3 18.25z M4 7V5.75A1.75 1.75 0 0 1 5.75 4h4.4l2.1 2H19a1.75 1.75 0 0 1 1.75 1.75v1.5',
    filter: 'M3 7h6m4 0h8M3 17h11m4 0h3 M9 4v6m8 4v6',
    flask: 'M9 3h6 M10 3v6.5L4.5 18a1.9 1.9 0 0 0 1.6 3h11.8a1.9 1.9 0 0 0 1.6-3L14 9.5V3 M7.8 13.5h8.4',
    members: 'M16 20v-1a5 5 0 0 0-5-5H8a5 5 0 0 0-5 5v1 M13.5 7.5a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M17 4a4 4 0 0 1 0 7.5 M17.5 14.5a4.5 4.5 0 0 1 3.5 4.4v1.1'
  };
  function symbol(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('class', 'catalog-symbol');
    svg.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', symbols[name]);
    svg.append(path);
    return svg;
  }
  function filterHeading(label, icon) {
    const heading = node('summary');
    heading.append(symbol(icon), document.createTextNode(label));
    return heading;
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
    const preview = card.querySelector('.project-inventory-preview');
    const section = card.querySelector('.project-inventory');
    section.replaceChildren();
    preview.replaceChildren();
    if (!records.length && !materials.length) return;
    const label = materials.length ? '成果文件' : '盘点记录';
    const first = materials[0] || records[0];
    preview.append(previewLine(label, first.name, 'project-material'));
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

  function projectRow(project) {
    const item = node('details', undefined, 'manual-project');
    item.dataset.project = project.id;
    const summary = node('summary');
    const identity = node('span', undefined, 'project-identity');
    const projectIcon = node('span', undefined, 'project-icon');
    projectIcon.append(symbol('project'));
    identity.append(projectIcon, node('small',project.id), node('b',project.name));
    summary.append(identity);
    if (project.purpose) summary.append(previewLine('研究用途', project.purpose, 'project-purpose'));
    if (project.result && project.result !== project.purpose) summary.append(previewLine('实测与进展', project.result, 'project-result'));
    const inventoryPreview = node('span', undefined, 'project-inventory-preview');
    summary.append(inventoryPreview);
    const tags = node('span', undefined, 'project-tags');
    if (project.section) tags.append(node('span', project.section, 'project-section-name'));
    const stage = node('span', project.stage || '阶段未填', 'project-stage');
    stage.dataset.stage = /^\s*(\d+)/.exec(project.stage || '')?.[1] || '';
    tags.append(stage);
    const footer = node('span', undefined, 'project-card-footer');
    footer.append(tags);
    if (project.members?.length) {
      const contributors = node('span', undefined, 'project-contributors');
      contributors.append(symbol('members'), node('span','主力成员','project-field-name'), document.createTextNode(project.members.join('、')));
      footer.append(contributors);
    }
    summary.append(footer);
    const info = node('dl', undefined, 'project-facts');
    appendFacts(info, [['当前限制',project.limit],['进入下一步的条件',project.next],['产研流程去向',project.route],
      ['对应产品 / 场景',project.products],['当前上线版本',project.version]]);
    const inventorySection = node('section', undefined, 'project-inventory');
    const figures = node('div', undefined, 'project-figures');
    item.addEventListener('toggle', () => {
      if (item.open && !figures.hasChildNodes()) {
        const content = window.TeamProjectFigures?.render(project.id);
        if (content) figures.append(content);
      }
    });
    const notes = node('div', undefined, 'manual-digest');
    notes.dataset.project=project.id;
    fillDigest(notes);
    const link = node('a', '打开项目实验记录本', 'text-link');
    link.href = '#notebooks?' + new URLSearchParams({project:project.id});
    item.append(summary);
    if (info.childElementCount) item.append(info);
    item.append(figures, inventorySection, notes, node('div', undefined, 'project-source-books'), link);
    fillInventory(item);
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
      status.textContent = '当前飞书视图没有项目记录。'; board.replaceChildren(); return;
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
      const searchable = [project.id,project.name,project.section,project.stage,project.purpose,...(project.members || [])].join(' ').toLowerCase();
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
      const heading = node('h3', undefined, 'project-group-heading');
      const [tier, ...description] = level.label.split(/[｜|]/);
      if (description.length) heading.append(node('small', tier.trim()));
      heading.append(node('span', (description.join('｜') || tier).trim()), node('span',level.projects.length + ' 项','project-group-count'));
      group.append(heading);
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
    controls.append(filterHeading('筛选项目', 'filter'),node('h3','落地层级'),overview,filters);
    controls.ontoggle = () => { if (controls.isConnected) filtersOpen = controls.open; };
    side.append(controls);
    const latest = node('details',undefined,'hub-recent');
    latest.open = recentOpen;
    latest.ontoggle = () => { if (latest.isConnected) recentOpen = latest.open; };
    latest.append(filterHeading('最近实验', 'flask'),node('div',undefined,'hub-recent-body'));
    board.replaceChildren(side,results,latest);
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
    if (refresh || !inventoryRequest) readInventory(refresh);
    if (refresh || !booksRequest) readBooks(refresh);
    if (!refresh && (current || pending)) return;
    const serial = ++request; pending=true; status.textContent='正在读取人工分类与项目进展…';
    try {
      const data = await api('/api/team/framework');
      if (serial !== request) return;
      if (data.state !== 'ready') throw new Error('人工分类快照暂不可用。');
      current=data;
      const source = document.getElementById('framework-source');
      if (data.source_url) source.href = data.source_url;
      source.hidden = !data.source_url;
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
