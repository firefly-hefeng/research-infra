const $ = (id) => document.getElementById(id);
const API_BASE = window.location.pathname.startsWith('/papers/') ? '/papers' : '';
const MANAGEMENT_VIEW = /\/manage\/?$/.test(window.location.pathname);
const MANAGE_URL = `${API_BASE}/manage#workspace`;
const canManage = () => MANAGEMENT_VIEW && state.access?.can_manage !== false;
const FAVORITES_KEY = 'research-papers:favorites:v1';
let localFavorites = new Set();
let activeFavoritesKey = FAVORITES_KEY;
function favoritesStorageKey() {
  const key = window.PaperCommunity?.member?.()?.key;
  return key ? `${FAVORITES_KEY}:${key}` : FAVORITES_KEY;
}
function loadLocalFavorites(key = favoritesStorageKey()) {
  activeFavoritesKey = key;
  let items = new Set();
  try {
    const saved = JSON.parse(window.localStorage?.getItem(key) || '[]');
    if (Array.isArray(saved)) items = new Set(saved.filter(id => /^[a-f0-9]{64}$/.test(id)));
  } catch { /* Browsing remains available when storage is disabled. */ }
  localFavorites = items;
}
loadLocalFavorites(FAVORITES_KEY);
const loadLibrary = async () => {
  const response = await api(MANAGEMENT_VIEW ? '/api/state' : '/api/catalog');
  if (!Array.isArray(response.papers) || !Array.isArray(response.jobs) || !response.agent) throw new Error('论文目录暂时无法读取。');
  const data = bibliographyState(response);
  if (!MANAGEMENT_VIEW) data.papers = data.papers.map(p => ({...p, favorite: localFavorites.has(p.id)}));
  return data;
};
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let state = {papers: [], jobs: [], agent: {}}, category = '', tag = '', selected = null;
let folder = '', privateTag = '';
let pageView = 'discover', recommendationIds = [], routeInitialized = false;
const RECOMMENDATION_LIMIT = 3;
const PAGE_SIZE = 12;
let currentPage = 1, pageCount = 1;
let providerRequest = 0, providerLoaded = false, providerBusy = false, providerSavePromise = null;
let toastTimer, searchTimer, readingPoll, readingPolling = false, readingRequest = null, renderedCardVersion = null;
let sessionRecovery, libraryLoaded = false, libraryRefreshing = false;
const noteDrafts = new Map();
const readingSections = [
  ['background', '研究背景', '这项工作从哪里出发'],
  ['problem', '研究问题', '要解决什么，难点在哪里'],
  ['method', '方法详解', '核心思路与实现过程'],
  ['experiments', '实验设计', '数据、基线与评价条件'],
  ['results', '结果与分析', '收益、对照与适用条件'],
  ['discussion', '讨论与启发', '结论的边界与研究意义'],
  ['reproduction', '复现要点', '实现设置与尚缺的信息']
];
const hasReading = c => readingSections.some(([key]) => c.reading?.[key]);
const bibliographyState = data => ({...data, papers: (data.papers || []).map(p => {
  if (p.card || !p.bibliography) return p;
  const b = p.bibliography;
  return {...p, bibliography_only: true, card: {
    title: b.title, authors: b.authors || [], year: b.year, venue: b.venue || '', doi: b.doi || '',
    category: b.category || '文献题录', tags: b.tags || [], summary: b.summary || '资料说明待补充。',
    contributions: [], limitations: [], reading: {}, evidence: [], needs_review: true,
    review_reason: '题录继承既有整理索引；本轮未逐篇核验原文，不代表已生成精读卡片。',
    updated_at: b.imported_at,
  }};
})});

