'use strict';

const projectNotebooks = (() => {
  const byId = id => document.getElementById(id);
  const workspace = byId('notebook-workspace');
  const status = byId('notebook-status');
  const projectSelect = byId('notebook-project'), memberSelect = byId('notebook-member');
  const drafts = new Map();
  let projects, version = 0;

  function route(project, member) {
    const params = new URLSearchParams({project});
    if (member) params.set('member', member);
    location.hash = 'notebooks?' + params;
  }
  projectSelect.onchange = () => route(projectSelect.value);
  memberSelect.onchange = () => route(projectSelect.value, memberSelect.value);
  byId('notebook-refresh').onclick = () => open(new URLSearchParams(location.hash.split('?')[1]), true);

  function options(select, rows, selected, placeholder) {
    select.replaceChildren();
    if (placeholder) select.append(new Option(placeholder, ''));
    for (const row of rows) select.append(new Option(row.name || row.id, row.id));
    select.value = selected || '';
    select.disabled = !rows.length;
  }
  function section(title) {
    const box = node('section', undefined, 'panel notebook-section');
    box.append(node('h2', title));
    return box;
  }
  function readableTime(value) {
    if (value === undefined || value === null || value === '') return '';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('zh-CN', {hour12:false});
  }
  const statusNames = {FINISHED:'已完成', RUNNING:'运行中', FAILED:'失败', KILLED:'已终止', SCHEDULED:'待运行'};
  const fields = [['question','研究问题'], ['method','方法与配置'], ['result','结果与证据'], ['next_step','下一步']];
  function noteList(entries) {
    const list = section('实验条目');
    if (!entries.length) list.append(node('p', '本记录本还没有实验条目。', 'muted'));
    for (const entry of entries) {
      const item = node('details', undefined, 'notebook-entry');
      const label = node('summary');
      label.append(node('strong', entry.title), node('time', readableTime(entry.created_at)));
      item.append(label);
      const dl = node('dl');
      for (const [key, title] of [...fields, ['run_id','关联运行 ID']]) {
        if (entry[key]) dl.append(node('dt', title), node('dd', entry[key]));
      }
      item.append(dl);
      list.append(item);
    }
    return list;
  }
  function entryEditor(path, data, reload) {
    const panel = node('details', undefined, 'panel notebook-editor');
    const summary = node('summary', '新增实验条目');
    const form = node('form');
    const draft = drafts.get(path) || {};
    panel.open = Boolean(drafts.has(path));
    const inputs = {};
    for (const [key, title] of [['title','实验标题'], ...fields]) {
      const label = node('label', title);
      const input = node(key === 'title' ? 'input' : 'textarea');
      input.name = key; input.value = draft[key] || '';
      input.required = key === 'title'; input.maxLength = key === 'title' ? 180 : 8000;
      if (key !== 'title') input.rows = 2;
      label.append(input); form.append(label); inputs[key] = input;
    }
    const runLabel = node('label', '关联 MLflow 运行');
    const run = node('select'); run.name = 'run_id';
    run.append(new Option('不关联运行', ''));
    for (const item of data.runs) run.append(new Option(item.name + ' · ' + item.id, item.id));
    if (draft.run_id && !data.runs.some(item => item.id === draft.run_id)) run.append(new Option(draft.run_id, draft.run_id));
    run.value = draft.run_id || ''; inputs.run_id = run; runLabel.append(run); form.append(runLabel);
    const feedback = node('p', '', 'workspace-status'); feedback.setAttribute('role','status');
    const save = node('button', '保存条目', 'primary'); save.type = 'submit';
    form.append(save, feedback); panel.append(summary, form);
    const read = () => Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.value.trim()]));
    form.addEventListener('input', () => drafts.set(path, read()));
    form.onsubmit = async event => {
      event.preventDefault();
      if (save.disabled) return;
      const values = read();
      if (!values.title || !fields.some(([key]) => values[key])) {
        feedback.textContent = '请填写实验标题和至少一项实验内容。'; return;
      }
      const previous = drafts.get(path);
      const request_id = previous?.request_id || Array.from(crypto.getRandomValues(new Uint8Array(16)), n=>n.toString(16).padStart(2,'0')).join('');
      drafts.set(path, {...values, request_id});
      save.disabled = true;
      for (const input of Object.values(inputs)) input.disabled = true;
      feedback.textContent = '正在保存条目…';
      try {
        await api(path + '/entries', {method:'POST', headers:{'Content-Type':'application/json','X-Requested-With':'ResearchWeekly'}, body:JSON.stringify({...values, request_id})});
        drafts.delete(path);
        if (panel.isConnected && !byId('view-notebooks').hidden) { toast('已保存实验条目。'); await reload(); }
      } catch (error) {
        feedback.textContent = error.message;
      } finally {
        save.disabled = false;
        for (const input of Object.values(inputs)) input.disabled = false;
      }
    };
    return panel;
  }
  function numeric(value) { return typeof value === 'number' && Number.isFinite(value); }
  function display(value) {
    if (value === '' || value === undefined || value === null) return '未记录';
    if (typeof value === 'object') return JSON.stringify(value);
    return String(value);
  }
  function compareTable(runs) {
    const table = node('table', undefined, 'run-table');
    const header = table.createTHead().insertRow();
    for (const label of ['字段', ...runs.map(r => r.name || r.id)]) {
      const th = node('th', label); th.scope = 'col'; header.append(th);
    }
    const body = table.createTBody();
    function row(label, get) {
      const tr = body.insertRow();
      const th = node('th', label); th.scope = 'row'; tr.append(th);
      for (const run of runs) tr.insertCell().textContent = display(get(run));
    }
    row('运行 ID', r => r.id);
    row('状态', r => statusNames[r.status] || r.status);
    row('开始时间', r => readableTime(r.start_time));
    row('结束时间', r => readableTime(r.end_time));
    row('Git 提交', r => r.git_commit);
    row('工作区改动', r => r.git_dirty === true || r.git_dirty === 'true' ? '有未提交改动' : r.git_dirty === false || r.git_dirty === 'false' ? '干净' : undefined);
    row('数据版本', r => r.data_version);
    for (const [key, label] of [['metrics','指标'],['params','参数']]) {
      const names = new Set(runs.flatMap(r => Object.keys(r[key] || {})));
      for (const name of [...names].sort()) row(label + ' · ' + name, r => r[key]?.[name]);
    }
    return table;
  }
  function historyChart(container, metric, series) {
    const points = series.flatMap(s => s.points);
    if (!points.length) return;
    const w = Math.max(220, Math.min(container.clientWidth || 620, 820)), h = 195, left = 50, right = 18, top = 14, bottom = 42;
    const range = (values, padding) => {
      const [min, max] = d3.extent(values);
      return min === max ? [min - padding, max + padding] : [min, max];
    };
    const x = d3.scaleLinear().domain(range(points.map(p => p.step), 1)).range([left,w-right]);
    const y = d3.scaleLinear().domain(range(points.map(p => p.value), Math.max(Math.abs(points[0].value) * .05, .001))).nice().range([h-bottom,top]);
    const label = metric + ' 随训练步数的变化';
    const svg = d3.create('svg').attr('viewBox', '0 0 ' + w + ' ' + h).attr('role','img').attr('aria-label', label);
    svg.append('title').text(label);
    svg.append('g').attr('class','run-axis').attr('transform','translate(0,' + (h-bottom) + ')').call(d3.axisBottom(x).ticks(w < 350 ? 3 : 5).tickFormat(d3.format('~g')));
    svg.append('g').attr('class','run-axis').attr('transform','translate(' + left + ',0)').call(d3.axisLeft(y).ticks(4).tickFormat(d3.format('.3~g')));
    svg.append('text').attr('x', w-right).attr('y', h-4).attr('text-anchor','end').attr('class','run-axis-label').text('训练步数');
    const legend = node('div', undefined, 'run-legend');
    for (const [i,item] of series.entries()) {
      if (!item.points.length) continue;
      const color = i ? '#ad551e' : '#205594';
      const sorted = item.points.slice().sort((a,b) => a.step-b.step || a.timestamp-b.timestamp);
      svg.append('path').datum(sorted).attr('d', d3.line().x(p=>x(p.step)).y(p=>y(p.value)))
        .attr('fill','none').attr('stroke',color).attr('stroke-width',2.2).attr('stroke-dasharray',i?'6 3':null);
      if (sorted.length === 1) svg.append('circle').attr('cx',x(sorted[0].step)).attr('cy',y(sorted[0].value)).attr('r',4).attr('fill',color);
      legend.append(node('span', item.name, i ? 'compare-b' : 'compare-a'));
    }
    container.append(svg.node(), legend);
    const detail = node('details', undefined, 'run-values');
    detail.append(node('summary','查看指标数据点'));
    const table = node('table', undefined, 'run-table');
    const tr = table.createTHead().insertRow();
    for (const title of ['运行','训练步数','数值']) tr.append(node('th',title));
    detail.addEventListener('toggle', () => {
      if (!detail.open || table.tBodies.length) return;
      const body = table.createTBody();
      for (const item of series) for (const point of item.points) {
        const row = body.insertRow();
        for (const value of [item.name,point.step,point.value]) row.insertCell().textContent = value;
      }
    });
    detail.append(table); container.append(detail);
  }
  const trackingNotes = {
    not_configured:'尚未配置 MLflow 服务。', unavailable:'MLflow 服务暂时无法读取，可稍后刷新。',
    no_experiment:'此记录本尚无关联的 MLflow 实验。',
  };
  function artifactFolder(runPath, directory, title) {
    const details = node('details',undefined,'run-files'), body = node('div');
    details.append(node('summary',title),body);
    let loaded = false, busy = false;
    details.addEventListener('toggle', async () => {
      if (!details.open || busy || loaded) return;
      busy = true; body.textContent = '正在读取产物清单…';
      try {
        const query = directory ? '?' + new URLSearchParams({path:directory}) : '';
        const reply = await api(runPath + '/artifacts' + query);
        const list = node('ul');
        for (const entry of reply.artifacts) {
          const row = node('li');
          if (entry.is_dir && entry.path !== directory) row.append(artifactFolder(runPath,entry.path,entry.path + '/'));
          else row.textContent = entry.path;
          list.append(row);
        }
        body.replaceChildren(list);
        if (!list.children.length) body.textContent = '没有已登记产物。';
        if (reply.truncated) body.append(node('p','仅展示部分产物。','muted'));
        loaded = true;
      } catch (error) {body.textContent = error.message;}
      finally {busy = false;}
    });
    return details;
  }
  function trainingGuide(project, member) {
    const guide = node('details',undefined,'run-files');
    guide.append(node('summary','接入训练'));
    const download = node('a','下载 tracking.py');
    download.href = 'api/notebooks/tracking.py'; download.download = 'tracking.py';
    const setup = node('p'); setup.append(download,'，放在训练脚本旁，在训练环境中运行 ',node('code','python -m pip install mlflow'),'。');
    const server = node('p'); server.append('101 号机在启动训练前运行 ',node('code','export MLFLOW_TRACKING_URI=http://127.0.0.1:5050'),'。47 号机先建立到 101 号机的 SSH 隧道，再将该变量设为本机转发端口的地址。');
    const code = [
      'import mlflow',
      'from tracking import notebook_run',
      '',
      'with notebook_run(' + JSON.stringify(project.id) + ', ' + JSON.stringify(member.id) + ', repository="."):',
      '    # 将下列训练循环替换为项目的真实训练步骤，repository 指向训练代码所在仓库。',
      '    for step, batch in enumerate(train_loader):',
      '        loss = train_step(batch)',
      '        mlflow.log_metric("loss", float(loss), step=step)',
    ].join('\n');
    const pre = node('pre'); pre.append(node('code',code));
    const copy = node('button','复制 Python 示例','secondary'); copy.type='button';
    const feedback = node('span','','workspace-status'); feedback.setAttribute('role','status');
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(code); feedback.textContent = '示例已复制。';
      } catch {
        const range = document.createRange(); range.selectNodeContents(pre);
        const selection = window.getSelection();
        selection.removeAllRanges(); selection.addRange(range);
        feedback.textContent = '代码已选中，请使用系统复制。';
      }
    };
    guide.append(setup,server,pre,copy,feedback); return guide;
  }
  function runPanel(path, data, project, member) {
    const panel = section('MLflow 运行对比');
    panel.append(trainingGuide(project,member));
    const runs = data.runs;
    if (data.tracking_status !== 'ok') panel.append(node('p', trackingNotes[data.tracking_status] || '运行记录暂不可用。','muted'));
    if (!runs.length) {
      if (data.tracking_status === 'ok') panel.append(node('p', '当前没有已登记的运行。','muted'));
      return panel;
    }
    const paging = node('button','加载更早的运行','secondary');
    paging.type = 'button'; paging.hidden = !data.next_page_token;
    const pageStatus = node('p','','workspace-status'); pageStatus.setAttribute('role','status');
    const selectors = node('div',undefined,'notebook-selectors run-selectors');
    function selectRun(title, id, optional) {
      const label = node('label', title), select = node('select');
      select.setAttribute('aria-label', title);
      options(select, runs, id, optional ? '只查看一项' : '');
      for (const option of select.options) if (option.value) option.textContent += ' · ' + option.value.slice(0,8);
      label.append(select); selectors.append(label); return select;
    }
    const first = selectRun('运行 A', runs[0].id, false), second = selectRun('对照运行 B', runs[1]?.id || '', true);
    const content = node('div'); panel.append(selectors, paging, pageStatus, content);
    paging.onclick = async () => {
      paging.disabled = true; pageStatus.textContent = '正在读取下一页…';
      try {
        const page = await api(path + '?' + new URLSearchParams({page_token:data.next_page_token}));
        if (page.tracking_status !== 'ok') throw new Error(trackingNotes[page.tracking_status] || '读取失败');
        const known = new Set(runs.map(r=>r.id));
        for (const r of page.runs) if (!known.has(r.id)) {
          known.add(r.id); runs.push(r);
          for (const select of [first,second]) select.append(new Option((r.name||r.id)+' · '+r.id.slice(0,8),r.id));
          const entryRuns = workspace.querySelector('select[name="run_id"]');
          if (entryRuns) entryRuns.append(new Option((r.name||r.id)+' · '+r.id,r.id));
        }
        data.next_page_token = page.next_page_token; paging.hidden = !page.next_page_token;
        pageStatus.textContent = '已载入 ' + runs.length + ' 项运行。';
      } catch (error) {pageStatus.textContent = error.message;}
      finally {paging.disabled = false;}
    };
    function compare() {
      if (second.value === first.value) second.value = '';
      for (const option of second.options) option.disabled = option.value === first.value;
      const selected = [first.value,second.value].filter(Boolean).map(id => runs.find(r=>r.id===id));
      content.replaceChildren();
      const metrics = [...new Set(selected.flatMap(r=>Object.keys(r.metrics || {})))].sort();
      if (metrics.length) {
        const plot = node('div',undefined,'run-plot'), label = node('label','指标曲线'), pick = node('select');
        for (const name of metrics) pick.append(new Option(name,name));
        label.append(pick); const chart = node('div'); chart.setAttribute('aria-live','polite'); plot.append(label,chart); content.append(plot);
        let serial = 0;
        async function plotMetric() {
          const current = ++serial, metric = pick.value;
          chart.replaceChildren(node('p','正在读取指标历史…','muted'));
          const results = await Promise.all(selected.map(async r => {
            if (!Object.hasOwn(r.metrics || {},metric)) return {name:r.name,points:[],note:'未记录该指标'};
            try {
              const reply = await api(path+'/runs/'+encodeURIComponent(r.id)+'/history?'+new URLSearchParams({metric}));
              const points = reply.points.filter(p=>numeric(p.step) && numeric(p.value));
              return {name:r.name,points,note:reply.truncated?'历史序列已截断':points.length?'':'暂无数据点'};
            } catch (error) {return {name:r.name,points:[],note:error.message};}
          }));
          if (current !== serial || !plot.isConnected) return;
          chart.replaceChildren(); historyChart(chart, metric, results);
          for (const result of results) if (result.note) chart.append(node('p',result.name + ' · ' + result.note,'muted'));
        }
        pick.onchange = plotMetric; queueMicrotask(plotMetric);
      }
      content.append(compareTable(selected));
      for (const run of selected) content.append(artifactFolder(path+'/runs/'+encodeURIComponent(run.id),'',(run.name || run.id) + ' · 产物清单'));
    }
    first.onchange = second.onchange = compare; compare(); return panel;
  }
  async function open(params, refresh = false) {
    const current = ++version;
    status.textContent = '正在读取实验记录本…';
    workspace.replaceChildren();
    try {
      if (!projects || refresh) {
        const index = await api('/api/notebooks');
        if (current !== version) return;
        projects = index.projects;
      }
      const askedProject = params.get('project'), askedMember = params.get('member');
      const project = askedProject ? projects.find(p => p.id === askedProject) : projects[0];
      options(projectSelect, projects, project?.id, project ? '' : '选择项目');
      const members = project?.members || [];
      const member = askedMember ? members.find(m => m.id === askedMember) : members[0];
      options(memberSelect, members, member?.id, member ? '' : '选择成员');
      if (!project || !member) {
        status.textContent = !project ? (askedProject?'指定项目不在可用列表中。':'还没有可查看的项目。') : (askedMember?'所选成员不在该项目中。':'此项目尚未登记成员。');
        return;
      }
      const path = '/api/notebooks/' + encodeURIComponent(project.id) + '/' + encodeURIComponent(member.id);
      const data = await api(path);
      if (current !== version) return;
      status.textContent = data.entries.length + ' 条实验记录 · ' + data.runs.length + (data.more_runs?' 项近期运行':' 项运行');
      workspace.replaceChildren(entryEditor(path, data, () => open(params)), noteList(data.entries), runPanel(path,data,project,member));
    } catch (error) { if (current === version) status.textContent = '读取失败。' + error.message; }
  }
  return {open};
})();
