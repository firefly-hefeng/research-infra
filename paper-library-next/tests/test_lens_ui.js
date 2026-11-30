'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync('web/lens.js', 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));

function node() {
  return {
    children: [], dataset: {}, isConnected: true,
    append(...children) { this.children.push(...children); },
    replaceChildren() { this.children = []; },
    setAttribute() {}, addEventListener() {},
  };
}

async function panel(...responses) {
  const host = node();
  const requests = [];
  const window = {location: {pathname: '/papers/', search: '?a=b', hash: '#reader', assign(url) { this.next = url; }}};
  const document = {
    getElementById: () => host, createElement: node, createElementNS: node, createTextNode: text => ({textContent: text}),
    dispatchEvent() {},
  };
  const fetch = async (url, options) => {
    requests.push({method: options.method || 'GET', body: options.body && JSON.parse(options.body)});
    const [status, data] = responses.shift();
    return {status, ok: status === 200, json: async () => data};
  };
  vm.runInNewContext(source, {document, window, fetch, AbortController, URL, URLSearchParams, setTimeout, clearTimeout, CustomEvent: class {}});
  window.PaperLens.open({id: 'p', card: {summary: '先前保存的馆内导读'}}, [{id: 'f', name: '视角'}]);
  await flush();
  const [header, , body] = host.children;
  const [title, tools] = header.children;
  const [badge, action] = tools.children;
  return {window, requests, body, action, badge: badge.children[0], subtitle: title.children[1].children[1]};
}

test('飞书会话过期时可以带着当前阅读位置重新登录', async () => {
  const {action, window, requests} = await panel([401, {error: {code: 'feishu_login_required'}}]);
  assert.equal(action.textContent, '登录飞书');
  action.onclick();
  const login = new URL(window.location.next, 'https://example.org');
  assert.equal(login.pathname, '/auth/login');
  assert.equal(login.searchParams.get('return_to'), '/papers/?a=b#reader');
  assert.equal(requests.length, 1);
});

test('成员权限和论文资料问题均保留馆内导读，且无重新分析按钮', async () => {
  for (const [response, badgeText, message] of [
    [[403, {error: '此操作需要已验证的团队成员身份。'}], '访问受限', '此操作需要已验证的团队成员身份。'],
    [[200, {status: 'unavailable', coverage: 'public_abstract', message: '未登记公开摘要。'}], '缺少已核验公开摘要', '未登记公开摘要。'],
    [[200, {status: 'unavailable', message: '论文原件缺失，暂时无法生成。'}], '原件不可用', '论文原件缺失，暂时无法生成。'],
    [[200, {status: 'error', message: '阅读模型返回 HTTP 401'}], '模型请求被拒绝', '阅读模型返回 HTTP 401'],
  ]) {
    const {badge, subtitle, action, body, requests} = await panel(response);
    assert.equal(badge.textContent, badgeText);
    assert.equal(subtitle.textContent, message);
    assert.equal(action.hidden, true);
    assert.equal(body.children.at(-1).children[0].textContent, '馆内已有导读');
    assert.equal(requests.length, 1);
  }
});

test('网关故障恢复时优先读取已有精读', async () => {
  const {badge, action, requests} = await panel([502, null], [200, {status: 'ready', model: 'DeepSeek'}]);
  assert.equal(action.textContent, '重新加载');
  action.onclick();
  await flush();
  assert.deepEqual(requests.map(r => r.method), ['GET', 'GET']);
  assert.equal(badge.textContent, '当前模型 DeepSeek');
});

test('模型超时可以重试，只有手动重新生成已完成的分析才清除旧结果', async () => {
  const done = [200, {status: 'ready', model: 'DeepSeek'}];
  const {badge, action, requests} = await panel([200, {status: 'error', message: '阅读模型暂时无法连接或响应超时'}], done, done);
  assert.equal(badge.textContent, '模型连接失败');
  assert.equal(action.textContent, '重试分析');
  action.onclick();
  await flush();
  assert.equal(requests[1].method, 'POST');
  assert.equal(requests[1].body.force, undefined);
  assert.equal(action.textContent, '重新分析');
  action.onclick();
  await flush();
  assert.equal(requests[2].body.force, true);
});
