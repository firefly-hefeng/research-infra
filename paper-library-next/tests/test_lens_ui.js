'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync('web/lens.js', 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));

function node(tagName = 'div') {
  return {
    tagName: tagName.toUpperCase(),
    children: [],
    dataset: {},
    classList: { contains(c) { return String(this._owner.className || '').split(/\s+/).includes(c); } },
    isConnected: true,
    className: '',
    textContent: '',
    innerHTML: '',
    get lastElementChild() { return this.children[this.children.length - 1] || null; },
    append(...children) { this.children.push(...children); },
    replaceChildren() { this.children = []; },
    setAttribute() {},
    addEventListener() {},
  };
}

function makeNode(tag) {
  const n = node(tag);
  n.classList._owner = n;
  return n;
}

async function panel(responses, katexImpl = null) {
  const host = makeNode('section');
  const requests = [];
  const events = [];
  const window = {
    location: {pathname: '/papers/', search: '?a=b', hash: '#reader', assign(url) { this.next = url; }},
    katex: katexImpl,
  };
  const document = {
    getElementById: () => host,
    createElement: makeNode,
    createElementNS: (_ns, tag) => makeNode(tag),
    createTextNode: text => ({textContent: text}),
    dispatchEvent(evt) { events.push(evt); },
  };
  const fetch = async (_url, options) => {
    requests.push({method: options.method || 'GET', body: options.body && JSON.parse(options.body)});
    const [status, data] = responses.shift();
    return {status, ok: status === 200, json: async () => data};
  };
  vm.runInNewContext(source, {
    document, window, fetch, AbortController, URL, URLSearchParams, setTimeout, clearTimeout,
    CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
  });
  window.PaperLens.open({id: 'p', card: {summary: '先前保存的馆内导读'}});
  await flush();
  await flush();
  const [header, body] = host.children;
  const [title, tools] = header.children;
  const [badge, action] = tools.children;
  return {window, requests, events, host, body, action, badge: badge.children[0], subtitle: title.children[1].children[1]};
}

test('首次打开未读论文自动提交 DeepSeek 全文分析，完成后渲染 Markdown、表格与 KaTeX 公式', async () => {
  const timers = [];
  const sampleMd = [
    '> **一句话核心洞见**：用时序掩码提升抑郁症语音检测稳健性。',
    '> **代码与数据开源**：论文未找到公开代码仓库。',
    '',
    '## 1. 论文要解决什么任务？',
    '- **任务**：输入朗读录音 $x_t$，输出抑郁风险评分 (p.2)。',
    '',
    '| 模型 | F1 |',
    '| --- | --- |',
    '| Baseline | 0.71 |',
    '| 本文模型 | **$p < 0.001$** |',
    '',
    '## 2. 公式与方法',
    '$$',
    '\\mathcal{L} = \\sum_i y_i',
    '$$',
  ].join('\n');
  const katexCalls = [];
  const katex = {
    renderToString(tex, opts) {
      katexCalls.push({tex, displayMode: opts.displayMode, trust: opts.trust});
      return `<span class="katex">${tex}</span>`;
    },
  };
  const {requests, events, badge, subtitle, action, body} = await panel([
    [200, {status: 'available'}],
    [200, {status: 'ready', model: 'deepseek-v4-pro', model_label: 'DeepSeek V4 Pro', total_pages: 12, cached: false, markdown: sampleMd}],
  ], katex);
  void timers;
  assert.deepEqual(requests.map(r => r.method), ['GET', 'POST']);
  assert.equal(badge.textContent, 'DeepSeek V4 Pro');
  assert.equal(subtitle.textContent, '已通读全文 12 页');
  assert.equal(action.hidden, true);
  assert.equal(action.onclick, null);
  assert.equal(events.at(-1).detail.status, 'ready');
  const article = body.children[0];
  assert.ok(article.children.some(el => el.tagName === 'BLOCKQUOTE'));
  assert.ok(article.children.some(el => el.tagName === 'HR'));
  assert.ok(article.children.some(el => el.tagName === 'DIV' && el.className === 'pi-table-wrap'));
  assert.deepEqual(katexCalls, [
    {tex: 'x_t', displayMode: false, trust: false},
    {tex: 'p < 0.001', displayMode: false, trust: false},
    {tex: '\\mathcal{L} = \\sum_i y_i', displayMode: true, trust: false},
  ]);
});

test('已有精读重复打开只读取保存的正文', async () => {
  const ready = [200, {status: 'ready', model: 'deepseek-v4-pro', model_label: 'DeepSeek V4 Pro', cached: true, total_pages: 9, markdown: '## 1. 任务\n已缓存结果 (p.1)。'}];
  const {requests, subtitle, action, window} = await panel([ready, ready]);
  assert.deepEqual(requests.map(r => r.method), ['GET']);
  assert.equal(subtitle.textContent, '已通读全文 9 页 · 缓存直读');
  assert.equal(action.hidden, true);
  assert.equal(action.onclick, null);
  window.PaperLens.open({id: 'p'});
  await flush();
  await flush();
  assert.deepEqual(requests.map(r => r.method), ['GET', 'GET']);
});