function externalURL(value) {
  try { const u = new URL(value); return ['http:', 'https:'].includes(u.protocol) && !u.username && !u.password ? u.href : ''; }
  catch { return ''; }
}
function rememberNote() { if (canManage() && selected && $('notes')) noteDrafts.set(selected, $('notes').value); }
function toast(message) {
  // Native dialogs occupy the top layer; their feedback must live there too.
  const notice = $('toast');
  (document.querySelector('dialog[open]') || document.body).appendChild(notice);
  notice.textContent = message; notice.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => notice.hidden = true, 5000);
}
function showSessionRecovery() {
  if (!sessionRecovery) {
    sessionRecovery = document.createElement('section');
    sessionRecovery.className = 'session-recovery';
    sessionRecovery.setAttribute('aria-label', '恢复飞书登录');
    const message = document.createElement('p');
    message.setAttribute('role', 'status');
    message.textContent = '登录已过期。请在新标签完成飞书登录，再返回此页恢复。';
    const actions = document.createElement('div');
    actions.className = 'session-recovery-actions';
    const login = document.createElement('a');
    login.className = 'secondary';
    login.textContent = '重新登录飞书（新标签）';
    login.target = '_blank';
    login.rel = 'noopener noreferrer';
    const recover = document.createElement('button');
    recover.type = 'button';
    recover.className = 'secondary';
    recover.textContent = '已登录，恢复页面';
    recover.addEventListener('click', async () => {
      recover.disabled = true;
      message.textContent = '正在确认登录状态…';
      try {
        rememberNote();
        state = await loadLibrary();
        await window.PaperCommunity?.load();
        const recoveredFavKey = favoritesStorageKey();
        if (recoveredFavKey !== activeFavoritesKey) {
          loadLocalFavorites(recoveredFavKey);
          if (!MANAGEMENT_VIEW) state.papers = state.papers.map(p => ({...p, favorite: localFavorites.has(p.id)}));
        }
        libraryLoaded = true;
        renderLibraryNotice();
        sessionRecovery.hidden = true;
        if (routeInitialized) render(); else applyRoute();
        refreshOpenReader();
        toast('登录已恢复，可以继续阅读和保存。');
      } catch (error) {
        message.textContent = error.feishuLoginRequired
          ? '登录尚未恢复。请完成新标签中的飞书登录后重试。'
          : '暂时无法恢复登录，请稍后重试。';
      } finally { recover.disabled = false; }
    });
    actions.append(login, recover);
    sessionRecovery.append(message, actions);
    document.addEventListener('close', () => {
      if (!sessionRecovery.hidden) placeSessionRecovery();
    }, true);
  }
  const returnTo = window.RmpWorkspace?.child ? window.RmpWorkspace.returnTo()
    : window.location.pathname + (window.location.search || '') + window.location.hash;
  sessionRecovery.querySelector('a').href = '/auth/login?' + new URLSearchParams({return_to: returnTo});
  sessionRecovery.hidden = false;
  placeSessionRecovery();
}
function placeSessionRecovery() {
  const container = document.querySelector('dialog[open]') || $('main');
  if (sessionRecovery.parentNode !== container) container.prepend(sessionRecovery);
}
async function api(path, options = {}) {
  const loginRequest = path === '/api/login' && options.method === 'POST';
  const communityRequest = /^\/api\/community(?:$|\/(?:[a-z-]+|screening\/(?:import|delete))(?:\?|$))/.test(path);
  if (!MANAGEMENT_VIEW && !loginRequest && !communityRequest && ((options.method || 'GET') !== 'GET' || !['/api/catalog', '/api/graph'].includes(path))) {
    throw new Error('请从管理入口使用此功能');
  }
  const response = await fetch(API_BASE + path, {...options, headers: {'Content-Type': 'application/json', 'X-Paper-Library': '1', ...(options.headers || {})}});
  const data = await response.json().catch(() => null);
  if (response.status === 401) {
    const reason = data?.error?.code || data?.code || data?.error;
    if (reason === 'feishu_login_required') {
      showSessionRecovery();
      const error = new Error('登录已过期，请重新登录飞书。');
      error.feishuLoginRequired = true;
      throw error;
    }
    if (data?.login_required && !$('login').open) $('login').showModal();
    throw new Error(typeof data?.error === 'string' ? data.error : data?.error?.message || '访问验证未通过');
  }
  if (!response.ok) throw new Error(typeof data?.error === 'string' ? data.error : `请求失败（HTTP ${response.status}）`);
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('服务返回了无法读取的响应。');
  return data;
}
function renderLibraryNotice(message = '', retry = false) {
  if (!$('papers-notice')) { if (message && retry) toast(message); return; }
  $('papers-notice').hidden = !message;
  $('papers-status').textContent = message;
  $('retry-papers').hidden = !retry;
}
async function refresh(silent = false) {
  if (libraryRefreshing) return;
  libraryRefreshing = true;
  if (!libraryLoaded) renderLibraryNotice('正在读取文献库。');
  $('papers').setAttribute('aria-busy', String(!libraryLoaded));
  try {
    state = await loadLibrary();
    await window.PaperCommunity?.load();
    const nextFavKey = favoritesStorageKey();
    if (nextFavKey !== activeFavoritesKey) {
      loadLocalFavorites(nextFavKey);
      if (!MANAGEMENT_VIEW) state.papers = state.papers.map(p => ({...p, favorite: localFavorites.has(p.id)}));
    }
    libraryLoaded = true;
    renderLibraryNotice();
    if (routeInitialized) render(); else applyRoute();
    refreshOpenReader();
    if (!silent) toast('论文库已刷新');
  } catch (error) {
    if ($('login').open || error.feishuLoginRequired) renderLibraryNotice('登录后可读取文献库。');
    else renderLibraryNotice(libraryLoaded ? '刷新失败，当前显示上次读取的结果。' : '暂时无法读取文献库。', true);
  } finally {
    libraryRefreshing = false;
    $('papers').setAttribute('aria-busy', 'false');
  }
}
const ready = () => state.papers.filter(p => p.card);
const pending = () => state.papers.filter(p => !p.card);
const topicTags = p => [...new Set(
  (p.insight?.keywords?.length ? p.insight.keywords : p.card?.tags || []).filter(word => word && word !== p.card?.category)
)];
const authorKeywords = p => p.insight?.author_keywords?.terms || [];
const paperTags = p => [...new Set([
  ...(p.card?.tags || []).filter(word => word && word !== p.card?.category),
  ...(p.insight?.keywords || []),
  ...authorKeywords(p),
])];
const matchesTag = (p, activeTag) => {
  if (!activeTag) return true;
  if (paperTags(p).includes(activeTag)) return true;
  const q = activeTag.toLowerCase();
  const hay = [p.card.title, p.card.summary, ...(p.insight?.summary ? Object.values(p.insight.summary) : []), ...paperTags(p)].join(' ').toLowerCase();
  return hay.includes(q);
};
const countBy = (items, fn) => {
  const counts = new Map();
  items.forEach(p => new Set(fn(p)).forEach(x => counts.set(x, (counts.get(x) || 0) + 1)));
  return [...counts].sort((a,b) => b[1] - a[1] || a[0].localeCompare(b[0]));
};
function readRoute(hash = window.location.hash || '') {
  const [path, query = ''] = hash.replace(/^#/, '').split('?');
  if (path === 'backfill') return {view: 'discover', backfill: true};
  if (path === 'reader') {
    const params = new URLSearchParams(query);
    return {view: 'discover', reader: true, paperId: params.get('paper') || '', folderId: params.get('folder') || ''};
  }
  if (path === 'categories') return {view: 'discover', section: 'categories', previewFolder: new URLSearchParams(query).get('folder') || ''};
  if (path === 'screen') return {view: 'screen', runId: new URLSearchParams(query).get('id') || ''};
  if (path === 'frontier') {
    const params = new URLSearchParams(query);
    return {
      view: 'frontier',
      item: params.get('item') || '',
      issue: params.get('issue') || '',
      tab: params.get('tab') || '',
      day: params.get('day') || '',
    };
  }
  if (path === 'graph') return {view: 'graph'};
  if (path === 'workspace') return {view: MANAGEMENT_VIEW ? 'workspace' : 'discover'};
  if (!['catalog', 'library-view', 'favorites'].includes(path)) return {view: 'discover'};
  const params = new URLSearchParams(query);
  const page = Number(params.get('page'));
  return {view: 'catalog', filters: {
    category: params.get('category') || '', tag: params.get('tag') || '', query: params.get('q') || '',
    folder: params.get('folder') || '', privateTag: params.get('privateTag') || '',
    year: params.get('year') || '', favorites: path === 'favorites' || params.get('favorites') === '1',
    sort: ['hot', 'stars', 'year', 'title'].includes(params.get('sort')) ? params.get('sort') : 'newest',
    page: Number.isSafeInteger(page) && page > 0 ? page : 1
  }};
}
function catalogHash(filters = {}) {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries({category: filters.category, tag: filters.tag, q: filters.query,
    folder: filters.folder, privateTag: filters.privateTag, year: filters.year, favorites: filters.favorites ? '1' : '', sort: filters.sort === 'newest' ? '' : filters.sort,
    page: Number.isSafeInteger(filters.page) && filters.page > 1 ? filters.page : ''})) {
    if (value) params.set(name, value);
  }
  return '#catalog' + (params.size ? '?' + params.toString() : '');
}
function currentFilters() {
  return {category, tag, folder, privateTag, query: $('search').value, year: $('year').value,
    favorites: $('favorites-only').checked, sort: $('sort').value || 'newest', page: currentPage};
}
function updatePaperRoute(hash, replace, state = null) {
  if (window.RmpWorkspace?.child) {
    window.RmpWorkspace.setHash(hash, {replace, notify: false});
  } else {
    window.history[replace ? 'replaceState' : 'pushState'](state, '', hash);
  }
}
function navigateCatalog(filters = {}, replace = false, scroll = true) {
  const hash = catalogHash(filters);
  if (window.location.hash !== hash) updatePaperRoute(hash, replace);
  applyRoute(scroll);
}
function applyRoute(scroll = false) {
  clearTimeout(searchTimer);
  const route = readRoute();
  routeInitialized = true;
  if ($('detail').open && !route.reader) leaveReaderPage();
  if (route.view !== 'screen') window.PaperScreening?.stop();
  pageView = route.view;
  category = route.filters?.category || '';
  tag = route.filters?.tag || '';
  folder = route.filters?.folder || '';
  privateTag = route.filters?.privateTag || '';
  currentPage = route.filters?.page || 1;
  render(route.filters || {query: '', year: '', favorites: false, sort: 'newest'});
  if (route.reader) {
    showReaderPage(route.paperId, route.folderId);
    return;
  }
  if (route.backfill) {
    window.PaperCommunity?.showBackfillPage();
    return;
  }
  if (route.section === 'categories') {
    const section = (route.previewFolder && document.getElementById('folder-preview')) || $('categories');
    section.setAttribute('tabindex', '-1');
    section.focus({preventScroll: true});
    section.scrollIntoView({block: 'start', behavior: 'instant'});
    return;
  }
  if (scroll) {
    if (pageView === 'frontier') { $('frontier-view').focus({preventScroll:true}); window.scrollTo(0,0); return; }
    if (pageView === 'graph') {
      $('graph-title').focus({preventScroll: true});
      $('graph-view').scrollIntoView({block: 'start', behavior: 'instant'});
      return;
    }
    if (pageView === 'screen') {
      $('screen-title')?.focus({preventScroll: true});
      $('screen-view')?.scrollIntoView({block: 'start', behavior: 'instant'});
      return;
    }
    const target = $(pageView === 'discover' ? 'discovery-view' : pageView === 'workspace' ? 'management' : 'section-title');
    target.setAttribute('tabindex', '-1');
    target.focus({preventScroll: true});
    if (pageView === 'discover') window.scrollTo?.(0, 0);
    else $(pageView === 'workspace' ? 'management' : 'library-view').scrollIntoView({block: 'start', behavior: 'instant'});
  }
}
function recommendedPapers(reshuffle = false) {
  const papers = ready(), byId = new Map(papers.map(p => [p.id, p]));
  const previous = recommendationIds;
  let ids = reshuffle ? [] : previous.filter(id => byId.has(id));
  const pool = papers.filter(p => !ids.includes(p.id));
  for (let i = pool.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [pool[i], pool[j]] = [pool[j], pool[i]];
  }
  ids = [...ids, ...pool.map(p => p.id)].slice(0, RECOMMENDATION_LIMIT);
  // A requested new batch should include something new when the library allows it.
  if (reshuffle && papers.length > RECOMMENDATION_LIMIT && ids.every(id => previous.includes(id))) {
    ids[ids.length - 1] = pool.find(p => !previous.includes(p.id)).id;
  }
  recommendationIds = ids;
  return ids.map(id => byId.get(id));
}
// Category introductions describe the scope of the collection, not verified findings.
const CATEGORY_DESCRIPTIONS = Object.freeze({
  '关联研究_不计音频核心': '收录访谈转写、语言标记及相关疾病研究，提供语义与方法参考；不计入纯音频抑郁识别的核心证据。',
  '临床验证与纵向追踪': '关注临床队列、重复测量与治疗过程，考察语音标记在不同人群中的适用性，以及随症状变化的表现。',
  '音文与视听融合': '联合语音、文本、面部与视频线索，研究跨模态对齐和信息融合，用于抑郁识别与严重度估计。',
  '采集协议与基础工具': '汇集录音采集规范、基础语音模型、训练工具与统计方法，为实验设计、数据处理和结果核对提供参考。',
  '跨域泛化与可信评估': '关注跨语料、跨语言与跨人群迁移，检查说话人泄漏、录音混杂、模型选择偏差及预测可靠性。',
  '数据集Bench与算法竞赛': '收录抑郁语音及多模态数据集、公开挑战赛和参赛方法，便于查找任务定义、标签、基线与评测协议。',
  '深度学习与预训练音频': '关注深度网络、自监督语音表征与长序列建模，研究如何提取音频线索，并汇总为个体层面的判断。',
  '声学特征与病理机制': '围绕韵律、声谱、声门与构音协调等特征，探索语音变化与抑郁症状、精神运动及发声机制的联系。',
  '言语机制': '关注反刍思维、情绪表达、叙事身份与语言互动，探索表达方式、治疗关系和心理变化之间的联系。',
  '对话交互': '汇集心理健康聊天机器人、情感支持智能体及用户体验研究，关注共情互动、治疗关系与使用效果评估。',
  '传统特征与机器学习': '以手工声学特征、统计表征和传统分类回归方法为主，比较特征选择、归一化与模型设计的作用。',
  '音乐疗法': '收录即兴演奏、音乐聆听、团体节奏等干预研究与证据汇总，关注干预形式、适用人群和心理健康结局。',
  '综述与证据综合': '汇总语音抑郁评估与精神健康语音分析的综述和元分析，梳理方法、数据条件、证据质量及临床应用边界。',
  '安全监管': '关注心理健康 AI 的风险识别、不当回应与污名问题，并收录数字疗法监管资料，帮助核对使用边界。',
  '心理LLM': '收录面向心理理解、共情支持与咨询对话的大语言模型，关注训练数据、专业知识、推理能力与模型评测。',
  '治疗对话策略': '研究动机访谈、情感支持与个性化咨询中的策略规划，关注倾听、反映、回应生成及共情与安全的平衡。',
  '歌唱干预': '关注社区合唱与团体歌唱在老年人、产后人群等场景的应用，收录试验方案、效果评估和实施成本研究。',
  '机制': '现有资料侧重音乐干预的心理生理机制，围绕奖赏加工、快感缺失、疼痛体验与神经调节展开研究。',
  '基准与数据集': '收录心理咨询与情感支持对话的数据集、专家评测和对抗基准，用于核对语言模型的对话质量与安全表现。',
  '朗读言语': '关注共享朗读、团体阅读与书目疗法，探索文学参与、情绪表达和健康体验，并比较干预研究的评估方式。',
  '数字疗法': '现有资料聚焦通过自动化对话实施心理干预的研究，关注认知行为治疗等内容及随机对照试验中的效果评估。',
  '危机干预': '收录文本危机咨询、自杀风险识别与干预聊天机器人研究，关注风险发现、响应流程和用户体验评估。',
  '中文研究': '收录阅读疗法及养老院团体音乐干预的研究，帮助了解大学生与老年人群的干预设计和评估场景。',
  '综述': '现有资料聚焦心理健康与心理治疗中的大语言模型，梳理咨询场景、智能体架构、评测框架和研究方向。',
  '通用方法支撑': '收录自适应实验设计与贝叶斯推断等通用方法，为研究设计提供背景参考，不作为抑郁语音识别的直接证据。',
  '医疗器械与监管': '收录抑郁症状辅助治疗软件的注册技术审评资料，便于查阅产品用途、申报信息与技术审评要求。',
  '语言模型': '关注语言模型的结构、预训练、指令微调与评测，梳理模型如何理解和生成文本，以及不同训练方法的适用条件。',
  '数据选择': '研究训练与微调数据的筛选、采样和混合策略，比较数据质量、多样性、模型效果与计算成本之间的关系。',
  '表征学习': '关注模型如何学习有用的特征表示，涵盖自监督学习、表示质量评估与迁移能力，帮助理解特征与下游任务的联系。',
  '泛化理论': '从理论角度研究训练表现如何延伸到新数据，关注模型、数据分布与任务结构对泛化误差和学习行为的影响。',
  '核方法': '收录核学习、核岭回归与随机近似方法，关注相似性建模、统计保证及大规模计算中的效率与精度取舍。',
});
function categoryDescription(name) {
  return Object.hasOwn(CATEGORY_DESCRIPTIONS, name) ? CATEGORY_DESCRIPTIONS[name] :
    `收录与“${name}”相关的研究文献，可结合论文摘要、原文与阅读笔记，了解具体方法和适用范围。`;
}
function renderDiscovery() {
  if (window.PaperCommunity) return window.PaperCommunity.renderDiscovery(ready());
  const papers = ready(), recommendations = recommendedPapers();
  const topics = countBy(papers, p => [p.card.category]);
  $('recommendation-count').textContent = recommendations.length;
  $('recommendation-note').textContent = recommendations.length ? `随机选取 ${recommendations.length} 篇` : '';
  $('shuffle-recommendations').disabled = papers.length <= RECOMMENDATION_LIMIT;
  $('shuffle-recommendations').title = papers.length <= RECOMMENDATION_LIMIT ? '已展示全部可推荐论文' : '随机发现另一批论文';
  $('recommended-papers').innerHTML = recommendations.map(p => paperCard(p, true)).join('') ||
    '<div class="empty"><div class="empty-symbol">◇</div><h3>等待第一篇推荐论文</h3><p>论文收录后会在这里随机展示。</p></div>';
  $('category-count').textContent = topics.length;
  $('category-grid').innerHTML = topics.map(([name, count], index) => {
    return `<a class="category-card" href="${esc(catalogHash({category: name}))}" aria-label="${esc(name)}，${count} 篇论文" aria-describedby="category-description-${index}"><div class="category-copy"><h3>${esc(name)} <span class="category-card-count">${count}</span></h3><p id="category-description-${index}" class="category-description">${esc(categoryDescription(name))}</p></div></a>`;
  }).join('') || '<div class="empty"><h3>分类将随论文一起出现</h3><p>这里按论文现有分类自动汇总，不需要另行建立目录。</p></div>';
}
function render(routeFilters = null) {
  for (const id of ['guide-button', 'settings-button', 'nav-workspace', 'nav-workspace-secondary', 'pending-stat', 'export-catalog']) $(id).hidden = !canManage();
  $('management-link').hidden = canManage();
  $('management-link').href = MANAGE_URL;
  $('public-library-link').hidden = !canManage();
  $('public-library-link').href = `${API_BASE}/`;
  $('favorites-note').hidden = canManage() || !(pageView === 'catalog' && (routeFilters?.favorites ?? $('favorites-only').checked));
  const papers = ready(), tags = countBy(papers, paperTags), topics = countBy(papers, p => [p.card.category]);
  $('stat-ready').innerHTML = `${papers.length}<small>条</small>`;
  const folderCount = window.PaperCommunity?.folders().filter(f => !f.archived).length ?? topics.length;
  $('stat-categories').innerHTML = `${folderCount}<small>个</small>`;
  $('stat-tags').innerHTML = `${tags.length}<small>个</small>`;
  $('stat-pending').innerHTML = `${pending().length}<small>篇</small>`;
  $('inbox-count').textContent = pending().length;
  $('management-count').textContent = `${pending().length} 篇待处理`;
  $('nav-all-count').textContent = papers.length;
  $('nav-favorite-count').textContent = papers.filter(inPersonalLibrary).length;
  $('nav-pending-count').textContent = pending().length;
  document.querySelector('.agent-state').classList.toggle('is-running', state.running);
  $('agent-label').textContent = state.running ? '正在整理' : !state.agent.configured ? '整理通道未配置' : state.agent.mode === 'api' ? '自定义 API' : state.agent.mode === 'agent' ? 'Agent' : state.agent.api_configured ? 'Agent 优先 · API 备用' : 'Agent · API 未配置';
  $('agent-caption').textContent = state.agent.enabled ? `每日 ${state.agent.time} · ${state.agent.timezone}` : '自动调度未启用';
  $('category').innerHTML = '<option value="">全部方向</option>' + topics.map(([name, n]) => `<option value="${esc(name)}">${esc(name)} · ${n}</option>`).join('');
  if (category && !topics.some(([name]) => name === category)) $('category').insertAdjacentHTML('beforeend', `<option value="${esc(category)}">${esc(category)} · 0</option>`);
  $('category').value = category;
  const year = routeFilters?.year ?? $('year').value;
  const years = [...new Set(papers.map(p => p.card.year).filter(Boolean))].sort((a,b) => b-a);
  $('year').innerHTML = '<option value="">全部年份</option>' + years.map(y => `<option value="${y}">${y} 年</option>`).join('') + (papers.some(p => !p.card.year) ? '<option value="unknown">年份待核对</option>' : '');
  if (year && !years.some(y => String(y) === year) && !(year === 'unknown' && papers.some(p => !p.card.year))) $('year').insertAdjacentHTML('beforeend', `<option value="${esc(year)}">${esc(year === 'unknown' ? '年份待核对' : year + ' 年')} · 0</option>`);
  $('year').value = year;
  if (routeFilters) {
    $('search').value = routeFilters.query;
    $('favorites-only').checked = routeFilters.favorites;
    $('sort').value = routeFilters.sort;
  }
  $('discovery-view').hidden = pageView !== 'discover';
  $('frontier-view').hidden = pageView !== 'frontier';
  if (pageView === 'frontier') {
    const frontierRoute = readRoute();
    window.ResearchFrontier?.page($('frontier-view'), frontierRoute.item, false, {
      issue: frontierRoute.issue,
      tab: frontierRoute.tab,
      day: frontierRoute.day,
      openPaper,
    });
  } else if (!$('detail')?.open) {
    window.PaperLens?.stop?.();
  }
  $('graph-view').hidden = pageView !== 'graph';
  if (pageView === 'graph') window.LiteratureGraph?.show(api, state.papers);
  if ($('screen-view')) $('screen-view').hidden = pageView !== 'screen';
  if (pageView === 'screen') window.PaperScreening?.show({
    api, openPaper, refresh,
    folders: () => window.PaperCommunity?.folders() || [],
    toast,
  }, readRoute().runId);
  $('library-view').hidden = pageView !== 'catalog';
  $('management').hidden = pageView !== 'workspace' || !canManage();
  const activeNav = pageView === 'catalog' && $('favorites-only').checked ? 'favorites' : pageView;
  ['discover', 'frontier', 'catalog', 'screen', 'favorites', 'workspace'].forEach(name => {
    const navEl = $('nav-' + name);
    if (!navEl) return;
    if (name === activeNav) navEl.setAttribute('aria-current', 'page');
    else navEl.removeAttribute('aria-current');
  });
  $('catalog-categories').innerHTML = [['', papers.length], ...topics].map(([name, count]) =>
    `<a href="${esc(catalogHash({...currentFilters(), category: name, page: 1}))}"${category === name ? ' aria-current="page"' : ''}><span>${esc(name || '全部分类')}</span><span>${count}</span></a>`).join('');
  const dynamicTags = window.PaperCommunity?.hotTags?.(folder);
  $('tag-cloud-title').textContent = folder ? '本专题热门标签' : (dynamicTags?.length ? '研究方向热门标签' : '热门主题标签');
  $('tag-cloud').innerHTML = dynamicTags?.length
    ? dynamicTags.map(item => `<button class="chip ${tag === item.tag ? 'active' : ''}" data-tag="${esc(item.tag)}">${esc(item.tag)}<small>${item.count}</small></button>`).join('')
    : tags.slice(0, 10).map(([name]) => `<button class="chip ${tag === name ? 'active' : ''}" data-tag="${esc(name)}">${esc(name)}</button>`).join('');
  $('inbox-path').textContent = $('guide-path').textContent = state.inbox || '';
  $('run').disabled = !state.agent.configured || state.running;
  $('run').textContent = state.running ? '正在整理…' : state.agent.configured ? '开始整理' : '请先配置整理方式';
  renderDiscovery(); renderPapers(); renderInbox(); renderJobs();
}
function normalizePaperQuery(query) {
  let candidate = query.replace(/^doi:\s*/i, '');
  if (/^https?:\/\/(?:dx\.)?doi\.org\//i.test(candidate)) {
    try { candidate = decodeURIComponent(new URL(candidate).pathname.slice(1)); }
    catch { return query; }
  }
  return /^10\.\d+\/\S+$/.test(candidate) ? candidate : query;
}
function inPersonalLibrary(paper) {
  return paper.favorite || Boolean(window.PaperCommunity?.paperMetadata(paper.id)?.tags?.length);
}
function renderPapers() {
  const query = normalizePaperQuery($('search').value.trim()).toLowerCase();
  const year = $('year').value;
  $('catalog-search-clear').hidden = !$('search').value.trim();
  let papers = ready().filter(p => (!$('favorites-only').checked || inPersonalLibrary(p)) && (!category || p.card.category === category) && (!tag || matchesTag(p, tag)) && (!year || (year === 'unknown' ? !p.card.year : String(p.card.year) === year)) && (!window.PaperCommunity || window.PaperCommunity.filter(p)));
  const terms = query.split(/\s+/).filter(Boolean);
  papers = papers.filter(p => {
    const haystack = [p.card.title, ...p.card.authors, p.card.doi, p.card.summary, ...p.card.contributions, ...authorKeywords(p), ...paperTags(p), p.card.venue, ...readingSections.map(([key]) => p.card.reading?.[key] || ''), p.insight?.abstract?.text, ...Object.values(p.insight?.summary || {}), p.notes].join(' ').toLowerCase();
    return terms.every(q => haystack.includes(q) || (p.card.category || '').toLowerCase().includes(q));
  });
  const sortBy = $('sort').value;
  const communityMeta = id => window.PaperCommunity?.paperMetadata(id) || {score: 0, stars: 0};
  if (sortBy === 'hot') papers.sort((a,b) => (communityMeta(b.id).score - communityMeta(a.id).score) || (communityMeta(b.id).stars - communityMeta(a.id).stars) || ((b.card.year || 0) - (a.card.year || 0)));
  else if (sortBy === 'stars') papers.sort((a,b) => (communityMeta(b.id).stars - communityMeta(a.id).stars) || (communityMeta(b.id).score - communityMeta(a.id).score) || ((b.card.year || 0) - (a.card.year || 0)));
  else if (sortBy === 'year') papers.sort((a,b) => (b.card.year || 0) - (a.card.year || 0));
  else if (sortBy === 'title') papers.sort((a,b) => a.card.title.localeCompare(b.card.title));
  $('section-title').innerHTML = `${$('favorites-only').checked ? '我的收藏' : category ? esc(category) : '全部论文'} <span>${papers.length}</span>`;
  $('category-breadcrumb').textContent = category || '全部论文';
  $('catalog-description').textContent = category ? categoryDescription(category) : '可搜索作者关键词，或按主题标签筛选。';
  $('clear-filters').hidden = !tag && !privateTag && !year && !query && !$('favorites-only').checked;
  const activeFolderObj = folder ? window.PaperCommunity?.folders?.().find(f => f.id === folder) : null;
  const summary = [
    $('favorites-only').checked && '仅看收藏',
    activeFolderObj?.name || folder,
    !folder && category,
    privateTag && `私签 #${privateTag}`,
    tag && `标签 ${tag}`,
    query && `关键词「${$('search').value.trim()}」`,
    year && (year === 'unknown' ? '年份待核对' : year + ' 年')
  ].filter(Boolean);
  $('filter-summary').hidden = !summary.length;
  $('filter-summary').textContent = `当前筛选：${summary.join(' / ')} · ${papers.length} 篇论文`;
  pageCount = Math.max(1, Math.ceil(papers.length / PAGE_SIZE));
  const page = Math.min(Math.max(1, currentPage), pageCount);
  if (page !== currentPage) {
    currentPage = page;
    if (pageView === 'catalog') updatePaperRoute(catalogHash(currentFilters()), true);
  }
  const offset = (currentPage - 1) * PAGE_SIZE;
  $('papers-prev').disabled = currentPage <= 1;
  $('papers-next').disabled = currentPage >= pageCount;
  $('page-label').textContent = `第 ${currentPage} / ${pageCount} 页`;
  $('page-summary').textContent = papers.length ? `显示 ${offset + 1}–${Math.min(offset + PAGE_SIZE, papers.length)} 条，共 ${papers.length} 条文献` : '共 0 条文献';
  $('papers-pagination').hidden = !papers.length;
  $('papers').innerHTML = papers.slice(offset, offset + PAGE_SIZE).map(p => paperCard(p)).join('') || `<div class="empty"><div class="empty-symbol">⌕</div><h3>${ready().length ? '没有找到匹配的论文' : '暂无论文'}</h3><p>${ready().length ? '试试其他关键词，或清除方向、主题标签与年份筛选。' : '论文收录后将在这里展示。'}</p></div>`;
  window.PaperCommunity?.renderCatalog(ready(), pageView);
}
function relatedPapers(paper) {
  const terms = item => new Set([...topicTags(item), ...authorKeywords(item)]
    .map(word => word.trim().toLowerCase()).filter(Boolean));
  const labels = new Map();
  for (const word of [...topicTags(paper), ...authorKeywords(paper)]) {
    const key = word.trim().toLowerCase();
    if (key && !labels.has(key)) labels.set(key, word);
  }
  const matches = [];
  for (const candidate of ready()) {
    if (candidate.id === paper.id) continue;
    const keywords = terms(candidate);
    const shared = [...labels].filter(([key]) => keywords.has(key)).map(([,label]) => label);
    if (shared.length) matches.push({paper: candidate, shared});
  }
  return matches.sort((a,b) => b.shared.length - a.shared.length ||
    a.paper.card.title.localeCompare(b.paper.card.title) || a.paper.id.localeCompare(b.paper.id)).slice(0, 3);
}
function paperSource(p) {
  if (p.fulltext_available === true && (!p.bibliography || p.bibliography.fulltext_policy === 'public')) {
    return {url: `${API_BASE}/api/papers/${p.id}/pdf`, local: true};
  }
  const doi = p.card?.doi || p.bibliography?.doi;
  if (doi) return {url: `https://doi.org/${encodeURIComponent(doi)}`, local: false};
  for (const value of [p.bibliography?.url, p.card?.url, p.bibliography?.source_url]) {
    const url = externalURL(value);
    if (url) return {url, local: false};
  }
  return null;
}
function paperCard(p, recommended = false) {
  const c = p.card, source = paperSource(p);
  const tags = topicTags(p).slice(0, 3);
  const header = window.PaperCommunity?.cardHeader(p) || `<div class="card-top"><span class="category-label">${recommended || !category ? esc(c.category) : ''}</span><span class="card-year">${c.year || '年份未注明'}</span><button class="favorite ${p.favorite ? 'on' : ''}" data-favorite="${p.id}" aria-label="${p.favorite ? '取消收藏' : '收藏'}：${esc(c.title)}" aria-pressed="${p.favorite}"><svg class="icon" aria-hidden="true"><use href="#icon-bookmark"/></svg></button></div>`;
  return `<article class="paper-card ${recommended ? 'recommended-card' : ''}">${recommended ? (window.PaperCommunity ? '' : '<span class="sr-only">随机推荐</span>') : ''}${header}<button class="card-title" title="${esc(c.title)}" data-open="${p.id}">${esc(c.title)}</button><div class="authors" title="${esc(c.authors.join(' · '))}">${esc(c.authors.join(' · ') || '作者未注明')}</div><p class="summary">${esc(p.insight?.summary?.overview || c.reading?.takeaway || c.summary)}</p>${tags.length ? `<div class="card-tags"><span class="card-tag-label">主题标签</span>${tags.map(t => `<button class="chip" data-tag="${esc(t)}">${esc(t)}</button>`).join('')}</div>` : ''}<div class="card-bottom"><span class="journal" title="${esc(c.venue)}">${esc(c.venue || '')}</span><div class="card-links">${p.bibliography?.fulltext_policy === 'restricted' ? '<span class="source-unavailable">原件限阅</span>' : ''}<button data-open="${p.id}">详情</button>${source ? `<a href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">${source.local ? '阅读原文' : '论文来源'}</a>` : p.bibliography?.fulltext_policy === 'restricted' ? '' : '<span class="source-unavailable">暂无原文</span>'}</div></div>${window.PaperCommunity?.cardExtras(p) || ''}</article>`;
}

