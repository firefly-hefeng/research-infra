'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');

const source = fs.readFileSync('web/screening.js', 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));

function createHarness(apiHandler) {
  const listeners = new Map();
  let html = '';
  const el = {
    id: 'screen-view',
    values: new Map([
      ['#screen-query', ''],
      ['#screen-scope', 'hybrid'],
      ['#screen-preset', 'clinical'],
      ['#screen-year', '2023'],
      ['#screen-limit', '6'],
      ['#screen-target-folder', ''],
    ]),
    snowballChecked: true,
    get innerHTML() { return html; },
    set innerHTML(v) { html = String(v); },
    addEventListener(name, fn) { listeners.set(name, fn); },
    querySelector(sel) {
      if (sel === '#screen-snowball') {
        return {
          get checked() { return el.snowballChecked; },
          set checked(v) { el.snowballChecked = Boolean(v); },
          disabled: false,
          focus() {},
        };
      }
      if (this.values.has(sel)) {
        return { value: this.values.get(sel), focus() {} };
      }
      return null;
    },
    async dispatchSubmit(targetId) {
      const handler = listeners.get('submit');
      if (handler) await handler({ target: { id: targetId }, preventDefault() {} });
    },
    async dispatchClick(targetProps) {
      const handler = listeners.get('click');
      if (!handler) return;
      const target = {
        closest(sel) {
          const m = /^\[([a-z0-9-]+)\]$/.exec(sel);
          if (m && targetProps[m[1]] !== undefined) return { dataset: targetProps.dataset || {} };
          if (sel.startsWith('#') && targetProps.id === sel.slice(1)) return target;
          return null;
        },
      };
      await handler({ target });
    },
  };
  const toasts = [];
  const opened = [];
  let refreshes = 0;
  const window = {
    location: { hash: '#screen' },
    history: { replaceState(_s, _t, url) { window.location.hash = url; } },
    prompt: () => '自定义新专题',
  };
  const document = { getElementById: id => (id === 'screen-view' ? el : null) };
  vm.runInNewContext(source, {
    document, window, CSS: { escape: s => s }, setTimeout, clearTimeout,
  });
  const ctx = {
    api: apiHandler,
    openPaper: id => opened.push(id),
    refresh: async () => { refreshes++; },
    folders: () => [{ id: 'psych', name: '精神心理与情感计算', kind: 'core', archived: false }],
    toast: msg => toasts.push(msg),
  };
  return { el, ctx, window, toasts, opened, getRefreshes: () => refreshes, api: window.PaperScreening };
}