test('飞书会话过期时可以带着当前阅读位置重新登录', async () => {
  const {action, window, requests} = await panel([[401, {error: {code: 'feishu_login_required'}}]]);
  assert.equal(action.textContent, '登录飞书');
  action.onclick();
  const login = new URL(window.location.next, 'https://example.org');
  assert.equal(login.pathname, '/auth/login');
  assert.equal(login.searchParams.get('return_to'), '/papers/?a=b#reader');
  assert.equal(requests.length, 1);
});

test('成员权限、缺原件、模型拒绝和 OCR 缺陷均保留馆内导读且隐藏重试按钮', async () => {
  for (const [response, badgeText, message] of [
    [[403, {error: '此操作需要已验证的团队成员身份。'}], '访问受限', '此操作需要已验证的团队成员身份。'],
    [[200, {status: 'unavailable', message: '论文原件缺失，暂时无法生成。'}], '原件不可用', '论文原件缺失，暂时无法生成。'],
    [[200, {status: 'error', message: '阅读模型返回 HTTP 401'}], '模型请求被拒绝', '阅读模型返回 HTTP 401'],
    [[200, {status: 'error', message: '原件缺少可读取文字层（可能是扫描版 PDF），需先完成 OCR 后再精读'}], '需要补充可读原件', '原件缺少可读取文字层（可能是扫描版 PDF），需先完成 OCR 后再精读'],
  ]) {
    const {badge, subtitle, action, body, requests} = await panel([response]);
    assert.equal(badge.textContent, badgeText);
    assert.equal(subtitle.textContent, message);
    assert.equal(action.hidden, true);
    assert.equal(body.children[0].children.at(-1).children[0].textContent, '馆内已有导读');
    assert.equal(requests.length, 1);
  }
});

test('网络恢复时读取现有精读，首次生成失败可重试，旧版缓存仍可打开', async () => {
  const done = [200, {status: 'ready', model: 'deepseek-v4-pro', model_label: 'DeepSeek V4 Pro', markdown: '## 1. 任务\n新版分析。'}];
  const {badge, action, requests} = await panel([
    [502, null],
    done,
  ]);
  assert.equal(action.textContent, '重新加载');
  action.onclick();
  await flush();
  assert.deepEqual(requests.map(r => r.method), ['GET', 'GET']);
  assert.equal(badge.textContent, 'DeepSeek V4 Pro');

  const retryState = await panel([
    [200, {status: 'error', message: '阅读模型暂时无法连接或响应超时'}],
    done,
  ]);
  assert.equal(retryState.badge.textContent, '模型连接失败');
  assert.equal(retryState.action.textContent, '重试分析');
  retryState.action.onclick();
  await flush();
  await flush();
  assert.equal(retryState.requests[1].method, 'POST');
  assert.deepEqual(retryState.requests[1].body, {paper_id: 'p'});
  assert.equal(retryState.action.hidden, true);

  const cachedFail = await panel([
    [200, {status: 'error', has_cached: true, message: '阅读模型暂时无法连接或响应超时', markdown: '## 1. 任务\n旧版缓存正文。'}],
  ]);
  assert.equal(cachedFail.events.at(-1).detail.status, 'ready');
  assert.ok(cachedFail.body.children[0].children.some(el => el.tagName === 'H2'));
  assert.equal(cachedFail.action.hidden, true);
  assert.deepEqual(cachedFail.requests.map(r => r.method), ['GET']);
});

test('openFrontier 在自定义宿主调用 /api/community/frontier-lens 并如实标注摘要模式', async () => {
  const host = makeNode('section');
  const seenUrls = [];
  const window = { location: { pathname: '/papers/', search: '', hash: '#frontier?item=f1' } };
  const document = {
    getElementById: () => null,
    createElement: makeNode,
    createElementNS: (_ns, tag) => makeNode(tag),
    createTextNode: text => ({ textContent: text }),
    dispatchEvent() {},
  };
  const responses = [
    [200, { status: 'available' }],
    [200, {
      status: 'ready',
      model: 'deepseek-v4-pro',
      model_label: 'DeepSeek V4 Pro',
      coverage: 'abstract_only',
      source_mode: 'abstract_only',
      cached: false,
      markdown: '> **一句话核心洞见**：摘要模式诚实标注。\n\n## 1. 论文要解决什么任务？\n公开摘要未披露实验细节。',
    }],
  ];
  const fetch = async (url, options) => {
    seenUrls.push({ url, method: options.method || 'GET', body: options.body && JSON.parse(options.body) });
    const [status, data] = responses.shift();
    return { status, ok: status === 200, json: async () => data };
  };
  vm.runInNewContext(source, {
    document, window, fetch, AbortController, URL, URLSearchParams, setTimeout, clearTimeout,
    CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
  });
  window.PaperLens.openFrontier({ id: 'frt-item-1', reason: '前沿导读' }, host);
  await flush();
  await flush();
  assert.equal(seenUrls.length, 2);
  assert.match(seenUrls[0].url, /\/community\/frontier-lens\?item_id=frt-item-1/);
  assert.deepEqual(seenUrls[1].body, { item_id: 'frt-item-1' });
  const [header, body] = host.children;
  const subtitle = header.children[0].children[1].children[1];
  assert.equal(subtitle.textContent, '基于公开摘要与元数据整理（来源未开放 PDF 全文）');
  assert.ok(body.children[0].children.some(el => el.tagName === 'H2'));
});