function renderInbox() {
  $('inbox-list').innerHTML = pending().map(p => `<div class="queue-item"><div><h3>${esc(p.filename)}</h3><p>${esc(p.error || '等待阅读、归类并生成论文卡片')}</p><p>${esc(p.source)}</p></div><span class="status-review">${p.status === 'error' ? '处理失败 · 可重试' : '等待整理'}</span></div>`).join('') || '<p class="queue-clear">✓ 暂无待整理论文</p>';
}
const date = value => value ? new Date(value).toLocaleString('zh-CN', {timeZone: 'Asia/Shanghai', hour12: false}) : '—';
function renderJobs() {
  $('schedule-info').innerHTML = `<p class="panel-hint">${state.agent.enabled ? '每日 ' + esc(state.agent.time) + '（' + esc(state.agent.timezone) + '）自动整理' : '自动调度未启用'}${state.running ? ' · 正在整理中' : ''}</p>${!state.agent.configured ? '<p class="panel-hint">配置 Agent 或 API 后，可在这里查看处理结果。</p>' : ''}${state.scheduler_error ? `<p class="warning">${esc(state.scheduler_error)}</p>` : ''}`;
  $('job-count').textContent = state.jobs.length;
  const statuses = {completed: '已完成', partial: '部分完成', failed: '失败', running: '运行中', interrupted: '被中断'};
  $('jobs').innerHTML = state.jobs.map(j => `<article class="job"><h3>${j.result.task === 'reading' ? '详细解读' : '整理任务'} #${j.id} · ${statuses[j.status] || esc(j.status)}</h3><p>已整理 ${j.result.completed || 0} 篇 · 失败 ${j.result.failed || 0} 篇</p>${j.result.providers ? `<p>Agent ${j.result.providers.agent} 篇 · API ${j.result.providers.api} 篇 · 自动切换 ${j.result.fallbacks || 0} 次 · 输出修正 ${j.result.repairs || 0} 次</p>` : ''}${(j.result.items || []).filter(x => x.attempts.some(a => a.error)).map(x => `<p>${esc(x.filename)}：${x.attempts.map(a => `${a.provider === 'api' ? 'API' : 'Agent'}${a.number === 2 ? '（修正）' : ''} ${a.error ? esc(a.error) : '卡片校验通过'}`).join(' → ')}</p>`).join('')}<p>${(j.result.errors || []).map(e => esc((e.filename || '') + ' ' + e.message)).join('<br>')}</p>${j.result.log_file ? `<p>日志文件：${esc(j.result.log_file)}</p>` : ''}${j.result.log_warning ? `<p>${esc(j.result.log_warning)}</p>` : ''}<small>${date(j.started)} → ${date(j.finished)} · 北京时间</small></article>`).join('') || '<p class="panel-hint">暂无自动整理记录。</p>';
}
// Reflow the displayed abstract independently of the stored PDF text and its citations.
function abstractTextForDisplay(abstract) {
  let text = abstract.text.replace(/\r\n?/g, '\n').replace(/[ \t]*\n[ \t]*/g, '\n');
  if (abstract.language === 'zh') {
    // Some PDF extractors insert a blank line even in the middle of a Chinese word.
    text = text.replace(/([\p{Script=Han}，、])\n+(?=\p{Script=Han})/gu, '$1');
    text = text.replace(/([\p{Script=Han}，、。！？；：）])\n(?=[\p{Script=Han}，、。！？；：（）])/gu, '$1');
  }
  return text.split(/\n{2,}/)
    .map(paragraph => paragraph.replace(/\u00ad\n/g, '').replace(/([-‐])\n(?=\p{L})/gu, '$1').replace(/\n/g, ' '))
    .join('\n\n');
}

