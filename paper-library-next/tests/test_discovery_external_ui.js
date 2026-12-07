'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');

const source = fs.readFileSync('web/community.js', 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));

function libPaper(idx, title, stars = 0) {
  const id = String(idx).padStart(64, '0');
  return {
    id,
    card: {
      title,
      authors: ['Author ' + idx],
      year: 2024,
      venue: 'Interspeech',
      doi: '10.1000/lib.' + idx,
      tags: ['帕金森'],
      summary: 'Library paper summary ' + idx,
      reading: {},
    },
    favorite: false,
  };
}

function extPaper(idx, dir, title, hasPdf = true) {
  return {
    id: 'ext-000' + idx,
    core_folder_id: dir,
    title,
    authors: ['Ext Author ' + idx],
    year: 2026,
    published_date: '2026-11-1' + idx,
    venue: hasPdf ? 'arXiv' : 'Movement Disorders',
    doi: '10.1000/ext.' + idx,
    cited_by_count: idx * 5,
    abstract: 'External abstract content for testing item ' + idx,
    sources: [hasPdf ? 'arxiv' : 'pubmed'],
    landing_url: 'https://example.org/paper/' + idx,
    oa_pdf_url: hasPdf ? 'https://example.org/paper/' + idx + '.pdf' : '',
    has_code: hasPdf,
    evidence_type: hasPdf ? '开源方法' : 'RCT/临床试验',
    score: 86 - idx * 2,
    tier: 'S',
    coverage: 0.94,
    score_breakdown: [
      { key: 'relevance', label: '调研契合度', source: 'model', weight: 30, score: 9.0 },
      { key: 'momentum', label: '学术引用动量', source: 'script', weight: 10, score: null },
    ],
    role: '最新前沿',
    reason: '与团队研究方向高度契合 ' + idx,
    focus_points: '重点关注实验设置',
    caveat: '边界提示 ' + idx,
  };
}

function createHarness(apiHandler, timers = {setTimeout, clearTimeout}) {
  const docHandlers = new Map();
  const nodes = new Map();
  const makeNode = id => ({
    id,
    innerHTML: '',
    textContent: '',
    hidden: false,
    open: false,
    dataset: {},
    children: [],
    addEventListener(name, fn) { this['_ev_' + name] = fn; },
    append(n) { this.children.push(n); },
    replaceChildren() { this.innerHTML = ''; },
    insertAdjacentHTML(_pos, markup) { this.innerHTML += markup; },
    querySelector(sel) {
      if (sel === '.recommendations') return nodes.get('recommendations');
      if (sel === '.dr-ext-preview') return this.innerHTML.includes('dr-ext-preview') ? {} : null;
      if (sel === '.pc-topic-editor') return null;
      return null;
    },
    querySelectorAll() { return []; },
    setAttribute() {},
    showModal() { this.open = true; },
    close() { this.open = false; this['_ev_close']?.(); },
    focus() {},
  });
  nodes.set('discovery-view', makeNode('discovery-view'));
  nodes.set('recommendations', makeNode('recommendations'));
  nodes.set('categories', makeNode('categories'));
  nodes.set('stat-categories', makeNode('stat-categories'));

  const document = {
    getElementById: id => nodes.get(id) || null,
    createElement: tag => makeNode('el-' + tag),
    body: { append(node) { nodes.set(node.id || 'pc-dialog', node); } },
    addEventListener(name, fn) { docHandlers.set(name, fn); },
    querySelectorAll: () => [],
  };
  const window = {
    location: { hash: '#discover' },
    history: { replaceState() {} },
    addEventListener() {},
    getSelection: () => null,
  };
  const ctx = { document, window, location: window.location, URLSearchParams, ...timers };
  vm.runInNewContext(source, ctx);

  let papers = [
    libPaper(1, 'Library Paper 1'),
    libPaper(2, 'Library Paper 2'),
    libPaper(3, 'Library Paper 3'),
    libPaper(4, 'Library Paper 4'),
    libPaper(5, 'Library Paper 5'),
  ];
  const opened = [];
  const toasts = [];
  let refreshes = 0;

  window.PaperCommunity.init({
    api: apiHandler,
    refresh: async () => {
      refreshes++;
      await window.PaperCommunity.load();
    },
    openPaper: id => opened.push(id),
    navigateCatalog: () => {},
    paperSource: () => null,
    toast: msg => toasts.push(msg),
    currentFilters: () => ({}),
    getPapers: () => papers,
    onChange: () => window.PaperCommunity.renderDiscovery(papers),
  });

  return {
    api: window.PaperCommunity,
    get recHtml() { return nodes.get('recommendations').innerHTML; },
    get dialog() { return nodes.get('pc-dialog'); },
    opened,
    toasts,
    get refreshes() { return refreshes; },
    addPaper(p) { papers.push(p); },
    async clickCommunity(action, value = '') {
      const target = {
        closest(sel) {
          if (sel === '[data-community]') return { dataset: { community: action, value }, disabled: false };
          return null;
        },
      };
      await docHandlers.get('click')({ target, preventDefault() {} });
      await flush();
    },
  };
}

