'use strict';

const teamHierarchy = (() => {
  const board = document.getElementById('hierarchy-board');
  const status = document.getElementById('hierarchy-status');
  let current, digest, request = 0, pending = false, levelId = '', selectedSection = '', selectedStage = '';
  let query = '', recent, recentRequest = 0;
  let filtersOpen = window.matchMedia('(min-width: 851px)').matches, recentOpen = filtersOpen;
  function fillDigest(container) {
    container.replaceChildren();
    if (!current?.revision || digest?.framework_revision !== current.revision) return;
    const notes = progressDigest.projectNotes(digest, container.dataset.project);
    if (notes) container.append(notes);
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
  function projectRow(project) {
    const item = node('details',undefined,'manual-project');
    const summary = node('summary'), identity = node('span',undefined,'project-identity');
    identity.append(node('small',project.id),node('b',project.name));
    const tags = node('span',undefined,'project-tags');
    if (project.section) tags.append(node('span',project.section,'project-section-name'));
    tags.append(node('span',project.stage || '阶段未填','project-stage'));
    summary.append(identity,tags);
    item.append(summary);
    const info = node('dl',undefined,'project-facts');
    const entries = [['一句话用途',project.purpose],['产研流程去向',project.route],['已有实测与成熟度',project.result],
      ['对应产品 / 场景',project.products],['硬限制与风险',project.limit],['进入下一步门槛',project.next],
      ['主力人员',project.members],['当前产品上线版本名称',project.version]];
    for (const [label, raw] of entries) {
      const value = Array.isArray(raw) ? raw.join('、') : raw;
      if (value) info.append(node('dt',label),node('dd',value));
    }
    const link = node('a','打开项目实验记录本','text-link'); link.href = '#notebooks?' + new URLSearchParams({project:project.id});
    const notes = node('div',undefined,'manual-digest');
    notes.dataset.project=project.id; fillDigest(notes);
    item.append(info,notes,link); return item;
  }
  function recentContent() {
    const area = board.querySelector('.hub-recent-body');
    if (!area) return;
    area.replaceChildren();
    const stats=recent?.capture_summary;
    if (stats?.last_observed_at) area.append(node('p',stats.observations+' 条目录实验 · '+stats.books+' 本记录本','muted'));
    if (!recent || recent.error || !recent.items?.length) {
      area.append(node('p',recent?.error || (recent ? '尚无已采集的实验。' : '正在读取最近实验…'),'muted')); return;
    }
    const list = node('ul');
    for (const row of recent.items) {
      const params = new URLSearchParams({project:row.project_id,member:row.member_id});
      if (row.id) params.set('observation',row.id);
      const li = node('li'), link = node('a',row.title || row.project_name || row.project_id);
      link.href = '#notebooks?' + params;
      const when = (row.updated_at || row.observed_at) && new Date(row.updated_at || row.observed_at);
      const summary = [row.project_name || row.project_id,row.member_name || row.member_id,
        when && !isNaN(when) ? when.toLocaleDateString('zh-CN') : ''].filter(Boolean).join(' · ');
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
    const chart = node('div',undefined,'stage-chart');
    const counts = new Map();
    for (const project of shown) {
      const key = project.stage || '阶段未填'; counts.set(key,(counts.get(key)||0)+1);
    }
    if (counts.size) {
      chart.append(node('h3','项目阶段分布'));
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
    }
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
      for (const project of level.projects) group.append(projectRow(project));
      results.append(group);
    }
    status.textContent = shown.length === all.length ? '' : '已筛选 ' + shown.length + ' / ' + all.length + ' 项。';
    if (!shown.length) results.append(node('p','当前筛选下没有项目。','muted'));
    const side = node('aside',undefined,'hub-library-sidebar');
    const controls = node('details',undefined,'hub-filter-details');
    controls.open = filtersOpen;
    controls.append(node('summary','筛选项目'),node('h3','落地层级'),overview,filters);
    controls.ontoggle = () => { if (controls.isConnected) filtersOpen = controls.open; };
    side.append(controls,chart);
    const latest = node('details',undefined,'hub-recent');
    latest.open = recentOpen;
    latest.ontoggle = () => { if (latest.isConnected) recentOpen = latest.open; };
    latest.append(node('summary','最近实验'),node('div',undefined,'hub-recent-body'));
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
    if (!refresh && (current || pending)) return;
    const serial = ++request; pending=true; status.textContent='正在读取人工分类与项目进展…';
    try {
      const data = await api('/api/team/framework');
      if (serial !== request) return;
      if (data.state !== 'ready') throw new Error('人工分类快照暂不可用。');
      current=data;
      const date = data.observed_at ? new Date(data.observed_at) : null;
      document.getElementById('hierarchy-date').textContent = [data.view_name,
        date && !Number.isNaN(date.getTime()) ? '快照 ' + date.toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'}) : ''].filter(Boolean).join(' · ');
      draw();
    } catch (error) {
      if (serial === request) status.textContent = (current ? '仍显示上次读取的快照。' : '') + error.message;
    } finally { if (serial === request) pending=false; }
  }
  document.getElementById('hierarchy-refresh').onclick=()=>open(true);
  return {open, updateDigest};
})();