const cardVersion = p => p?.card ? `${p.id}:${p.card.updated_at || p.updated}:${p.insight?.updated_at || ""}` : null;
let renderedReaderFolder = '';
let readerTrigger = null;
let readerOrigin = '';
function readerHash(paperId, folderId = '') {
  const params = new URLSearchParams();
  if (paperId) params.set('paper', paperId);
  if (folderId) params.set('folder', folderId);
  return '#reader' + (params.size ? '?' + params.toString() : '');
}
function rememberReaderOrigin() {
  if (!$('detail').open) {
    readerTrigger = document.activeElement;
    readerOrigin = window.location.hash || '';
  }
}
function leaveReaderPage() {
  if ($('detail').open) $('detail').close();
}
function handleReaderClose() {
  if ($('detail').open) return;
  rememberNote();
  window.PaperLens?.stop();
  const paperId = selected;
  selected = null;
  renderedReaderFolder = '';
  renderedCardVersion = null;
  if (readRoute().reader) {
    updatePaperRoute('#discover', true);
  } else if (readerOrigin === (window.location.hash || '') && readerTrigger && !readerTrigger.isConnected && paperId) {
    // A refresh can replace the card while the native dialog is open.
    const cards = document.querySelectorAll('[data-open]');
    Array.from(cards).find(card => card.dataset.open === paperId && !card.closest('dialog') && card.getClientRects().length)?.focus({preventScroll: true});
  }
  readerTrigger = null;
  readerOrigin = '';
}
function refreshOpenReader() {
  if (!$('detail').open) return;
  const route = readRoute();
  if (route.reader) showReaderPage(route.paperId, route.folderId);
  else if (selected && cardVersion(state.papers.find(p => p.id === selected)) !== renderedCardVersion) openPaper(selected, true);
}
function showReaderPage(paperId, folderId = '') {
  const papers = ready();
  const paper = paperId ? papers.find(item => item.id === paperId) : papers[0];
  if (!paper) {
    rememberReaderOrigin();
    rememberNote();
    window.PaperLens?.stop();
    selected = null;
    renderedCardVersion = null;
    renderedReaderFolder = '';
    $('detail-content').innerHTML = '<h2 class="reader-empty" id="detail-title">' +
      (paperId ? '这篇论文不在当前文献库中。' : '文献库暂时没有可阅读的论文。') + '</h2>';
    if (!$('detail').open) $('detail').showModal();
    return;
  }
  if (!paperId) updatePaperRoute(readerHash(paper.id, folderId), true, window.history.state);
  if (selected !== paper.id || renderedReaderFolder !== folderId || renderedCardVersion !== cardVersion(paper) || !$('detail').open) {
    openPaper(paper.id, selected === paper.id, folderId);
  }
}
function openPaper(id, keepPosition = false, preferredFolderId = null) {
  const p = state.papers.find(p => p.id === id);
  if (!p?.card) return;
  rememberReaderOrigin();
  rememberNote();
  const scroll = keepPosition && selected === id ? $('detail').scrollTop : 0;
  const route = readRoute();
  const retainedFolder = keepPosition && selected === id ? renderedReaderFolder : '';
  renderedReaderFolder = preferredFolderId ?? (retainedFolder || folder || route.previewFolder || '');
  selected = id;
  if (route.reader && (route.paperId !== id || route.folderId !== renderedReaderFolder)) {
    updatePaperRoute(readerHash(id, renderedReaderFolder), true, window.history.state);
  }
  renderedCardVersion = cardVersion(p);
  const c = p.card, r = c.reading || {}, insight = p.insight, pdf = `${API_BASE}/api/papers/${id}/pdf`, source = paperSource(p), sections = [];
  const fieldNames = {title: '标题', authors: '作者', year: '年份', venue: '会议 / 期刊', summary: '核心摘要', contributions: '主要贡献', limitations: '适用范围与局限', doi: 'DOI', 'reading.takeaway': '研究速览', 'reading.result_table': '实验对照', 'reading.resources': '研究资源', ...Object.fromEntries(readingSections.map(([key, title]) => ['reading.' + key, title]))};
  const paragraphs = value => String(value).split(/\n\s*\n/).filter(x => x.trim()).map(x => `<p class="reading-paragraph">${esc(x)}</p>`).join('');
  const citations = field => {
    const refs = c.evidence.map((e, i) => ({...e, index: i + 1})).filter(e => e.field === field);
    return refs.length ? `<div class="section-sources"><span>原文依据</span>${refs.map(e => `<button data-evidence="${e.index}" title="查看第 ${e.index} 条原文依据">[${e.index}] 第 ${e.page} 页</button>`).join('')}</div>` : '';
  };
  const section = (key, title, subtitle, body, field) => {
    sections.push([key, title]);
    return `<section class="detail-section" id="reader-${key}" tabindex="-1"><div class="reading-section-heading"><h3>${esc(title)}</h3></div>${body}${field ? citations(field) : ''}</section>`;
  };
  const pageLink = page => source?.local
    ? `<a href="${pdf}#page=${page}" target="_blank" rel="noopener">PDF 第 ${page} 页</a>`
    : `<span>原文第 ${page} 页</span>`;
  const sourceReferences = (evidence = []) => {
    const refs = evidence.filter(e => Number.isSafeInteger(e.page) && e.page > 0);
    return refs.length ? `<details class="insight-evidence"><summary>原文依据 · ${[...new Set(refs.map(e => e.page))].map(page => `第 ${page} 页`).join('、')}</summary>${refs.map(e => `<blockquote>${esc(e.quote)}<cite>${pageLink(e.page)}</cite></blockquote>`).join('')}</details>` : '';
  };
  let article = '';
  const keywords = authorKeywords(p);
  if (keywords.length) {
    const terms = keywords.map(word => `<li>${esc(word)}</li>`).join('');
    article += section('author-keywords', '作者关键词', '',
      `<ul class="author-keywords">${terms}</ul>${sourceReferences(insight.author_keywords.evidence)}`);
  }
  const tags = topicTags(p);
  if (tags.length) {
    const buttons = tags.map(tag => `<button class="chip" data-detail-tag="${esc(tag)}">${esc(tag)}</button>`).join('');
    article += section('topic-tags', '主题标签', '', `<div class="insight-tags">${buttons}</div>`);
  }
  if (insight?.abstract) {
    const a = insight.abstract;
    const pages = [...new Set((a.pages || []).filter(page => Number.isSafeInteger(page) && page > 0))];
    const language = {en: '英文', zh: '中文', other: '原文'}[a.language] || '原文';
    const body = a.status === 'available' && a.text?.trim()
      ? `<div class="abstract-metadata"><span>${language}摘要${insight.source_method === 'ocr' ? ' · 扫描件文字识别' : ''}</span>${pages.map(pageLink).join('')}</div><div class="original-abstract"${['en', 'zh'].includes(a.language) ? ` lang="${a.language}"` : ''}>${paragraphs(abstractTextForDisplay(a))}</div>`
      : `<p class="reading-paragraph insight-missing">${esc(a.reason || '尚未提取到原文摘要。')}</p>`;
    article += section('abstract', '原文摘要', '', body);
  }
  if (insight?.summary) {
    const labels = {overview: '概述', problem: '研究问题', method: '研究方法', findings: '主要结果', limitations: '局限与适用范围'};
    const body = Object.entries(labels).filter(([key]) => insight.summary[key]?.trim()).map(([key, label]) => `<div class="insight-summary-part" id="insight-${key}">${key === 'overview' ? '' : `<h4>${label}</h4>`}${paragraphs(insight.summary[key])}${sourceReferences(insight.evidence?.filter(e => e.field === 'summary.' + key))}</div>`).join('');
    const coverage = {abstract: '基于原文摘要整理', selected_pages: '基于部分原文整理', full_text: '基于论文全文整理'}[insight.coverage] || '根据现有论文内容整理';
    if (body) article += section('chinese-summary', '中文导读', '', `<p class="insight-caption insight-coverage">${coverage}${insight.source_method === 'ocr' ? ' · 扫描件文字识别' : ''}</p>${body}`);
  }
  if (!insight) article += section('summary', '索引简介', '', paragraphs(c.summary), 'summary');
  else if (c.summary) article += section('index-summary', '索引简介', '', `<details class="index-summary"><summary>查看原有索引简介</summary>${paragraphs(c.summary)}</details>`);
  if (c.contributions.length) article += section('contributions', '主要贡献', '这篇论文带来了什么', `<ol class="contribution-list">${c.contributions.map(x => `<li>${esc(x)}</li>`).join('')}</ol>`, 'contributions');
  readingSections.forEach(([key, title, subtitle]) => {
    if (r[key]) article += section(key, title, subtitle, paragraphs(r[key]), 'reading.' + key);
    if (key === 'results' && r.result_table?.rows?.length) {
      const t = r.result_table;
      article += section('result-table', '实验对照', '指标与结论需结合原文实验条件阅读', `<div class="results-table" role="region" aria-label="实验结果表" tabindex="0"><table><caption>${esc(t.caption || '论文报告的实验结果')}</caption><thead><tr>${t.columns.map(x => `<th scope="col">${esc(x)}</th>`).join('')}</tr></thead><tbody>${t.rows.map(row => `<tr>${row.map((x, i) => i === 0 ? `<th scope="row">${esc(x)}</th>` : `<td>${esc(x)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`, 'reading.result_table');
    }
  });
  if (c.limitations.length) article += section('limitations', '适用范围与局限', '哪些结论还不能下', `<ul class="limitation-list">${c.limitations.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`, 'limitations');
  if (r.resources?.length) article += section('resources', '开源与研究资源', '论文提供的链接；可达性、许可证与复现结果尚未核验', `<div class="resource-list">${r.resources.map(x => { const url = externalURL(x.url); return url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer"><span class="resource-kind">${{code: '代码', data: '数据', project: '项目', other: '资源'}[x.kind] || '资源'}</span><span>${esc(x.label)}<small>${esc(new URL(url).hostname)}</small></span><span aria-hidden="true">↗</span></a>` : `<p>${esc(x.label)} · 链接不可用</p>`; }).join('')}</div>`, 'reading.resources');
  if (c.year_note) article += section('version', '版本说明', '', paragraphs(c.year_note));
  if (!p.bibliography_only) article += section('evidence', '原文依据', '点击页码回到 PDF 核对；引文存在不代表解读必然正确', `<details id="evidence-details"><summary>${c.evidence.length} 条可追溯引用 <span>展开原文摘录</span></summary>${c.evidence.map((e, i) => `<div class="evidence" id="evidence-${i + 1}" tabindex="-1"><div><span class="evidence-index">[${i + 1}]</span> ${esc(fieldNames[e.field] || e.field)}${pageLink(e.page)}</div><blockquote>${esc(e.quote)}</blockquote></div>`).join('')}</details>`);
  if (p.bibliography_only) article += section('bibliography', '题录来源', '', `<p class="reading-paragraph">${p.bibliography.provenance?.length ? '标题、作者与索引简介来自以下已有文献索引。' : '此条题录尚未登记索引来源。'}</p><ul class="bibliography-provenance">${(p.bibliography.provenance || []).map(source => `<li><strong>${esc(source.label)}</strong>${source.record_id ? `<span>记录 ${esc(source.record_id)}</span>` : ''}</li>`).join('')}</ul>`);
  const related = relatedPapers(p);
  if (related.length) {
    const links = related.map(({paper, shared}) => `<li><button type="button" class="related-title" data-open="${esc(paper.id)}">${esc(paper.card.title)}</button><small>共同关键词或主题 · ${shared.map(esc).join('、')}</small></li>`);
    article += section('related', '相关阅读', '', `<ul class="related-papers">${links.join('')}</ul>`);
  }
  if (canManage()) article += section('notes', '阅读笔记', '', `<textarea id="notes" aria-label="阅读笔记" placeholder="记录阅读笔记" maxlength="20000">${esc(noteDrafts.has(id) ? noteDrafts.get(id) : p.notes)}</textarea><div class="note-footer"><button class="secondary" id="save-notes">保存笔记</button><span id="notes-status" role="status">${noteDrafts.has(id) && noteDrafts.get(id) !== p.notes ? '有未保存的修改' : ''}</span></div>`);
  $('detail-content').innerHTML = `<header class="reader-header"><div class="eyebrow">${esc(c.category)}</div><h2 id="detail-title">${esc(c.title)}</h2><p class="detail-authors">${esc(c.authors.join(' · ') || '作者未注明')}</p><div class="reader-byline"><span>${esc(c.venue || '出版信息未注明')}</span><span>${c.year || '年份未注明'}</span></div><div class="detail-actions">${p.bibliography?.fulltext_policy === 'restricted' ? '<span class="source-unavailable">原件限阅</span>' : ''}${source ? `<a class="primary" href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">${source.local ? '阅读 PDF 原文' : '查看论文来源'}</a>${source.local ? `<a class="secondary" href="${pdf}" download="${esc(p.filename)}">下载 PDF</a>` : ''}` : p.bibliography?.fulltext_policy === 'restricted' ? '' : '<span class="source-unavailable">暂未收录原文文件或来源链接</span>'}<button class="secondary" data-favorite="${id}">${p.favorite ? '已收藏' : '收藏'}</button></div>${c.needs_review && !p.bibliography_only ? `<p class="review-note">待核对：${esc(c.review_reason)}</p>` : ''}</header>
    <div class="reader-columns"><main class="reader-article">${!insight && r.takeaway ? `<div class="reading-takeaway"><p>${esc(r.takeaway)}</p>${citations('reading.takeaway')}</div>` : ''}<div class="reading-update" ${!canManage() || p.bibliography_only ? 'hidden' : ''}><p id="reading-status" role="status"></p><button class="secondary" id="generate-reading" ${!canManage() || p.bibliography_only ? 'hidden' : ''} ${state.running || !state.agent.configured || !p.available ? 'disabled' : ''}>${hasReading(c) ? '更新详细解读' : '生成详细解读'}</button></div>${article}</main>
    <aside class="reader-aside"><div class="reader-aside-inner"><nav class="reader-toc" aria-label="本篇阅读目录"><p>目录</p>${sections.map(([key, title]) => `<button data-section="reader-${key}">${esc(title)}</button>`).join('')}</nav><div class="reader-facts"><h3>文献信息</h3><dl><dt>发表年份</dt><dd>${c.year || '未注明'}</dd>${c.doi ? `<dt>DOI</dt><dd><a href="https://doi.org/${esc(encodeURIComponent(c.doi))}" target="_blank" rel="noopener noreferrer">${esc(c.doi)}</a></dd>` : ''}<dt>更新时间</dt><dd>${date(insight?.updated_at || c.updated_at || p.updated)}</dd></dl><details><summary>文件信息</summary><p>${esc(p.filename)}</p>${canManage() && p.pdf ? `<p>位置：${esc(p.pdf)}</p>` : ''}<p>SHA-256：${id}</p></details></div></div></aside></div>`;
  if (!$('detail').open) $('detail').showModal();
  if (window.PaperLens && window.PaperCommunity) {
    $('detail').classList.add('pi-reader');
    $('close-detail').textContent = '‹ 返回';
    const content = $('detail-content');
    const header = content.querySelector('.reader-header');

    header.querySelector('.eyebrow')?.remove();
    header.querySelector('.reader-byline')?.remove();
    header.querySelector('.review-note')?.remove();
    header.insertAdjacentHTML('beforeend', window.PaperCommunity.cardExtras(p, true));

    const membershipsRow = header.querySelector('.pc-memberships:not(.pc-private-tags)');
    const badges = document.createElement('div');
    badges.className = 'pi-badges';
    const venueLabel = [c.year, c.venue].filter(Boolean).join(' · ');
    if (venueLabel) {
      const vb = document.createElement('span');
      vb.className = 'pi-badge pi-badge-venue';
      vb.textContent = venueLabel;
      badges.append(vb);
    }
    if (membershipsRow) {
      membershipsRow.querySelectorAll('.pc-membership').forEach(link => {
        link.textContent = link.textContent.replace(/^＋/, '');
        badges.append(link);
      });
      membershipsRow.remove();
    }
    const codeResource = r.resources?.find(item => item.kind === 'code' && externalURL(item.url));
    if (codeResource) {
      const cb = document.createElement('a');
      cb.className = 'pi-badge pi-badge-code';
      cb.href = externalURL(codeResource.url);
      cb.target = '_blank';
      cb.rel = 'noopener noreferrer';
      cb.textContent = '</> Code available ↗';
      badges.append(cb);
    }
    const kwSeen = new Set();
    [...topicTags(p), ...authorKeywords(p)].forEach(kw => {
      const trimmed = String(kw || '').trim();
      const key = trimmed.toLowerCase();
      if (!trimmed || kwSeen.has(key) || kwSeen.size >= 6) return;
      const idx = kwSeen.size;
      kwSeen.add(key);
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'pi-badge ' + (idx % 2 === 0 ? 'pi-kw-warm' : 'pi-kw-violet');
      chip.dataset.detailTag = trimmed;
      chip.textContent = trimmed;
      badges.append(chip);
    });
    const authorsNode = header.querySelector('.detail-authors');
    authorsNode?.after(badges);

    const hasOriginalAbstract = insight?.abstract?.status === 'available' && Boolean(insight.abstract.text?.trim());
    const abstractText = hasOriginalAbstract ? abstractTextForDisplay(insight.abstract) : (c.summary || '');
    const actionsNode = header.querySelector('.detail-actions');
    if (abstractText.trim()) {
      const absBlock = document.createElement('div');
      absBlock.className = 'pi-abstract-block';
      const absLabel = document.createElement('h3');
      absLabel.className = 'pi-abstract-label';
      absLabel.textContent = hasOriginalAbstract ? 'ABSTRACT' : 'SUMMARY';
      const absBody = document.createElement('div');
      absBody.className = 'pi-abstract-body';
      if (hasOriginalAbstract && ['en', 'zh'].includes(insight.abstract.language)) absBody.lang = insight.abstract.language;
      absBody.innerHTML = paragraphs(abstractText);
      absBlock.append(absLabel, absBody);
      if (abstractText.length > 1000) {
        absBody.classList.add('is-collapsed');
        const toggle = document.createElement('button');
        toggle.type = 'button';
        toggle.className = 'pi-abstract-toggle';
        toggle.textContent = '展开完整摘要';
        toggle.addEventListener('click', () => {
          const collapsed = absBody.classList.toggle('is-collapsed');
          toggle.textContent = collapsed ? '展开完整摘要' : '收起摘要';
        });
        absBlock.append(toggle);
      }
      badges.after(absBlock);
    }

    const tools = header.querySelector('.pc-extra .pc-card-buttons');
    if (tools && actionsNode) {
      tools.querySelectorAll('.pc-action').forEach(btn => actionsNode.append(btn));
      tools.remove();
    }
    const privateTags = header.querySelector('.pc-private-tags');
    if (privateTags) {
      privateTags.className = 'pi-private-tags';
      const prefix = document.createElement('span');
      prefix.textContent = '我的私签';
      privateTags.prepend(prefix);
      header.append(privateTags);
    }
    const recQuote = header.querySelector('.pc-quote');
    if (recQuote) {
      recQuote.className = 'pi-rec-quote';
      header.append(recQuote);
    }
    header.querySelector('.pc-extra')?.remove();

    header.insertAdjacentHTML('afterend', '<section id="paper-lens" tabindex="-1" aria-label="AI 精读分析"></section>');
    const articleNode = content.querySelector('.reader-article');
    if (articleNode) {
      ['reader-author-keywords', 'reader-topic-tags', 'reader-abstract', 'reader-summary', 'reader-index-summary', 'reader-chinese-summary']
        .forEach(secId => articleNode.querySelector('#' + secId)?.remove());
      articleNode.querySelector('.reading-takeaway')?.remove();
      const notesSec = articleNode.querySelector('#reader-notes');
      const remaining = [...articleNode.querySelectorAll('section.detail-section')].filter(sec => sec !== notesSec);
      if (notesSec) {
        notesSec.classList.add('pi-notes-card');
        articleNode.prepend(notesSec);
      }
      if (remaining.length) {
        const more = document.createElement('details');
        more.className = 'pi-more-details';
        const moreSum = document.createElement('summary');
        moreSum.textContent = '更多文献线索与档案信息';
        more.append(moreSum);
        remaining.forEach(sec => more.append(sec));
        articleNode.append(more);
      } else if (!notesSec) {
        content.querySelector('.reader-columns')?.remove();
      }
    }

    window.PaperLens.open(p);
  } else {
    $('detail').classList?.remove('pi-reader');
  }
  $('detail').scrollTop = scroll;
  updateReadingStatus();
  if (state.running) startReadingPoll();
}
function updateReadingStatus() {
  if (!$('detail').open || !selected || !$('reading-status')) return;
  const p = state.papers.find(p => p.id === selected);
  if (!canManage() || p?.bibliography_only) { $('generate-reading').hidden = true; $('reading-status').textContent = ''; return; }
  const job = state.jobs.find(j => j.result.task === 'reading' && j.result.paper_ids?.includes(selected));
  const busy = state.running || readingRequest === selected;
  $('generate-reading').disabled = busy || !state.agent.configured || !p?.available;
  $('generate-reading').textContent = busy && (job?.status === 'running' || readingRequest === selected) ? '正在生成…' : hasReading(p.card) ? '更新详细解读' : '生成详细解读';
  $('reading-status').textContent = busy ? '整理任务进行中，可以继续阅读；完成后详情会自动更新。' : job?.status === 'failed' ? '上次生成未完成，原有内容已保留。' + (job.result.errors?.[0]?.message || '可在整理记录中查看原因并重试。') : !p?.available ? '原件缺失，暂时无法补充解读。' : !state.agent.configured ? '请先在论文库的整理设置中配置 Agent 或 API。' : '仅在点击后调用当前配置的 Agent / API，处理这一篇论文。';
}
function startReadingPoll() {
  if (!canManage()) return;
  if (readingPoll) return;
  readingPoll = setInterval(async () => {
    if (readingPolling) return;
    readingPolling = true;
    try {
      state = await loadLibrary();
      render();
      if ($('detail').open && cardVersion(state.papers.find(p => p.id === selected)) !== renderedCardVersion) openPaper(selected, true);
      updateReadingStatus();
      if (!state.running) { clearInterval(readingPoll); readingPoll = null; }
    } catch (e) { toast(e.message); clearInterval(readingPoll); readingPoll = null; }
    finally { readingPolling = false; }
  }, 2500);
}
document.addEventListener('click', async event => {
  const b = event.target.closest('button'); if (!b) return;
  try {
    if (b.dataset.tag) navigateCatalog({... (pageView === 'catalog' ? currentFilters() : {}), tag: tag === b.dataset.tag ? '' : b.dataset.tag, page: 1});
    if (b.dataset.detailTag) navigateCatalog({tag: b.dataset.detailTag});
    if (b.dataset.open) {
      openPaper(b.dataset.open);
    }
    if (b.dataset.section || b.dataset.evidence) {
      if (b.dataset.evidence) $('evidence-details').open = true;
      const target = $(b.dataset.section || 'evidence-' + b.dataset.evidence);
      target?.focus({preventScroll: true});
      target?.scrollIntoView({behavior: 'smooth', block: 'start'});
      document.querySelectorAll('[data-section]').forEach(x => x.classList.toggle('active', x === b));
    }
    if (b.id === 'generate-reading' && canManage()) {
      b.disabled = true;
      readingRequest = selected;
      updateReadingStatus();
      try {
        await api(`/api/papers/${selected}/reading`, {method: 'POST', body: '{}'});
        toast('已开始生成这篇论文的详细解读');
        await refresh(true);
        startReadingPoll();
      } finally { readingRequest = null; updateReadingStatus(); }
    }
    if (b.dataset.favorite) {
      const p = state.papers.find(p => p.id === b.dataset.favorite);
      b.disabled = true;
      if (canManage()) {
        await api(`/api/papers/${p.id}`, {method: 'PATCH', body: JSON.stringify({favorite: !p.favorite})});
        await refresh(true);
      } else {
        if (p.favorite) localFavorites.delete(p.id); else localFavorites.add(p.id);
        p.favorite = localFavorites.has(p.id);
        try { window.localStorage?.setItem(activeFavoritesKey, JSON.stringify([...localFavorites])); }
        catch { toast('收藏仅在本次浏览中保留'); }
        render();
      }
      if ($('detail').open && selected === p.id) openPaper(p.id, true);
    }
    if (b.id === 'save-notes' && canManage()) {
      const paperId = selected, value = $('notes').value;
      b.disabled = true;
      await api(`/api/papers/${paperId}`, {method: 'PATCH', body: JSON.stringify({notes: value})});
      noteDrafts.set(paperId, value);
      await refresh(true);
      if (selected === paperId && $('notes-status')) $('notes-status').textContent = $('notes').value === value ? '已保存' : '有未保存的修改';
      b.disabled = false;
      toast('阅读笔记已保存');
    }
  } catch (e) { toast(e.message); b.disabled = false; }
});
$('detail').addEventListener('input', e => { if (e.target.id === 'notes') { noteDrafts.set(selected, e.target.value); $('notes-status').textContent = '有未保存的修改'; } });
$('search').addEventListener('input', () => {clearTimeout(searchTimer); $('catalog-search-clear').hidden = !$('search').value.trim(); searchTimer = setTimeout(() => navigateCatalog({...currentFilters(), page: 1}, true, false), 120);});
$('search').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); clearTimeout(searchTimer); navigateCatalog({...currentFilters(), page: 1}, false, false); } });
$('catalog-search-submit').onclick = () => { clearTimeout(searchTimer); navigateCatalog({...currentFilters(), page: 1}, false, false); };
$('catalog-search-clear').onclick = () => { clearTimeout(searchTimer); $('search').value = ''; navigateCatalog({...currentFilters(), query: '', page: 1}, false, false); };
$('year').onchange = $('sort').onchange = $('favorites-only').onchange = () => navigateCatalog({...currentFilters(), page: 1}, false, false);
$('category').onchange = () => navigateCatalog({...currentFilters(), category: $('category').value, page: 1}, false, false);
$('clear-filters').onclick = () => navigateCatalog({category: folder ? '' : category, folder, sort: $('sort').value}, false, false);
$('discovery-search-form').onsubmit = event => { event.preventDefault(); navigateCatalog({query: $('discovery-search').value.trim()}); };
if (!window.PaperCommunity) $('shuffle-recommendations').onclick = () => { recommendedPapers(true); renderDiscovery(); };
$('papers-prev').onclick = () => { if (currentPage > 1) navigateCatalog({...currentFilters(), page: currentPage - 1}); };
$('papers-next').onclick = () => { if (currentPage < pageCount) navigateCatalog({...currentFilters(), page: currentPage + 1}); };
window.addEventListener('hashchange', () => applyRoute(true));
$('grid-view').onclick = () => {$('papers').classList.remove('list'); $('grid-view').classList.add('selected'); $('list-view').classList.remove('selected'); $('grid-view').setAttribute('aria-pressed', 'true'); $('list-view').setAttribute('aria-pressed', 'false');};
$('list-view').onclick = () => {$('papers').classList.add('list'); $('list-view').classList.add('selected'); $('grid-view').classList.remove('selected'); $('grid-view').setAttribute('aria-pressed', 'false'); $('list-view').setAttribute('aria-pressed', 'true');};
$('guide-button').onclick = () => { if (canManage()) $('guide').showModal(); };
$('guide-open-upload').onclick = () => { $('guide').close(); window.PaperUpload?.open(); };
$('close-guide').onclick = () => $('guide').close(); $('close-detail').onclick = leaveReaderPage;
$('detail').addEventListener('close', handleReaderClose);
$('refresh').onclick = () => refresh();
if ($('retry-papers')) $('retry-papers').onclick = () => refresh();
$('copy-path').onclick = async () => {try {await navigator.clipboard.writeText(state.inbox); toast('路径已复制');} catch {toast('请手动复制上方路径');}};
$('scan').onclick = async () => { $('scan').disabled = true; try {const r = await api('/api/scan', {method:'POST',body:'{}'}); await refresh(true); toast(`发现 ${r.added} 篇新论文，归档 ${r.duplicates} 份重复文件${r.skipped.length ? '；' + r.skipped.join('；') : ''}`);} catch(e){toast(e.message);} finally {$('scan').disabled = false;} };
$('run').onclick = async () => {try {await api('/api/run', {method:'POST',body:'{}'}); toast('整理任务已启动'); await refresh(true);} catch(e){toast(e.message);}};
$('login-form').onsubmit = async e => {e.preventDefault(); try {await api('/api/login', {method:'POST',body:JSON.stringify({password:$('password').value})}); $('password').value=''; $('login').close(); await refresh(true);} catch(error){$('login-error').textContent=error.message;}};
$('login').addEventListener('cancel', e => e.preventDefault());
document.addEventListener('keydown', event => {
  if (event.key !== '/' || !['discover','catalog','graph'].includes(pageView) ||
      ['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName) ||
      document.activeElement.isContentEditable || document.querySelector('dialog[open]')) return;
  event.preventDefault();
  $(pageView === 'graph' ? 'graph-query' : pageView === 'discover' ? 'discovery-search' : 'search').focus();
});
window.PaperCommunity?.init({api, refresh, openPaper, navigateCatalog, paperCard, paperSource, toast, currentFilters, getPapers: ready, onChange: () => {
  render();
  if ($('detail').open && selected) openPaper(selected, true);
}});
window.PaperUpload?.init({api, refresh, getPapers: ready, folders: () => window.PaperCommunity?.folders() || [], navigateCatalog, currentFilters});
setInterval(() => {
  if (!document.hidden && window.RmpWorkspace?.visible !== false && !document.querySelector('dialog[open]')) refresh(true);
}, 30000);
refresh(true);

function describeProvider() {
  const mode = $('provider-mode').value;
  $('provider-description').textContent = mode === 'auto' ? '先尝试 Agent；未接入、超时、调用失败或卡片校验失败时，自动改用已配置的 API。每篇论文只归档一次。' : mode === 'agent' ? '只调用服务器上的 Agent，失败后保留论文等待重试。' : '直接调用自定义 API，使用同一份 skill 生成并校验卡片。';
}
async function loadProviderSettings() {
  const request = ++providerRequest;
  providerLoaded = false;
  providerBusy = true;
  $('provider-fields').disabled = true;
  $('save-provider').disabled = true;
  $('retry-settings').hidden = true;
  $('settings-status').textContent = '正在加载整理设置…';
  try {
    // A reopened dialog must wait for an earlier save before reading its result.
    if (providerSavePromise) await providerSavePromise.catch(() => {});
    if (request !== providerRequest || !$('provider-settings').open) return;
    const c = await api('/api/settings');
    if (request !== providerRequest || !$('provider-settings').open) return;
    fillProviderSettings(c);
    providerLoaded = true;
    $('settings-status').textContent = '';
  } catch (error) {
    if (request !== providerRequest || !$('provider-settings').open) return;
    $('settings-status').textContent = `设置加载失败：${error.message}`;
    $('retry-settings').hidden = false;
  } finally {
    if (request === providerRequest && $('provider-settings').open) {
      providerBusy = false;
      $('provider-fields').disabled = !providerLoaded;
      $('save-provider').disabled = !providerLoaded;
    }
  }
}
function fillProviderSettings(c) {
  $('provider-mode').value = c.mode;
  $('api-base-url').value = c.api_base_url;
  $('api-model').value = c.api_model;
  $('api-key').value = '';
  $('clear-api-key').checked = false;
  $('api-key-status').textContent = c.api_key_set ? '已保存密钥 · 留空可保留' : '尚未设置密钥（无鉴权的本地服务可留空）';
  $('api-timeout').value = c.api_timeout;
  $('agent-timeout').value = c.agent_timeout;
  $('api-json-mode').checked = c.api_json_mode;
  $('agent-config-status').textContent = c.agent_error || (c.agent_configured ? 'Agent 命令已配置，实际可用性以任务结果为准。' : 'Agent 未配置；自动模式下可直接使用已配置的 API。');
  describeProvider();
}
function openProviderSettings() {
  if (!canManage()) return;
  if ($('provider-settings').open) return;
  $('provider-settings').showModal();
  return loadProviderSettings();
}
$('provider-settings').addEventListener('close', () => {
  ++providerRequest;
  providerLoaded = false;
  providerBusy = false;
  $('api-key').value = '';
  $('clear-api-key').checked = false;
  $('provider-fields').disabled = true;
  $('save-provider').disabled = true;
});
$('settings-button').onclick = $('workspace-settings').onclick = openProviderSettings;
$('close-settings').onclick = () => $('provider-settings').close();
$('retry-settings').onclick = () => { if ($('provider-settings').open && !providerBusy) return loadProviderSettings(); };
$('provider-mode').onchange = describeProvider;
$('provider-form').onsubmit = async event => {
  event.preventDefault();
  if (!providerLoaded || providerBusy || !$('provider-settings').open) return;
  const payload = {
    mode: $('provider-mode').value, api_base_url: $('api-base-url').value.trim(),
    api_model: $('api-model').value.trim(), api_key: $('api-key').value,
    clear_api_key: $('clear-api-key').checked, api_json_mode: $('api-json-mode').checked,
    api_timeout: Number($('api-timeout').value), agent_timeout: Number($('agent-timeout').value)
  };
  if (payload.mode === 'api' && (!payload.api_base_url || !payload.api_model)) {
    $('settings-status').textContent = '请填写 API Base URL 和模型名称'; return;
  }
  const request = ++providerRequest;
  providerBusy = true;
  $('provider-fields').disabled = true;
  $('save-provider').disabled = true;
  $('settings-status').textContent = '正在保存整理设置…';
  const saving = api('/api/settings', {method: 'PATCH', body: JSON.stringify(payload)});
  providerSavePromise = saving;
  try {
    const c = await saving;
    if (request === providerRequest && $('provider-settings').open) {
      fillProviderSettings(c);
      $('settings-status').textContent = c.configured ? '已保存，对下一批整理生效' : '已保存，请继续配置可用的整理通道';
    }
    await refresh(true);
  } catch (error) {
    if (request === providerRequest && $('provider-settings').open) $('settings-status').textContent = error.message;
  } finally {
    if (providerSavePromise === saving) providerSavePromise = null;
    if (request === providerRequest && $('provider-settings').open) {
      providerBusy = false;
      $('provider-fields').disabled = false;
      $('save-provider').disabled = false;
    }
  }
};