test('发现文献近期推荐呈现 4 库内 + 2 库外混排、轻量预览与入库精读闭环', async () => {
  const calls = [];
  const extPool = [
    extPaper(1, 'neuro_speech', '<script>alert(1)</script>External Parkinson Study', true),
    extPaper(2, 'audio_llm', 'External Audio LLM Study', false),
  ];
  const snapshotPayload = () => ({
    literature_digest: {
      edition_at: '2026-12-07T14:30:00+08:00', recent_days: 30, profile: 'matched', stale: false,
      directions: {neuro_speech: '神经认知与多病种语音'}, recent: [extPool[0]].filter(Boolean), team_picks: [],
      last_attempt: {failed_sources: ['arxiv']},
    },
    folders: [
      { id: 'neuro_speech', name: '神经认知与多病种语音', kind: 'core', scope_rule: 's', lens_type: 'neuro_speech', archived: false },
      { id: 'audio_llm', name: '音频大模型、记忆与可信推理', kind: 'core', scope_rule: 's', lens_type: 'audio_llm', archived: false },
      { id: 'psych', name: '精神心理与情感计算', kind: 'core', scope_rule: 's', lens_type: 'psych', archived: false },
    ],
    papers: Object.fromEntries([1, 2, 3, 4, 5].map(i => [String(i).padStart(64, '0'), { folders: [{ id: 'neuro_speech', primary: true }], stars: 1, starred: false, tags: ['待精读'], score: 0.9 }])),
    member: { name: '测试成员', authenticated: true, key: 'k1' },
    external_discovery: {
      items: extPool,
      meta: { status: 'ready', refreshed_at: 1733000000, stale: false, mode: 'deepseek', count: extPool.length },
    },
  });

  const h = createHarness(async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', body: opts.body && JSON.parse(opts.body) });
    if (url === '/api/community') return snapshotPayload();
    if (url === '/api/community/external-import') {
      const id = JSON.parse(opts.body).id;
      const newPid = id === 'ext-0001' ? 'a'.repeat(64) : 'b'.repeat(64);
      h.addPaper(libPaper(9, 'Imported External', 0));
      return { id, paper_id: newPid, added: true, import_mode: id === 'ext-0001' ? 'pdf' : 'bibliography', fulltext_available: id === 'ext-0001', warning: '' };
    }
    if (url === '/api/community/external-dismiss') {
      const id = JSON.parse(opts.body).id;
      const idx = extPool.findIndex(x => x.id === id);
      if (idx >= 0) extPool.splice(idx, 1);
      return { ok: true };
    }
    throw new Error('Unexpected call: ' + url);
  });

  await h.api.load();
  h.api.renderDiscovery([1, 2, 3, 4, 5].map(i => libPaper(i, 'Library Paper ' + i)));

  const libCount = (h.recHtml.match(/data-study="/g) || []).length;
  const extCount = (h.recHtml.match(/data-external-id="/g) || []).length;
  assert.equal(libCount, 4);
  assert.ok(h.recHtml.includes('我的方向 · 近 30 天'));
  assert.ok(h.recHtml.includes('全员精选'));
  assert.ok(h.recHtml.includes('arXiv 暂未完整更新'));
  assert.equal(extCount, 2);
  assert.ok(h.recHtml.includes('库外发现'));
  assert.ok(h.recHtml.includes('一键入库'));
  assert.ok(h.recHtml.includes('入库并精读'));
  assert.ok(!h.recHtml.includes('<script>alert(1)</script>'));
  assert.ok(h.recHtml.includes('&lt;script&gt;alert(1)&lt;/script&gt;'));

  // Other tabs remain pure library.
  await h.clickCommunity('mode', 'top');
  assert.equal((h.recHtml.match(/data-external-id="/g) || []).length, 0);
  await h.clickCommunity('mode', 'hot');
  assert.equal((h.recHtml.match(/data-external-id="/g) || []).length, 2);

  // Clicking title opens preview modal without importing.
  await h.clickCommunity('ext-preview', 'ext-0001');
  assert.equal(h.dialog.open, true);
  assert.ok(h.dialog.innerHTML.includes('7 维量化打分拆解'));
  assert.ok(h.dialog.innerHTML.includes('免罚未计'));
  assert.equal(calls.filter(c => c.url === '/api/community/external-import').length, 0);

  // Clicking 入库并精读 imports and opens detail page.
  await h.clickCommunity('ext-read', 'ext-0001');
  assert.equal(calls.filter(c => c.url === '/api/community/external-import').length, 1);
  assert.equal(h.refreshes, 1);
  assert.deepEqual(h.opened, ['a'.repeat(64)]);
  assert.equal(h.dialog.open, false);

  // Clicking 一键入库 imports without calling openPaper.
  await h.clickCommunity('ext-import', 'ext-0002');
  assert.equal(calls.filter(c => c.url === '/api/community/external-import').length, 2);
  assert.equal(h.opened.length, 1);

  // Clicking 暂不看 calls external-dismiss.
  extPool.push(extPaper(3, 'psych', 'External Depression Study', true));
  await h.api.load();
  await h.clickCommunity('ext-dismiss', 'ext-0003');
  assert.equal(calls.filter(c => c.url === '/api/community/external-dismiss').length, 1);
});

test('首次打开时持续等待外部候选，结果就绪后立即展示并停止轮询', async () => {
  let pending;
  const timers = {
    setTimeout(callback) { pending = callback; return callback; },
    clearTimeout(handle) { if (pending === handle) pending = null; },
  };
  let calls = 0;
  const h = createHarness(async () => {
    calls++;
    const ready = calls >= 3;
    return {
      folders: [], papers: {},
      external_discovery: {
        meta: { status: ready ? 'ready' : 'refreshing' },
        items: ready ? [extPaper(1, 'audio_llm', 'Fresh Audio Study')] : [],
      },
    };
  }, timers);
  await h.api.load();
  h.api.renderDiscovery([]);
  for (let round = 0; round < 2; round++) {
    assert.match(h.recHtml, /正在后台同步库外前沿/);
    assert.equal(typeof pending, 'function');
    await pending();
  }
  assert.match(h.recHtml, /Fresh Audio Study/);
  assert.equal(pending, null);
  assert.equal(calls, 3);
});