test('提交调研后轮询直至简报渲染完成，XSS 被安全转义且支持显式单篇入库', async () => {
  const calls = [];
  let pollStep = 0;
  const completedRun = {
    id: 'scr-101',
    query: '帕金森语音标志物',
    options: { scope: 'hybrid', preset: 'clinical', year_from: 2023, limit: 6, snowball: true },
    status: 'ready',
    stage: '',
    created_at: 1733000000,
    result: {
      mode: 'deepseek',
      models: { configured: true, label: 'deepseek-flash 快筛 · deepseek-v4-pro 精排' },
      calibration: {
        preset: 'clinical',
        preset_label: '临床循证优先',
        disclaimer: '评分仅反映当前调研的阅读优先级，不代表同行评议质量终判。',
      },
      plan: { english_queries: ['Parkinson acoustic'], chinese_terms: ['帕金森'], inclusion_criteria: ['队列研究'], exclusion_criteria: ['综述外杂项'] },
      retrieval: { raw_count: 18, deduped_count: 13, snowball_added: 1, counts_by_source: { library: 2, openalex: 9, europepmc: 1, snowball: 1 }, source_errors: {} },
      landscape_overview: '该领域当前集中于宽带频谱矩与跨语言泛化。',
      reading_roadmap: [{ phase: '1小时速览', candidate_ids: ['C1'], goal: '先看多中心方法。' }],
      recommendations: [
        {
          candidate_id: 'C1',
          score: 88,
          tier: 'S',
          coverage: 0.9,
          evidence_type: '多中心队列',
          role: '代表方法',
          title: '<script>alert(1)</script>Cross-lingual Parkinson Study',
          authors: ['Alice', 'Bob'],
          year: 2024,
          published_date: '2024-06-10',
          venue: 'IEEE JBHI',
          doi: '10.1109/test.1',
          cited_by_count: 25,
          abstract: '<img onerror=alert(2)>Multi-center voice corpus validation.',
          sources: ['openalex', 'snowball'],
          snowball_relation: '最新跟进',
          landing_url: 'https://example.org/paper1',
          oa_pdf_url: 'https://example.org/paper1.pdf',
          in_library: false,
          paper_id: '',
          score_breakdown: [
            { key: 'relevance', label: '调研契合度', source: 'model', weight: 28, score: 9.0 },
            { key: 'momentum', label: '学术引用动量', source: 'script', weight: 10, score: null },
          ],
          criteria_checks: [
            { criterion: '包含临床队列验证', kind: 'include', status: 'pass', evidence: '多中心语音队列样本验证' },
            { criterion: '非医学语音硬件', kind: 'exclude', status: 'pass', evidence: '未触犯排除条件' },
          ],
          reason: '多中心跨语言验证高度契合。',
          focus_points: '关注构音特征跨语言归一化。',
          caveat: '样本仅两语种。',
          matrix: { dataset_cohort: '两语种队列', method_signal: '构音+停顿', key_result: 'AUC 0.89', open_status: '含开放 PDF' },
        },
      ],
      excluded_highlights: [{ candidate_id: 'C9', title: 'Off-topic hardware', year: 2024, reason: '非医学语音研究' }],
    },
  };

  const h = createHarness(async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', body: opts.body && JSON.parse(opts.body) });
    if (url === '/api/community/screening' && !opts.method) {
      return { runs: [], model_info: { configured: true, label: 'deepseek-flash 快筛 · deepseek-v4-pro 精排' } };
    }
    if (url === '/api/community/screening' && opts.method === 'POST') {
      return { id: 'scr-101', status: 'running', stage: '1/4 正在拆解调研需求…' };
    }
    if (url.startsWith('/api/community/screening?id=scr-101')) {
      pollStep++;
      if (pollStep === 1) return { id: 'scr-101', query: '帕金森语音标志物', options: { scope: 'hybrid', limit: 6 }, status: 'running', stage: '2/4 正在检索…', result: {} };
      return completedRun;
    }
    if (url === '/api/community/screening/import') {
      return { items: [{ candidate_id: 'C1', paper_id: 'd'.repeat(64), added: true, import_mode: 'pdf', warning: '' }], folder_id: '' };
    }
    throw new Error('Unexpected API call: ' + url);
  });

  await h.api.show(h.ctx, '');
  assert.ok(h.el.innerHTML.includes('从一个研究问题开始文献初筛'));

  h.el.values.set('#screen-query', '帕金森病构音障碍声学标志物');
  await h.el.dispatchSubmit('screen-form');
  // Wait for 1500ms polling cycle? Override check by direct poll await or check immediate running -> wait: let's wait 1650ms once cleanly.
  await new Promise(resolve => setTimeout(resolve, 1650));
  await flush();

  const startCall = calls.find(c => c.url === '/api/community/screening' && c.method === 'POST');
  assert.equal(startCall.body.options.preset, 'clinical');
  assert.equal(startCall.body.options.snowball, true);

  assert.ok(h.el.innerHTML.includes('方向全景速览'));
  assert.ok(h.el.innerHTML.includes('临床循证优先'));
  assert.ok(h.el.innerHTML.includes('S 级 · 88 分'));
  assert.ok(h.el.innerHTML.includes('多中心队列'));
  assert.ok(h.el.innerHTML.includes('最新跟进'));
  assert.ok(h.el.innerHTML.includes('查看 7 维量化打分拆解与准则核对（有效维度覆盖率 90%）'));
  assert.ok(h.el.innerHTML.includes('免罚未计'));
  assert.ok(h.el.innerHTML.includes('✔ 符合'));
  assert.ok(h.el.innerHTML.includes('评分仅反映当前调研的阅读优先级'));
  assert.ok(h.el.innerHTML.includes('&lt;script&gt;alert(1)&lt;/script&gt;'));
  assert.ok(!h.el.innerHTML.includes('<script>alert(1)</script>'));
  assert.ok(h.el.innerHTML.includes('横向对比矩阵'));
  assert.ok(h.el.innerHTML.includes('导入 PDF 入库'));
  assert.ok(!h.el.innerHTML.includes('已入库 · 打开详情精读'));

  // User explicitly clicks import on C1
  await h.el.dispatchClick({ 'data-screen-import': 'C1', dataset: { screenImport: 'C1' } });
  await flush();
  const importCall = calls.find(c => c.url === '/api/community/screening/import');
  assert.ok(importCall);
  assert.deepEqual(importCall.body.candidate_ids, ['C1']);
  assert.equal(h.getRefreshes(), 1);
  assert.ok(h.el.innerHTML.includes('已入库 · 打开详情精读'));
  h.api.stop();
});

test('public-route communityRequest guard allows screening import and delete routes', () => {
  const appSource = fs.readFileSync('web/app.js', 'utf8');
  const match = appSource.match(/const communityRequest = (\/.*\/)\.test\(path\);/);
  assert.ok(match, 'communityRequest regex must exist in web/app.js');
  const pattern = vm.runInNewContext(match[1]);
  for (const allowed of [
    '/api/community',
    '/api/community/screening',
    '/api/community/screening?id=scr-1',
    '/api/community/screening/import',
    '/api/community/screening/delete',
  ]) {
    assert.equal(pattern.test(allowed), true, `expected allowed route: ${allowed}`);
  }
  for (const blocked of ['/api/community/screening/other', '/api/settings']) {
    assert.equal(pattern.test(blocked), false, `expected blocked route: ${blocked}`);
  }
});
