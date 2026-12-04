'use strict';

/* Laboratory ELN views. All source text is inserted as text, never as markup. */
const labELN = (() => {
  const filterKeys = ['direction', 'project', 'owner', 'status', 'from', 'to'];
  const statusLabels = {
    historical_result: '历史结果', finished: '已完成', completed: '已完成', running: '运行中',
    failed: '失败', blocked: '受阻', review: '待复核', needs_review: '待复核',
  };
  const fieldLabels = {
    name: '名称', owner: '负责人', collaborators: '协作者', question: '科学问题',
    hypothesis: '假设', purpose: '目的', started_at: '开始时间', completed_at: '完成时间',
    evidence_at: '证据时间', date_kind: '时间口径', source: '来源', version: '版本',
    path: '路径', time_range: '时间范围', sample_size: '样本量', inclusion: '纳入标准',
    exclusion: '排除标准', split: '数据划分', preprocessing: '预处理', features: '特征',
    scripts: '脚本', checksum: '校验值', dvc: 'DVC', baseline: '基线', groups: '分组',
    params: '参数', model: '模型', seeds: '随机种子', repeats: '重复次数', metrics: '评估指标',
    success: '成功判据', stop: '停止条件', comparison: '比较方案', protocol: '比较协议',
    code: '代码', environment: '环境', workflow: '工作流', hardware: '硬件', command: '命令',
    log: '日志', error: '错误', resource: '资源', run_number: '运行序号', run_id: 'MLflow Run ID',
    run_url: 'MLflow 运行地址', tracking_uri: 'Tracking URI', statistics: '统计结果',
    comparisons: '比较记录', best: '最佳记录', metric_text: '指标原文', conclusion: '结论',
    supports: '支持', does_not_support: '不支持', robustness: '稳健性', negative: '负结果',
    anomalies: '异常', limitations: '局限', risks: '风险', review: '复核', next: '下一步',
  };
  let serial = 0;
  let notebookProjects = [];

  const rows = (value, keys = ['items', 'records', 'experiments', 'projects', 'pairs', 'rows']) => {
    if (Array.isArray(value)) return value;
    if (!value || typeof value !== 'object') return [];
    for (const key of keys) if (Array.isArray(value[key])) return value[key];
    return [];
  };
  const list = value => Array.isArray(value) ? value : value === null || value === undefined || value === '' ? [] : [value];
  const text = value => value === null || value === undefined || value === '' ? '未记录' :
    typeof value === 'object' ? JSON.stringify(value) : String(value);
  const idOf = value => typeof value === 'string' ? value : value?.id || value?.experiment_id || value?.project_id || value?.source_id;
  const experimentId = value => typeof value === 'string' ? value : value?.experiment_id || value?.id || value?.experiment?.id;
  const projectId = value => typeof value === 'string' ? value : value?.project_id || value?.id || value?.project?.id;
  const experimentHref = id => '#notebooks?' + new URLSearchParams({experiment: id});
  const projectHref = id => '#notebooks?' + new URLSearchParams({project: id, view: 'project'});
  const statusName = value => statusLabels[String(value || '').toLowerCase()] || text(value);
  const statusTone = value => {
    const state = String(value || '').toLowerCase();
    if (/fail|blocked|error|killed|失败|受阻|异常/.test(state)) return 'danger';
    if (/review|unknown|pending|历史|待复核|缺失/.test(state)) return 'warning';
    if (/finish|complete|success|已完成/.test(state)) return 'success';
    if (/run|进行|运行/.test(state)) return 'running';
    return 'neutral';
  };
  function badge(value) {
    return node('span', statusName(value), 'eln-status eln-status-' + statusTone(value));
  }
  function readableTime(value) {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString('zh-CN', {hour12: false, timeZone: config?.timezone || 'Asia/Shanghai'});
  }
  function recordTime(experiment) {
    const times = experiment?.basic?.times || {};
    return times.completed_at || times.started_at || times.evidence_at || '';
  }
  function byRecent(left, right) {
    return String(recordTime(right)).localeCompare(String(recordTime(left)));
  }
  function safeUrl(value) {
    if (!value) return null;
    try {
      const url = new URL(value, location.href);
      if (!['http:', 'https:'].includes(url.protocol)) return null;
      return url.href;
    } catch { return null; }
  }
  function externalLink(label, value, className = 'text-link') {
    const href = safeUrl(value);
    if (!href) return node('span', text(value), 'eln-unavailable');
    const link = node('a', label, className);
    link.href = href;
    if (new URL(href).origin !== location.origin) {
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
    }
    return link;
  }
  function sourceHref(source) {
    const id = source?.source_id || source?.id;
    const local = source?.availability ? source.availability === 'local_original' : Boolean(source?.local_path);
    return id && local ? 'api/eln/evidence/' + encodeURIComponent(id) : null;
  }
  function sourceLink(source, label = '查看本地原件') {
    const href = sourceHref(source);
    if (!href) return null;
    const link = node('a', label, 'text-link');
    link.href = href;
    return link;
  }
  function panel(title, className = '') {
    const section = node('section', undefined, 'panel eln-panel ' + className.trim());
    const header = node('header', undefined, 'eln-panel-heading');
    header.append(node('h2', title));
    section.append(header);
    return section;
  }
  function empty(message) {
    return node('p', message, 'muted eln-empty');
  }
  function definition(entries, className = 'eln-facts') {
    const dl = node('dl', undefined, className);
    for (const [label, value] of entries) {
      const group = node('div');
      const dd = node('dd');
      dd.append(valueNode(value));
      group.append(node('dt', label), dd);
      dl.append(group);
    }
    return dl;
  }
  function valueNode(value, depth = 0) {
    if (value === null || value === undefined || value === '') return node('span', '未记录', 'muted');
    if (typeof value !== 'object') return node('span', String(value));
    if (depth >= 3) return node('span', JSON.stringify(value));
    if (Array.isArray(value)) {
      if (!value.length) return node('span', '未记录', 'muted');
      const ul = node('ul', undefined, 'eln-value-list');
      for (const item of value) {
        const li = node('li');
        li.append(valueNode(item, depth + 1));
        ul.append(li);
      }
      return ul;
    }
    const entries = Object.entries(value);
    if (!entries.length) return node('span', '未记录', 'muted');
    return definition(entries.map(([key, val]) => [fieldLabels[key] || key, val]), 'eln-nested-facts');
  }
  function fieldsPanel(title, object, labels = fieldLabels) {
    const section = panel(title);
    const entries = Object.entries(object || {}).filter(([key]) => !['mlflow', 'times', 'project', 'experiment'].includes(key));
    if (!entries.length) section.append(empty('当前记录未登记此部分。'));
    else section.append(definition(entries.map(([key, value]) => [labels[key] || key, value])));
    return section;
  }
  function metricCards(experiment) {
    const metrics = rows(experiment?.results?.metrics);
    const wrap = node('div', undefined, 'eln-metric-wrap');
    if (!metrics.length) {
      wrap.append(empty(experiment?.results?.metric_text ? '指标仅以原文记录，未转换为数值。' : '当前实验未记录结构化指标。'));
    } else {
      const dl = node('dl', undefined, 'eln-metric-cards');
      for (const metric of metrics) {
        const card = node('div');
        const name = metric?.name || metric?.label || metric?.metric || '未命名指标';
        const dt = node('dt', text(name));
        const meta = [metric?.unit, metric?.aggregation].filter(value => value !== null && value !== undefined && value !== '');
        if (meta.length) dt.append(node('small', meta.join(' · ')));
        const value = metric && typeof metric === 'object' && Object.hasOwn(metric, 'value') ? metric.value : metric;
        const dd = node('dd', text(value));
        if (value !== null && value !== undefined) dd.title = text(value);
        card.append(dt, dd);
        dl.append(card);
      }
      wrap.append(dl);
    }
    if (experiment?.results?.metric_text) {
      const prose = node('p', undefined, 'eln-metric-prose');
      prose.append(node('strong', '指标原文：'), node('span', experiment.results.metric_text));
      wrap.append(prose);
    }
    return wrap;
  }
  function resultTable(raw) {
    if (typeof raw === 'string') {
      const wrap = node('div');
      const href = safeUrl(raw);
      if (href) wrap.append(externalLink('打开结果表', href));
      else wrap.append(node('p', raw));
      return wrap;
    }
    let columns = raw?.columns;
    let body = raw?.rows || raw?.data;
    if (Array.isArray(raw)) body = raw;
    if (!Array.isArray(body) && raw && typeof raw === 'object') return valueNode(raw);
    if (!Array.isArray(body) || !body.length) return empty('结果表已登记，但没有可展示的行。');
    if (!Array.isArray(columns)) {
      if (body.every(row => Array.isArray(row))) columns = Array.from({length: Math.max(...body.map(row => row.length))}, (_, i) => '列 ' + (i + 1));
      else columns = [...new Set(body.flatMap(row => row && typeof row === 'object' ? Object.keys(row) : []))];
    }
    columns = columns.map(column => typeof column === 'object' ? column.name || column.key || column.label : column);
    const scroll = node('div', undefined, 'eln-table-scroll');
    scroll.tabIndex = 0;
    scroll.setAttribute('role', 'region');
    scroll.setAttribute('aria-label', raw?.name || raw?.title || '实验结果表，可横向滚动');
    const table = node('table', undefined, 'eln-table');
    const head = table.createTHead().insertRow();
    for (const column of columns) {
      const th = node('th', text(column));
      th.scope = 'col';
      head.append(th);
    }
    const tbody = table.createTBody();
    for (const rawRow of body) {
      const tr = tbody.insertRow();
      for (let i = 0; i < columns.length; i++) {
        const value = Array.isArray(rawRow) ? rawRow[i] : rawRow && typeof rawRow === 'object' ? rawRow[columns[i]] : i === 0 ? rawRow : null;
        tr.insertCell().append(valueNode(value));
      }
    }
    scroll.append(table);
    return scroll;
  }
  function tablesBlock(experiment) {
    const wrap = node('div', undefined, 'eln-stack');
    const tables = rows(experiment?.results?.tables);
    if (!tables.length) wrap.append(empty('当前实验未登记结果表。'));
    for (const [index, table] of tables.entries()) {
      const card = node('article', undefined, 'eln-result-table');
      card.append(node('h3', table?.name || table?.title || '结果表 ' + (index + 1)), resultTable(table));
      const link = sourceLink(table);
      if (link) card.append(link);
      wrap.append(card);
    }
    return wrap;
  }
  function artifactCard(artifact, index, context = {}) {
    const card = node('article', undefined, 'eln-artifact');
    const heading = node('div');
    heading.append(node('h3', artifact?.name || artifact?.title || artifact?.path || '产物 ' + (index + 1)));
    if (artifact?.kind || artifact?.type) heading.append(badge(artifact.kind || artifact.type));
    card.append(heading);
    const metadata = Object.entries(artifact && typeof artifact === 'object' ? artifact : {path: artifact})
      .filter(([key]) => !['name', 'title'].includes(key));
    if (metadata.length) card.append(definition(metadata.map(([key, value]) => [fieldLabels[key] || key, value]), 'eln-compact-facts'));
    const link = sourceLink(artifact, '打开本地原件');
    if (link) card.append(link);
    if (context.experimentId) {
      const drill = node('a', '查看对应实验', 'text-link');
      drill.href = experimentHref(context.experimentId);
      card.append(drill);
    } else if (context.projectId) {
      const drill = node('a', '查看所属项目', 'text-link');
      drill.href = projectHref(context.projectId);
      card.append(drill);
    }
    return card;
  }
  function artifactsBlock(experiment) {
    const artifacts = rows(experiment?.results?.artifacts);
    if (!artifacts.length) return empty('当前实验未登记产物。');
    const grid = node('div', undefined, 'eln-artifact-grid');
    artifacts.forEach((artifact, index) => grid.append(artifactCard(artifact, index, {experimentId: experiment.id})));
    return grid;
  }
  function experimentOf(ref, data) {
    if (ref?.basic) return ref;
    if (ref?.experiment?.basic) return ref.experiment;
    const id = experimentId(ref);
    return rows(data.experiments).find(item => item.id === id) || (ref && typeof ref === 'object' ? ref : null);
  }
  function projectOf(ref, data) {
    if (ref?.experiment_ids || ref?.physical || ref?.legacy) return ref;
    if (ref?.project?.experiment_ids) return ref.project;
    const id = projectId(ref);
    return rows(data.projects).find(item => item.id === id) || (ref && typeof ref === 'object' ? ref : null);
  }
  function experimentLink(experiment, fallback = '未命名实验') {
    const id = experiment?.id || experimentId(experiment);
    const link = node('a', experiment?.basic?.name || experiment?.name || id || fallback);
    if (id) link.href = experimentHref(id);
    return link;
  }
  function projectLink(project) {
    const id = project?.id || projectId(project);
    const link = node('a', project?.name || id || '未命名项目');
    if (id) link.href = projectHref(id);
    return link;
  }
  function experimentRow(ref, data) {
    const experiment = experimentOf(ref, data) || {};
    const id = experiment.id || experimentId(ref);
    const project = rows(data.projects).find(item => item.id === (experiment.project_id || experiment.basic?.project?.id || ref?.project_id));
    const row = node('article', undefined, 'eln-record-row');
    const main = node('div', undefined, 'eln-record-main');
    const title = node('h3');
    title.append(experimentLink({...experiment, id}));
    const meta = [project?.name || experiment.basic?.project?.name, experiment.basic?.owner || ref?.owner,
      readableTime(recordTime(experiment) || ref?.updated_at || ref?.date)].filter(Boolean);
    main.append(title, node('p', meta.join(' · ') || '记录归属与时间未完整登记', 'eln-record-meta'));
    const conclusion = experiment.interpretation?.conclusion || ref?.conclusion || experiment.results?.metric_text;
    if (conclusion) main.append(node('p', text(conclusion), 'eln-record-summary'));
    row.append(main, badge(experiment.basic?.status || ref?.status));
    return row;
  }
  function recordSection(title, records, data, id, emptyText) {
    const section = panel(title);
    section.id = id;
    const items = rows(records);
    if (!items.length) section.append(empty(emptyText));
    else {
      const listNode = node('div', undefined, 'eln-record-list');
      items.forEach(item => listNode.append(experimentRow(item, data)));
      section.append(listNode);
    }
    return section;
  }
  function summaryCard(label, value, target) {
    const button = node('button', undefined, 'eln-summary-card');
    button.type = 'button';
    button.append(node('span', label), node('strong', Number.isFinite(Number(value)) ? Number(value).toLocaleString('zh-CN') : text(value)));
    button.addEventListener('click', () => document.getElementById(target)?.scrollIntoView({block: 'start', behavior: 'smooth'}));
    return button;
  }
  function countOf(value, fallback = 0) {
    if (typeof value === 'number') return value;
    if (Array.isArray(value)) return value.length;
    if (value && typeof value === 'object') return value.count ?? value.total ?? (rows(value).length || fallback);
    return fallback;
  }
  function filteredQuery(params) {
    const query = new URLSearchParams();
    for (const key of filterKeys) if (params.get(key)) query.set(key, params.get(key));
    return query;
  }
  function filterOptions(filters, key, values) {
    const configured = filters?.[key] || filters?.[key + 's'];
    if (Array.isArray(configured)) return configured;
    if (Array.isArray(values)) return values;
    return [];
  }
  function optionValues(items) {
    return items.map(item => {
      if (typeof item === 'string') return {id: item, name: item};
      return {id: item.id || item.value || item.name, name: item.name || item.label || item.title || item.id || item.value};
    }).filter(item => item.id);
  }
  function filterField(labelText, key, params, items, type = 'select') {
    const label = node('label', labelText);
    let input;
    if (type === 'date') {
      input = node('input');
      input.type = 'date';
      input.value = params.get(key) || '';
    } else {
      input = node('select');
      input.append(new Option('全部', ''));
      for (const item of optionValues(items)) input.append(new Option(item.name, item.id));
      input.value = params.get(key) || '';
      if (input.value !== (params.get(key) || '')) input.value = '';
    }
    input.name = key;
    input.id = 'eln-filter-' + key;
    label.append(input);
    return label;
  }
  function filtersPanel(params, data) {
    const form = node('form', undefined, 'panel eln-filters');
    form.setAttribute('aria-label', 'ELN 总览筛选');
    const projects = rows(data.projects);
    const experiments = rows(data.experiments);
    const filters = data.filters || {};
    const owners = filterOptions(filters, 'owner', [...new Set([...projects.flatMap(project => list(project.owners)), ...experiments.map(item => item.basic?.owner)].filter(Boolean))]);
    const statuses = filterOptions(filters, 'status', [...new Set(experiments.map(item => item.basic?.status).filter(Boolean))]);
    const directions = filterOptions(filters, 'direction', rows(data.index?.directions));
    form.append(
      filterField('研究方向', 'direction', params, directions),
      filterField('项目', 'project', params, projects),
      filterField('负责人', 'owner', params, owners),
      filterField('状态', 'status', params, statuses),
      filterField('开始日期', 'from', params, [], 'date'),
      filterField('结束日期', 'to', params, [], 'date'),
    );
    const actions = node('div', undefined, 'eln-filter-actions');
    const apply = node('button', '应用筛选', 'primary');
    apply.type = 'submit';
    const reset = node('a', '清除筛选', 'secondary');
    reset.href = '#notebooks';
    actions.append(apply, reset);
    const exportJson = node('a', '导出 JSON', 'secondary');
    const exportCsv = node('a', '导出 CSV', 'secondary');
    const query = filteredQuery(params).toString();
    exportJson.href = 'api/eln/export.json' + (query ? '?' + query : '');
    exportCsv.href = 'api/eln/export.csv' + (query ? '?' + query : '');
    exportJson.download = 'eln.json';
    exportCsv.download = 'eln.csv';
    actions.append(exportJson, exportCsv);
    form.append(actions);
    const applyFilters = event => {
      event.preventDefault();
      const next = new URLSearchParams();
      for (const key of filterKeys) {
        const value = form.elements[key]?.value;
        if (value) next.set(key, value);
      }
      // A bare project parameter is the project permalink; view=overview keeps it as a lab filter.
      if (next.get('project')) next.set('view', 'overview');
      setProgressHash('notebooks' + (next.toString() ? '?' + next : ''));
    };
    form.addEventListener('submit', applyFilters);
    form.addEventListener('change', applyFilters);
    return form;
  }
  function projectGapCount(project, data) {
    const own = list(project.gaps).length + list(project.missing_fields).length;
    const fromExperiments = rows(data.experiments).filter(item => item.project_id === project.id)
      .reduce((sum, item) => sum + list(item.missing_fields).length, 0);
    const report = rows(data.completeness?.experiments).filter(item => item.project_id === project.id)
      .reduce((sum, item) => sum + (Number(item.missing_fields) || 0), 0);
    return own + (fromExperiments || report);
  }
  function gapsPanel(data) {
    const section = panel('缺失较多项目');
    section.id = 'eln-gaps';
    const projects = rows(data.projects).map(project => ({project, count: projectGapCount(project, data)}))
      .filter(item => item.count > 0).sort((a, b) => b.count - a.count).slice(0, 8);
    if (!projects.length) section.append(empty('当前筛选范围未记录项目证据缺口。'));
    else {
      const listNode = node('div', undefined, 'eln-record-list');
      for (const {project, count} of projects) {
        const row = node('article', undefined, 'eln-record-row');
        const main = node('div');
        const title = node('h3');
        title.append(projectLink(project));
        main.append(title, node('p', count + ' 项已登记缺口或缺失字段', 'eln-record-meta'));
        const gap = list(project.gaps)[0] || list(project.missing_fields)[0];
        if (gap) main.append(node('p', text(gap?.reason || gap?.field || gap), 'eln-record-summary'));
        row.append(main, badge('warning'));
        listNode.append(row);
      }
      section.append(listNode);
    }
    return section;
  }
  function assetsPanel(data) {
    const section = panel('可复用资产');
    section.id = 'eln-assets';
    const assets = [];
    for (const project of rows(data.projects)) {
      for (const asset of rows(project.assets)) assets.push({asset, projectId: project.id});
    }
    for (const experiment of rows(data.experiments)) {
      for (const artifact of rows(experiment.results?.artifacts)) assets.push({asset: artifact, experimentId: experiment.id});
    }
    if (!assets.length) section.append(empty('当前筛选范围未登记可复用资产。'));
    else {
      const grid = node('div', undefined, 'eln-artifact-grid');
      assets.slice(0, 12).forEach(({asset, projectId, experimentId}, index) => grid.append(artifactCard(asset, index, {projectId, experimentId})));
      section.append(grid);
      if (assets.length > 12) section.append(node('p', '仅展示前 12 项；其余产物可在各实验详情中查看。', 'muted'));
    }
    return section;
  }
  function limitationsPanel(data) {
    const section = panel('比较冲突与证据限制');
    section.id = 'eln-conflicts';
    const conflicts = rows(data.conflicts, ['conflicts', 'items', 'rows']);
    const pairs = rows(data.incomparable, ['pairs', 'items', 'rows']);
    if (!conflicts.length && !pairs.length) section.append(empty('当前筛选范围未登记来源冲突或不可比实验对。'));
    if (data.incomparable?.note) section.append(node('p', data.incomparable.note, 'eln-warning-note'));
    const listNode = node('div', undefined, 'eln-record-list');
    for (const conflict of conflicts.slice(0, 6)) {
      const item = node('article', undefined, 'eln-record-row eln-record-warning');
      const main = node('div');
      main.append(node('h3', conflict.title || conflict.type || '来源冲突'), node('p', text(conflict.description || conflict.reason || conflict), 'eln-record-summary'));
      item.append(main, badge('review'));
      listNode.append(item);
    }
    for (const pair of pairs.slice(0, 8)) {
      const item = node('article', undefined, 'eln-record-row eln-record-warning');
      const main = node('div');
      const title = node('h3', '不可直接排名');
      const links = node('p', undefined, 'eln-inline-links');
      for (const id of list(pair.experiment_ids)) {
        const experiment = rows(data.experiments).find(candidate => candidate.id === id) || {id};
        links.append(experimentLink(experiment, id), node('span', ' / '));
      }
      const reasons = list(pair.reasons).join('、') || '比较口径未完整对齐';
      main.append(title, links, node('p', reasons, 'eln-record-summary'));
      item.append(main, badge('review'));
      listNode.append(item);
    }
    if (listNode.children.length) section.append(listNode);
    return section;
  }
  function projectsPanel(data) {
    const section = panel('项目清单');
    section.id = 'eln-projects';
    const projects = rows(data.projects);
    if (!projects.length) section.append(empty('当前筛选条件下没有项目记录。'));
    else {
      const grid = node('div', undefined, 'eln-project-grid');
      for (const project of projects) {
        const card = node('article', undefined, 'eln-project-card');
        const title = node('h3');
        title.append(projectLink(project));
        card.append(title, node('p', project.question || project.description || '科学问题未记录', 'eln-record-summary'));
        const meta = node('div', undefined, 'eln-card-meta');
        meta.append(badge(project.stage || project.status), node('span', list(project.owners).join('、') || '负责人未记录'), node('span', list(project.experiment_ids).length + ' 项实验'));
        card.append(meta);
        grid.append(card);
      }
      section.append(grid);
    }
    return section;
  }
  function experimentComparison(first, second) {
    const compare = node('section', undefined, 'eln-compare');
    const firstName = first.basic?.name || first.id, secondName = second.basic?.name || second.id;
    compare.setAttribute('aria-label', '两条实验的对比');
    compare.append(node('h3', '实验对比'));
    const both = [first, second];
    const metricMaps = both.map(row => new Map(rows(row.results?.metrics).filter(m => m?.name).map(m => [m.name, m])));
    const common = [...metricMaps[0].keys()].filter(name => metricMaps[1].has(name));
    const plotLabel = node('label','对比指标'), pick = node('select');
    pick.setAttribute('aria-label','对比指标');
    common.forEach(name => pick.append(new Option(name, name)));
    plotLabel.append(pick);
    if (common.length) compare.append(plotLabel);
    const result = node('p', undefined, 'eln-comparison-verdict');
    result.setAttribute('role', 'status');
    const body = node('div');
    const reasonLabels = {
      no_common_metric:'没有同名的结构化指标', metric_unknown:'指标缺失', metric_value_not_numeric:'指标缺少数值',
      metric_ambiguous:'同名指标有多个读数', dataset_name_unknown:'数据集名称缺失',
      project_mismatch:'项目不同', dataset_name_mismatch:'数据集名称不同', dataset_unknown:'数据集未登记',
      dataset_version_unknown:'数据版本缺失', dataset_version_mismatch:'数据版本不同',
      dataset_split_unknown:'划分缺失', dataset_split_mismatch:'划分不同',
      protocol_unknown:'评估协议缺失', protocol_mismatch:'评估协议不同',
      metric_unit_unknown:'单位缺失', metric_unit_mismatch:'单位不同',
      metric_aggregation_unknown:'汇总方式缺失', metric_aggregation_mismatch:'汇总方式不同',
    };
    let version = 0;
    async function draw() {
      const ticket = ++version, key = pick.value;
      const pairRow = (label, getter) => [label, ...both.map((record, i) => text(getter(record, i)))];
      const protocol = record => record.design?.comparison?.protocol ?? record.design?.comparison;
      const dataset = record => rows(record.datasets).map(d => [d.name, d.version, d.split].map(text).join(' / ')).join('\n');
      const values = [
        pairRow('项目', record => record.project_name || record.project_id),
        pairRow('数据集 / 版本 / 划分', dataset), pairRow('评估协议', protocol),
      ];
      if (key) {
        values.push(pairRow(key, (_, i) => metricMaps[i].get(key).value),
          pairRow('单位 / 汇总方式', (_, i) => [metricMaps[i].get(key).unit, metricMaps[i].get(key).aggregation].map(text).join(' / ')));
      } else values.push(pairRow('指标原文', record => record.results?.metric_text));
      const paramKeys = new Set(both.flatMap(record => Object.keys(record.design?.params || {})));
      for (const name of paramKeys) values.push(pairRow('参数 · ' + name, record => record.design?.params?.[name]));
      body.replaceChildren(resultTable({columns:['字段',firstName,secondName],rows:values}));
      if (!key) {
        result.textContent = '没有同名的结构化指标，可逐项核对原始记录。';
        return;
      }
      result.textContent = '正在核对比较条件…';
      try {
        const check = await api('/api/eln/compare?' + new URLSearchParams({left:first.id,right:second.id,metric:key}));
        if (ticket !== version) return;
        if (check.reasons.length || !Number.isFinite(check.delta)) {
          result.textContent = '仅并列展示。' + check.reasons.map(reason => reasonLabels[reason] || reason).join('、');
        } else {
          const difference = new Intl.NumberFormat('zh-CN',{maximumSignificantDigits:8,signDisplay:'exceptZero'}).format(check.delta);
          result.textContent = '第二项 − 第一项　' + difference + '　·　同数据版本、划分、协议与指标口径';
        }
      } catch (error) {
        if (ticket === version) result.textContent = '比较条件读取失败。' + error.message;
      }
    }
    pick.onchange = draw;
    compare.append(result, body);
    draw();
    return compare;
  }

  function runBrowser(experiments) {
    const section = panel('实验列表', 'eln-run-browser');
    section.id = 'eln-recent';
    const tools = node('div', undefined, 'eln-run-tools');
    const search = node('input');
    search.type = 'search'; search.placeholder = '查找实验名称、编号或项目';
    search.setAttribute('aria-label', '查找实验');
    const selected = new Map();
    const compare = node('button','对比所选实验','secondary'), clear = node('button','清除选择','text-link');
    compare.type = clear.type = 'button';
    compare.disabled = true; clear.hidden = true;
    const members = node('a','成员运行与采集记录','text-link');
    members.href = '#notebooks?view=members';
    tools.append(search, compare, clear, members);
    const scroller = node('div', undefined, 'eln-table-scroll eln-runs-scroll');
    scroller.tabIndex = 0; scroller.setAttribute('role','region'); scroller.setAttribute('aria-label','实验列表');
    const table = node('table',undefined,'eln-table eln-run-table');
    const head = table.createTHead().insertRow();
    for (const label of ['对比','实验记录','状态','指标','项目 / 负责人','证据日期']) {
      const th = node('th',label); th.scope = 'col'; head.append(th);
    }
    const tbody = table.createTBody();
    scroller.append(table);
    const pager = node('footer', undefined, 'eln-run-pager');
    const range = node('span'); range.setAttribute('aria-live','polite');
    const prev = node('button','上一页','secondary'), next = node('button','下一页','secondary');
    prev.type = next.type = 'button';
    const buttons = node('div'); buttons.append(prev,next); pager.append(range,buttons);
    const comparison = node('div');
    const ordered = experiments.slice().sort(byRecent);
    const pageSize = 10;
    let page = 0;
    function syncSelection() {
      clear.hidden = selected.size === 0;
      compare.disabled = selected.size !== 2;
      compare.textContent = selected.size ? '对比所选实验（' + selected.size + '/2）' : '对比所选实验';
      for (const box of tbody.querySelectorAll('input')) box.disabled = selected.size >= 2 && !box.checked;
    }
    function draw() {
      const q = search.value.trim().toLocaleLowerCase();
      const matches = ordered.filter(r => [r.basic?.name,r.id,r.project_name,r.project_id,r.basic?.owner,r.execution?.mlflow?.run_id]
        .some(v => v && String(v).toLocaleLowerCase().includes(q)));
      const start = page * pageSize;
      tbody.replaceChildren();
      for (const record of matches.slice(start,start+pageSize)) {
        const row = tbody.insertRow();
        row.className = 'eln-record-row';
        const check = node('input'); check.type = 'checkbox';
        check.setAttribute('aria-label','选择 ' + (record.basic?.name || record.id)); check.checked = selected.has(record.id);
        check.onchange = () => {
          if (check.checked) selected.set(record.id,record); else selected.delete(record.id);
          comparison.replaceChildren(); syncSelection();
        };
        row.insertCell().append(check);
        const name = row.insertCell();
        name.append(experimentLink(record), node('small',record.execution?.mlflow?.run_id ? 'Run · ' + record.execution.mlflow.run_id :
          record.id,'eln-row-id'));
        row.insertCell().append(badge(record.basic?.status));
        const metric = rows(record.results?.metrics).find(m => m?.name && m.value != null);
        const summary = record.results?.metric_text || record.interpretation?.conclusion;
        const metricCell = row.insertCell();
        if (metric) metricCell.append(node('b', metric.name + '　' + text(metric.value)), node('small',[metric.unit,metric.aggregation].filter(Boolean).join(' · ')));
        else {const snippet = node('span', summary || '—','eln-run-summary'); snippet.title = summary || ''; metricCell.append(snippet);}
        const project = row.insertCell();
        project.append(node('span',record.project_name || record.basic?.project?.name || record.project_id),
          node('small',record.basic?.owner || ''));
        row.insertCell().textContent = record.basic?.times?.evidence_at?.slice(0,10) || '—';
      }
      if (!tbody.rows.length) {
        const cell = tbody.insertRow().insertCell(); cell.colSpan = head.cells.length;
        cell.append(empty(q ? '没有匹配的实验记录。' : '当前筛选条件下没有实验记录。'));
      }
      range.textContent = matches.length ? (start+1)+'–'+Math.min(start+pageSize,matches.length)+' / '+matches.length+' 条实验记录' : '0 条实验记录';
      prev.disabled = page === 0; next.disabled = start+pageSize >= matches.length;
      syncSelection();
    }
    search.oninput = () => {page = 0; draw();};
    prev.onclick = () => {page--; draw();}; next.onclick = () => {page++; draw();};
    clear.onclick = () => {selected.clear(); comparison.replaceChildren(); draw();};
    compare.onclick = () => {comparison.replaceChildren(experimentComparison(...selected.values()));};
    draw();
    section.append(tools, comparison, scroller, pager);
    return section;
  }

  function renderOverview(params, data) {
    const root = node('div', undefined, 'eln-view eln-overview');
    const filters = node('details', undefined, 'eln-filter-drawer');
    filters.open = Boolean(filteredQuery(params).size);
    filters.append(node('summary', '筛选与导出'), filtersPanel(params, data));
    root.append(filters);
    const counts = data.counts || {};
    const cards = node('div', undefined, 'eln-summary-grid');
    cards.append(
      summaryCard('项目', countOf(counts.projects, rows(data.projects).length), 'eln-projects'),
      summaryCard('实验', countOf(counts.experiments, rows(data.experiments).length), 'eln-recent'),
      summaryCard('待复核', countOf(counts.review, rows(data.review).length), 'eln-review'),
      summaryCard('失败 / 受阻', countOf(counts.failed, rows(data.failed).length), 'eln-failed'),
      summaryCard('有缺项的项目', rows(data.projects).filter(project => projectGapCount(project, data) > 0).length, 'eln-gaps'),
    );
    root.append(cards);
    root.append(runBrowser(rows(data.experiments)));
    const columns = node('div', undefined, 'eln-two-columns');
    columns.append(
      recordSection('待复核', data.review, data, 'eln-review', '当前筛选范围没有待复核记录。'),
      recordSection('失败 / 受阻', data.failed, data, 'eln-failed', '当前快照未记录失败实验'),
    );
    root.append(columns, gapsPanel(data), assetsPanel(data), limitationsPanel(data), projectsPanel(data));
    return root;
  }
  function figureUrl(figure) {
    const evidence = sourceHref(figure);
    if (evidence) return evidence;
    return safeUrl(figure?.url || figure?.image_url || figure?.src);
  }
  function figureCard(figure, index) {
    const card = node('figure', undefined, 'eln-figure');
    const title = figure?.title || figure?.name || figure?.path || '原始结果图 ' + (index + 1);
    const url = figureUrl(figure);
    if (url) {
      const image = node('img');
      image.src = url;
      image.alt = title;
      image.loading = 'lazy';
      image.addEventListener('error', () => {
        image.replaceWith(node('p', '原图地址当前无法加载；以下保留来源元数据。', 'eln-warning-note'));
      }, {once: true});
      card.append(image);
    } else card.append(node('p', '本地原件不可用，仅展示原图元数据；不以示意图替代。', 'eln-warning-note'));
    const caption = node('figcaption');
    caption.append(node('strong', title));
    const metadata = Object.entries(figure && typeof figure === 'object' ? figure : {path: figure})
      .filter(([key]) => !['url', 'image_url', 'src', 'local_path'].includes(key));
    if (metadata.length) caption.append(definition(metadata.map(([key, value]) => [fieldLabels[key] || key, value]), 'eln-compact-facts'));
    const link = sourceLink(figure, '下载原始图');
    if (link) caption.append(link);
    card.append(caption);
    return card;
  }
  function physicalPanel(project) {
    const section = panel('真实原图与物理证据');
    const figures = rows(project.physical).flatMap(physical => rows(physical?.figures));
    if (!figures.length) section.append(empty('当前项目未登记可核对的原图。'));
    else {
      const grid = node('div', undefined, 'eln-figure-grid');
      figures.forEach((figure, index) => grid.append(figureCard(figure, index)));
      section.append(grid);
    }
    return section;
  }
  function timelinePanel(experiments) {
    const section = panel('实验时间线');
    const ordered = experiments.slice().sort(byRecent);
    if (!ordered.length) section.append(empty('当前项目未登记实验。'));
    else {
      const timeline = node('ol', undefined, 'eln-timeline');
      for (const experiment of ordered) {
        const item = node('li');
        const marker = node('span', undefined, 'eln-timeline-marker eln-status-' + statusTone(experiment.basic?.status));
        marker.setAttribute('aria-hidden', 'true');
        const body = node('div');
        const heading = node('h3');
        heading.append(experimentLink(experiment));
        body.append(heading, node('time', readableTime(recordTime(experiment)) || '时间未记录'));
        if (experiment.basic?.times?.date_kind) body.append(node('small', experiment.basic.times.date_kind));
        if (experiment.interpretation?.conclusion) body.append(node('p', experiment.interpretation.conclusion));
        item.append(marker, body, badge(experiment.basic?.status));
        timeline.append(item);
      }
      section.append(timeline);
    }
    return section;
  }
  function interpretationPanel(interpretation, title = '结论、限制与下一步') {
    const section = panel(title);
    const order = ['conclusion', 'supports', 'does_not_support', 'robustness', 'negative', 'anomalies', 'limitations', 'risks', 'review', 'next'];
    const entries = order.filter(key => Object.hasOwn(interpretation || {}, key)).map(key => [fieldLabels[key], interpretation[key]]);
    const extra = Object.entries(interpretation || {}).filter(([key]) => !order.includes(key)).map(([key, value]) => [fieldLabels[key] || key, value]);
    section.append(definition([...entries, ...extra], 'eln-interpretation'));
    return section;
  }
  function renderProject(data) {
    const project = data.project || {};
    const experiments = rows(data.experiments).slice().sort(byRecent);
    const latest = experiments[0];
    const legacy = project.legacy || {};
    const root = node('div', undefined, 'eln-view eln-project-view');
    const back = node('a', '← 返回实验室总览', 'text-link');
    back.href = '#notebooks';
    root.append(back);
    const hero = node('section', undefined, 'eln-hero eln-project-hero');
    const copy = node('div');
    copy.append(node('p', [project.id, data.direction?.name || project.direction_id].filter(Boolean).join(' · '), 'eln-eyebrow'), node('h2', project.name || project.id));
    const meta = node('div', undefined, 'eln-card-meta');
    meta.append(badge(project.stage || project.status), node('span', '负责人：' + (list(project.owners).join('、') || '未记录')));
    copy.append(meta, definition([['科学问题', project.question], ['一句话结论', legacy.conclusion || latest?.interpretation?.conclusion]], 'eln-project-question'));
    hero.append(copy);
    root.append(hero, runBrowser(experiments));
    const summary = node('div', undefined, 'eln-two-columns');
    const milestone = panel('状态与里程碑');
    milestone.append(definition([
      ['当前阶段', project.stage || project.status], ['里程碑', legacy.milestones || legacy.milestone || legacy.stage_detail],
      ['实验数量', experiments.length], ['最近证据时间', latest ? recordTime(latest) : null],
    ]));
    const keyResults = panel('最新关键结果');
    if (latest) {
      const title = node('h3');
      title.append(experimentLink(latest));
      keyResults.append(title, metricCards(latest));
    } else keyResults.append(empty('当前项目尚无关键结果记录。'));
    summary.append(milestone, keyResults);
    root.append(summary);
    const reliable = panel('可靠模型与分析');
    const reliableRecords = experiments.filter(experiment => experiment.results?.best || experiment.interpretation?.review);
    if (!legacy.best && !legacy.reliable && !reliableRecords.length) reliable.append(empty('当前项目未登记可靠模型或已复核分析。'));
    else {
      if (legacy.best || legacy.reliable) reliable.append(definition([['最佳模型 / 结果', legacy.best], ['可靠性说明', legacy.reliable]]));
      const listNode = node('div', undefined, 'eln-record-list');
      reliableRecords.forEach(experiment => listNode.append(experimentRow(experiment, {projects: [project], experiments})));
      reliable.append(listNode);
    }
    root.append(reliable, physicalPanel(project));
    const tables = panel('结果表');
    const withTables = experiments.filter(experiment => rows(experiment.results?.tables).length);
    if (!withTables.length) tables.append(empty('当前项目未登记结果表。'));
    else for (const experiment of withTables) {
      const title = node('h3');
      title.append(experimentLink(experiment));
      tables.append(title, tablesBlock(experiment));
    }
    root.append(tables, timelinePanel(experiments));
    const risks = panel('风险、证据缺口与下一步');
    risks.append(definition([
      ['项目风险', legacy.risks || legacy.risk], ['项目缺口', project.gaps],
      ['项目缺失字段', project.missing_fields], ['下一步', legacy.next || latest?.interpretation?.next],
      ['历史限制', legacy.limits],
    ], 'eln-interpretation'));
    root.append(risks);
    return root;
  }
  function datasetsPanel(experiment) {
    const section = panel('数据');
    const datasets = rows(experiment.datasets);
    if (!datasets.length) section.append(empty('当前实验未登记数据集。'));
    else for (const [index, dataset] of datasets.entries()) {
      const card = node('article', undefined, 'eln-dataset');
      card.append(node('h3', dataset.name || '数据集 ' + (index + 1)));
      card.append(definition(Object.entries(dataset).filter(([key]) => key !== 'name').map(([key, value]) => [fieldLabels[key] || key, value])));
      section.append(card);
    }
    return section;
  }
  function evidencePanel(experiment) {
    const section = panel('来源与证据');
    const evidence = rows(experiment.evidence);
    if (!evidence.length) section.append(empty('当前实验未登记来源证据。'));
    else {
      const listNode = node('div', undefined, 'eln-record-list');
      for (const source of evidence) {
        const item = node('article', undefined, 'eln-record-row');
        const main = node('div');
        main.append(node('h3', source.title || source.source_id || source.id || '来源未命名'));
        main.append(definition(Object.entries(source).filter(([key]) => !['title', 'local_path'].includes(key)).map(([key, value]) => [fieldLabels[key] || key, value]), 'eln-compact-facts'));
        const link = sourceLink(source);
        if (link) main.append(link);
        else main.append(node('p', '本地原件不可用，未提供伪造下载入口。', 'eln-warning-note'));
        item.append(main, badge(source.availability || source.status));
        listNode.append(item);
      }
      section.append(listNode);
    }
    return section;
  }
  function missingPanel(experiment) {
    const section = panel('缺失字段');
    const missing = rows(experiment.missing_fields);
    if (!missing.length) section.append(empty('当前记录未列出缺失字段。'));
    else {
      const listNode = node('ul', undefined, 'eln-missing-list');
      for (const field of missing) {
        const item = node('li');
        item.append(node('code', field.field || text(field)), node('span', field.reason ? ' · ' + field.reason : ''));
        listNode.append(item);
      }
      section.append(listNode);
    }
    return section;
  }
  function relatedPanel(experiment, experiments) {
    const section = panel('相关后续实验');
    const currentTime = recordTime(experiment);
    const index = experiments.findIndex(item => item.id === experiment.id);
    const related = experiments.filter((item, itemIndex) => item.id !== experiment.id &&
      ((currentTime && recordTime(item) && String(recordTime(item)).localeCompare(currentTime) >= 0) || (!currentTime && index >= 0 && itemIndex > index)))
      .sort(byRecent).reverse().slice(0, 6);
    if (!related.length) section.append(empty('当前项目未登记时间更晚的相关实验。'));
    else {
      const listNode = node('div', undefined, 'eln-record-list');
      related.forEach(item => listNode.append(experimentRow(item, {experiments, projects: []})));
      section.append(listNode);
    }
    return section;
  }
  function experimentTabs(groups) {
    const wrap = node('div', undefined, 'eln-detail-tabs');
    const tabs = node('div', undefined, 'eln-tabs');
    tabs.setAttribute('role','tablist');
    tabs.setAttribute('aria-label','实验详情');
    const panes = [], buttons = [];
    function select(index) {
      buttons.forEach((button,i) => {
        button.setAttribute('aria-selected', String(i === index));
        button.tabIndex = i === index ? 0 : -1;
        panes[i].hidden = i !== index;
      });
    }
    wrap.append(tabs);
    groups.forEach(([label, ...sections],i) => {
      const button = node('button',label);
      button.type = 'button'; button.id = 'eln-tab-' + i;
      button.setAttribute('role','tab');
      const pane = node('div',undefined,'eln-tab-pane');
      pane.id = 'eln-pane-' + i;
      pane.tabIndex = 0;
      pane.setAttribute('role','tabpanel');
      pane.setAttribute('aria-labelledby', button.id);
      button.setAttribute('aria-controls', pane.id);
      button.onclick = () => select(i);
      button.onkeydown = event => {
        const n = groups.length;
        const targets = {ArrowLeft:(i+n-1)%n,ArrowRight:(i+1)%n,Home:0,End:n-1};
        if (!Object.hasOwn(targets,event.key)) return;
        event.preventDefault();
        select(targets[event.key]);
        buttons[targets[event.key]].focus();
      };
      buttons.push(button); panes.push(pane); tabs.append(button);
      pane.append(...sections.filter(Boolean)); wrap.append(pane);
    });
    select(0);
    return wrap;
  }

  function renderExperiment(data, projectExperiments) {
    const experiment = data.experiment || {};
    const basic = experiment.basic || {};
    const project = data.project || {};
    const root = node('div', undefined, 'eln-view eln-experiment-view');
    const back = node('a', '← 返回项目：' + (project.name || project.id || experiment.project_id || '未记录'), 'text-link');
    if (project.id || experiment.project_id) back.href = projectHref(project.id || experiment.project_id);
    else back.href = '#notebooks';
    root.append(back);
    const hero = node('section', undefined, 'eln-hero');
    const copy = node('div');
    copy.append(node('p', [experiment.id, basic.experiment?.kind].filter(Boolean).join(' · '), 'eln-eyebrow'), node('h2', basic.name || experiment.id));
    const meta = node('div', undefined, 'eln-card-meta');
    meta.append(badge(basic.status), node('span', '负责人：' + (basic.owner || '未记录')), node('span', readableTime(recordTime(experiment)) || '时间未记录'));
    copy.append(meta);
    if (basic.times?.date_kind) copy.append(node('p', basic.times.date_kind, 'eln-snapshot'));
    const links = node('div', undefined, 'eln-hero-actions');
    const mlflow = experiment.execution?.mlflow || {};
    if (mlflow.run_url) links.append(externalLink('在 MLflow 中打开运行 ↗', mlflow.run_url, 'secondary'));
    if (experiment.id) {
      const permalink = node('a', '本实验固定链接', 'secondary');
      permalink.href = experimentHref(experiment.id);
      links.append(permalink);
    }
    if (links.children.length) copy.append(links);
    hero.append(copy);
    root.append(hero);
    const basicPanel = panel('基本信息');
    basicPanel.append(definition([
      ['项目', basic.project?.name || project.name || experiment.project_id], ['实验 ID', experiment.id],
      ['负责人', basic.owner], ['协作者', basic.collaborators], ['科学问题', basic.question],
      ['假设', basic.hypothesis], ['目的', basic.purpose], ['开始时间', readableTime(basic.times?.started_at)],
      ['完成时间', readableTime(basic.times?.completed_at)], ['证据时间', readableTime(basic.times?.evidence_at)],
      ['时间口径', basic.times?.date_kind],
    ]));

    const execution = panel('执行');
    execution.append(definition(Object.entries(experiment.execution || {}).filter(([key]) => key !== 'mlflow').map(([key, value]) => [fieldLabels[key] || key, value])));
    execution.append(definition([
      ['MLflow Run ID', mlflow.run_id], ['MLflow 运行地址', mlflow.run_url], ['Tracking URI', mlflow.tracking_uri],
    ], 'eln-mlflow-facts'));
    if (mlflow.run_url) execution.append(externalLink('打开 MLflow 运行 ↗', mlflow.run_url, 'secondary'));
    const results = panel('指标');
    results.append(metricCards(experiment));
    const tables = panel('结果表');
    tables.append(tablesBlock(experiment));
    const artifacts = panel('产物');
    artifacts.append(artifactsBlock(experiment));
    root.append(experimentTabs([
      ['指标与结论', results, tables, interpretationPanel(experiment.interpretation), relatedPanel(experiment, projectExperiments)],
      ['参数与数据', fieldsPanel('设计参数', experiment.design), datasetsPanel(experiment)],
      ['产物与证据', artifacts, evidencePanel(experiment), missingPanel(experiment), experiment.provenance && fieldsPanel('归档来源', experiment.provenance)],
      ['执行信息', execution, basicPanel],
    ]));
    return root;
  }
  function setSelectors(context, projects, selectedId) {
    const {projectSelect, memberSelect} = context;
    projectSelect.replaceChildren(new Option('实验室总览', ''));
    for (const project of projects) projectSelect.append(new Option(project.name || project.id, project.id));
    projectSelect.value = selectedId || '';
    projectSelect.disabled = false;
    memberSelect.replaceChildren();
    const notebook = notebookProjects.find(project => project.id === selectedId);
    const members = notebook?.members || [];
    memberSelect.append(new Option(selectedId ? '打开成员实验本…' : '先选择项目', ''));
    for (const member of members) memberSelect.append(new Option(member.name || member.id, member.id));
    memberSelect.value = '';
    memberSelect.disabled = !selectedId || !members.length;
    memberSelect.title = selectedId && !members.length ? '该项目没有旧成员本入口；项目 ELN 仍可阅读' : '';
  }
  async function loadNotebookProjects() {
    try {
      const index = await api('/api/notebooks');
      notebookProjects = rows(index.projects);
    } catch { notebookProjects = []; }
  }
  function memberDirectory(projects) {
    const section = panel('成员运行与采集记录','eln-member-directory');
    const back = node('a','返回实验登记','text-link');
    back.href = '#notebooks';
    section.querySelector('header').append(back);
    const search = node('input');
    search.type = 'search'; search.placeholder = '搜索项目、编号或成员'; search.setAttribute('aria-label','搜索成员记录本');
    const listNode = node('div', undefined, 'eln-member-list');
    const all = projects.flatMap(project => (project.members || []).map(member => ({project,member})))
      .sort((a,b) => (b.member.observation_count || 0) - (a.member.observation_count || 0));
    function render() {
      const q = search.value.trim().toLocaleLowerCase();
      const matched = all.filter(({project,member}) => [project.name,project.id,member.name,member.id]
        .some(value => value && String(value).toLocaleLowerCase().includes(q)));
      listNode.replaceChildren();
      for (const {project,member} of matched) {
        const link = node('a',undefined,'eln-member-book');
        link.href = '#notebooks?' + new URLSearchParams({project:project.id,member:member.id});
        link.append(node('strong',project.name || project.id),node('span',member.name || member.id),
          node('small',(member.observation_count || 0).toLocaleString('zh-CN')+' 个已采集目录'));
        listNode.append(link);
      }
      if (!matched.length) listNode.append(empty('没有匹配的成员记录本。'));
    }
    search.oninput = render;
    render();
    section.append(search,listNode);
    return section;
  }

  async function open(params, context) {
    const current = ++serial;
    const alive = () => current === serial && (!context.isCurrent || context.isCurrent());
    const askedExperiment = params.get('experiment');
    const selectedProject = params.get('project');
    const projectView = selectedProject && params.get('view') !== 'overview';
    context.status.textContent = askedExperiment ? '正在读取实验详情…' : projectView ? '正在读取项目 ELN…' : '正在读取实验室 ELN…';
    try {
      if (params.get('view') === 'members') {
        await loadNotebookProjects();
        if (!alive()) return;
        context.workspace.replaceChildren(memberDirectory(notebookProjects));
        setSelectors(context, notebookProjects, '');
        context.status.textContent = '选择成员记录本，查看 MLflow 运行、采集曲线和实验手记。';
        return;
      }
      if (askedExperiment) {
        const [data] = await Promise.all([api('/api/eln/experiments/' + encodeURIComponent(askedExperiment)), loadNotebookProjects()]);
        if (!alive()) return;
        const projectId = data.project?.id || data.experiment?.project_id;
        let related = [];
        let catalog = data.project ? [data.project] : [];
        if (projectId) {
          try {
            const [projectData, index] = await Promise.all([api('/api/eln/projects/' + encodeURIComponent(projectId)), api('/api/eln?view=compact')]);
            if (!alive()) return;
            related = rows(projectData.experiments);
            catalog = rows(index.projects).length ? rows(index.projects) : catalog;
          } catch { /* The experiment remains readable when related records are unavailable. */ }
        }
        setSelectors(context, catalog, projectId);
        context.workspace.replaceChildren(renderExperiment(data, related));
        context.status.textContent = '实验 1 项 · 关联实验 ' + related.length + ' 项 · 缺失字段 ' + rows(data.experiment?.missing_fields).length + ' 项';
        return;
      }
      if (projectView) {
        const [data, index] = await Promise.all([
          api('/api/eln/projects/' + encodeURIComponent(selectedProject)), api('/api/eln?view=compact'), loadNotebookProjects(),
        ]);
        if (!alive()) return;
        setSelectors(context, rows(index.projects).length ? rows(index.projects) : [data.project], selectedProject);
        context.workspace.replaceChildren(renderProject(data));
        context.status.textContent = '项目 1 项 · 实验 ' + rows(data.experiments).length + ' 项 · 原图 ' + rows(data.project?.physical).reduce((sum, item) => sum + rows(item?.figures).length, 0) + ' 张';
        return;
      }
      const query = filteredQuery(params);
      query.set('view', 'compact');
      const [data] = await Promise.all([api('/api/eln?' + query), loadNotebookProjects()]);
      if (!alive()) return;
      setSelectors(context, rows(data.projects), '');
      context.workspace.replaceChildren(renderOverview(params, data));
      context.status.textContent = [data.index?.source_as_of && '登记截至 ' + data.index.source_as_of, '按证据日期排列'].filter(Boolean).join(' · ');
    } catch (error) {
      if (!alive()) return;
      context.status.textContent = '实验登记读取失败。' + error.message;
      if (!askedExperiment && !projectView && error.status === 404) {
        await loadNotebookProjects();
        if (!alive()) return;
        setSelectors(context, notebookProjects, '');
        context.workspace.replaceChildren(memberDirectory(notebookProjects));
      } else {
        const link = node('a', '查看成员运行与采集记录', 'text-link');
        link.href = '#notebooks?view=members';
        context.workspace.replaceChildren(link);
      }
    }
  }
  return {open};
})();
