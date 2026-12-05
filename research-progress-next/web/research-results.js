/* Unified results reader. The reviewed snapshot owns all scientific statements. */
'use strict';
const researchResults = (() => {
  let pending, catalog, management;
  const projectLoads = new Map();
  const array = value => Array.isArray(value) ? value : value == null || value === '' ? [] : [value];
  const present = value => value !== undefined && value !== null && value !== '' && (!Array.isArray(value) || value.length);
  function valueText(value) {
    if (!present(value)) return '';
    if (Array.isArray(value)) return value.map(valueText).filter(Boolean).join('；');
    if (typeof value === 'object') return Object.entries(value)
      .filter(([, item]) => present(item)).map(([key, item]) => key + ' ' + valueText(item)).join(' · ');
    return String(value);
  }
  const listText = values => array(values).map(valueText).filter(Boolean).join('、');
  const indexed = rows => new Map(array(rows).map(row => [row.id, row]));
  const states = {scanned:'已递归检查',missing:'未找到',FileNotFoundError:'本次未找到',PermissionError:'无读取权限',verified:'已核对',changed:'内容有变化',unavailable:'不可用',error:'读取出错'};
  const bestLabels = {comparable_best:'同协议最优',single_high:'单次最高',reliable:'可靠结果',incomparable:'不可直接比较',undetermined:'目前无法可靠判定'};
  const evidenceLabels = {controlled:'受控对照',development:'开发 / 回顾评测',engineering:'工程验收',exploratory:'探索阶段'};
  function badge(label, kind) { return node('span',label,'rr-badge rr-badge-' + (kind || 'neutral')); }
  function bestBadge(p) { return badge(bestLabels[p.best_status] || bestLabels.undetermined,p.best_status); }
  function evidenceBadge(row) { return badge(evidenceLabels[row.evidence_status] || evidenceLabels.exploratory,row.evidence_status); }
  function link(label, href, cls) {
    const a = node('a', label, cls);
    a.href = href;
    return a;
  }
  function route(key, id) { return '#research?' + new URLSearchParams({[key]:id}); }
  function safeUrl(raw, local = false) {
    if (typeof raw !== 'string' || !raw.trim() || /[\u0000-\u001f\\]/.test(raw)) return '';
    try {
      const url = new URL(raw, location.href);
      return ['https:', 'http:'].includes(url.protocol) && (!local || url.origin === location.origin) ? url.href : '';
    } catch { return ''; }
  }
  function details(title, cls) {
    const block = node('details', undefined, cls || 'rr-disclosure');
    block.append(node('summary', title));
    return block;
  }
  function facts(entries) {
    const dl = node('dl', undefined, 'rr-facts');
    for (const [name, value] of entries.filter(([,v]) => present(v))) {
      dl.append(node('dt', name), node('dd', valueText(value)));
    }
    return dl;
  }
  function bullets(values) {
    const ul = node('ul', undefined, 'rr-bullets');
    array(values).forEach(v => ul.append(node('li', valueText(v))));
    return ul;
  }
  function section(title) {
    const el = node('section', undefined, 'rr-section');
    el.append(node('h3', title));
    return el;
  }
  function sourceEntry(s) {
    const el = node('div', undefined, 'rr-source');
    const url = safeUrl(s.url);
    const name = s.title || s.name || s.kind || s.id;
    if (name || url) el.append(url ? link(name || '打开原件', url) : node('strong', name));
    if (s.path) el.append(node('code', [s.host, s.path].filter(Boolean).join(' · ')));
    if (s.locator || s.date || s.status) el.append(node('small', [s.locator, [s.date_type || s.date_kind,s.date].filter(Boolean).join(' '), states[s.status] || s.status].filter(Boolean).join(' · ')));
    if (s.quoted_text) el.append(node('blockquote',s.quoted_text));
    if (s.sha256 && s.observed_sha256 && s.sha256 !== s.observed_sha256) {
      el.append(node('small','归档 SHA-256 ' + s.sha256),node('small','本次读取 SHA-256 ' + s.observed_sha256));
    } else if (s.sha256 || s.observed_sha256) el.append(node('small', 'SHA-256 ' + (s.sha256 || s.observed_sha256)));
    if (s.verified_at) el.append(node('small','复核日期 ' + s.verified_at));
    return el;
  }
  function cite(parent, ids, label = '定位原始证据') {
    const sources = [...new Set(array(ids))].map(id => catalog.sources.get(id)).filter(Boolean);
    if (!sources.length) return;
    const block = details(label + '（' + sources.length + '）', 'rr-citations');
    block.addEventListener('toggle',()=>{
      if (block.open && block.childElementCount === 1) for (const s of sources) block.append(sourceEntry(s));
    });
    parent.append(block);
  }
  function projectLinks(parent, ids) {
    const links = node('div', undefined, 'rr-links');
    for (const id of array(ids)) {
      const project = catalog.projects.get(id);
      if (project) links.append(link(project.name, route('project', id)));
    }
    if (links.children.length) parent.append(links);
  }
  function nav(...items) {
    const el = node('nav', undefined, 'rr-nav');
    el.setAttribute('aria-label', '成果阅读导航');
    items.forEach(([label, href]) => el.append(link(label, href)));
    return el;
  }
  function breadcrumb(direction) {
    const el = node('nav', undefined, 'rr-trail');
    el.setAttribute('aria-label', '成果位置');
    el.append(link('成果总览', '#research'));
    if (direction) el.append(node('span', ' / '), link(direction.name, route('direction', direction.id)));
    return el;
  }
  function pageTitle(text, stage) {
    const head = node('div', undefined, 'rr-title');
    const title = node('h2', text);
    title.tabIndex = -1;
    head.append(title);
    if (stage) head.append(node('span', valueText(stage), 'rr-stage'));
    return head;
  }
  function table(headers, rows, label) {
    const scroll = node('div', undefined, 'rr-table');
    scroll.tabIndex = 0; scroll.setAttribute('role','region'); scroll.setAttribute('aria-label',label);
    const grid = node('table');
    const head = grid.createTHead().insertRow();
    for (const col of headers) {
      const th = node('th', valueText(col)); th.scope = 'col'; head.append(th);
    }
    const body = grid.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const cell of row) {
        const td = tr.insertCell();
        if (cell instanceof Node) td.append(cell); else td.textContent = valueText(cell) || '—';
      }
    }
    scroll.append(grid);
    return scroll;
  }
  function projectMembers(d) {
    return array(catalog.data.projects).filter(p => p.direction_id === d.id);
  }
  async function loadEvidence(p) {
    if (!p.detail_url) return;
    const url = safeUrl(p.detail_url,true);
    if (!url) throw Error('项目证据地址无效。');
    if (!projectLoads.has(p.id)) projectLoads.set(p.id,api(new URL(url)).then(detail=>{
      if (!Array.isArray(detail.physical)) throw Error('项目来源结构不完整。');
      p.physical = detail.physical;
    }).catch(error=>{projectLoads.delete(p.id);throw error;}));
    return projectLoads.get(p.id);
  }
  function managementItem(kind, id) {
    return management?.items?.find(item => item.target_type === kind && item.target_id === id);
  }
  function algorithmSummary(kind, row, compact = false) {
    const item = managementItem(kind,row.id);
    if (!item) return null;
    const content = item.manual && !item.manual.needs_review ? item.manual : item.automatic;
    const block = node('section',undefined,'rr-algorithm-summary');
    const head = node('header',undefined,'rr-summary-heading');
    const heading = node(compact ? 'h3' : 'h4');
    if (compact) heading.append(link(row.name,route('direction',row.id)));
    else heading.textContent = kind === 'direction' ? '方向进展说明' : '项目进展说明';
    head.append(heading); block.append(head);
    const reading = node('div',undefined,'rr-summary-reading');
    if (kind === 'direction' && compact) {
      const generated = typeof item.overview?.summary === 'string' ? item.overview.summary.trim() : '';
      const narrative = generated || valueText(content.result).trim() || valueText(content.summary).trim();
      if (!narrative) return null;
      reading.append(node('p',narrative,'rr-summary-intro'));
      block.append(reading);
      return block;
    }
    if (item.manual) {
      reading.append(node('small',item.manual.author + ' · ' + item.manual.updated_at.slice(0,10) +
        (item.manual.needs_review ? ' · 原始资料已更新，旧修订待核对' : ' · 管理者修订'),'rr-meta'));
      if (item.manual.needs_review && !compact) {
        const previous=details('查看上一版人工说明');
        previous.append(node('p',item.manual.summary),facts([['原版算法',item.manual.algorithm],['原版进展',item.manual.progress],['原版结果',item.manual.result],['原版限制',item.manual.limits],['原版下一步',item.manual.next_step]]),node('small','来源版号 '+item.manual.catalogue_revision));
        reading.append(previous);
      }
    }
    if (content.summary && !(kind === 'direction' && !compact && content.summary === row.question)) reading.append(node('p',content.summary,'rr-summary-intro'));
    const columns = node('div',undefined,compact ? '' : 'rr-summary-columns');
    const main = node('div',undefined,'rr-summary-main');
    main.append(facts([[kind === 'direction' ? '整体方法' : '代表方法',content.algorithm || '尚待确认'],['做到哪一步',kind === 'direction' && !compact && content.progress === row.conclusion ? '' : content.progress || '进展待补充']]));
    columns.append(main);
    if (!compact) {
      main.append(facts([['取得的结果',content.result]]));
      if (content.limits || content.next_step) {
        const next = node('aside',undefined,'rr-summary-next');
        for (const [label,value] of [['仍有哪些限制',content.limits],['接下来做什么',content.next_step]]) {
          if (present(value)) next.append(facts([[label,value]]));
        }
        columns.append(next);
      }
      if (kind === 'project') {
        const linked = new Set();
        for (const ref of array(content.result_refs)) {
          const project=catalog.projects.get(ref.project_id);
          if (project && !linked.has(project.id)) {
            linked.add(project.id);
            main.append(link('查看项目成果 · '+project.name,route('project',project.id),'rr-summary-result'));
          }
        }
      }
    }
    reading.append(columns);
    if (!compact) cite(reading,content.source_ids,'查看说明的依据');
    block.append(reading);
    if (!compact && management.can_manage) {
      const actions=node('div',undefined,'rr-summary-actions');
      actions.setAttribute('role','group'); actions.setAttribute('aria-label','维护进展说明');
      let trigger;
      const editor=managementEditor(item,()=>{
        editor.element.hidden=true; reading.hidden=false; actions.hidden=false;
        trigger?.focus();
      });
      const edit=button('修改说明',()=>show('edit',edit),'secondary');
      const upload=button('上传修订',()=>show('upload',upload),'secondary');
      function show(mode, source) {
        trigger=source; reading.hidden=true; actions.hidden=true;
        editor.show(mode);
      }
      actions.append(edit,upload);head.append(actions);block.append(editor.element);
    } else if (!compact) {
      const access=node('div',undefined,'rr-summary-access');
      access.append(node('span','当前为只读。修改需使用已授权的飞书账号；已登录但无法修改时，请联系项目管理者。'));
      const login=link('登录 / 切换账号',progressLoginUrl());
      if (window.RmpWorkspace?.child) login.target='_top';
      access.append(login); head.append(access);
    }
    return block;
  }
  function managementEditor(item, onBack) {
    const panel=node('section',undefined,'rr-edit-panel'); panel.hidden=true;
    const head=node('header',undefined,'rr-edit-heading');
    const title=node('h4','修改进展说明'); title.tabIndex=-1;
    head.append(title,button('返回说明',onBack,'secondary'));
    const context=node('p',item.name+' · 修改后保存到当前成果版本','rr-meta');
    const fields=[['summary',item.target_type === 'direction' ? '方向要解决什么问题' : '项目要解决什么问题'],['algorithm',item.target_type === 'direction' ? '整体方法' : '代表方法'],['progress','目前做到哪一步'],
      ['result','取得了什么结果'],['limits','还有哪些限制'],['next_step','接下来做什么']];
    const content=item.manual || item.automatic;
    const inputs={}, fieldGrid=node('div',undefined,'rr-editor-fields');
    const form=node('form',undefined,'rr-editor');
    for (const [key,labelText] of fields) {
      const label=node('label',labelText), input=node('textarea'); input.rows=key==='result'?4:3;
      if (key==='summary' || key==='result') label.className='rr-editor-wide';
      input.maxLength=4000; input.value=content[key] || ''; inputs[key]=input; label.append(input); fieldGrid.append(label);
    }
    let resultRefs=[...content.result_refs];
    const sourceLabel=node('label','依据编号（用英文逗号分隔）');
    const sources=node('input'); sources.value=content.source_ids.join(', '); sourceLabel.append(sources);
    const hint=node('p','写清已完成的工作、测试范围和下一步。数值应能从所选依据中查到。返回说明后，本页尚未保存的文字会保留。','rr-note');
    const status=node('p'); status.setAttribute('role','status');
    const uploadBox=node('div',undefined,'rr-upload-panel');
    const uploadLabel=node('label','上传 JSON 修订文件'), upload=node('input'); upload.type='file'; upload.accept='.json,application/json';
    uploadLabel.append(upload);
    uploadBox.append(uploadLabel,node('p','先下载当前模板，修改后上传。文件载入后可继续编辑，点击「保存修改」才会发布。','rr-note'));
    upload.onchange=async()=>{
      try {
        const file=upload.files[0]; if (!file) return;
        if (file.size>60000) throw Error('文件须小于 60 KB');
        const data=JSON.parse(await file.text());
        if (data.target_type!==item.target_type || data.target_id!==item.target_id || data.catalogue_revision!==management.catalogue_revision || data.expected_version!==(item.manual?.version || 0)) throw Error('文件的项目或版本与当前页面不同，请下载新模板后核对');
        if (!data.content || fields.some(([key])=>typeof data.content[key]!=='string') || !Array.isArray(data.content.source_ids) || !Array.isArray(data.content.result_refs)) throw Error('文件字段不完整');
        fields.forEach(([key])=>inputs[key].value=data.content[key]);
        sources.value=data.content.source_ids.join(', '); resultRefs=data.content.result_refs;
        status.textContent='已载入，请检查内容后保存。';
      } catch(error) { status.textContent=error.message; }
    };
    function payload() { return {target_type:item.target_type,target_id:item.target_id,catalogue_revision:management.catalogue_revision,
      expected_version:item.manual?.version || 0,content:{...Object.fromEntries(fields.map(([key])=>[key,inputs[key].value.trim()])),
        source_ids:sources.value.split(',').map(s=>s.trim()).filter(Boolean),result_refs:resultRefs}}; }
    const download=button('下载 JSON 模板',()=>{
      const url=URL.createObjectURL(new Blob([JSON.stringify(payload(),null,2)],{type:'application/json'}));
      const a=link('下载',url);a.download=item.target_id+'-summary.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    },'secondary'); download.type='button';
    const save=node('button','保存修改');save.type='submit';
    const actions=node('div',undefined,'rr-editor-actions');actions.append(save,download);
    form.onsubmit=async event=>{
      event.preventDefault();save.disabled=true;
      try {
        await api('/api/research-results/management',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'ResearchWeekly'},body:JSON.stringify(payload())});
        management=await api('/api/research-results/management');
        open(new URLSearchParams(location.hash.split('?')[1] || ''));
      } catch(error) { status.textContent=error.message+'。可先下载 JSON 保存本次编辑。'; }
      finally { save.disabled=false; }
    };
    form.append(uploadBox,hint,fieldGrid,sourceLabel,actions,status);
    const evidence=details('核对可用的原始依据');
    const available=new Set([...item.automatic.source_ids,...content.source_ids]);
    for (const id of available) {
      const source=catalog.sources.get(id);
      if (source) {const entry=sourceEntry(source);entry.prepend(node('code',id));evidence.append(entry);}
    }
    panel.append(head,context,form,evidence);
    return {element:panel,show(mode){
      panel.hidden=false;uploadBox.hidden=mode!=='upload';
      title.textContent=mode==='upload'?'上传修订 · '+item.name:'修改说明 · '+item.name;
      title.focus({preventScroll:true});panel.scrollIntoView({block:'start'});
    }};
  }
  function projectCard(p) {
    const article = node('article',undefined,'rr-project-card');
    const head = node('header',undefined,'rr-project-heading');
    const title = node('h4'); title.append(link(p.name,route('project',p.id)));
    const badges = node('div',undefined,'rr-project-badges'); badges.append(evidenceBadge(p));
    head.append(title,badges); article.append(head);
    const purpose = [...new Set([p.question,p.description].filter(present))];
    if (purpose.length) article.append(node('p',purpose.join(' '),'rr-project-purpose'));
    const body = node('div',undefined,'rr-project-reading');
    for (const [label,copy] of [['方法与验证',p.route],['项目成果',p.conclusion]]) {
      if (!present(copy)) continue;
      const section=node('section'); section.append(node('h5',label),node('p',valueText(copy))); body.append(section);
    }
    const preferred = new Set(array(p.representative_result_ids));
    const supported = array(p.results).filter(result=>array(result.source_ids).some(id=>catalog.sources.has(id)));
    const results = preferred.size ? supported.filter(result=>preferred.has(result.id)) : supported;
    const measured = results.filter(result=>present(result.metric));
    if (measured.length) {
      const observations=node('div',undefined,'rr-project-measures');
      for (const result of measured) {
        const observation=node('p');
        observation.append(node('strong',valueText(result.metric)));
        const scope=[...new Set([result.dataset,result.split,result.protocol,result.baseline && '对照：'+valueText(result.baseline)].filter(present).map(valueText))];
        if (scope.length) observation.append(node('span',scope.join(' · '),'rr-project-measure-scope'));
        observations.append(observation);
      }
      body.append(observations);
    }
    const boundaries = [...new Set([p.evidence_note,p.reliability,p.limits].map(valueText).filter(Boolean))];
    if (boundaries.length) {
      const scope=node('section',undefined,'rr-project-boundary');
      scope.append(node('h5','结果能说明什么'),node('p',boundaries.join(' '))); body.append(scope);
    }
    article.append(body);
    const footer=node('footer',undefined,'rr-project-footer');
    footer.append(node('span',['负责人 · '+(listText(p.owners) || '待确认'),valueText(p.stage)].filter(Boolean).join(' · ')),
      link('查看项目完整成果 →',route('project',p.id)));
    article.append(footer);
    cite(article,[...array(p.source_ids),...results.flatMap(result=>array(result.source_ids))],'核对项目依据');
    return article;
  }
  function directionCard(d, members, dedicated = false) {
    const card=node('article',undefined,'rr-direction-card');
    const head=node('div',undefined,'rr-direction-head');
    const copy=node('div');
    const title=node(dedicated ? 'h2' : 'h3');title.tabIndex=-1;title.append(link(d.name,route('direction',d.id)));
    const badges = node('div',undefined,'rr-direction-badges'); badges.append(evidenceBadge(d));
    copy.append(title,badges,node('p',d.question),node('p',d.conclusion,'rr-direction-result'));
    const summary=algorithmSummary('direction',d);
    copy.append(facts(summary ? [['验证路线',d.method_overview && d.route],['证据说明',d.evidence_note],['当前阶段',d.stage]] : [['整体方法',d.method_overview],['验证路线',d.route],['证据说明',d.evidence_note],['验证范围',d.reliability],['当前阶段',d.stage]]));
    cite(copy,[...array(d.source_ids),...array(d.method_source_ids)],'方向结论与方法的依据');
    head.append(copy);
    const cards=node('div',undefined,'rr-nested-projects');
    members.forEach(p=>cards.append(projectCard(p)));
    card.append(head);
    if (summary) card.append(summary);
    card.append(node('h3','关联项目 · '+members.length,'rr-related-heading'),cards);
    return card;
  }
  function directory(host, data) {
    const form = node('div',undefined,'rr-filter');
    const label = node('label','查找项目或负责人');
    const field = node('input'); field.type = 'search'; field.maxLength = 120;
    field.placeholder = '输入项目名称、编号、方向或成员';
    label.append(field); form.append(label);
    const grid = node('div',undefined,'rr-direction-list');
    const status = node('p',undefined,'rr-filter-status'); status.setAttribute('role','status');
    function update() {
      const term = field.value.trim().toLocaleLowerCase();
      grid.replaceChildren();
      let count = 0;
      for (const d of data.directions) {
        const all = projectMembers(d);
        const matches = item => valueText(item).toLocaleLowerCase().includes(term);
        const members = matches([d.name,d.id]) ? all : all.filter(p => matches([p.id,p.name,p.owners,p.record_ids]) ||
          array(data.records).some(r=>r.project_id===p.id && matches([r.name,r.owner,r.account])));
        if (term && !members.length) continue;
        grid.append(directionCard(d,members));
        count += members.length;
      }
      status.textContent = term ? '找到 ' + grid.children.length + ' 个方向，' + count + ' 个项目。' : '';
      if (!grid.children.length) grid.append(node('p',term ? '没有匹配的项目或成员。' : '当前没有已归类的项目。','rr-empty'));
    }
    field.addEventListener('input',update);
    host.append(form,status,grid);
    update();
  }
  const sections = [
    ['comparison','跨方向验证进展'], ['assets','成果资产'], ['issues','证据缺口与冲突'],
    ['actions','优先补做的工作'], ['sources','取证范围与来源']
  ];
  function appendixMenu(host) {
    const menu = details('资产、待核事项与完整证据索引');
    menu.append(nav(...sections.map(([id,label])=>[label,route('section',id)])));
    host.append(menu);
  }

  function outcomeCard(project, result) {
    const card = node('article',undefined,'rr-outcome');
    const direction = catalog.directions.get(project.direction_id);
    const meta = node('div',undefined,'rr-outcome-meta');
    if (direction) meta.append(link(direction.name,route('direction',direction.id)));
    if (result.evidence_type) meta.append(node('span',result.evidence_type));
    const title = node('h3');
    const params = new URLSearchParams({project:project.id});
    if (result.id) params.set('result',result.id);
    title.append(link(result.title || result.model || project.name,'#research?'+params));
    card.append(meta,title);
    if (present(result.metric)) card.append(node('p',valueText(result.metric),'rr-outcome-metric'));
    if (result.claim && result.claim !== result.title) card.append(node('p',valueText(result.claim),'rr-outcome-claim'));
    const conditions = facts([['评价数据',result.dataset],['评测条件',result.protocol || result.split]]);
    if (conditions.childElementCount) card.append(conditions);
    const footer = node('footer');
    footer.append(link(project.name,route('project',project.id)));
    cite(footer,result.source_ids,'原始证据');
    card.append(footer);
    return card;
  }

  function home(host,data) {
    const summaries=node('section',undefined,'rr-direction-summaries');
    summaries.append(node('h2','各方向的研究成果'));
    for (const direction of data.directions) { const summary=algorithmSummary('direction',direction,true); if(summary) summaries.append(summary); }
    if (summaries.childElementCount>1) host.append(summaries);
    const map = node('section',undefined,'rr-map');
    const heading = node('header',undefined,'rr-map-header');
    const title = node('h2','成果地图');
    const edition = data.review_status === 'automatic' ? 'Agent 自动整理版' : '人工审阅版';
    const overview = link('整体研究情况与方向目录',route('section','directions'));
    heading.append(title,node('span',[edition,data.as_of].filter(Boolean).join(' · '),'rr-meta'),overview,
      link('成果文件',route('section','assets')));
    const toolbar = node('div',undefined,'rr-map-tools');
    const label = node('label','搜索成果');
    const query = node('input'); query.type = 'search'; query.maxLength = 120;
    query.placeholder = '结果、指标、项目或负责人';
    label.append(query);
    const filter = node('label','研究方向');
    const select = node('select'); select.append(new Option('全部方向',''));
    for (const direction of data.directions) select.append(new Option(direction.name,direction.id));
    filter.append(select); toolbar.append(label,filter);
    const status = node('p',undefined,'rr-map-status'); status.setAttribute('role','status');
    const grid = node('div',undefined,'rr-outcome-grid');
    const records = data.projects.flatMap(project => array(project.results).map(result => {
      const text = [project.id,project.name,project.owners,catalog.directions.get(project.direction_id)?.name,
        result.id,result.title,result.model,result.metric,result.claim,result.dataset,result.protocol];
      return {project,result,search:valueText(text).toLocaleLowerCase()};
    }));
    let visible = 0, matches = [];
    const more = button('显示更多成果',()=>appendPage(true),'secondary');
    function appendPage(focusFirst) {
      const start = visible;
      const rows = matches.slice(start,start + 9);
      grid.append(...rows.map(({project,result})=>outcomeCard(project,result)));
      visible += rows.length;
      more.hidden = visible >= matches.length;
      status.textContent = '共 ' + matches.length + ' 条成果' + (visible < matches.length ? ' · 已显示 ' + visible + ' 条' : '');
      if (focusFirst) grid.children[start]?.querySelector('h3 a')?.focus();
    }
    function filterResults() {
      const term = query.value.trim().toLocaleLowerCase();
      matches = records.filter(({project,search})=>(!select.value || project.direction_id === select.value) && search.includes(term));
      visible = 0; grid.replaceChildren(); appendPage(false);
      if (!matches.length) grid.append(node('p',records.length ? '没有符合筛选条件的成果。' : '当前版本暂无登记的实验结果。','rr-empty'));
    }
    query.addEventListener('input',filterResults); select.addEventListener('change',filterResults);
    map.append(heading,toolbar,status,grid,more); host.append(map);
    appendixMenu(host); filterResults();
  }

  function directionOverview(host,data) {
    host.append(breadcrumb());
    const intro = node('header',undefined,'rr-intro');
    intro.append(node('p',[data.as_of && '整理于 ' + data.as_of, data.directions.length + ' 个核心方向', data.projects.length + ' 个具体项目'].filter(Boolean).join('　·　'),'rr-meta'),
      pageTitle('整体研究情况'),node('p',valueText(data.overview),'rr-lead'));
    intro.append(badge(data.review_status === 'automatic' ? 'Agent 自动整理版' : '人工审阅版',data.review_status === 'automatic' ? 'development' : 'reliable'));
    cite(intro,data.overview_source_ids,'核对总览中的实验结果');
    if (data.generation) {
      const provenance = details('本版生成与扫描口径','rr-citations');
      provenance.append(facts([['扫描时间',data.generation.based_on_scan_at],['扫描节点',listText(data.generation.scan_hosts)],
        ['说明',data.generation.note],['模型',data.generation.model],['输入指纹',data.generation.input_sha256],['基线版本',data.generation.baseline_revision]]));
      intro.append(provenance);
    }
    const evidence = node('section',undefined,'rr-evidence-overview');
    evidence.append(node('h2','项目证据状态概览'));
    const statusGrid = node('div',undefined,'rr-status-grid');
    for (const status of ['controlled','development','engineering','exploratory']) {
      const count = data.projects.filter(p=>(p.evidence_status || 'exploratory') === status).length;
      const card = node('div',undefined,'rr-status-card');
      card.append(node('strong',String(count)),node('span',evidenceLabels[status] + ' · 项目'));
      statusGrid.append(card);
    }
    evidence.append(statusGrid,node('p','状态描述现有证据形态，不比较不同指标的高低，也不构成项目价值排名。单次最高、可靠结果和不可直接比较在项目卡中分别标记。','rr-status-note'));
    const shortcuts = node('nav',undefined,'rr-direction-nav');
    shortcuts.setAttribute('aria-label','核心方向目录');
    const header = node('div',undefined,'rr-title');
    const jump = button('查找项目或负责人 ↓',()=>host.querySelector('.rr-filter input')?.focus(),'text-link');
    header.append(node('h2','核心研究方向'),jump);
    const links = node('div',undefined,'rr-direction-links');
    data.directions.forEach(d=>links.append(link(d.name,route('direction',d.id))));
    shortcuts.append(header,links);
    host.append(intro,evidence,shortcuts);
    directory(host,data);
    appendixMenu(host);
    if (data.provenance?.convention) {
      const criteria = details('项目归属、计数与日期口径','rr-citations');
      criteria.append(node('p',data.provenance.convention),node('p','方向结论综合该方向的项目记录。每项结果标明证据类型；有分歧的来源单列在“证据缺口与冲突”。'),link('查看项目盘点原表','#team?section=inventory'));
      host.append(criteria);
    }
  }
  function reviewedFigures(project) {
    return array(project.physical).flatMap(e=>array(e.figures)).filter(f=>f.path && safeUrl(f.url,true));
  }
  function directionView(host,d) {
    host.append(breadcrumb(),directionCard(d,projectMembers(d),true));
    if (present(d.gaps)) { const gaps=section('待补验证'); gaps.append(bullets(d.gaps));host.append(gaps); }
  }
  function figure(f,p,compact = false) {
    const block = node('figure',undefined,'rr-figure');
    const url = safeUrl(f.url,true);
    const title = valueText(f.title || f.name || '原始结果图');
    if (url) {
      const a = link('',url);
      const img = node('img'); img.loading = compact ? 'eager' : 'lazy'; img.decoding = 'async'; img.alt = title;
      if (Number(f.width)>0 && Number(f.height)>0) { img.width=Number(f.width); img.height=Number(f.height); }
      img.addEventListener('error',()=>a.replaceChildren(node('span','预览暂不可用，打开原件核对。')),{once:true});
      img.src = url; a.append(img); block.append(a);
    }
    const cap = node('figcaption');
    cap.append(node('strong',title),node('p',valueText(f.caption) || '原文件缺少图注，读图结论待核实。'));
    const metadata = compact ? details('原图、实验条件与来源') : cap;
    metadata.append(facts([['项目',p.name],['模型或实验',f.model || f.experiment],['评价数据',f.dataset],
      ['关键指标',f.metric || f.metrics],['坐标与对照',f.axes],['统计标注',f.statistics],['图表局限',f.limitations || f.quality || f.issues],
      ['原图分辨率',f.width && f.height ? f.width + ' × ' + f.height + ' 像素' : '']]));
    metadata.append(sourceEntry({...f,title:'查看原图',url,sha256:f.original_sha256 || f.sha256}));
    if (f.original_sha256 && f.original_sha256 !== f.sha256) metadata.append(node('small','展示图 SHA-256 ' + f.sha256));
    if (compact) cap.append(link(p.name,route('project',p.id)),metadata);
    block.append(cap); return block;
  }
  function fileTable(t,label) {
    const rows = Array.isArray(t) ? t : t?.rows;
    if (!Array.isArray(rows) || !rows.length) return null;
    if (!Array.isArray(rows[0]) && typeof rows[0] !== 'object') return null;
    const columns = t.headers || t.columns || (!Array.isArray(rows[0]) ? Object.keys(rows[0]) : rows[0].map((_,i)=>'列 ' + (i+1)));
    return table(columns,rows.map(r=>Array.isArray(r) ? r : columns.map(c=>r[c])),label);
  }
  function physical(block,p,leadFigure) {
    const entries = array(p.physical);
    const images = entries.flatMap(e=>array(e.figures));
    const files = entries.flatMap(e=>array(e.sources));
    const originals = section('原始图表与结果文件');
    const copies = new Map();
    for (const row of [...files,...images]) {
      if (!row.sha256 || !row.host) continue;
      if (!copies.has(row.sha256)) copies.set(row.sha256,new Set());
      copies.get(row.sha256).add(String(row.host));
    }
    const replicated = [...copies.values()].filter(hosts=>hosts.size>1).length;
    if (files.length || images.length) originals.append(node('p', '收录 ' + files.length + ' 条文件记录与 ' + images.length + ' 条原图记录。' +
      (replicated ? '其中 ' + replicated + ' 种文件内容在不同服务器上的 SHA-256 相同，跨机副本只作一份科学证据。' :
        '已记录的 SHA-256 中未见跨机相同内容。'),'rr-note'));
    images.filter(f=>f !== leadFigure).forEach(f=>originals.append(figure(f,p)));
    if (!images.length) originals.append(node('p','缺失图表：本次整理尚未核实可在此展示的原始结果图。','rr-note'));
    const withTables = files.filter(s=>present(s.metrics) || present(s.table));
    for (const s of withTables) {
      const b = details(s.title || s.path || s.kind || '原始数值');
      b.append(sourceEntry(s));
      if (present(s.context)) b.append(node('p',valueText(s.context)));
      if (Array.isArray(s.metrics) && s.metrics.every(m=>m && typeof m === 'object' && 'label' in m)) {
        b.append(table(['源文件指标','值'],s.metrics.map(m=>[m.label,m.value]),'文件记录的指标'));
      } else if (present(s.metrics)) b.append(facts([['文件记录的指标',s.metrics]]));
      const extracted = fileTable(s.table,'源文件中的表格摘录');
      if (extracted) {
        b.append(extracted);
        if (s.table.locator || s.table.row_limit) b.append(node('small',[s.table.locator,s.table.row_limit && '最多摘录 ' + s.table.row_limit + ' 行'].filter(Boolean).join(' · ')));
      }
      originals.append(b);
    }
    if (files.some(s=>!withTables.includes(s))) {
      const more = details('配置、元数据与其他来源');
      more.addEventListener('toggle',()=>{
        if (more.open && more.childElementCount === 1) sourceBrowser(more,files.filter(s=>!withTables.includes(s)));
      });
      originals.append(more);
    }
    if (originals.childElementCount > 1) block.append(originals);
    const roots = entries.flatMap(e=>array(e.roots));
    if (roots.length) {
      const scan = details('项目目录与扫描状态（' + roots.length + '）');
      scan.append(table(['服务器','登记目录','检查状态','目录数','文件数'],
        roots.map(s=>[s.host,s.path,states[s.status] || s.status,s.directories,s.files]),'项目目录扫描记录'));
      block.append(scan);
    }
  }
  function renderResult(r) {
    const card = node('article',undefined,'rr-result');
    if (r.id) card.dataset.result = r.id;
    if (r.evidence_type) card.append(node('small',r.evidence_type,'rr-meta'));
    card.append(node('h4',r.title || r.model || '已记录的实验结果'));
    if (r.claim && r.claim !== r.title) card.append(node('p',valueText(r.claim)));
    card.append(facts([['模型 / 版本',r.model],['数据集 / 版本',r.dataset],['数据划分',r.split],['评价协议',r.protocol],
      ['指标',r.metric],['对照基线',r.baseline],['与基线或前版的差异',r.delta],['实验日期',r.date]]));
    cite(card,r.source_ids);
    return card;
  }
  function projectView(host,p,physicalLoaded = true,nested = false) {
    const d = catalog.directions.get(p.direction_id);
    if (!nested) host.append(breadcrumb(d),pageTitle(p.name,p.stage),node('p',p.description || p.question),
      node('p',valueText(p.conclusion) || '项目结论待核实。','rr-lead'));
    const summary=algorithmSummary('project',p); if(summary) host.append(summary);
    const badges = node('div',undefined,'rr-project-badges'); badges.append(bestBadge(p),evidenceBadge(p)); host.append(badges);
    host.append(facts([['当前最优判定',p.best || '目前无法可靠判定。'],['证据说明',p.evidence_note]]));
    const images = reviewedFigures(p);
    const leadFigure = images.find(f=>f.featured===true) || images[0];
    if (leadFigure) host.append(figure(leadFigure,p));
    const representative = array(p.representative_result_ids);
    const orderedResults = [...array(p.results)].sort((a,b)=>{
      const ai=representative.indexOf(a.id), bi=representative.indexOf(b.id);
      return (ai<0 ? representative.length : ai) - (bi<0 ? representative.length : bi);
    });
    const results = section('关键结果与评价条件');
    orderedResults.forEach(r=>results.append(renderResult(r)));
    if (!orderedResults.length) results.append(node('p','尚无已核实、带评价条件的结果记录。','rr-note'));
    host.append(results);
    if (p.evidence_review) {
      const review = section('实验原件复核');
      if (p.evidence_review.finding !== p.conclusion) review.append(node('p',p.evidence_review.finding));
      review.append(node('p',p.evidence_review.limit,'rr-note'));
      for (const t of array(p.evidence_review.tables)) {
        review.append(node('h4',t.title),table(t.columns,t.rows,t.title),node('p',t.caption,'rr-note'));
        cite(review,t.source_ids,'定位原表或指标字段');
      }
      for (const id of array(p.evidence_review.source_ids)) {
        const s=catalog.sources.get(id);
        if (s) review.append(sourceEntry({title:s.title,path:s.path,host:s.host,url:s.url,locator:s.locator}));
      }
      if (array(p.evidence_review.searched).length) {
        const scanned=details('本轮检查的实验目录');
        scanned.append(table(['主机','检查路径','读取状态'],p.evidence_review.searched.map(r=>[r.host,r.path,
          {read:'已读取',missing:'未找到',partial:'部分可读'}[r.status] || r.status]),'本轮核查路径'));
        review.append(scanned);
      }
      host.append(review);
    }
    const meta = node('div',undefined,'rr-project-meta');
    meta.append(facts([['负责人',listText(p.owners) || '待核实'],['负责人依据',p.owner_basis],['项目来源',p.origin],['项目版本',p.version],['原表阶段说明',p.stage_detail],
      ['主要归属',d?.name],['次要关联',array(p.secondary_direction_ids).map(id=>catalog.directions.get(id)?.name || id)],['科学问题',p.question],['技术路线',p.route]]));
    cite(meta,p.source_ids,'项目依据');
    const best = section('最优判定与可靠性');
    best.append(facts([
      ['重复验证与可靠结果',p.reliable || '重复实验和独立验证情况待核实。'],['适用范围与局限',p.limits]]));
    cite(best,p.source_ids);
    host.append(best);
    if (physicalLoaded) physical(host,p,leadFigure);
    const background = section('项目问题、路线与负责人');
    background.append(meta);
    host.append(background);
    if (array(p.report_evidence).length) {
      const reports = details('日报与周报的原文摘录（' + p.report_evidence.length + '）');
      for (const report of p.report_evidence) {
        const quote = node('div',undefined,'rr-entry');
        quote.append(node('small',report.date || ''),node('blockquote',report.quote)); cite(quote,report.source_id); reports.append(quote);
      }
      host.append(reports);
    }
    if (present(p.gaps)) { const gaps = section('待补充的验证'); gaps.append(bullets(p.gaps)); host.append(gaps); }
    const problems = array(catalog.data.conflicts).filter(c=>array(c.project_ids).includes(p.id));
    if (problems.length) { const conflicts = section('尚待核实的冲突'); problems.forEach(c=>item(conflicts,c)); host.append(conflicts); }
    const rows = array(catalog.data.records).filter(r=>r.project_id === p.id);
    if (rows.length) {
      const records = details('归并的项目原表记录（' + rows.length + '）');
      rows.forEach(row=>{
        const r = node('article',undefined,'rr-entry');
        r.append(node('h4',row.name || row.id),facts([['登记编号',row.id],['负责人',row.owner],['归并依据',row.role],['登记目录',row.roots],
          ['科学问题',row.question],['技术路线',row.route],['原表结论',row.conclusion],['局限',row.limits]]));
        cite(r,row.source_ids); records.append(r);
      });
      host.append(records);
    }
  }
  function item(host,row) {
    const b = node('article',undefined,'rr-entry');
    b.append(node('h4',row.title || row.name),node('p',valueText(row.detail || row.status)));
    projectLinks(b,row.project_ids);
    if (row.status && row.detail) b.append(node('small',row.status));
    if (array(row.related_project_ids).length) {
      b.append(node('p','待核对的相关项目'));
      projectLinks(b,row.related_project_ids);
    }
    cite(b,row.source_ids);
    host.append(b);
  }
  function sourceBrowser(host,rows) {
    const limit = 25, filter = node('label','查找源文件、路径或引文');
    const input = node('input'); input.type = 'search'; input.maxLength = 160;
    filter.append(input);
    const form = node('div',undefined,'rr-filter'); form.append(filter);
    const status = node('p',undefined,'rr-meta'); status.setAttribute('role','status');
    const list = node('div'), controls = node('div',undefined,'rr-links');
    let index = 0, matched = rows;
    const previous = button('上一页',()=>show(index-1),'secondary');
    const next = button('下一页',()=>show(index+1),'secondary');
    function show(page) {
      index = Math.max(0,Math.min(Math.max(0,Math.ceil(matched.length/limit)-1),page));
      const start = index*limit;
      status.textContent = matched.length ? '共 ' + matched.length + ' 条，当前显示第 ' + (start+1) + '–' + Math.min(start+limit,matched.length) + ' 条。' : '没有匹配的来源。';
      list.replaceChildren(...matched.slice(start,start+limit).map(sourceEntry));
      previous.disabled = index === 0; next.disabled = start + limit >= matched.length;
      controls.hidden = matched.length <= limit;
    }
    input.oninput = ()=>{
      const term = input.value.trim().toLocaleLowerCase();
      matched = term ? rows.filter(s=>[s.title,s.id,s.source_id,s.path,s.locator,s.quoted_text,s.status].some(v=>String(v||'').toLocaleLowerCase().includes(term))) : rows;
      show(0);
    };
    controls.append(previous,next); host.append(form,status,list,controls); show(0);
  }
  function discoveryIndex(data) {
    const group = details('原表其余工作区');
    const s = data.summary || {};
    const labels = {...states,partial:'部分已读','covered-alias':'与已审阅入口指向同一位置',
      'out-of-scope-alias':'链接目标不在登记范围','not-directory':'路径指向文件'};
    const scope = facts([['原表工作区数',s.root_count],['完整 / 部分检查', [s.scanned_roots,s.partial_roots].filter(present).join(' / ')],
      ['已覆盖的别名',s.alias_roots],['未能访问',s.unavailable_roots],['枚举文件',s.files],['枚举目录',s.directories],
      ['候选证据',s.evidence_candidate_count],['抽查原件',s.source_count],['包含汇总指标的原件',s.metric_source_count],['排除的原表条目',s.excluded_count],['检查时间',s.as_of]]);
    group.append(scope,node('p',s.coverage_note || '这里保留盘点原表其余位置的检查记录。尚未归入具体科研项目的工作区单独计数。','rr-note'));
    const form = node('div',undefined,'rr-filter'), label = node('label','搜索全部工作区');
    const input = node('input'); input.type='search'; input.maxLength=160; input.placeholder='路径、服务器、原表行号或抽查文件';
    label.append(input); form.append(label);
    const status = node('p',undefined,'rr-meta'); status.setAttribute('role','status');
    const list = node('div'), controls = node('div',undefined,'rr-links');
    const buttons = [button('上一页工作区',()=>show(page-1),'secondary'),button('下一页工作区',()=>show(page+1),'secondary')];
    controls.append(...buttons); group.append(form,status,list,controls);
    const urls = array(data.urls), inline = array(data.rows), pageSize = 15, cache = new Map();
    let draw = 0, page = 0, timer;
    async function fetchPage(i) {
      const url = safeUrl(urls[i],true);
      if (!url) throw Error('工作区索引地址无效。');
      if (!cache.has(i)) cache.set(i,api(new URL(url)).then(part=>{
        if (!Array.isArray(part.rows)) throw Error('工作区索引结构不完整。');
        return part.rows;
      }).catch(e=>{cache.delete(i);throw e;}));
      return cache.get(i);
    }
    function entry(row) {
      const item = details([row.host && row.host+' 号机', row.path].filter(Boolean).join(' · '));
      item.dataset.workspace = String(row.host) + ':' + row.path;
      const brief = node('span',' · ' + (labels[row.state] || row.state || '待核对') + (present(row.files) ? ' · '+row.files+' 个文件' : ''),'rr-workspace-state');
      item.querySelector('summary').append(brief);
      item.addEventListener('toggle',()=>{
        if (!item.open || item.childElementCount > 1) return;
        item.append(facts([['来源原表',row.refs],['检查状态',labels[row.state] || row.state],['目录数',row.directories],['文件数',row.files],
          ['候选证据',row.evidence_candidates],['跳过的子树',row.excluded_subtrees],['链接目标',row.resolved],['已覆盖的位置',row.covered_by]]));
        for (const source of array(row.sources)) {
          const record = sourceEntry({path:source.relative_path,title:'抽查原件',sha256:source.sha256,date:source.mtime_utc,date_kind:'文件修改时间（UTC）'});
          if (array(source.aggregate_fields).length) record.append(table(['原件字段','汇总值'],source.aggregate_fields,'工作区原件的汇总字段'));
          item.append(record);
        }
        if (!array(row.sources).length) item.append(node('p','该位置未抽取可公开核对的汇总文件。','rr-note'));
      });
      return item;
    }
    async function show(next) {
      if (!group.open) return;
      const epoch = ++draw, query = input.value.trim().toLocaleLowerCase();
      status.textContent = query ? '正在检索全部工作区…' : '正在读取工作区…';
      page = Math.max(0,next);
      let rows = inline, pages;
      try {
        if (urls.length && !query) {
          page = Math.min(page,urls.length-1); pages = urls.length;
          rows = await fetchPage(page);
        } else {
          if (urls.length) {
            rows = [];
            for (let i=0;i<urls.length;i+=3) {
              const part = await Promise.all(urls.slice(i,i+3).map((_,j)=>fetchPage(i+j)));
              if (draw !== epoch) return;
              rows.push(...part.flat());
            }
          }
          if (query) rows = rows.filter(r=>[r.host,r.path,r.resolved,r.covered_by,r.state,labels[r.state],...array(r.refs),
            ...array(r.sources).map(s=>s.relative_path)].some(v=>String(v||'').toLocaleLowerCase().includes(query)));
          pages = Math.max(1,Math.ceil(rows.length/pageSize)); page = Math.min(page,pages-1);
          rows = rows.slice(page*pageSize,(page+1)*pageSize);
        }
        if (draw !== epoch) return;
        status.textContent = rows.length ? '第 '+(page+1)+' / '+pages+' 页，本页 '+rows.length+' 处工作区。' : '没有匹配的工作区。';
        list.replaceChildren(...rows.map(entry)); controls.hidden = pages<=1;
        buttons[0].disabled = page===0; buttons[1].disabled = page>=pages-1;
      } catch (e) {
        if (draw !== epoch) return;
        status.textContent='工作区读取失败。'+e.message; controls.hidden=true;
        list.replaceChildren(button('重新读取工作区',()=>show(page),'secondary'));
      }
    }
    controls.hidden = true;
    group.addEventListener('toggle',()=>{ if (group.open) show(page); else draw++; });
    input.oninput = ()=>{draw++;clearTimeout(timer);timer=setTimeout(()=>show(0),150);};
    return group;
  }
  function appendix(host,key,data) {
    const name = sections.find(([id])=>id===key)?.[1];
    if (!name) return false;
    host.append(breadcrumb(),pageTitle(name));
    if (key === 'comparison') {
      host.append(node('p','跨方向只比较证据完备程度，不把不同任务、数据集和指标放在同一排行榜。','rr-note'));
      host.append(table(['研究方向','证据状态','当前阶段','可支持的结论','验证范围与缺口'],
        data.directions.map(d=>[link(d.name,route('direction',d.id)),evidenceBadge(d), d.stage, d.conclusion,
          [d.evidence_note,d.reliability,...array(d.gaps)]]),'跨方向验证进展'));
    } else if (key === 'assets') {
      for (const row of array(data.assets)) {
        const b = node('article',undefined,'rr-entry');
        b.append(node('small',row.type,'rr-meta'),node('h3',row.name),facts([['可复用状态',row.status],['资产说明',row.detail],['服务器',row.host],['资产路径',row.path],['登记日期',row.date]]));
        projectLinks(b,row.project_ids); cite(b,row.source_ids); host.append(b);
      }
      if (!array(data.assets).length) host.append(node('p','当前没有经核实的可复用成果资产。'));
    } else if (key === 'issues') {
      const conflicts = section('不同来源的冲突');
      const unassigned = c=>!array(c.project_ids).length && (array(c.related_project_ids).length || String(c.title).startsWith('待归属'));
      const rows = array(data.conflicts).filter(c=>!unassigned(c));
      rows.forEach(c=>item(conflicts,c));
      if (!rows.length) conflicts.append(node('p','本次审阅未登记明确冲突。'));
      host.append(conflicts);
      const observations = array(data.conflicts).filter(unassigned);
      if (observations.length) {
        const block = section('待归属的现场观察');
        observations.forEach(c=>item(block,c)); host.append(block);
      }
      const gaps = section('项目缺口');
      for (const p of data.projects.filter(p=>present(p.gaps))) {
        const block = details(p.name); block.append(bullets(p.gaps),link('查看项目证据',route('project',p.id))); gaps.append(block);
      }
      host.append(gaps);
    } else if (key === 'actions') {
      const ranks = node('ol',undefined,'rr-actions');
      for (const row of array(data.actions)) {
        const li = node('li');
        if (present(row.priority)) li.append(node('small','优先级 ' + valueText(row.priority),'rr-meta'));
        item(li,row); ranks.append(li);
      }
      host.append(ranks);
    } else {
      const scope = section('本次取证范围');
      if (data.provenance?.convention) scope.append(node('p',data.provenance.convention));
      const totals = data.scope?.totals;
      if (totals) scope.append(facts([['登记路径',totals.root_count],['成功扫描',totals.scanned_roots],['未找到的路径',totals.missing_roots],['扫描文件',totals.files],['扫描目录',totals.directories],['索引来源',totals.source_count],['已核实来源',totals.verified_sources],['汇总原表',totals.aggregate_table_count],['保留的原图',totals.figure_count]]));
      for (const note of [data.scope?.coverage_note,data.scope?.reading_note]) if (note) scope.append(node('p',valueText(note)));
      if (data.scope && !data.scope.totals) {
        if (typeof data.scope === 'object' && !Array.isArray(data.scope)) scope.append(facts(Object.entries(data.scope)));
        else scope.append(bullets(data.scope));
      }
      const rootRows = roots=>roots.map(r=>typeof r==='string' ? ['',r,'','',''] : [r.host,r.path,states[r.status] || r.status,r.directories,r.files]);
      const archiveRoots = array(data.scope?.archive_roots);
      const seen = new Set(archiveRoots.map(r=>r.host + ':' + r.path));
      const rootGroups = [['团队进度原目录',archiveRoots], ...array(data.unassigned_inventory).map(g=>['尚未归属具体项目 · ' + g.id,
        array(g.roots).filter(r=>!seen.has(r.host + ':' + r.path))])];
      for (const [label,roots] of rootGroups) if (roots.length) {
        const group = details(label + '（' + roots.length + '）');
        group.append(table(['服务器','路径','状态','目录数','文件数'],rootRows(roots),label)); scope.append(group);
      }
      const changed = array(data.scope?.changed_sources);
      if (changed.length) {
        const group = details('与历史指纹不同的文件（' + changed.length + '）');
        group.append(table(['服务器','登记编号','路径','历史 SHA-256','本次 SHA-256'],changed.map(row=>[row.host,row.id,row.path,row.previous_sha256,row.sha256]),'来源指纹变化'));
        scope.append(group);
      }
      const evidenceZip = link('下载完整证据索引','api/research-results/evidence.zip');
      evidenceZip.download = '';
      const sourceActions = nav(['查看项目盘点原表','#team?section=inventory'],['查阅历史方法索引','direction-methods']);
      sourceActions.append(evidenceZip); scope.append(sourceActions);
      host.append(scope);
      if (data.discovery) host.append(discoveryIndex(data.discovery));
      const sourceList = section('可定位的原始来源');
      sourceBrowser(sourceList,data.sources);
      host.append(sourceList);
    }
    return true;
  }
  async function open(params) {
    const host = $('research-results'), status = $('results-live');
    const here = location.hash;
    if (!catalog) {
      host.replaceChildren(); status.textContent = '正在读取成果总结与证据…';
      try {
        pending ||= api('/api/research-results');
        const [data, edits] = await Promise.all([pending,api('/api/research-results/management').catch(()=>null)]);
        management=edits && edits.catalogue_revision===data.revision ? edits : null;
        if (![data.directions,data.projects,data.sources].every(Array.isArray)) throw Error('成果总结结构不完整。');
        catalog = {data,directions:indexed(data.directions),projects:indexed(data.projects),sources:indexed(data.sources)};
      } catch (e) {
        pending = null;
        if (location.hash === here) {
          status.textContent = '成果总结读取失败。' + e.message;
          host.replaceChildren(button('重新读取',()=>open(params),'secondary'));
        }
        return;
      }
    }
    if (location.hash !== here) return;
    const data = catalog.data;
    status.textContent = ''; host.replaceChildren();
    const project = params.get('project'), direction = params.get('direction'), key = params.get('section');
    if (project && catalog.projects.has(project)) {
      const current = catalog.projects.get(project);
      if (current.detail_url) {
        try {
          status.textContent = '正在读取该项目的原始图表和来源…';
          await loadEvidence(current);
        } catch (e) {
          if (location.hash !== here) return;
          status.textContent = '项目原始证据读取失败。' + e.message;
          host.append(button('重新读取项目证据',()=>open(params),'secondary'));
          projectView(host,current,false); return;
        }
        if (location.hash !== here) return;
        status.textContent = '';
      }
      projectView(host,current);
    }
    else if (direction && catalog.directions.has(direction)) directionView(host,catalog.directions.get(direction));
    else if (key === 'directions') directionOverview(host,data);
    else if (key && appendix(host,key,data)) { /* Rendered the linked appendix. */ }
    else if (project || direction || key) host.append(breadcrumb(),pageTitle('没有找到对应的成果记录'));
    else home(host,data);
    if (project || direction || key) {
      const title = host.querySelector('h2');
      if (title) {
        const resultId = params.get('result');
        const result = project && resultId && Array.from(host.querySelectorAll('.rr-result')).find(card=>card.dataset.result===resultId);
        const target = result?.querySelector('h4') || title;
        target.tabIndex = -1;
        target.focus({preventScroll:true});
        (result || $('view-research')).scrollIntoView({block:'start'});
        document.title = target.textContent + ' · 成果管理';
      }
    }
  }
  return {open};
})();
