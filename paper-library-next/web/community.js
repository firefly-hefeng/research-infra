/* The community view shares the original catalogue, paper reader and gateway. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const html = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const icon = name => '<svg class="icon" aria-hidden="true"><use href="#icon-' + name + '"/></svg>';
  const lensNames = {
    auto:'自动适配（按专题范围 AI 提炼）',
    psych:'精神心理与情感计算',
    neuro_speech:'神经认知与多病种语音',
    representation:'通用语音表征与副语言生成',
    audio_llm:'音频大模型、记忆与可信推理',
    intervention:'临床干预、数字疗法与监管',
    data_review:'语料管道、基准与领域综述',
  };
  const topicTones = ['psych','neuro_speech','representation','audio_llm','intervention','data_review'];
  function topicTone(folder) {
    if (!folder) return '';
    if (topicTones.includes(folder.id)) return folder.id;
    if (folder.lens_type && topicTones.includes(folder.lens_type)) return folder.lens_type;
    let index = 0;
    for (const char of folder.id) index = (index * 31 + char.charCodeAt(0)) % topicTones.length;
    return topicTones[index];
  }
  const modes = {hot:'近期推荐', top:'最多人推荐', private:'我的标签', random:'随机选读'};
  const externalSources = {openalex:'OpenAlex', pubmed:'PubMed', arxiv:'arXiv', europepmc:'Europe PMC', snowball:'引文扩展'};
  const discoveryLenses = {...lensNames, custom:'按专题范围自动适配'};
  const presets = ['待精读', '组会汇报', '实验基线', '写论文引用'];
  const emptyMetadata = {folders:[], stars:0, starred:false, tags:[], score:0};
  const safeExternalUrl = u => /^https?:\/\/\S+$/i.test(String(u || '').trim()) ? String(u).trim() : '';
  const normTitle = t => String(t || '').toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]+/g, '');
  let host, snapshot, loadError = '', mode = 'hot', selectedPrivateTag = '', priorities = new Map(), externalPriorities = new Map(), lastMemberKey = '';
  let dialog, installed = false, viewRevision = 0, coldRefreshTimer = null;
  let busyExternal = new Set();
  let topicOpener, topicOrigin;
  const folders = () => snapshot?.folders || [];
  const available = () => folders().filter(f => !f.archived && f.kind !== 'archived');
  const folderById = id => folders().find(f => f.id === id);
  const paperMetadata = id => snapshot?.papers?.[id] || emptyMetadata;
  const allPapers = () => host.getPapers().filter(p => p.card);
  const getPaper = id => allPapers().find(p => p.id === id);
  const writable = () => Boolean(snapshot?.member && (snapshot.member.can_write ?? (snapshot.member.authenticated !== false && (snapshot.member.name || snapshot.member.subject))));
  const toolButton = (action, value, label, css='pc-tool', extra='') => '<button type="button" class="'+css+'" data-community="'+action+'" data-value="'+html(value)+'" '+extra+'>'+label+'</button>';
  const richEmpty = (title, body='') => '<div class="pc-empty"><strong>'+html(title)+'</strong>'+(body?'<p>'+html(body)+'</p>':'')+'</div>';
  function params() {
    const [view, query] = location.hash.slice(1).split('?');
    return new URLSearchParams(['catalog','library-view','favorites'].includes(view) ? query : '');
  }
  const activeFolder = () => params().get('folder') || '';
  const privateTag = () => params().get('privateTag') || '';
  function filter(paper) {
    const meta = paperMetadata(paper.id);
    return (!activeFolder() || meta.folders.some(f => f.id === activeFolder())) &&
      (!privateTag() || meta.tags.includes(privateTag()));
  }
  function navigate(changes) {
    host.navigateCatalog({...host.currentFilters?.(), folder:activeFolder(), privateTag:privateTag(), ...changes, page:1});
  }
  const openFolder = id => host.navigateCatalog({folder:id, page:1});
  async function load() {
    const revision = ++viewRevision;
    try {
      const result = await host.api('/api/community');
      if (!Array.isArray(result.folders) || !result.papers) throw new Error('专题与推荐数据格式不完整');
      if (revision === viewRevision) {
        const nextKey = result.member?.key || '';
        if (lastMemberKey && nextKey !== lastMemberKey) {
          selectedPrivateTag = '';
          topicDrafts.clear();
          externalPriorities.clear();
        }
        lastMemberKey = nextKey;
        snapshot = result;
        loadError = '';
      }
    } catch (err) {
      if (revision === viewRevision) { snapshot = null; loadError = err.message || '暂时无法读取团队专题'; }
    }
    return snapshot;
  }
  const write = (action, fields) => host.api('/api/community/'+action, {method:'POST',body:JSON.stringify(fields)});
  async function update(action, fields) {
    const result = await write(action, fields);
    await load();
    host.onChange();
    return result;
  }
  function externalAlreadyInLibrary(item) {
    const doi = String(item?.doi || '').trim().toLowerCase();
    const nt = normTitle(item?.title);
    for (const p of host?.getPapers?.() || []) {
      const cardDoi = String(p.card?.doi || p.bibliography?.doi || '').trim().toLowerCase();
      if (doi && cardDoi && doi === cardDoi) return true;
      const cardTitle = normTitle(p.card?.title || p.bibliography?.title || '');
      if (nt && cardTitle && nt === cardTitle) return true;
    }
    return false;
  }
  function findExternalItem(id) {
    return (snapshot?.external_discovery?.items || []).find(item => item.id === id) || null;
  }
  function chooseHotMix(entries, extItems) {
    const availableExt = (extItems || []).filter(item => !externalAlreadyInLibrary(item));
    for (const item of availableExt) if (!externalPriorities.has(item.id)) externalPriorities.set(item.id, Math.random());
    const maxTotal = 6;
    const desiredLib = Math.min(4, entries.length);
    const desiredExt = Math.min(availableExt.length, Math.max(2, maxTotal - desiredLib), maxTotal - Math.min(desiredLib, 4));
    const orderedExt = availableExt.slice().sort((a, b) => externalPriorities.get(a.id) - externalPriorities.get(b.id));
    const chosenExt = [];
    const seenDirs = new Set();
    for (const item of orderedExt) {
      if (chosenExt.length >= desiredExt) break;
      const dir = item.core_folder_id || '';
      if (!seenDirs.has(dir)) {
        chosenExt.push(item);
        seenDirs.add(dir);
      }
    }
    for (const item of orderedExt) {
      if (chosenExt.length >= desiredExt) break;
      if (!chosenExt.includes(item)) chosenExt.push(item);
    }

    for (const {paper} of entries) if (!priorities.has(paper.id)) priorities.set(paper.id, Math.random());
    const random = list => list.slice().sort((a,b) => priorities.get(a.paper.id) - priorities.get(b.paper.id));
    const libQuota = Math.max(0, maxTotal - chosenExt.length);
    const boosted = entries.filter(x => x.meta.score >= 0.35).sort((a,b) => b.meta.score-a.meta.score || b.meta.stars-a.meta.stars);
    const boostedIds = new Set(boosted.map(x => x.paper.id));
    const explore = random(entries.filter(x => !boostedIds.has(x.paper.id)));
    const headCount = libQuota <= 4 ? (explore.length >= 1 && boosted.length ? Math.min(3, Math.max(0, libQuota - 1)) : libQuota) : (explore.length >= 2 ? 4 : 6);
    const head = boosted.slice(0, Math.min(libQuota, headCount));
    const tail = explore.slice(0, Math.max(0, libQuota - head.length));
    let chosenLib = [...head, ...tail];
    if (chosenLib.length < libQuota) {
      const used = new Set(chosenLib.map(x => x.paper.id));
      chosenLib = [...chosenLib, ...boosted.filter(x => !used.has(x.paper.id))].slice(0, libQuota);
    }
    return { lib: chosenLib, ext: chosenExt };
  }
  function choosePapers(entries) {
    for (const {paper} of entries) if (!priorities.has(paper.id)) priorities.set(paper.id, Math.random());
    const random = list => list.slice().sort((a,b) => priorities.get(a.paper.id) - priorities.get(b.paper.id));
    if (mode === 'private') return entries.filter(({meta}) => selectedPrivateTag ? meta.tags.includes(selectedPrivateTag) : meta.tags.length).slice(0,6);
    if (mode === 'random') return random(entries).slice(0,6);
    if (mode === 'top') return entries.filter(x => x.meta.stars > 0).sort((a,b) => b.meta.stars-a.meta.stars || b.meta.score-a.meta.score).slice(0,6);
    const boosted = entries.filter(x => x.meta.score >= 0.35).sort((a,b) => b.meta.score-a.meta.score || b.meta.stars-a.meta.stars);
    const boostedIds = new Set(boosted.map(x => x.paper.id));
    const explore = random(entries.filter(x => !boostedIds.has(x.paper.id)));
    const head = explore.length >= 2 ? boosted.slice(0,4) : boosted.slice(0,6);
    const tail = explore.slice(0, Math.max(0, 6 - head.length));
    if (head.length + tail.length < 6) {
      const used = new Set([...head, ...tail].map(x => x.paper.id));
      return [...head, ...tail, ...boosted.filter(x => !used.has(x.paper.id))].slice(0,6);
    }
    return [...head, ...tail];
  }
  function folderCounts(papers) {
    const counts = new Map();
    for (const paper of papers) for (const entry of paperMetadata(paper.id).folders) {
      const count = counts.get(entry.id) || {papers:0, stars:0};
      count.papers++;
      if (paperMetadata(paper.id).stars > 0) count.stars++;
      counts.set(entry.id,count);
    }
    return counts;
  }
  function folderCard(folder, count = {papers:0, stars:0}, selected = false) {
    const name = html(folder.name), lens = discoveryLenses[folder.lens_type] || discoveryLenses.custom;
    const source = folder.kind === 'core' ? '团队分类' : (folder.created_by_name ? html(folder.created_by_name)+' 创建' : '成员专题');
    return `<a class="pc-folder dr-folder" data-topic-tone="${topicTone(folder)}" href="#categories?folder=${encodeURIComponent(folder.id)}" ${selected?'aria-current="true"':''}>
      <div class="pc-folder-top"><span class="dr-folder-count">${icon('book')}${count.papers} 篇文献</span>
        ${count.stars ? '<span class="pc-star-count">'+count.stars+' 篇获荐</span>' : ''}
        <span class="pc-folder-arrow" aria-hidden="true">→</span></div>
      <h3>${name}</h3><p>${html(folder.scope_rule)}</p>
      <div class="dr-folder-lens"><span>精读视角</span><strong>${lens}</strong></div>
      <div class="pc-folder-foot"><span>${source}</span><i aria-hidden="true"></i></div>
    </a>`;
  }

  function discoveryPaper({paper, meta}, contextFolder = null) {
    const c = paper.card, id = html(paper.id);
    const links = paperFolders(paper.id);
    const primaryFolder = links.find(item => item.row.primary)?.folder || links[0]?.folder;
    const folder = contextFolder || primaryFolder;
    const category = memberships(paper.id) || '<span class="pc-unclassified">待分类</span>';
    const authors = c.authors.join(' · ');
    const summary = paper.insight?.summary?.overview || c.reading?.takeaway || c.summary;
    const source = host.paperSource?.(paper);
    const code = c.reading?.resources?.find(item => item.kind === 'code' && /^https?:\/\//i.test(item.url || ''));
    const rawState = snapshot?.lens_states?.[paper.id];
    const status = typeof rawState === 'string' ? rawState : (folder && rawState?.[folder.id]);
    const coverage = Object.values(paper.insight?.summary || {}).some(value => typeof value === 'string' && value.trim())
      ? {abstract:'摘要导读',selected_pages:'选页导读',full_text:'全文导读'}[paper.insight.coverage] || '' : '';
    const starMarker = meta.stars > 0 && meta.score >= 0.35 ? '<span class="dr-heat dr-heat-star">★ 团队热推</span>' : '';
    const marker = meta.fresh ? '<span class="dr-heat">新近收录</span>' : '';
    const note = meta.recommendation ? '<blockquote class="dr-quote"><b>'+html(meta.recommender || '团队成员')+'</b>「'+html(meta.recommendation)+'」</blockquote>' : '';
    const tags = meta.tags.map(t=>toolButton('tag-filter',t,'#'+html(t),'pc-mytag')).join('');
    const recommend = toolButton('star',paper.id,icon('star')+' '+Number(meta.stars || 0),'pc-action',
      'aria-pressed="'+Boolean(meta.starred)+'" aria-label="'+(meta.starred?'编辑我的推荐':'推荐给团队')+'，'+Number(meta.stars || 0)+' 人已推荐" title="公开团队 Star 推荐"');
    const privateAction=toolButton('tags',paper.id,icon('tag'),'pc-action','aria-label="编辑私人标签" title="添加仅自己可见的私人标签"');
    return `<article class="dr-paper paper-card pc-rec-slot" data-topic-tone="${topicTone(primaryFolder)}" data-study="${id}">
      <div class="dr-paper-head"><div class="pc-head-folders">${category}</div><div class="dr-votes">${recommend}${privateAction}</div></div>
      <div class="dr-paper-meta">${c.year?'<time>'+html(c.year)+'</time>':''}${c.venue?'<span>'+html(c.venue)+'</span>':''}${starMarker}${marker}
        ${code?'<a class="dr-code" href="'+html(code.url)+'" rel="noopener noreferrer" target="_blank">‹/› Code</a>':''}</div>
      <h3><button type="button" class="card-title" data-open="${id}" title="${html(c.title)}">${html(c.title)}</button></h3>
      ${authors?'<p class="dr-byline" title="'+html(authors)+'">'+html(authors)+'</p>':''}
      ${summary?'<p class="dr-abstract">'+html(summary)+'</p>':''}
      ${tags?'<div class="dr-private-tags" aria-label="我的私人标签"><span>我的私签</span>'+tags+'</div>':''}${note}
      <footer class="dr-paper-foot"><div class="dr-paper-lens pc-extra" data-paper="${id}">
        ${snapshot?.lens_states ? '<small data-read-paper="'+id+'" data-coverage="'+html(coverage)+'">'+html(readingLabel(status,coverage))+'</small>' : ''}
      </div><button type="button" class="dr-open" data-open="${id}">查看精读 →</button>
        <details class="dr-paper-menu"><summary aria-label="更多论文操作" title="更多论文操作">•••</summary><div>
          <button type="button" data-favorite="${id}" aria-pressed="${Boolean(paper.favorite)}">${icon('bookmark')}${paper.favorite?'取消个人收藏':'加入个人收藏'}</button>
          ${toolButton('assign',paper.id,icon('folder')+' 调整分类')}
          ${source?'<a href="'+html(source.url)+'" target="_blank" rel="noopener noreferrer">'+icon('file')+(source.local?'阅读原文':'论文来源')+'</a>':''}
        </div></details>
      </footer>
    </article>`;
  }

  function discoveryExternalCard(item) {
    const id = html(item.id);
    const folder = folderById(item.core_folder_id);
    const tone = item.core_folder_id && topicTones.includes(item.core_folder_id) ? item.core_folder_id : '';
    const folderBadge = folder
      ? `<a class="pc-membership pc-primary-folder" data-topic-tone="${html(tone)}" href="#catalog?folder=${encodeURIComponent(folder.id)}">${html(folder.name)}</a>`
      : '<span class="pc-unclassified">研究前沿</span>';
    const tier = item.tier ? String(item.tier) : 'A';
    const score = Number(item.score || 0);
    const tierBadge = `<span class="dr-ext-tier is-tier-${html(tier)}">${html(tier)} 级 · ${score}</span>`;
    const pubDate = item.published_date || item.year || '';
    const srcLabel = (item.sources || []).map(s => externalSources[s] || s)[0] || '';
    const oaPdf = safeExternalUrl(item.oa_pdf_url);
    const link = safeExternalUrl(item.landing_url) || (item.doi ? 'https://doi.org/' + encodeURIComponent(item.doi) : '');
    const authors = (item.authors || []).slice(0, 4).join(' · ') + ((item.authors || []).length > 4 ? ' 等' : '');
    const isBusy = busyExternal.has(item.id);
    return `<article class="dr-paper paper-card pc-rec-slot dr-paper-external" data-topic-tone="${html(tone)}" data-external-id="${id}">
      <div class="dr-paper-head"><div class="pc-head-folders">${folderBadge}<span class="dr-ext-badge">库外发现</span></div><div class="dr-votes">${tierBadge}</div></div>
      <div class="dr-paper-meta">${pubDate ? '<time>' + html(pubDate) + '</time>' : ''}${item.venue ? '<span>' + html(item.venue) + '</span>' : ''}${item.evidence_type ? '<span class="dr-ext-evidence">' + html(item.evidence_type) + '</span>' : ''}${srcLabel ? '<span class="dr-ext-src">' + html(srcLabel) + '</span>' : ''}${oaPdf ? '<span class="dr-heat">含开放 PDF</span>' : ''}${item.has_code ? '<span class="dr-code">‹/› Code</span>' : ''}</div>
      <h3><button type="button" class="card-title" data-community="ext-preview" data-value="${id}" title="${html(item.title)}">${html(item.title)}</button></h3>
      ${authors ? '<p class="dr-byline" title="' + html(authors) + '">' + html(authors) + '</p>' : ''}
      ${item.abstract ? '<p class="dr-abstract">' + html(item.abstract) + '</p>' : ''}
      ${item.reason ? '<blockquote class="dr-quote"><b>前沿推荐</b>「' + html(item.reason) + '」</blockquote>' : ''}
      <footer class="dr-paper-foot">
        <button type="button" class="secondary dr-ext-import-btn" data-community="ext-import" data-value="${id}" ${isBusy ? 'disabled' : ''}>${isBusy ? '导入中…' : '一键入库'}</button>
        <button type="button" class="dr-open" data-community="ext-read" data-value="${id}" ${isBusy ? 'disabled' : ''}>${isBusy ? '正在拉取 PDF…' : '入库并精读 →'}</button>
        <details class="dr-paper-menu"><summary aria-label="更多外部论文操作" title="更多外部论文操作">•••</summary><div>
          <button type="button" data-community="ext-preview" data-value="${id}">${icon('layers')}查看 7 维打分详情</button>
          ${link ? '<a href="' + html(link) + '" target="_blank" rel="noopener noreferrer">' + icon('arrow') + '查看原文来源 ↗</a>' : ''}
          ${oaPdf ? '<a href="' + html(oaPdf) + '" target="_blank" rel="noopener noreferrer">' + icon('file') + '开放 PDF ↗</a>' : ''}
          <button type="button" data-community="ext-dismiss" data-value="${id}">暂不看（仅本人隐藏）</button>
        </div></details>
      </footer>
    </article>`;
  }

  function openExternalPreview(item) {
    if (!dialog || !item) return;
    const folder = folderById(item.core_folder_id);
    const tone = item.core_folder_id && topicTones.includes(item.core_folder_id) ? item.core_folder_id : '';
    const link = safeExternalUrl(item.landing_url) || (item.doi ? 'https://doi.org/' + encodeURIComponent(item.doi) : '');
    const oaPdf = safeExternalUrl(item.oa_pdf_url);
    const breakdown = Array.isArray(item.score_breakdown) ? item.score_breakdown : [];
    const pct = Math.round((typeof item.coverage === 'number' ? item.coverage : 1) * 100);
    const id = html(item.id);
    const tier = html(item.tier || 'A');
    const score = Number(item.score || 0);
    const isBusy = busyExternal.has(item.id);
    const barsHtml = breakdown.length ? `<div class="dr-ext-rubric">
      <div class="dr-ext-rubric-head"><strong>7 维量化打分拆解</strong><span>有效维度覆盖率 ${pct}%</span></div>
      <div class="dr-ext-rubric-grid">${breakdown.map(b => {
        const hasVal = b.score !== null && b.score !== undefined;
        const valNum = hasVal ? Number(b.score) : 0;
        const w = Math.max(0, Math.min(100, valNum * 10));
        return `<div class="dr-ext-rubric-row">
          <div class="dr-ext-rubric-meta">
            <span>${html(b.label || b.key)}</span>
            <small class="${b.source === 'model' ? 'is-model' : ''}">${b.source === 'model' ? '模型' : '脚本'} · ${Number(b.weight || 0)}%</small>
            <strong>${hasVal ? html(valNum) + ' / 10' : '免罚未计'}</strong>
          </div>
          <div class="dr-ext-track" aria-hidden="true"><span class="dr-ext-fill" style="width:${hasVal ? w : 0}%"></span></div>
        </div>`;
      }).join('')}</div>
    </div>` : '';

    dialog.innerHTML = `<article class="dr-ext-preview" data-topic-tone="${html(tone)}">
      <header class="dr-ext-preview-head">
        <div class="dr-ext-preview-badges">
          ${folder ? '<span class="pc-membership pc-primary-folder" data-topic-tone="' + html(tone) + '">' + html(folder.name) + '</span>' : ''}
          <span class="dr-ext-badge">库外发现</span>
          <span class="dr-ext-tier is-tier-${tier}">${tier} 级 · ${score} 分</span>
          ${item.evidence_type ? '<span class="dr-ext-evidence">' + html(item.evidence_type) + '</span>' : ''}
          ${item.role ? '<span class="dr-ext-role">' + html(item.role) + '</span>' : ''}
        </div>
        ${toolButton('close', '', '×', 'pc-dismiss', 'aria-label="关闭库外论文预览"')}
      </header>
      <h2 id="pc-dialog-title">${html(item.title)}</h2>
      <p class="dr-ext-preview-meta">
        ${(item.authors || []).length ? '<span>' + html(item.authors.join(' · ')) + '</span>' : ''}
        ${(item.published_date || item.year) ? '<span>' + html(item.published_date || item.year) + '</span>' : ''}
        ${item.venue ? '<span>' + html(item.venue) + '</span>' : ''}
        ${item.cited_by_count ? '<span>被引 ' + Number(item.cited_by_count) + ' 次</span>' : ''}
      </p>
      ${item.reason ? '<blockquote class="dr-quote"><strong>推荐理由：</strong>' + html(item.reason) + '</blockquote>' : ''}
      ${item.focus_points ? '<p class="dr-ext-detail"><strong>阅读抓手：</strong>' + html(item.focus_points) + '</p>' : ''}
      ${item.caveat ? '<p class="dr-ext-detail is-caveat"><strong>边界提醒：</strong>' + html(item.caveat) + '</p>' : ''}
      ${barsHtml}
      ${item.abstract ? '<section class="dr-ext-abs"><h3>原始摘要</h3><p>' + html(item.abstract) + '</p></section>' : ''}
      <div class="dr-ext-links">
        ${link ? '<a class="secondary" href="' + html(link) + '" target="_blank" rel="noopener noreferrer">查看原文来源 ↗</a>' : ''}
        ${oaPdf ? '<a class="secondary" href="' + html(oaPdf) + '" target="_blank" rel="noopener noreferrer">开放 PDF 原文 ↗</a>' : ''}
      </div>
      <p class="dr-ext-disclaimer">评分仅反映当前调研的阅读优先级，不代表同行评议质量终判；当前文章尚未加入团队文献库。</p>
      <footer class="dr-ext-preview-foot">
        <button type="button" class="secondary" data-community="ext-dismiss" data-value="${id}" ${isBusy ? 'disabled' : ''}>暂不看</button>
        <div class="dr-ext-preview-cta">
          <button type="button" class="secondary" data-community="ext-import" data-value="${id}" ${isBusy ? 'disabled' : ''}>${isBusy ? '正在导入…' : '仅一键入库'}</button>
          <button type="button" class="primary" data-community="ext-read" data-value="${id}" ${isBusy ? 'disabled' : ''}>${isBusy ? '正在拉取 PDF 并入库…' : (oaPdf ? '入库并实时拉取 PDF 精读 →' : '入库题录并查看详情 →')}</button>
        </div>
      </footer>
    </article>`;
    if (!dialog.open) dialog.showModal();
  }

  async function importExternal(itemId, openReading = false) {
    if (!itemId || busyExternal.has(itemId)) return;
    const previewItem = findExternalItem(itemId);
    busyExternal.add(itemId);
    if (dialog?.open && dialog.querySelector('.dr-ext-preview')) openExternalPreview(previewItem);
    renderDiscovery(allPapers());
    try {
      const res = await host.api('/api/community/external-import', {
        method: 'POST',
        body: JSON.stringify({ id: itemId }),
      });
      await host.refresh?.(true);
      if (dialog?.open && dialog.querySelector('.dr-ext-preview')) closeDialog();
      if (openReading && res.paper_id) {
        if (res.import_mode === 'pdf') host.toast('已拉取开放 PDF 入库，正在打开 DeepSeek 全文精读…');
        else if (res.warning) host.toast(res.warning);
        else host.toast('已关联库内文献，正在打开详情…');
        host.openPaper?.(res.paper_id);
      } else {
        host.toast(res.warning || (res.import_mode === 'pdf' ? '已下载开放 PDF 并归入研究方向' : '已导入文献库并归入研究方向'));
      }
    } finally {
      busyExternal.delete(itemId);
      if (dialog?.open && dialog.querySelector('.dr-ext-preview') && previewItem) openExternalPreview(previewItem);
      if (byId('discovery-view') && !byId('discovery-view').hidden) renderDiscovery(allPapers());
    }
  }

  async function dismissExternal(itemId) {
    if (!itemId) return;
    await host.api('/api/community/external-dismiss', {
      method: 'POST',
      body: JSON.stringify({ id: itemId }),
    });
    if (dialog?.open && dialog.querySelector('.dr-ext-preview')) closeDialog();
    await load();
    host.onChange?.();
    host.toast('已从你的发现页隐藏此条库外文献');
  }
  function arrangeCards(container) {
    for (const article of container.querySelectorAll('.paper-card')) {
      const extra=article.querySelector('.pc-extra'), foot=article.querySelector('.card-bottom');
      if (!extra || !foot) continue;
      const memberships=extra.querySelector('.pc-memberships:not(.pc-private-tags)');
      if (memberships) article.querySelector('.category-label')?.replaceWith(memberships);
      const buttons=extra.querySelector('.pc-card-buttons');
      if (buttons) foot.insertBefore(buttons,foot.querySelector('.card-links'));
      if (extra.children.length) foot.before(extra); else extra.remove();
      article.classList.add('pc-paper');
      article.dataset.topicTone = article.querySelector('.pc-head-folders [data-topic-tone]')?.dataset.topicTone || '';
    }
  }
  function literatureDigest(digest) {
    if (!digest) return '';
    const list = (items, empty) => items.length ? '<ul>' + items.map(paper => {
      const url = safeExternalUrl(paper.landing_url) || (paper.doi ? 'https://doi.org/' + encodeURI(paper.doi) : '');
      const title = url ? '<a href="'+html(url)+'" target="_blank" rel="noopener noreferrer">'+html(paper.title)+'</a>' : html(paper.title);
      const info = [digest.directions[paper.core_folder_id], paper.published_date || paper.year, paper.venue,
        paper.is_preprint ? '预印本' : '', (paper.sources || []).map(s=>externalSources[s] || s).join(' / ')].filter(Boolean).join(' · ');
      return '<li>'+title+'<small>'+html(info)+'</small>'+(paper.reason ? '<small>'+html(paper.reason)+'</small>' : '')+'</li>';
    }).join('')+'</ul>' : '<p>'+html(empty)+'</p>';
    const own = digest.profile === 'matched';
    const label = own ? '我的方向 · 近 '+digest.recent_days+' 天' : '各方向近 '+digest.recent_days+' 天';
    const when = digest.edition_at ? digest.edition_at.slice(0,16).replace('T',' ')+' 北京时间' : '等待首期';
    const missed = (digest.last_attempt?.failed_sources || digest.failed_sources || []).map(s=>externalSources[s] || s);
    const notes = [when, digest.stale ? '本期有待刷新' : '', missed.length ? missed.join(' / ')+' 暂未完整更新' : ''].filter(Boolean).join(' · ');
    const personal = own || digest.profile === 'team'
      ? list(digest.recent, '当前没有匹配且出版日期已核实的近作。')
      : '<p>'+ (digest.profile === 'unavailable' ? '项目归属来源暂不可用，可先看全员精选。' : '尚未匹配到本账号的项目方向，可先看全员精选。')+'</p>';
    return '<section class="dr-digest" aria-label="文献简报"><header><h3>文献简报</h3><small>'+html(notes)+'</small></header>'+
      '<div><section><h4>'+html(label)+'</h4>'+personal+'</section><section><h4>全员精选</h4>'+
      list(digest.team_picks,'本期暂无达到推荐等级的候选。')+'</section></div></section>';
  }
  function renderDiscovery(papers) {
    const recRoot = byId('discovery-view')?.querySelector('.recommendations');
    const categories = byId('categories');
    if (!recRoot || !categories) return;
    clearTimeout(coldRefreshTimer);
    coldRefreshTimer = null;
    const myTags = mode==='private' ? [...new Set(papers.flatMap(p=>paperMetadata(p.id).tags))] : [];
    if (mode==='private' && selectedPrivateTag && !myTags.includes(selectedPrivateTag)) selectedPrivateTag='';
    const entries = papers.map(paper=>({paper, meta:paperMetadata(paper.id)}));
    const extMeta = snapshot?.external_discovery?.meta;
    let libSelections = [];
    let extSelections = [];
    if (mode === 'hot') {
      const mix = chooseHotMix(entries, snapshot?.external_discovery?.items || []);
      libSelections = mix.lib;
      extSelections = mix.ext;
    } else {
      libSelections = choosePapers(entries);
    }
    const endorsed = libSelections.filter(({meta})=>meta.stars > 0).length;
    const hotHint = extSelections.length
      ? `库内 ${libSelections.length} 篇 + 库外前沿 ${extSelections.length} 篇`
      : extMeta?.status === 'refreshing'
        ? (endorsed ? `热推 ${endorsed} 篇 + 随机探索 · 正在同步库外前沿…` : '库内推荐 · 正在后台同步库外前沿…')
        : (endorsed ? '热推 '+endorsed+' 篇 + 随机探索' : libSelections.length ? '近期热度与随机探索混排' : '');
    const hints = {hot:hotHint, top:'按团队 Star 数排序', random:'从全库随机选读', private:'只对你可见'};
    const glyph = {hot:'book',top:'star',private:'tag',random:'refresh'};
    const choices = Object.entries(modes).map(([key,label]) => {
      const shuffle = key==='random' && mode==='random';
      return toolButton(shuffle?'reshuffle':'mode', key, icon(glyph[key])+(shuffle?'再换一批':label), 'pc-tab','aria-pressed="'+(key===mode)+'"');
    }).join('') + (mode==='hot' && (libSelections.length || extSelections.length) ? toolButton('reshuffle','hot',icon('refresh')+'换一批探索','dr-reshuffle','title="刷新非置顶探索与库外前沿"') : '');
    const filters = mode==='private' && myTags.length ? '<div class="dr-tag-filters" aria-label="筛选我的私人标签">'+
      ['',...myTags].map(t=>toolButton('private-filter',t,t?'#'+html(t):'全部标签','dr-tag-filter','aria-pressed="'+(selectedPrivateTag===t)+'"')).join('')+'</div>' : '';
    const noPapers = mode==='top' ? richEmpty('团队还没有推荐论文','在论文卡片上点亮星标，就能推荐给大家。')
      : mode==='private' ? richEmpty('还没有标记的论文','用论文右上角的标签按钮，标记想精读或准备组会的文献。')
      : richEmpty('暂无可展示的论文','可以上传 PDF，或从已有专题中查找。');
    const cardsMarkup = libSelections.map(entry=>discoveryPaper(entry)).join('') + extSelections.map(item=>discoveryExternalCard(item)).join('');
    recRoot.innerHTML = `<div class="dr-section-head"><div class="dr-heading-pair"><h2 id="recommendation-title">推荐阅读</h2><span>${hints[mode]}</span></div>
      <div class="dr-modes" aria-label="推荐阅读方式">${choices}</div></div>${filters}
      <div class="pc-rec-grid dr-rec-grid">${cardsMarkup || noPapers}</div>${mode === 'hot' ? literatureDigest(snapshot?.literature_digest) : ''}`;
    if (mode === 'hot' && extMeta?.status === 'refreshing' && !extSelections.length) {
      const rev = viewRevision;
      coldRefreshTimer = setTimeout(async () => {
        if (rev !== viewRevision || mode !== 'hot' || document.hidden || window.RmpWorkspace?.visible === false || byId('discovery-view')?.hidden) return;
        await load();
        // load() advances the revision once. A later revision belongs to another request.
        if (viewRevision === rev + 1 && mode === 'hot' && byId('discovery-view')?.hidden === false) {
          renderDiscovery(allPapers());
        }
      }, 4000);
    }
    const counts = folderCounts(papers);
    const core = available().filter(f => f.kind === 'core'), custom = available().filter(f => f.kind !== 'core');
    const [section,query] = location.hash.slice(1).split('?');
    const previewId = section === 'categories' ? new URLSearchParams(query).get('folder') : null;
    const preview = previewId && available().find(f=>f.id===previewId);
    const tile = f=>folderCard(f,counts.get(f.id),f.id===previewId);
    categories.innerHTML = `<div class="dr-section-head dr-collection-head"><h2 id="categories-title">研究专题</h2>${toolButton('create','',icon('plus')+' 新建专题','dr-create')}</div>
      <div class="dr-folder-group"><h3 class="dr-subheading">团队研究方向 <span>${core.length}</span></h3>
        <div class="pc-folder-grid">${core.map(tile).join('') || richEmpty(loadError?'专题暂时无法读取':'暂无核心分类',loadError)}</div></div>
      <div class="dr-folder-group"><h3 class="dr-subheading">成员专题 <span>${custom.length}</span></h3>
        <div class="pc-folder-grid">${custom.map(tile).join('')}
          <button class="pc-add-folder dr-add-folder" type="button" data-community="create"><span>${icon('plus')}</span>
            <strong>新建专题</strong><small>支持直接上传 PDF、文件夹或 ZIP 批量建库</small></button></div></div>`;
    if (preview) {
      const items = entries.filter(({meta})=>meta.folders.some(f=>f.id===preview.id));
      const lens = discoveryLenses[preview.lens_type] || discoveryLenses.custom;
      categories.insertAdjacentHTML('beforeend',`<section class="dr-preview" id="folder-preview" aria-labelledby="dr-preview-title" tabindex="-1">
        <header class="dr-preview-head"><div><p>${icon('folder')}专题预览 · ${items.length} 篇文献</p>
          <h3 id="dr-preview-title">${html(preview.name)}</h3><span>${icon('layers')}精读视角 · ${html(lens)}</span></div>
          <div class="dr-preview-links"><a href="#catalog?folder=${encodeURIComponent(preview.id)}">查看全部 ${icon('arrow')}</a>
            <a href="#categories" class="dr-close-preview">关闭预览</a></div></header>
        <div class="dr-preview-grid">${items.slice(0,6).map(item=>discoveryPaper(item,preview)).join('') ||
          richEmpty('这个专题暂时没有论文','可以在完整专题里上传 PDF，或从已有文献中选择。')}</div>
      </section>`);
    }
    const count = byId('stat-categories');
    if (count && snapshot) count.textContent = available().length+' 个';
    const archived = folders().filter(f => f.archived || f.kind === 'archived');
    if (archived.length) {
      categories.insertAdjacentHTML('beforeend','<details class="pc-archived"><summary>已归档专题 · '+archived.length+'</summary><ul>'+archived.map(f=>'<li><strong>'+html(f.name)+'</strong>'+(f.scope_rule?'<p>'+html(f.scope_rule)+'</p>':'')+'</li>').join('')+'</ul></details>');
    }
  }
  function paperFolders(id) {
    return paperMetadata(id).folders.map(row=>({row,folder:folderById(row.id)})).filter(x=>x.folder && !x.folder.archived);
  }
  function memberships(id, compact=false) {
    const items = paperFolders(id);
    const first = items.find(x=>x.row.primary) || items[0];
    if (!first) return '';
    const link = ({row,folder}) => '<a class="pc-membership'+(row.primary?' pc-primary-folder':'')+'" data-topic-tone="'+topicTone(folder)+'" href="#catalog?folder='+encodeURIComponent(folder.id)+'">'+(row.primary?'':'＋')+html(folder.name)+'</a>';
    const cross=items.filter(x=>x!==first);
    if (!compact || !cross.length) return [first,...cross].map(link).join('');
    return link(first)+'<details class="pc-cross"><summary title="'+html(cross.map(x=>x.folder.name).join('、'))+'">＋'+cross.length+' 交叉</summary><div>'+cross.map(link).join('')+'</div></details>';
  }
  function memberActions(paper, compact) {
    const {stars,starred} = paperMetadata(paper.id), count = Number(stars || 0);
    const starLabel = (starred?'编辑我的推荐':'推荐给团队')+'，'+count+' 人已推荐';
    const opts = 'aria-label="'+starLabel+'" title="'+starLabel+'" aria-pressed="'+Boolean(starred)+'"';
    return toolButton('star',paper.id,icon('star')+' '+(compact?'':starred?'已推荐 ':'推荐 ')+count,'pc-action',opts)+
      toolButton('tags',paper.id,icon('tag')+(compact?'':' 私人标签'),'pc-action','aria-label="编辑私人标签" title="编辑私人标签"');
  }
  function cardHeader(paper) {
    if (!snapshot) return '';
    const chips = memberships(paper.id,true);
    const bookmarkLabel = (paper.favorite?'取消收藏':'收藏')+'：'+paper.card.title;
    const bookmark = '<button class="favorite '+(paper.favorite?'on':'')+'" type="button" data-favorite="'+html(paper.id)+'" aria-pressed="'+Boolean(paper.favorite)+'" aria-label="'+html(bookmarkLabel)+'" title="个人收藏">'+icon('bookmark')+'</button>';
    const publine = [paper.card.year, paper.card.venue].filter(Boolean).map(html).join(' · ');
    return '<div class="pc-card-header"><div class="pc-header-main"><div class="pc-head-folders">'+(chips || '<span class="pc-unclassified">待分类</span>')+'</div><div class="pc-head-tools">'+memberActions(paper,true)+bookmark+'</div></div>'+(publine?'<span class="pc-year" title="'+html(paper.card.venue || '')+'">'+publine+'</span>':'')+'</div>';
  }
  function readingLabel(status, coverage = '') {
    const label = {ready:'已精读', queued:'精读中', running:'精读中', error:'精读待重试'}[status] || '待精读';
    return coverage && status !== 'ready' ? coverage + ' · ' + label : label;
  }
  function cardExtras(paper, detail=false) {
    if (!snapshot || !paper?.id) return '';
    const id=paper.id, meta=paperMetadata(id);
    const provenance=meta.recommendation?'<blockquote class="pc-quote"><b>'+html(meta.recommender || '成员推荐')+'</b> '+html(meta.recommendation)+'</blockquote>':'';
    const tags = meta.tags.map(t=>toolButton('tag-filter',t,'#'+html(t),'pc-mytag')).join('');
    const sourceCode = paper.card?.reading?.resources?.find(r=>r.kind==='code' && /^https?:\/\//i.test(r.url || ''));
    const codeLink = sourceCode ? '<a href="'+html(sourceCode.url)+'" target="_blank" rel="noopener noreferrer">代码链接 ↗</a>' : '';
    const coverage = Object.values(paper.insight?.summary || {}).some(value=>typeof value==='string' && value.trim()) ? {abstract:'摘要导读',selected_pages:'选页导读',full_text:'全文导读'}[paper.insight?.coverage] || '' : '';
    const current = activeFolder();
    const membership = meta.folders.find(f=>f.id === current) || meta.folders.find(f=>f.primary) || meta.folders[0];
    const folder = membership && folderById(membership.id);
    const rawState = snapshot.lens_states?.[id];
    const stateValue = typeof rawState === 'string' ? rawState : (folder ? rawState?.[folder.id] : undefined);
    const stateLabel = snapshot.lens_states ? '<span class="pc-coverage" data-read-paper="'+html(id)+'" data-coverage="'+html(coverage)+'">'+
      html(readingLabel(stateValue, coverage))+'</span>' :
      coverage ? '<span class="pc-coverage">'+html(coverage)+'</span>' : '';
    const controls = (detail?memberActions(paper,false):'')+toolButton('assign',id,icon('folder')+' 分类','pc-action','title="调整主分类与交叉分类" aria-label="调整论文分类"');
    const badges=detail?memberships(id):'';
    return '<div class="pc-extra" data-paper="'+html(id)+'">'+(badges?'<div class="pc-memberships">'+badges+'</div>':'')+provenance+(tags?'<div class="pc-memberships pc-private-tags">'+tags+'</div>':'')+
      '<div class="pc-card-buttons">'+stateLabel+codeLink+controls+'</div></div>';
  }

  function renderCatalog(papers, view) {
    const library = byId('library-view'), heading = library?.querySelector('.catalog-heading');
    if (!heading || view !== 'catalog') return;
    arrangeCards(byId('papers'));
    const rail = library.querySelector('.library-filters');
    if (!byId('pc-catalog-cover')) {
      const cover = document.createElement('header');
      cover.id = 'pc-catalog-cover';
      library.querySelector('.library-workspace').before(cover);
      cover.innerHTML = '<div class="pc-collection-copy"><span class="pc-collection-kind"></span></div><div class="pc-collection-actions"></div>';
      cover.firstElementChild.append(heading);
      const nav = document.createElement('nav');
      nav.id = 'pc-folder-navigation';
      nav.setAttribute('aria-label','专题目录');
      rail.prepend(nav);
      const controls = document.createElement('div');
      controls.id = 'pc-catalog-controls';
      const filterHead = rail.querySelector('.filter-heading');
      filterHead.after(controls);
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'pc-filter-toggle';
      toggle.setAttribute('aria-expanded','false');
      toggle.innerHTML = icon('settings')+' 筛选与切换专题 <span aria-hidden="true">⌄</span>';
      filterHead.prepend(toggle);
      toggle.addEventListener('click',()=>{
        const expanded = toggle.getAttribute('aria-expanded') !== 'true';
        toggle.setAttribute('aria-expanded',String(expanded)); rail.dataset.expanded=String(expanded);
      });
    }
    const legacy = byId('catalog-categories')?.parentElement;
    if (legacy && !legacy.parentElement.matches('.pc-legacy')) {
      const details = document.createElement('details'); details.className = 'pc-legacy';
      details.hidden = true;
      details.innerHTML = '<summary>原始研究分类</summary>'; legacy.before(details); details.append(legacy);
    }
    const mobileLegacySelect = byId('category')?.parentElement;
    if (mobileLegacySelect) mobileLegacySelect.hidden = true;
    const folder = folderById(activeFolder()), selectedTag = privateTag();
    const favorites = byId('favorites-only').checked;
    const myTags = [...new Set(papers.flatMap(p=>paperMetadata(p.id).tags))].sort((a,b)=>a.localeCompare(b,'zh'));
    if (selectedTag && !myTags.includes(selectedTag)) myTags.unshift(selectedTag);
    const core = available().filter(f=>f.kind==='core'), members = available().filter(f=>f.kind!=='core');
    const group = (name,items)=>'<optgroup label="'+name+'">'+items.map(f=>'<option value="'+html(f.id)+'" '+(f.id===activeFolder()?'selected':'')+'>'+html(f.name)+'</option>').join('')+'</optgroup>';
    byId('pc-catalog-controls').innerHTML = '<div class="pc-filterbar"><label class="pc-mobile-folder">研究专题<select id="pc-folder-filter"><option value="">全部专题</option>'+group('团队研究方向',core)+group('成员共创专题',members)+'</select></label><label>私人标签<select id="pc-private-filter"><option value="">全部标签</option>'+myTags.map(t=>'<option value="'+html(t)+'" '+(t===selectedTag?'selected':'')+'>#'+html(t)+'</option>').join('')+'</select></label></div>';
    const catalogPapers = favorites ? papers.filter(p=>p.favorite || paperMetadata(p.id).tags.length) : papers;
    const counts = folderCounts(catalogPapers);
    const navLink = (key, name, count) => {
      const query = params();
      query.delete('page'); query.delete('category');
      if (favorites) query.set('favorites','1');
      if (key) query.set('folder',key); else query.delete('folder');
      const address = '#catalog'+(query.size?'?'+query:'');
      return '<a href="'+html(address)+'" '+(key===activeFolder()?'aria-current="page"':'')+'>'+icon(key?'folder':'book')+'<span>'+html(name)+'</span><small>'+count+'</small></a>';
    };
    const navGroup = (name,items) => items.length ? '<h3>'+name+'</h3>'+items.map(f=>navLink(f.id,f.name,counts.get(f.id)?.papers || 0)).join('') : '';
    byId('pc-folder-navigation').innerHTML = navLink('','全部专题',catalogPapers.length)+navGroup('团队研究方向',core)+navGroup('成员专题',members);
    const cover = byId('pc-catalog-cover');
    cover.dataset.kind = folder?'folder':favorites?'favorites':'all';
    const type = folder ? folder.kind === 'core' ? '团队研究方向' : '成员专题' : favorites ? '个人书架' : '团队文献库';
    cover.querySelector('.pc-collection-kind').innerHTML = icon(folder?'folder':favorites?'bookmark':'book')+type;
    const headingCount = byId('section-title')?.querySelector('span')?.textContent;
    if (folder && headingCount !== undefined) {
      byId('section-title').innerHTML = html(folder.name)+' <span>'+html(headingCount)+'</span>';
      byId('category-breadcrumb').textContent = folder.name;
      byId('catalog-description').textContent = folder.scope_rule;
    } else if (!host.currentFilters().category) {
      byId('catalog-description').textContent = favorites ? '在这里找回收藏过或加过私人标签的论文。' : '';
      byId('category-breadcrumb').textContent = favorites ? '我的收藏' : '全部文献';
      if (!favorites && headingCount !== undefined) byId('section-title').innerHTML = '全部文献 <span>'+html(headingCount)+'</span>';
    }
    const operations = cover.querySelector('.pc-collection-actions');
    let actions = toolButton('upload',folder?.id || '',icon('plus')+' 上传论文','primary');
    if (folder) {
      actions += toolButton('backfill',folder.id,icon('search')+' 查找已有文献','secondary');
      if (folder.owned) actions += '<details class="pc-collection-menu"><summary aria-label="更多专题操作">•••</summary><div>'+toolButton('edit',folder.id,'编辑专题')+toolButton('archive',folder.id,'归档专题')+'</div></details>';
    }
    operations.innerHTML = actions;
    const note = byId('favorites-note');
    if (note && !note.hidden) note.textContent = '书签保存在当前浏览器，私人标签跟随成员账号。';
  }
  function init(options) {
    host = options;
    if (installed) return;
    installed = true;
    document.addEventListener('paper-lens-state', e => {
      const {paperId, status} = e.detail;
      if (!snapshot?.lens_states || !snapshot.papers[paperId]) return;
      const next = ['ready','queued','running','error'].includes(status) ? status : '';
      if (next && snapshot.lens_states[paperId] === next) return;
      if (next) snapshot.lens_states[paperId] = next;
      else delete snapshot.lens_states[paperId];
      for (const label of document.querySelectorAll('[data-read-paper]')) {
        if (label.dataset.readPaper === paperId) {
          label.textContent = readingLabel(next || undefined, label.dataset.coverage);
        }
      }
    });
    dialog = document.createElement('dialog'); dialog.id = 'pc-dialog'; dialog.setAttribute('aria-labelledby','pc-dialog-title');
    document.body.append(dialog);
    dialog.addEventListener('close', () => {
      if (dialog.open) return;
      const topicEditor = dialog.querySelector('.pc-topic-editor');
      dialog.replaceChildren();
      if (topicEditor && location.hash.split('?')[0] === '#backfill') {
        if (window.RmpWorkspace?.child) window.RmpWorkspace.setHash('#discover', {replace: true, notify: false});
        else history.replaceState(history.state, '', '#discover');
      } else if (topicEditor && location.hash===topicOrigin && topicOpener && !topicOpener.isConnected) {
        const replacement=[...document.querySelectorAll('[data-community]')].find(el=>
          el.dataset.community===topicOpener.dataset.community && el.dataset.value===topicOpener.dataset.value);
        const focusTarget=replacement?.getClientRects().length ? replacement : replacement?.closest('details')?.querySelector('summary');
        focusTarget?.focus({preventScroll:true});
      }
      topicOpener=null;
    });
    dialog.addEventListener('click', event => {
      if (event.target.closest('a.bf-open')) closeDialog();
    });
    // Allow text entry and Escape inside this dialog without the catalogue search shortcut taking focus.
    dialog.addEventListener('keydown', e => e.stopPropagation());
    window.addEventListener('hashchange', () => {
      if(dialog.open && dialog.querySelector('.pc-topic-editor') && location.hash!==topicOrigin) closeDialog();
    });
    document.addEventListener('click',e=>{
      const trigger = e.target.closest('[data-community]');
      if (!trigger) {
        const extCard = e.target.closest('.dr-paper-external[data-external-id]');
        if (extCard && !e.target.closest('a,button,details') && !window.getSelection()?.toString()) {
          const item = findExternalItem(extCard.dataset.externalId);
          if (item) openExternalPreview(item);
          return;
        }
        const card=e.target.closest('.dr-paper[data-study]');
        if (card && !e.target.closest('a,button,details') && !window.getSelection()?.toString()) host.openPaper(card.dataset.study);
        return;
      }
      e.preventDefault();
      handle(trigger).catch(err => host.toast(err.message || '操作失败，请重试。'));
    });
    document.addEventListener('change',e=>{
      if (e.target.id === 'pc-folder-filter') navigate({folder:e.target.value, category:''});
      if (e.target.id === 'pc-private-filter') navigate({privateTag:e.target.value});
    });
  }
  function closeDialog() { if (dialog.open) dialog.close(); }
  function showDialog(title, intro, content, onSubmit, submitLabel='保存', foot='') {
    dialog.innerHTML = '<form class="pc-dialog-form"><div class="pc-dialog-head"><h2 id="pc-dialog-title">'+html(title)+'</h2>'+toolButton('close','','×','pc-dismiss','aria-label="关闭"')+'</div>'+
      (intro?'<p class="pc-dialog-intro">'+html(intro)+'</p>':'')+'<div class="pc-dialog-fields">'+content+'</div><p class="pc-error" role="alert"></p><div class="pc-dialog-foot">'+foot+toolButton('close','','取消','secondary')+(onSubmit?'<button type="submit" class="primary">'+html(submitLabel)+'</button>':'')+'</div></form>';
    if (!dialog.open) dialog.showModal();
    const form = dialog.querySelector('form'), error = form.querySelector('.pc-error');
    form.addEventListener('submit',async e=>{
      e.preventDefault();
      if (!onSubmit || form.dataset.busy) return;
      const submit = form.querySelector('[type=submit]');
      form.dataset.busy='1'; submit.disabled=true; error.textContent='';
      try {
        await onSubmit(form);
      } catch(err) { error.textContent = err.message || '保存失败，请稍后重试。'; }
      finally { delete form.dataset.busy; submit.disabled=false; }
    });
    return form;
  }
  const input = (name,label,value,attrs='')=>'<label class="pc-field">'+label+'<input name="'+name+'" value="'+html(value)+'" '+attrs+'></label>';
  const textarea = (name,label,value,attrs='')=>'<label class="pc-field">'+label+'<textarea name="'+name+'" '+attrs+'>'+html(value)+'</textarea></label>';
  function needMember() {
    if (writable()) return true;
    host.toast(loadError || '请使用已验证的团队成员身份后再操作。'); return false;
  }
  async function handle(trigger) {
    const a=trigger.dataset.community, value=trigger.dataset.value || '';
    if (a==='close') { closeDialog(); return; }
    if (a==='ext-preview') {
      const item = findExternalItem(value);
      if (item) openExternalPreview(item);
      return;
    }
    if (a==='mode' || a==='reshuffle' || a==='private-filter') {
      if (a==='mode' && modes[value]) mode = value;
      if (a==='reshuffle') { priorities.clear(); externalPriorities.clear(); }
      if (a==='private-filter') selectedPrivateTag = value;
      renderDiscovery(allPapers());
      const controls=byId('discovery-view').querySelectorAll('.dr-modes button,.dr-tag-filter');
      const next = [...controls].find(el=>a==='private-filter' ? el.dataset.community===a && el.dataset.value===value : el.dataset.value===mode);
      next?.focus({preventScroll:true}); return;
    }
    if (a==='tag-filter') { navigate({privateTag:value, favorites:true, folder:'',category:''}); return; }
    if (!needMember()) return;
    if (a==='ext-import' || a==='ext-read') { await importExternal(value, a==='ext-read'); return; }
    if (a==='ext-dismiss') { await dismissExternal(value); return; }
    if (a==='upload') { window.PaperUpload?.open(value || null); return; }
    const paper = getPaper(value), meta = paperMetadata(value), folder=folderById(value);
    if (a==='star' && paper) {
      showDialog(meta.starred?'编辑我的推荐':'推荐给团队',paper.card.title,
        textarea('note','推荐理由（选填）',meta.note || '', 'maxlength="140" rows="3" placeholder="这篇论文有什么值得同事关注？"')+'<small>推荐人和理由对团队成员可见。</small>',
        async form=>{await update('star',{paper_id:value, active:true,note:form.elements.note.value.trim()}); closeDialog(); host.toast('团队推荐已保存');},'保存推荐',
        meta.starred?toolButton('unstar',value,'撤回推荐','pc-danger'):''); return;
    }
    if (a==='unstar' && paper) {
      trigger.disabled=true;
      try { await update('star',{paper_id:value,active:false,note:''}); closeDialog();host.toast('已撤回推荐'); } finally { trigger.disabled=false; }
      return;
    }
    if (a==='tags' && paper) {
      const selected = new Set(meta.tags);
      const form=showDialog('我的私人标签',paper.card.title,
        '<p class="pc-hint">这些标签仅你自己可见，可在「我的收藏」里按标签筛选。</p><div class="pc-tags-edit"></div>'+input('newTag','添加标签','','maxlength="50" placeholder="输入后按回车"')+toolButton('add-tag','','添加到标签','secondary'),
        async form=>{ addDraft(); await update('tags',{paper_id:value,tags:[...selected]});closeDialog();host.toast('私人标签已保存'); });
      const refreshTags=()=>{form.querySelector('.pc-tags-edit').innerHTML=[...new Set([...presets,...meta.tags,...selected])].map(t=>'<button type="button" data-draft-tag="'+html(t)+'" aria-pressed="'+selected.has(t)+'">#'+html(t)+'</button>').join('');};
      function addDraft() {
        const name=form.elements.newTag.value.trim().replace(/^#+/,'').trim();
        if (name) selected.add(name);
        form.elements.newTag.value='';refreshTags();
      }
      refreshTags();
      form.addEventListener('click',e=>{
        const b=e.target.closest('[data-draft-tag]');if (b) {const t=b.dataset.draftTag; if(selected.has(t))selected.delete(t);else selected.add(t);refreshTags();}
        if(e.target.closest('[data-community="add-tag"]'))addDraft();
      });
      form.elements.newTag.addEventListener('keydown',e=>{if(e.key==='Enter' && !e.isComposing){e.preventDefault();addDraft();}});return;
    }
    if(a==='assign' && paper) { editAssignment(paper);return; }
    if(a==='create'){ openTopicDialog('',false,trigger); return; }
    if((a==='backfill'||a==='edit') && folder) {
      openTopicDialog(folder.id, a==='edit',trigger);
      return;
    }
    if(a==='archive' && folder && folder.kind!=='core') {
      showDialog('归档专题',folder.name,'<p>专题会移出分类区，论文仍然可以在全库中阅读。</p>',
        async()=>{await update('archive',{folder_id:value});closeDialog();host.navigateCatalog({});host.toast('专题已归档');},'归档');return;
    }
  }
  function editAssignment(paper) {
    const choices = available(), assigned = paperMetadata(paper.id).folders;
    if (!choices.length) {host.toast('暂无可选专题');return;}
    const primary = assigned.find(f=>f.primary)?.id || assigned[0]?.id || '';
    const secondary=new Set(assigned.filter(f=>f.id!==primary).map(f=>f.id));
    const form=showDialog('调整论文分类',paper.card.title,
      '<label class="pc-field">主方向 / 主分类<select name="primary" required><option value="">选择一个主分类</option>'+choices.map(f=>'<option value="'+html(f.id)+'" '+(f.id===primary?'selected':'')+'>'+html(f.name)+'</option>').join('')+'</select></label><fieldset class="pc-checklist"><legend>交叉方向与成员专题 · 最多四项</legend>'+choices.map(f=>'<label><input type="checkbox" name="secondary" value="'+html(f.id)+'" '+(secondary.has(f.id)?'checked':'')+'>'+html(f.name)+'</label>').join('')+'</fieldset>',
      async form=>{
        const ids = [form.elements.primary.value,...[...form.querySelectorAll('input[name=secondary]:checked')].map(el=>el.value)];
        if(ids.length>5) throw new Error('最多可设四项交叉分类。');
        await update('assign',{paper_id:paper.id,folder_ids:ids});closeDialog();host.toast('论文归属已更新');
      });
    function sync(){
      const items=[...form.querySelectorAll('input[name=secondary]')];
      items.forEach(el=>{if(el.value===form.elements.primary.value)el.checked=false;});
      const count=items.filter(el=>el.checked).length;
      items.forEach(el=>{el.disabled=el.value===form.elements.primary.value || (!el.checked && count>=4);});
    }
    form.addEventListener('change',sync);sync();
  }
  const topicDrafts = new Map();
  function showBackfillPage() {
    const params=new URLSearchParams(location.hash.split('?')[1] || '');
    openTopicDialog(params.get('folder') || '', params.get('edit')==='1');
  }
  function openTopicDialog(id='', wantsEdit=false, opener=null) {
    if(!needMember()) return;
    const folder = id && folderById(id);
    if(id && (!folder || folder.archived)) { host.toast('专题已归档或不存在'); return; }
    const edit=Boolean(folder && folder.owned && wantsEdit);
    topicOpener=opener;
    topicOrigin=location.hash;
    const key=id?(edit?'edit:':'scan:')+id:'new';
    let page=topicDrafts.get(key);
    if(!page) {
      page=document.createElement('article');
      page.className='pc-workflow pc-topic-editor';
      if(!folder || edit) topicDrafts.set(key,page);
      editFolder(page,folder || null,Boolean(folder && !edit));
    }
    if(dialog.firstElementChild!==page) dialog.replaceChildren(page);
    if(!dialog.open) {
      dialog.showModal();
      dialog.scrollTop=0;
      (page.querySelector('[name=folderName]:enabled') || page.querySelector('.pc-dismiss')).focus({preventScroll:true});
    }
  }
  async function readDroppedEntries(transfer) {
    const entries = Array.from(transfer?.items || [], item => item.webkitGetAsEntry?.()).filter(Boolean);
    if (!entries.length) return {files: Array.from(transfer?.files || []), directoryName: ''};
    const files = [];
    async function walk(entry) {
      if (entry.isFile) {
        files.push(await new Promise((resolve, reject) => entry.file(resolve, reject)));
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        while (true) {
          const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
          if (!batch.length) break;
          for (const child of batch) await walk(child);
        }
      }
    }
    for (const entry of entries) await walk(entry);
    return {files, directoryName: entries.length === 1 && entries[0].isDirectory ? entries[0].name : ''};
  }
  function editFolder(page,folder,scanOnly) {
    const selected = folder?.lens_type || 'auto';
    const lensSelect='<label class="pc-field">基础阅读视角<select name="lens">'+Object.entries(lensNames).map(([key,name])=>'<option value="'+key+'" '+(key===selected?'selected':'')+'>'+html(name)+'</option>').join('')+'</select></label>';
    const uploadPanel = scanOnly ? '' : `<section class="pc-topic-upload">
      <h3>${icon('folder')} 批量导入本专题文献（选填）</h3>
      <p class="pc-hint">成员专题默认封闭，不会自动混入他人上传的文献；在此导入的 PDF、文件夹或 ZIP 会加入本专题，并自动分发到对应团队研究方向。</p>
      <div class="pc-dropzone" tabindex="0">
        <p>拖入 PDF 文件、整个文献文件夹或 .zip 压缩包</p>
        <div class="pc-dropzone-actions">
          <button type="button" class="secondary" data-topic-pick="pdf">选择 PDF</button>
          <button type="button" class="secondary" data-topic-pick="dir">选择文件夹</button>
          <button type="button" class="secondary" data-topic-pick="zip">上传 ZIP</button>
        </div>
        <input type="file" data-topic-input="pdf" multiple accept=".pdf,application/pdf" hidden>
        <input type="file" data-topic-input="dir" multiple webkitdirectory hidden>
        <input type="file" data-topic-input="zip" accept=".zip,application/zip,application/x-zip-compressed" hidden>
      </div>
      <label class="pc-check"><input type="checkbox" name="restrictedUpload"><span>原件仅限阅（默认团队成员可在线阅读）</span></label>
      <ul class="pc-topic-files" aria-label="待导入文献列表"></ul>
    </section>`;
    const fields = '<div class="pc-composer'+(scanOnly?' pc-composer-single':'')+'"><section class="pc-topic-settings"><h3>'+icon('folder')+' 专题信息</h3>'+
      input('folderName','专题名称',folder?.name || '', 'required maxlength="80" placeholder="例如，自然对话中的语音筛查"')+
      textarea('scope','收录范围',folder?.scope_rule || '', 'required rows="4" maxlength="750" placeholder="描述这个专题收录哪些疾病、任务、语料或研究方法；精读时 AI 将自动据此生成本专题关键追问。"')+
      lensSelect+'<p class="pc-hint">每篇论文精读时都会先输出「3 个基础必答问题」，再根据专题名称与收录范围自动提炼 1–2 个领域聚焦追问，无需提前手写问题。</p></section>'+uploadPanel+'</div>';
    const title=scanOnly?'查找已有文献':folder?'编辑专题':'新建专题';
    page.innerHTML='<header class="bf-heading"><div><h2 id="pc-dialog-title">'+html(title)+'</h2><p>'+(scanOnly?'根据已保存的收录范围筛选团队文献库。':'设置专题名称与收录范围，并可直接上传一批 PDF / 文件夹 / ZIP 文档。')+'</p></div>'+toolButton('close','','×','pc-dismiss','aria-label="关闭专题窗口"')+'</header>'+
      '<form class="bf-editor"><fieldset>'+fields+'</fieldset><div class="bf-publish"><p class="pc-error" role="alert"></p>'+
      (folder && !scanOnly ? '<button type="button" class="secondary" data-scan-existing>从已有库挑选</button>' : '')+
      '<button type="submit" class="primary">'+(scanOnly?'重新扫描':folder?'保存设置':'创建专题')+'</button></div></form>'+
      '<section class="bf-results" aria-label="导入与回溯结果" hidden></section>';
    const form=page.querySelector('.bf-editor'), results=page.querySelector('.bf-results'), save=form.querySelector('[type=submit]');
    const error=form.querySelector('.pc-error');
    const queued = [];
    const fileList = form.querySelector('.pc-topic-files');
    function updateSubmitLabel() {
      if (scanOnly) return;
      const pending = queued.filter(item => item.state === 'pending' || item.state === 'error').length;
      save.textContent = currentFolder ? (pending ? `保存并导入 ${pending} 项` : '保存设置') : (pending ? `创建专题并导入 ${pending} 项` : '创建专题');
    }
    function renderQueue() {
      if (!fileList) return;
      fileList.innerHTML = queued.map((item, idx) =>
        '<li><span>'+html(item.name)+'</span><small>'+html(item.message)+'</small>'+
        (item.state === 'pending' ? '<button type="button" class="pc-inline" data-queue-remove="'+idx+'" aria-label="移除">×</button>' : '')+'</li>'
      ).join('');
      updateSubmitLabel();
    }
    function enqueueFiles(files, directoryName = '') {
      const pdfLimit = 64 * 1024 * 1024, zipLimit = 128 * 1024 * 1024;
      if (!form.elements.folderName.value.trim()) {
        if (directoryName) form.elements.folderName.value = directoryName.slice(0, 80);
        else if (files.length === 1 && /\.zip$/i.test(files[0].name)) form.elements.folderName.value = files[0].name.replace(/\.zip$/i, '').slice(0, 80);
      }
      for (const file of files) {
        const isZip = /\.zip$/i.test(file.name), isPdf = /\.pdf$/i.test(file.name);
        if (!isPdf && !isZip) {
          queued.push({file, isZip:false, name:file.webkitRelativePath || file.name, state:'skip', message:'已跳过（非 PDF/ZIP）'});
          continue;
        }
        if (!file.size || (isPdf && file.size > pdfLimit) || (isZip && file.size > zipLimit)) {
          queued.push({file, isZip, name:file.webkitRelativePath || file.name, state:'skip', message:'已跳过（超出大小上限）'});
          continue;
        }
        queued.push({file, isZip, name:file.webkitRelativePath || file.name, state:'pending', message:isZip ? 'ZIP 压缩包 · 待导入' : 'PDF · 待导入'});
      }
      renderQueue();
    }
    if (!scanOnly) {
      form.querySelectorAll('[data-topic-pick]').forEach(btn => {
        btn.addEventListener('click', () => form.querySelector('[data-topic-input="'+btn.dataset.topicPick+'"]').click());
      });
      form.querySelectorAll('[data-topic-input]').forEach(inp => {
        inp.addEventListener('change', () => {
          const files = [...inp.files];
          const dirName = inp.dataset.topicInput === 'dir' && files[0]?.webkitRelativePath ? files[0].webkitRelativePath.split('/')[0] : '';
          enqueueFiles(files, dirName);
          inp.value = '';
        });
      });
      const dropzone = form.querySelector('.pc-dropzone');
      dropzone.addEventListener('dragover', e => { e.preventDefault(); e.stopPropagation(); dropzone.classList.add('is-over'); });
      dropzone.addEventListener('dragleave', () => dropzone.classList.remove('is-over'));
      dropzone.addEventListener('drop', async e => {
        e.preventDefault(); e.stopPropagation(); dropzone.classList.remove('is-over');
        const {files, directoryName} = await readDroppedEntries(e.dataTransfer);
        if (files.length) enqueueFiles(files, directoryName);
      });
      fileList.addEventListener('click', e => {
        const rm = e.target.closest('[data-queue-remove]');
        if (rm) { queued.splice(Number(rm.dataset.queueRemove), 1); renderQueue(); }
      });
    }
    form.addEventListener('input',()=>{ if (!results.dataset.uploaded) results.hidden=true; });
    let currentFolder=folder;
    page.addEventListener('click', e => {
      if (e.target.closest('[data-scan-existing]') && currentFolder) {
        showCandidates(currentFolder, results);
      }
    });
    form.addEventListener('submit',async e=>{
      e.preventDefault();
      if(save.disabled) return;
      save.disabled=true; error.textContent='';
      const fieldset=form.querySelector('fieldset');
      fieldset.disabled=true;
      try {
        if(scanOnly) { await showCandidates(currentFolder,results); return; }
        const data = {
          name:form.elements.folderName.value.trim(), scope_rule:form.elements.scope.value.trim(),
          lens_type:form.elements.lens.value, reading_questions:[]
        };
        if(!data.name || !data.scope_rule) throw new Error('请填写专题名称和收录范围。');
        if(currentFolder){data.id=currentFolder.id;data.folder_id=currentFolder.id;}
        const result=await update('folder',data);
        const id=currentFolder?.id || result.id || result.folder?.id;
        if (!id) throw new Error('专题已提交，未获得专题编号，请刷新列表核对。');
        currentFolder=folderById(id) || {...data,id};
        if(!folder && topicDrafts.get('new')===page) {
          topicDrafts.delete('new'); topicDrafts.set('edit:'+id,page);
          page.querySelector('.bf-heading h2').textContent='编辑专题';
        }
        const pendingItems = queued.filter(item => item.state === 'pending' || item.state === 'error');
        const restricted = Boolean(form.elements.restrictedUpload?.checked);
        let imported = 0, failed = 0;
        for (const item of pendingItems) {
          item.message = item.isZip ? '正在解压并导入…' : '正在导入并归类…';
          renderQueue();
          try {
            const q = new URLSearchParams({filename:item.file.name, folder_id:id});
            if (restricted) q.set('restricted', '1');
            const res = await host.api('/api/community/upload?' + q, {
              method:'POST', headers:{'Content-Type': item.isZip ? 'application/zip' : 'application/pdf'}, body:item.file
            });
            item.state = 'done';
            if (res.archive) {
              imported += (res.added || 0) + (res.reused || 0);
              item.message = `ZIP 完成：新增 ${res.added}、复用 ${res.reused}${res.skipped ? '、跳过 ' + res.skipped : ''}`;
            } else {
              imported += 1;
              item.message = res.warning || (res.added ? '已收录并自动分配研究方向' : '已关联库中论文');
            }
          } catch (uploadErr) {
            item.state = 'error';
            item.message = uploadErr.message || '上传失败';
            failed += 1;
          }
          renderQueue();
        }
        if (pendingItems.length) await host.refresh(true);
        results.hidden = false;
        results.dataset.uploaded = '1';
        const open='<a class="primary bf-open" href="#catalog?folder='+encodeURIComponent(id)+'">进入专题查看 '+icon('arrow')+'</a>';
        const scanBtn='<button type="button" class="secondary" data-scan-existing>从已有文献库补充挑选</button>';
        results.innerHTML='<div class="bf-result-head"><div><h3 tabindex="-1">专题「'+html(currentFolder.name)+'」已保存</h3><p>'+
          (pendingItems.length ? `已关联 ${imported} 篇文献${failed ? '，失败 ' + failed + ' 项' : ''}（同时已自动分发至匹配研究方向）。` : '当前为封闭成员专题，仅包含你主动上传或手动挑入的文献。')+
          '</p></div><div class="pc-result-actions">'+scanBtn+open+'</div></div>';
        updateSubmitLabel();
      } catch(err) { error.textContent=err.message || '无法保存专题。'; }
      finally {
        save.disabled=false; fieldset.disabled=false;
        if(page.isConnected && !results.hidden) results.querySelector('.bf-result-head h3')?.focus();
      }
    });
    if(scanOnly){
      form.querySelectorAll('input,select,textarea').forEach(el=>el.disabled=true);
      save.disabled=true;
      showCandidates(folder,results).finally(()=>{save.disabled=false;});
    }
  }
  async function showCandidates(folder,area) {
    area.hidden=false;
    area.innerHTML='<div class="pc-scan-progress" role="status">正在按「'+html(folder.name)+'」的收录范围核对已有文献…</div>';
    const open='<a class="bf-open" href="#catalog?folder='+encodeURIComponent(folder.id)+'">查看专题 '+icon('arrow')+'</a>';
    const head='<div class="bf-result-head"><div><h3 tabindex="-1">存量文献回溯结果</h3><p>勾选后作为交叉分类加入「'+html(folder.name)+'」，原主分类保留。</p></div>'+open+'</div>';
    let result;
    try { result=await write('candidates',{folder_id:folder.id}); }
    catch(err){
      area.innerHTML=head+'<p class="pc-error" role="alert">'+html(err.message || '暂时无法读取候选文献。')+'</p>';
      return;
    }
    const candidatePapers=(result.candidates || []).map(c=>({candidate:c, paper:getPaper(c.paper_id)})).filter(row=>row.paper);
    const metric=(value,label)=>'<div><dt>'+label+'</dt><dd>'+html(value)+'</dd></div>';
    const metrics='<dl class="pc-review-metrics">'+metric(result.examined,'已扫描')+metric(result.recalled,'初步匹配')+metric(candidatePapers.length,'待确认')+'</dl>';
    if(!candidatePapers.length){
      area.innerHTML=head+metrics+'<div class="pc-review-empty">'+icon('search')+'<h3>暂时没有匹配的论文</h3><p>新的文献入库后，可以再次按这个范围查找。</p></div>';
      return;
    }
    const strong=candidatePapers.filter(({candidate})=>candidate.selected);
    const manual=candidatePapers.filter(({candidate})=>!candidate.selected);
    const row=({candidate:c,paper})=>{
      const main=paperFolders(paper.id).find(f=>f.row.primary)?.folder.name;
      const details=[paper.card.year,main,c.source==='model' && Number.isFinite(c.confidence)?'模型匹配 '+Math.round(c.confidence*100)+'%':''].filter(Boolean);
      return '<label class="pc-candidate"><input type="checkbox" name="papers" value="'+html(paper.id)+'" '+(c.selected?'checked':'')+'><span>'+
        (details.length?'<span class="pc-candidate-meta">'+details.map(html).join(' · ')+'</span>':'')+'<strong>'+html(paper.card.title)+'</strong>'+
        (c.reason?'<small>'+html(c.reason)+'</small>':'')+(c.quote?'<q>'+html(c.quote)+'</q>':'')+'</span></label>';
    };
    const section=(name,group)=>group.length?'<fieldset class="pc-candidate-group"><legend>'+name+' · '+group.length+' 篇</legend>'+group.map(row).join('')+'</fieldset>':'';
    const groups=section('强相关',strong)+section(result.source==='keyword'?'关键词候选':'待人工判读',manual);
    area.innerHTML=head+metrics+'<form class="bf-candidates">'+groups+'<div class="bf-confirm"><p class="pc-error" role="alert"></p><button class="primary" type="submit">确认加入</button></div></form>';
    const form=area.querySelector('form');
    const submit=form.querySelector('[type=submit]');
    form.addEventListener('submit',async event=>{
      event.preventDefault();
      if(submit.disabled) return;
      const paper_ids=[...form.querySelectorAll('[name=papers]:checked')].map(input=>input.value);
      if(!paper_ids.length) return;
      submit.disabled=true;
      form.querySelectorAll('[name=papers]').forEach(el=>el.disabled=true);
      try {
        const result=await update('backfill',{folder_id:folder.id,paper_ids});
        area.innerHTML='<div class="bf-result-head"><div role="status"><h3>已加入 '+result.added+' 篇文献</h3><p>'+html(folder.name)+(result.skipped?' · 跳过 '+Number(result.skipped)+' 篇':'')+'</p></div>'+open+'</div>';
      } catch(err) {
        form.querySelector('.pc-error').textContent=err.message || '暂时无法加入，请重试。';
        form.querySelectorAll('[name=papers]').forEach(el=>el.disabled=false);
        count();
      }
    });
    function count(){const n=form.querySelectorAll('[name=papers]:checked').length;submit.disabled=!n;submit.textContent=n?'确认加入（'+n+'）':'确认加入';}
    form.addEventListener('change',count);count();
  }
  window.PaperCommunity = {init,load,renderDiscovery,renderCatalog,showBackfillPage,filter,cardHeader,cardExtras,openFolder,activeFolder,paperMetadata,folders,
    hotTags:(folderId='') => (folderId ? snapshot?.folder_tags?.[folderId] : null) || snapshot?.hot_tags || [],
    member:()=>snapshot?.member,
    openCreate:()=>openTopicDialog()};
})();
