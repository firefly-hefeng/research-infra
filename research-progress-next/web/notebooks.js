'use strict';

const projectNotebooks = (() => {
  const byId = id => document.getElementById(id);
  const workspace = byId('notebook-workspace');
  const status = byId('notebook-status');
  const projectSelect = byId('notebook-project'), memberSelect = byId('notebook-member');
  const drafts = new Map();
  const chartLayouts = new WeakMap();
  let indexRequest, version = 0, pollTimer;

  function resizeVisibleCharts() {
    for (const svg of workspace.querySelectorAll('.run-plot svg')) chartLayouts.get(svg)?.();
  }
  if (window.ResizeObserver) new ResizeObserver(resizeVisibleCharts).observe(workspace);
  else window.addEventListener('resize', resizeVisibleCharts);

  function index(refresh = false) {
    if (!indexRequest || refresh) {
      const next = api('/api/notebooks').then(reply => {
        if (indexRequest === next) {
          const notice = byId('notebook-snapshot');
          const through = readableTime(reply.capture_snapshot?.last_observed_at);
          notice.hidden = !through;
          notice.querySelector('span').textContent = through ? '采集快照 · 记录截至 ' + through : '';
        }
        return new Map(reply.projects.map(p => [p.id, p]));
      }).catch(error => {
        if (indexRequest === next) indexRequest = null;
        throw error;
      });
      indexRequest = next;
    }
    return indexRequest;
  }

  function sourceLinks(projectId, inventory, books) {
    const records = inventory?.projects?.[projectId] || [];
    const list = node('ul', undefined, 'notebook-source-links');
    const seen = new Set();
    for (const record of records) {
      if (record.id === projectId || seen.has(record.id)) continue;
      seen.add(record.id);
      const source = books?.get(record.id);
      for (const member of source?.members || []) {
        if (!(member.observation_count > 0)) continue;
        const text = '来源记录本 ' + source.id + ' · ' + member.observation_count.toLocaleString('zh-CN') + ' 个输出目录';
        const link = node('a', text, 'text-link');
        link.href = '#notebooks?' + new URLSearchParams({project:source.id, member:member.id});
        const item = node('li');
        item.append(link, node('small', [member.name, record.match].filter(Boolean).join(' · ')));
        list.append(item);
      }
    }
    return list.childElementCount ? list : null;
  }

  async function addSourceLinks(projectId, books, revision) {
    try {
      const inventory = await window.teamInventory.manifest();
      if (revision !== version) return;
      const links = sourceLinks(projectId, inventory, books);
      if (!links) return;
      const panel = section('关联来源记录本');
      panel.append(links);
      workspace.prepend(panel);
    } catch {
      // Workbook availability is independent of the opened notebook and its notes.
    }
  }

  function route(project, member) {
    const params = new URLSearchParams();
    if (project) params.set('project', project);
    if (member) params.set('member', member);
    if (project && !member && workspace.querySelector('.eln-view')) params.set('view', 'project');
    setProgressHash('notebooks' + (params.toString() ? '?' + params : ''));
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
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('zh-CN', {hour12:false,timeZone:config?.timezone || 'Asia/Shanghai'});
  }
  const statusNames = {FINISHED:'已完成', RUNNING:'运行中', FAILED:'失败', KILLED:'已终止', SCHEDULED:'待运行'};
  const observedStates = {finished:'已完成', running:'运行中', failed:'失败', unknown:'状态未记录'};
  const axisLabels = {step:'训练步数',epoch:'训练轮次',index:'记录序号'};
  const metricNames = {
    loss:'损失', accuracy:'准确率', acc:'准确率', macro_f1:'宏平均 F1', micro_f1:'微平均 F1',
    balanced_accuracy:'平衡准确率', precision:'精确率', recall:'召回率', learning_rate:'学习率',
    elapsed_seconds:'累计用时（秒）', gradient_norm:'梯度范数', grad_norm:'梯度范数',
    wer:'词错误率', cer:'字错误率', rmse:'均方根误差', mae:'平均绝对误差',
  };
  function metricName(key) {
    if (Object.hasOwn(metricNames,key)) return metricNames[key];
    const split = /^(train|eval|val|test)[/_.-](.+)$/.exec(key);
    if (!split || !Object.hasOwn(metricNames,split[2])) return key;
    return {train:'训练',eval:'评估',val:'验证',test:'测试'}[split[1]] + metricNames[split[2]];
  }
  function metricPriority(key) {
    return /(?:^|[_.\/-])(?:auc|auroc|f1|accuracy|acc|loss|rmse|mae|wer|cer)(?:$|[_.\/@-])/i.test(key) ? 0 : 1;
  }
  function conciseNumber(value) { return String(Number(value.toPrecision(6))); }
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
  function notebookDownload(path, label, args) {
    const link = node('a',label,'secondary');
    link.href = path.slice(1) + '/notebook.ipynb' + (args ? '?' + new URLSearchParams(args) : '');
    link.download = ''; return link;
  }
  function metadataValue(value, depth=0) {
    if (value===null || typeof value!=='object' || depth>=2) return node('span',display(value));
    const values=Object.entries(value);
    if (!values.length) return node('span','未记录');
    if (Array.isArray(value)) {
      const list=node('ul');
      for (const item of value) {const li=node('li');li.append(metadataValue(item,depth+1));list.append(li);}
      return list;
    }
    const list=node('dl',undefined,'metadata-pairs');
    for (const [key,val] of values) {
      const pair=node('div'), dd=node('dd');
      dd.append(metadataValue(val,depth+1));pair.append(node('dt',key),dd);list.append(pair);
    }
    return list;
  }
  function facts(title, values, preview) {
    const box = node('details',undefined,'run-files'), dl = node('dl',undefined,'capture-facts');
    const summary=node('summary',title);
    if (preview) summary.append(node('small',preview,'fact-preview'));
    box.append(summary);
    const rows = Object.entries(values || {}).filter(([,v])=>v !== null && v !== undefined && v !== '');
    for (const [key,val] of rows) {
      const dd=node('dd');dd.append(metadataValue(val));dl.append(node('dt',key),dd);
    }
    box.append(rows.length ? dl : node('p','来源中暂无记录。','muted')); return box;
  }
  function metricCards(metrics) {
    const rows = Object.entries(metrics || {}).filter(([,v])=>numeric(v));
    if (!rows.length) return node('p','来源中暂无可读的数值结果。','muted');
    const list = node('dl',undefined,'metric-cards');
    rows.sort(([a],[b])=>metricPriority(a)-metricPriority(b));
    for (const [key,v] of rows.slice(0,6)) {
      const card = node('div'), dt=node('dt',metricName(key)), dd=node('dd',conciseNumber(v));
      if (metricName(key)!==key) dt.append(node('code',key));
      dd.title=String(v);card.append(dt,dd);list.append(card);
    }
    const wrap = node('div'); wrap.append(list);
    if (rows.length>6 || rows.some(([,v])=>v!==Number(v.toPrecision(6)))) {
      wrap.append(facts('完整指标与原始精度',Object.fromEntries(rows)));
    }
    return wrap;
  }
  function collectorDetails(collectors) {
    const box = node('details',undefined,'run-files');
    box.append(node('summary','采集覆盖'));
    const labels = {ok:'已扫描',partial:'部分采集',unreadable:'不可读',pending:'尚未扫描'};
    const countLabels = {invalid_files:'无法解析',oversize_files:'超过大小上限',limited_files:'文件读取或采样受限',
      read_errors:'读取失败',truncated_directories:'目录未遍历完'};
    for (const row of collectors || []) {
      const line = node('p',[(row.node || ''), labels[row.status] || row.status || '尚未扫描',
        row.stale?'扫描状态已过期':'',readableTime(row.observed_at),row.path].filter(Boolean).join(' · '));
      box.append(line);
      const counts=Object.entries(countLabels).filter(([key])=>(row.counts?.[key] || 0)>0)
        .map(([key,label])=>label+' '+row.counts[key]);
      if (counts.length) box.append(node('p',counts.join(' · '),'muted'));
    }
    if (!collectors?.length) box.append(node('p','尚无该项目成员的目录扫描报告。','muted'));
    return box;
  }
  function reportProgress(report, showByDefault) {
    const box=node('details',undefined,'panel notebook-section');
    const items=report?.items || [];
    box.open = Boolean(showByDefault && items.length);
    box.append(node('summary','项目进展原文 · '+items.length+' 条'));
    if (!items.length) {box.append(node('p','当前摘要尚无可归属于该项目成员的原文。','muted'));return box;}
    const fields={done:'完成事项',results:'结果',blockers:'阻塞',next:'下一步'};
    const list=node('ul',undefined,'report-evidence');
    for (const item of items) {
      const row=node('li');
      row.append(node('span',fields[item.field] || item.field,'hub-tag'),node('blockquote',item.quote));
      const title=[item.title || item.source_id,item.date].filter(Boolean).join(' · ');
      let target;
      try { if (item.url) target=new URL(item.url,location.href); } catch {}
      if (target?.origin===location.origin) {
        const link=node('a',title);link.href=target.href;row.append(link);
      } else row.append(node('small',title));
      list.append(row);
    }
    if (report.revision!==null && report.revision!==undefined) box.append(node('p','团队摘要第 '+report.revision+' 版','muted'));
    box.append(list);return box;
  }
  function factPreview(values, names) {
    const summary=Object.entries(names).filter(([key])=>values?.[key] != null)
      .slice(0,3).map(([key,label])=>label+' '+values[key]);
    return summary.join(' · ') || fieldCount(values);
  }
  function fieldCount(values) {
    const count=Object.keys(values || {}).length;
    return count ? count+' 个字段' : '未记录';
  }
  function outputName(record) {
    const parts = (record.directory || '').split('/').filter(Boolean);
    const leaf = parts.at(-1);
    if (parts.length > 1 && leaf === record.title) return parts.slice(-2).join(' / ');
    return record.title || leaf || record.id;
  }
  function observationVersions(path, record) {
    const box=node('details',undefined,'run-files');
    box.append(node('summary','记录变化 · 当前第 '+(record.revision || 1)+' 版'));
    box.append(node('p','日志或参数发生变化后保留旧值，可以逐版核对。时间为采集到这份记录的时间。','muted'));
    const list=node('div'), more=node('button','加载记录');
    more.type='button'; let before=null, loaded=false;
    const load=async () => {
      more.disabled=true;
      try {
        const query=before ? '?'+new URLSearchParams({before}) : '';
        const result=await api(path+'/observations/'+encodeURIComponent(record.id)+'/revisions'+query);
        for (const item of result.versions || []) {
          const details=node('details',undefined,'run-files');
          details.append(node('summary','第 '+item.revision+' 版 · '+readableTime(item.observed_at)+' · '+
            (observedStates[item.state] || observedStates.unknown)));
          details.append(facts('指标',item.metrics),facts('训练参数',item.conditions),facts('使用数据',item.dataset));
          for (const source of item.sources || []) {
            const line=node('p',source.name+' · '+readableTime(source.mtime));
            if (source.sha256) line.append(node('code',(source.digest_scope==='tail'?'日志尾部 · ':'')+source.sha256));
            details.append(line);
          }
          list.append(details);
        }
        loaded=true;before=result.next_before;
        more.hidden=!before;more.textContent='加载更早记录';
      } catch (error) {
        more.textContent='读取失败，点击重试';
        more.title=error.message;
      } finally { more.disabled=false; }
    };
    box.addEventListener('toggle',()=>{if (box.open && !loaded && !more.disabled) load();});
    more.onclick=load;box.append(list,more);return box;
  }
  function observationCard(path, record, previousMetric) {
    const wrap = node('article',undefined,'observation-card');
    const header = node('header',undefined,'observation-heading'), name = node('div');
    const details=[record.node && '服务器 '+record.node,
      record.updated_at ? '文件更新于 '+readableTime(record.updated_at) : record.observed_at && '采集于 '+readableTime(record.observed_at)];
    name.append(node('h3',outputName(record)),node('p',details.filter(Boolean).join(' · '),'observation-dateline'));
    const state=observedStates[record.state] || observedStates.unknown;
    const badge=node('span',state,'hub-tag observation-state');
    badge.dataset.state=record.state || 'unknown';
    header.append(name,badge);
    wrap.append(header);
    if (record.present===false) wrap.append(node('p','最近一次完整扫描未找到这个目录。以下读数来自保留的历史记录。','capture-limit'));
    const readings=node('div',undefined,'observation-readings');
    const chartData = [];
    for (const [metric,values] of Object.entries(record.history || {})) {
      const groups = new Map();
      for (const point of Array.isArray(values) ? values : []) {
        if (!numeric(point.step) || !numeric(point.value) || !axisLabels[point.axis]) continue;
        if (!groups.has(point.axis)) groups.set(point.axis,[]);
        groups.get(point.axis).push(point);
      }
      // The collector suffixes a metric with @axis when it saw more than one coordinate system.
      for (const [axis,points] of groups) {
        const rawName=metric.endsWith('@'+axis) ? metric.slice(0,-axis.length-1) : metric;
        chartData.push({metric:rawName,axis,points});
      }
    }
    chartData.sort((a,b)=>metricPriority(a.metric)-metricPriority(b.metric));
    if (chartData.length) {
      const plot = node('div',undefined,'run-plot'), label = node('label','训练过程指标'), select = node('select');
      select.setAttribute('aria-label','训练过程指标');
      chartData.forEach((series,i)=>select.append(new Option(series.metric+' · '+axisLabels[series.axis],String(i))));
      for (const option of select.options) if (option.text===previousMetric) select.value=option.value;
      const chart = node('div');
      const plotHeading=node('div',undefined,'observation-plot-heading');
      plotHeading.append(node('h4','训练曲线'),label);
      const draw = () => {
        const s=chartData[Number(select.value)];
        chart.replaceChildren();
        historyChart(chart,s.metric,[{name:record.title || record.id,points:s.points}],axisLabels[s.axis]);
      };
      select.onchange=draw; label.append(select); plot.append(plotHeading,chart);
      if (record.truncated) plot.append(node('p','此目录仅采集了部分日志或采样点，图中首末值对应已显示的范围。','capture-limit'));
      readings.append(plot);
      queueMicrotask(draw);
    }
    const measured=node('section',undefined,'observation-metrics');
    measured.append(node('h4','日志指标'),metricCards(record.metrics));
    if (!chartData.length) {
      measured.append(node('p',record.truncated ? '仅采集了部分日志，已读取范围内没有带坐标的数据点。' : '日志中没有带坐标的数据点可供绘图。','metric-note'));
    }
    readings.prepend(measured);wrap.append(readings);
    const evidence=node('section',undefined,'observation-evidence');
    const condition=factPreview(record.conditions,{seed:'随机种子',random_seed:'随机种子',epochs:'轮次',num_train_epochs:'轮次',
      batch_size:'批大小',per_device_train_batch_size:'单设备批大小',learning_rate:'学习率',optimizer:'优化器'});
    const dataset=factPreview(record.dataset,{dataset_name:'数据集',dataset_id:'数据集',dataset_version:'版本',data_version:'版本',split:'划分'});
    const environment=factPreview(record.environment,{python:'Python',python_version:'Python',torch:'PyTorch',cuda:'CUDA',gpu_model:'GPU'});
    evidence.append(node('h4','复核记录'),facts('实验条件',record.conditions,condition),facts('使用数据',record.dataset,dataset),
      facts('运行环境',record.environment,environment));
    const source = node('details',undefined,'run-files');
    const sourceLabel=node('summary','来源文件与校验值');
    sourceLabel.append(node('small',record.sources?.length ? record.sources.length+' 份文件' : '未记录','fact-preview'));
    source.append(sourceLabel);
    if (record.directory) source.append(node('p',record.directory,'source-directory'));
    const files = node('ul');
    for (const file of record.sources || []) {
      const item = node('li');
      item.append(node('strong',file.name));
      const meta=[readableTime(file.mtime),numeric(file.size) ? file.size.toLocaleString('zh-CN')+' 字节' : ''].filter(Boolean);
      if (meta.length) item.append(node('small',meta.join(' · ')));
      if (file.sha256) item.append(node('code',(file.digest_scope==='tail'?'日志尾部 SHA-256 · ':'文件 SHA-256 · ')+file.sha256));
      files.append(item);
    }
    source.append(files); evidence.append(source,observationVersions(path,record));
    wrap.append(evidence,notebookDownload(path,'下载这次实验 .ipynb',{observation:record.id}));return wrap;
  }
  function observationPanel(path,data,asked,previousMetric) {
    const panel=section('服务器实验记录'); panel.classList.add('notebook-auto');
    const records=[...(data.observations || [])];
    if (data.selected_observation && !records.some(r=>r.id===data.selected_observation.id)) records.unshift(data.selected_observation);
    if (!records.length) {
      panel.append(node('p',data.collectors?.length ? '已登记目录尚未检出可读取的训练日志。' : '尚未收到这个项目和成员的目录扫描报告。','muted'),collectorDetails(data.collectors));
      return panel;
    }
    const label=node('label','输出目录'), select=node('select'); label.append(select);
    const toolbar=node('div',undefined,'notebook-selectors capture-selectors'); toolbar.append(label);
    const browser=node('div',undefined,'output-browser'), directory=node('div',undefined,'output-directory');
    const list=node('ul',undefined,'output-list');
    const count=node('span',undefined,'output-count');
    list.setAttribute('aria-label','输出目录列表');
    const body=node('div',undefined,'output-reader');
    function updateOptions() {
      const labels = records.map(r=>{
        const leaf=r.directory?.split('/').filter(Boolean).slice(-2).join('/');
        return [r.node,leaf || r.title || r.id].filter(Boolean).join(' · ');
      });
      const counts=new Map();
      for (const label of labels) counts.set(label,(counts.get(label)||0)+1);
      select.replaceChildren();
      const items=document.createDocumentFragment();
      for (const [i,r] of records.entries()) {
        const label=counts.get(labels[i])>1 ? labels[i]+' · '+r.id : labels[i];
        select.append(new Option(label,r.id));
        const row=node('li'), button=node('button',undefined,'output-file');
        button.type='button'; button.dataset.id=r.id; button.title=label;
        button.append(node('span',outputName(r)),node('small',[
          r.node && '服务器 '+r.node, readableTime(r.updated_at || r.observed_at).split(' ')[0],
        ].filter(Boolean).join(' · ')));
        row.append(button);items.append(row);
      }
      list.replaceChildren(items);
      const total=data.observation_total ?? records.length;
      count.textContent=records.length.toLocaleString('zh-CN')+' / '+total.toLocaleString('zh-CN');
      count.title='已载入 '+records.length+' 个输出目录，共 '+total+' 个';
      count.setAttribute('aria-label',count.title);
    }
    function markSelected() {
      const previous=list.querySelector('[aria-current]');
      previous?.removeAttribute('aria-current');
      const buttons=Array.from(list.querySelectorAll('button'));
      const current=buttons.find(button=>button.dataset.id===select.value);
      for (const button of buttons) button.tabIndex=button===(current || buttons[0]) ? 0 : -1;
      current?.setAttribute('aria-current','true');
      if (current && list.clientHeight) {
        const top=current.getBoundingClientRect().top - list.getBoundingClientRect().top;
        if (top<0 || top+current.offsetHeight>list.clientHeight) list.scrollTop+=top;
      }
    }
    updateOptions();
    const selected = asked && records.some(r=>r.id===asked) ? asked : !asked ? records[0].id : '';
    if (!selected) select.prepend(new Option('所选记录暂不可用',''));
    select.value=selected;
    function show() {
      const r=records.find(r=>r.id===select.value); body.replaceChildren();
      markSelected();
      if (r) body.append(observationCard(path,r,previousMetric));
      else body.append(node('p','此链接指定的实验未在本记录本中找到。','muted'));
    }
    select.onchange=()=>{
      const url=new URLSearchParams({project:data.project.id,member:data.member.id,observation:select.value});
      setProgressHash('#notebooks?' + url, {replace:true}); show();
    };
    list.addEventListener('click',event=>{
      const button=event.target.closest('.output-file');
      if (button && button.dataset.id!==select.value) {
        select.value=button.dataset.id;select.onchange();
      }
    });
    list.addEventListener('keydown',event=>{
      const row=event.target.closest('li');
      if (!row) return;
      const target={ArrowDown:row.nextElementSibling,ArrowUp:row.previousElementSibling,
        Home:list.firstElementChild,End:list.lastElementChild}[event.key];
      if (!target) return;
      event.preventDefault();
      target.querySelector('button').focus();
    });
    let offset=data.next_observation_offset;
    const more=node('button','加载更早的输出目录','secondary'); more.type='button'; more.hidden=offset==null;
    const note=node('span','','workspace-status'); note.setAttribute('role','status');
    more.onclick=async()=>{
      more.disabled=true;
      try {
        const page=await api(path+'?'+new URLSearchParams({observation_offset:offset}));
        const selected=select.value;
        for (const r of page.observations || []) if (!records.some(known=>known.id===r.id)) records.push(r);
        updateOptions();
        if (!selected) select.prepend(new Option('所选记录暂不可用',''));
        select.value=selected;markSelected();
        offset=page.next_observation_offset;more.hidden=offset==null;
        note.textContent='已载入 '+records.length+' 个输出目录。'; panel.dataset.paged='true';
      } catch (e) {note.textContent=e.message;} finally {more.disabled=false;}
    };
    const panelHead=node('div',undefined,'capture-header');
    panelHead.append(panel.firstElementChild,count,toolbar);
    directory.append(list,more,note);browser.append(directory,body);
    panel.append(panelHead,browser,collectorDetails(data.collectors)); show();
    if (asked) queueMicrotask(markSelected);
    return panel;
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
    row('数据划分', r => r.data_split);
    row('评估协议', r => r.evaluation_protocol);
    if (runs.some(r=>r.capture)) row('采集方式', r=>r.capture === 'autolog' ? '框架自动跟踪' : r.capture);
    for (const [key, label] of [['metrics','指标'],['params','参数']]) {
      const names = new Set(runs.flatMap(r => Object.keys(r[key] || {})));
      for (const name of [...names].sort()) row(label + ' · ' + name, r => r[key]?.[name]);
    }
    return table;
  }
  function historyChart(container, metric, series, axisTitle = '训练步数') {
    series=series.map(item=>({...item,points:item.points.slice().sort((a,b)=>a.step-b.step || (a.timestamp || 0)-(b.timestamp || 0))}));
    const points = series.flatMap(s => s.points);
    if (!points.length) return;
    const label = metric + ' 随' + axisTitle + '的变化';
    for (const item of series) {
      if (!item.points.length) continue;
      const first=item.points[0], last=item.points[item.points.length-1], single=item.points.length===1;
      const reading=node('div',undefined,'curve-reading');
      if (series.length>1) reading.append(node('strong',item.name,'curve-series-name'));
      reading.append(node('span',axisTitle+' '+first.step+(first.step!==last.step ? ' 至 '+last.step : '')+
        ' · '+item.points.length+' 个观测点','curve-range'));
      const endpoints=node('dl',undefined,'curve-endpoints');
      // Preserve distinguishable endpoints even when the compact six-digit format would round them together.
      const exact=first.value!==last.value && conciseNumber(first.value)===conciseNumber(last.value);
      const readouts=[[first,single ? '唯一读数' : '首个读数','curve-first']];
      if (!single) readouts.push([last,'末个读数','curve-last']);
      for (const [point,text,style] of readouts) {
        const group=node('div'), value=node('dd',exact ? String(point.value) : conciseNumber(point.value),style);
        value.title=String(point.value);group.append(node('dt',text),value);endpoints.append(group);
      }
      reading.append(endpoints);container.append(reading);
    }
    const detail = node('details', undefined, 'run-values');
    detail.append(node('summary','查看指标数据点'));
    const table = node('table', undefined, 'run-table');
    const tr = table.createTHead().insertRow();
    for (const title of ['运行',axisTitle,metric]) {const th=node('th',title);th.scope='col';tr.append(th);}
    detail.addEventListener('toggle', () => {
      if (!detail.open || table.tBodies.length) return;
      const body = table.createTBody();
      for (const item of series) for (const point of item.points) {
        const row = body.insertRow();
        for (const value of [item.name,point.step,point.value]) row.insertCell().textContent = value;
      }
    });
    detail.append(table);
    if (!window.d3) { detail.open = true; container.append(detail); return; }
    const svg = d3.create('svg').attr('role','img').attr('aria-label', label);
    const probe = node('output', undefined, 'curve-probe');
    probe.hidden = true;
    const legend = node('div', undefined, 'run-legend');
    for (const [i,item] of series.entries()) {
      if (item.points.length) legend.append(node('span', item.name, i ? 'compare-b' : 'compare-a'));
    }
    let drawnWidth;
    const redraw = () => {
      if (!container.clientWidth) return;
      const width = Math.max(220, Math.min(container.clientWidth, 820));
      if (width === drawnWidth) return;
      drawnWidth = width;
      drawTrainingCurve(svg, width, metric, series, points, label, axisTitle, probe);
    };
    chartLayouts.set(svg.node(), redraw);
    container.append(svg.node(),probe,legend,detail);
    redraw();
  }
  function drawTrainingCurve(svg, w, metric, series, points, label, axisTitle, probe) {
    const h = w < 400 ? 188 : 225, left = w < 400 ? 47 : 58, right = 19, top = 28, bottom = 42;
    const range = (values, padding) => {
      const [min, max] = d3.extent(values);
      return min === max ? [min - padding, max + padding] : [min, max];
    };
    const x = d3.scaleLinear().domain(range(points.map(p => p.step), 1)).range([left,w-right]);
    const y = d3.scaleLinear().domain(range(points.map(p => p.value), Math.max(Math.abs(points[0].value) * .05, .001))).nice().range([h-bottom,top]);
    svg.selectAll('*').remove();
    svg.attr('viewBox', '0 0 ' + w + ' ' + h);
    svg.append('title').text(label);
    const metricTitle=metricName(metric);
    // Keep long, custom metric keys in the selector and chart title instead of clipping a plot label.
    if (metricTitle.length<24) svg.append('text').attr('x',left).attr('y',14).attr('class','run-axis-label').text(metricTitle);
    svg.append('g').attr('class','run-grid').attr('transform','translate(' + left + ',0)')
      .call(d3.axisLeft(y).ticks(4).tickSize(-(w-left-right)).tickFormat('')).call(g=>g.select('.domain').remove());
    const xAxis=d3.axisBottom(x).ticks(w < 350 ? 3 : 5).tickFormat(d3.format('~g'));
    const positions=[...new Set(points.map(p=>p.step))].sort((a,b)=>a-b);
    if (positions.length <= (w < 350 ? 3 : 5)) xAxis.tickValues(positions);
    svg.append('g').attr('class','run-axis').attr('transform','translate(0,' + (h-bottom) + ')').call(xAxis);
    svg.append('g').attr('class','run-axis').attr('transform','translate(' + left + ',0)').call(d3.axisLeft(y).ticks(4).tickFormat(d3.format('.3~g')));
    svg.append('text').attr('x', w-right).attr('y', h-4).attr('text-anchor','end').attr('class','run-axis-label').text(axisTitle);
    for (const [i,item] of series.entries()) {
      if (!item.points.length) continue;
      const color = i ? '#ad541c' : '#416bc0';
      const sorted = item.points;
      svg.append('path').datum(sorted).attr('d', d3.line().x(p=>x(p.step)).y(p=>y(p.value)))
        .attr('fill','none').attr('stroke',color).attr('stroke-width',2.2).attr('stroke-dasharray',i?'6 3':null);
      const marked=sorted.length<=32 ? sorted : [sorted[0],sorted[sorted.length-1]];
      const marks=svg.append('g').selectAll('circle').data(marked).join('circle')
        .attr('cx',p=>x(p.step)).attr('cy',p=>y(p.value)).attr('r',3).attr('fill',color);
      marks.append('title').text(p=>item.name+' · '+axisTitle+' '+p.step+' · '+metric+' '+p.value);
    }
    const marker = svg.append('line').attr('class','curve-crosshair').attr('y1',top).attr('y2',h-bottom).attr('visibility','hidden');
    probe.hidden = true;
    function inspect(event) {
      const pointX = d3.pointer(event, svg.node())[0];
      const index = d3.bisectCenter(positions,x.invert(pointX));
      const step = positions[index];
      const parts = [];
      for (const item of series) {
        const i = d3.bisector(p => p.step).right(item.points,step) - 1;
        if (i >= 0 && item.points[i].step === step) parts.push(item.name + ' ' + item.points[i].value);
      }
      marker.attr('x1',x(step)).attr('x2',x(step)).attr('visibility','visible');
      probe.textContent = axisTitle + ' ' + step + '　·　' + parts.join('　/　');
      probe.hidden = false;
    }
    svg.on('pointermove.probe pointerdown.probe',inspect);
    svg.on('pointerleave.probe',()=>{marker.attr('visibility','hidden');probe.hidden=true;});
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
    const agent = node('p');
    agent.append('在服务器的项目目录告诉 Agent：', node('strong','请接入 lab-mlflow skill。'),
      ' 它会核对项目与成员，接入日常训练命令。训练结束后按 Run ID 打开本次实验本。');
    guide.append(agent);
    const download = node('a','下载 tracking.py');
    download.href = 'api/notebooks/tracking.py'; download.download = 'tracking.py';
    const setup = node('p'); setup.append(download,'，放在训练脚本旁，在训练环境中运行 ',node('code','python -m pip install mlflow==3.18.0'),'。');
    const server = node('p'); server.append('手动接入时，101、47 均使用 ',node('code','export MLFLOW_TRACKING_URI=http://127.0.0.1:5050'),'。47 由系统连接团队实验本服务。');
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
    const launch = node('pre');
    launch.append(node('code','python tracking.py --project '+project.id+' --member '+member.id+' -- train.py'));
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
    guide.append(setup,server,node('h3','自动跟踪训练脚本'),launch,node('p','将 train.py 换为自己的训练入口，并在后面保留训练参数。'),node('h3','记录自定义指标'),pre,copy,feedback); return guide;
  }
  function runPanel(path, data, project, member, selection={}) {
    const panel = section('MLflow 运行对比');
    panel.classList.add('mlflow-panel');
    const runs = data.runs;
    if (data.tracking_status !== 'ok') panel.append(node('p', trackingNotes[data.tracking_status] || '运行记录暂不可用。','muted'));
    if (!runs.length) {
      if (data.tracking_status === 'ok') panel.append(node('p', '团队 MLflow 已识别这个项目和成员，正在等待首次训练记录。','muted'));
      panel.append(trainingGuide(project,member));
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
    const has=id=>runs.some(r=>r.id===id);
    const first = selectRun('运行 A',has(selection.first) ? selection.first : runs[0].id,false);
    const second = selectRun('对照运行 B',has(selection.second) ? selection.second : '',true);
    let metricName=selection.metric;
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
        panel.dataset.paged = 'true';
        pageStatus.textContent = '已载入 ' + runs.length + ' 项运行。';
      } catch (error) {pageStatus.textContent = error.message;}
      finally {paging.disabled = false;}
    };
    function compare() {
      if (second.value === first.value) second.value = '';
      for (const option of second.options) option.disabled = option.value === first.value;
      const selected = [first.value,second.value].filter(Boolean).map(id => runs.find(r=>r.id===id));
      content.replaceChildren();
      const coverage=metric=>selected.filter(r=>Object.hasOwn(r.metrics || {},metric)).length;
      const metrics=[...new Set(selected.flatMap(r=>Object.keys(r.metrics || {})))]
        .sort((a,b)=>coverage(b)-coverage(a) || a.localeCompare(b));
      if (metrics.length) {
        const plot = node('div',undefined,'run-plot'), label = node('label','指标曲线'), pick = node('select');
        pick.setAttribute('aria-label','指标曲线');
        for (const name of metrics) pick.append(new Option(name,name));
        if (metrics.includes(metricName)) pick.value=metricName;
        label.append(pick); const chart = node('div'); chart.setAttribute('aria-live','polite'); plot.append(label,chart); content.append(plot);
        let serial = 0;
        async function plotMetric() {
          const current = ++serial, metric = pick.value;
          metricName=metric;
          chart.replaceChildren(node('p','正在读取指标历史…','muted'));
          const results = await Promise.all(selected.map(async r => {
            if (!Object.hasOwn(r.metrics || {},metric)) return {name:r.name,points:[],note:'未记录该指标'};
            try {
              const reply = await api(path+'/runs/'+encodeURIComponent(r.id)+'/history?'+new URLSearchParams({metric}));
              const points = reply.points.filter(p=>numeric(p.step) && numeric(p.value));
              return {name:r.name || r.id,points,note:reply.truncated?'历史序列已截断，图中读数仅涵盖已读取的范围。':points.length?'':'暂无数据点'};
            } catch (error) {return {name:r.name,points:[],note:error.message};}
          }));
          if (current !== serial || !plot.isConnected) return;
          chart.replaceChildren();
          const reference = selected[0];
          const fields = run => [run.data_version, run.data_split, run.evaluation_protocol,
            run.metric_metadata?.[metric]?.unit, run.metric_metadata?.[metric]?.aggregation];
          const aligned = selected.every(run => fields(run).every((value,i) =>
            value !== null && value !== undefined && value !== '' && value === fields(reference)[i]));
          if (selected.length === 2 && !aligned) {
            chart.append(node('p','两项运行的数据、协议或指标口径尚未对齐，曲线分开展示。','metric-note'));
            for (const result of results) {
              if (!result.points.length) continue;
              const plot = node('section',undefined,'curve-single');
              plot.append(node('h3',result.name));
              chart.append(plot);
              historyChart(plot, metric, [result]);
            }
          } else {
            historyChart(chart, metric, results);
          }
          for (const result of results) if (result.note) chart.append(node('p',result.name + ' · ' + result.note,'muted'));
        }
        pick.onchange = plotMetric; queueMicrotask(plotMetric);
      }
      if (!metrics.length) content.append(node('p','所选运行暂无指标点。','muted'));
      content.append(compareTable(selected));
      for (const run of selected) {
        const name=run.name || run.id;
        if (Object.keys(run.environment || {}).length) content.append(facts(name+' · 运行环境',run.environment));
        if (run.datasets?.length) content.append(facts(name+' · 使用数据',Object.fromEntries(run.datasets.map((d,i)=>[(i+1)+' · '+(d.name||'数据'),d]))));
        content.append(artifactFolder(path+'/runs/'+encodeURIComponent(run.id),'',name + ' · 产物清单'),
          notebookDownload(path,'下载 '+name+' .ipynb',{run:run.id}));
      }
    }
    first.onchange = second.onchange = compare;
    compare(); panel.append(trainingGuide(project,member)); return panel;
  }
  function liveRefresh(path,project,member,first,current) {
    let previousObs=JSON.stringify([first.observations,first.collectors,first.selected_observation]);
    let previousRuns=JSON.stringify([first.runs,first.tracking_status]);
    async function tick() {
      const showing=()=>current===version && !byId('view-notebooks').hidden;
      if (!showing()) return;
      try {
        if (!progressPageVisible()) return;
        const asked=new URLSearchParams(location.hash.split('?')[1]).get('observation');
        const data=await api(path+(asked?'?'+new URLSearchParams({observation:asked}):''));
        if (!showing()) return;
        const auto=workspace.querySelector('.notebook-auto'), runs=workspace.querySelector('.mlflow-panel');
        const replaceable=panel=>{
          if (!panel || panel.dataset.paged || panel.querySelector('details[open]')) return false;
          const active=document.activeElement;
          if (!panel.contains(active) || active.classList.contains('output-file')) return true;
          return active.tagName==='SELECT' && !(CSS.supports('selector(select:open)') && active.matches(':open'));
        };
        const replace=(panel,next)=>{
          const focused=[...panel.querySelectorAll('select')].indexOf(document.activeElement);
          const outputId=panel.contains(document.activeElement) ? document.activeElement.dataset.id : null;
          panel.replaceWith(next);
          if (focused>=0) next.querySelectorAll('select')[focused]?.focus({preventScroll:true});
          if (outputId) Array.from(next.querySelectorAll('.output-file')).find(row=>row.dataset.id===outputId)?.focus({preventScroll:true});
        };
        const obs=JSON.stringify([data.observations,data.collectors,data.selected_observation]);
        const runState=JSON.stringify([data.runs,data.tracking_status]);
        if (obs!==previousObs && replaceable(auto)) {
          const picked=auto.querySelector('.run-plot select')?.selectedOptions[0]?.text;
          replace(auto,observationPanel(path,data,asked,picked));previousObs=obs;
        }
        const [first,second]=runs?.querySelectorAll('.run-selectors select') || [];
        const live=data.runs.some(r=>r.status==='RUNNING' && (r.id===first?.value || r.id===second?.value));
        if ((runState!==previousRuns || live) && replaceable(runs)) {
          const selection={first:first?.value,second:second?.value,metric:runs.querySelector('.run-plot select')?.value};
          replace(runs,runPanel(path,data,project,member,selection));previousRuns=runState;
        }
        setBookStatus(data);
      } catch { if (showing()) status.textContent='自动刷新暂时失败，保留上次读取的记录。'; }
      finally { if (showing()) pollTimer=setTimeout(tick,60000); }
    }
    pollTimer=setTimeout(tick,60000);
  }
  function setBookStatus(data) {
    const counts=[(data.observation_total ?? data.observations?.length ?? 0).toLocaleString('zh-CN')+' 个输出目录'];
    if (data.tracking_status==='ok' || data.runs.length) {
      counts.push(data.runs.length+(data.more_runs?' 项已载入的 MLflow 运行':' 项 MLflow 运行'));
    }
    counts.push(data.entries.length+' 条手记');
    status.textContent=counts.join(' · ');
  }
  async function open(params, refresh = false) {
    const current = ++version;
    clearTimeout(pollTimer);
    status.textContent = '正在读取实验记录本…';
    workspace.replaceChildren();
    const download = byId('notebook-download'); download.hidden=true;
    if (params.get('experiment') || (!params.get('member') && (!params.get('project') || params.has('view')))) {
      await labELN.open(params, {workspace, status, projectSelect, memberSelect, isCurrent:()=>current===version});
      return;
    }
    try {
      const books = await index(refresh);
      if (current !== version) return;
      const projects = [...books.values()];
      const preferredBook = projects.find(p=>p.members.some(m=>m.observation_count>0));
      const askedProject = params.get('project'), askedMember = params.get('member');
      const project = askedProject ? projects.find(p => p.id === askedProject) : preferredBook || projects[0];
      options(projectSelect, projects, project?.id, '实验室总览');
      const members = project?.members || [];
      const member = askedMember ? members.find(m => m.id === askedMember) : members.find(m=>m.observation_count>0) || members[0];
      options(memberSelect, members, member?.id, member ? '' : '选择成员');
      if (!project || !member) {
        status.textContent = !project ? (askedProject?'指定项目不在可用列表中。':'还没有可查看的项目。') : (askedMember?'所选成员不在该项目中。':'此项目尚未登记成员。');
        if (project && !members.length) addSourceLinks(project.id, books, current);
        return;
      }
      const path = '/api/notebooks/' + encodeURIComponent(project.id) + '/' + encodeURIComponent(member.id);
      const asked=params.get('observation');
      const data = await api(path+(asked ? '?' + new URLSearchParams({observation:asked}) : ''));
      if (current !== version) return;
      download.href=path.slice(1)+'/notebook.ipynb'; download.hidden=false;
      setBookStatus(data);
      const auto=observationPanel(path,data,asked), runs=runPanel(path,data,project,member);
      const hasOutputs=Boolean(data.observation_total || data.observations?.length || data.selected_observation || asked);
      const reported=reportProgress(data.reported_progress,!hasOutputs && !data.runs.length);
      const readingOrder=data.runs.length && !asked ? [runs,auto,reported] : hasOutputs ? [auto,runs,reported] :
        data.reported_progress?.items?.length ? [reported,auto,runs] : [auto,runs,reported];
      workspace.replaceChildren(...readingOrder,
        entryEditor(path,data,()=>open(new URLSearchParams(location.hash.split('?')[1]))),noteList(data.entries));
      if (!hasOutputs && !data.runs.length) addSourceLinks(project.id, books, current);
      liveRefresh(path,project,member,data,current);
    } catch (error) { if (current === version) status.textContent = '读取失败。' + error.message; }
  }
  return {open, index, sourceLinks};
})();
