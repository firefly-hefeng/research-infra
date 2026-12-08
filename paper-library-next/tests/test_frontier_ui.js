"use strict";
// Behavioral test for automated web/frontier.js without Playwright or network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('web/frontier.js', 'utf8');
assert.ok(!source.includes('const edited = ['), 'frontier.js must not contain hardcoded edited items');

function makeNode(html = '') {
  const listeners = new Map();
  const classes = new Set();
  const attrs = new Map();
  return {
    innerHTML: html,
    hidden: false,
    dataset: {},
    classList: {
      toggle(cls, on) { if (on) classes.add(cls); else classes.delete(cls); },
      has(cls) { return classes.has(cls); },
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k); },
    addEventListener(type, fn) { listeners.set(type, fn); },
    contains() { return false; },
    matches() { return false; },
    querySelector(sel) {
      if (sel === '[data-rf-key=play]') return makeNode();
      if (sel === '[data-rf-key=prev]' || sel === '[data-rf-key=next]') return makeNode();
      if (sel === '.rf-swiper') return makeNode();
      if (sel === 'button') return makeNode();
      return null;
    },
    querySelectorAll() { return []; },
  };
}

async function run() {
  let fetchPayload;
  const swiperCalls = [];
  class FakeSwiper {
    constructor(el, opts) {
      this.activeIndex = 0;
      this.slides = [makeNode(), makeNode(), makeNode()];
      this.autoplay = { start() {}, stop() {} };
      swiperCalls.push(opts);
    }
    on() {}
    slidePrev() {}
    slideNext() {}
    slideTo(i) { this.activeIndex = i; }
    destroy() {}
  }

  const context = {
    URL,
    Intl,
    Date,
    Set,
    Map,
    Array,
    Object,
    String,
    Number,
    Boolean,
    Promise,
    Error,
    encodeURIComponent,
    queueMicrotask,
    AbortController,
    Swiper: FakeSwiper,
    window: { matchMedia: () => ({ matches: false, addEventListener() {} }) },
    document: {
      currentScript: { src: 'https://rmp.wuwangwo.top/papers/frontier.js' },
      hidden: false,
      activeElement: null,
      addEventListener() {},
    },
    fetch: async () => ({ ok: true, status: 200, json: async () => fetchPayload }),
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  const RF = context.window.ResearchFrontier;
  assert.ok(RF && typeof RF.home === 'function' && typeof RF.page === 'function');

  // 1. Test schema_version 2 automated edition rendering (adaptive 4-7 slides + Option B CSP-strict real covers).
  const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date());
  const validCid = 'frt-0123456789abcdef0123';
  fetchPayload = {
    schema_version: 2,
    edition_at: today + 'T07:15:00+08:00',
    stale: false,
    mode: 'deepseek',
    failed_sources: ['europepmc'],
    directions: { psych: '精神心理与情感计算', audio_llm: '音频大模型、记忆与可信推理', neuro_speech: '神经认知与多病种语音' },
    frontier: {
      edition_id: 'test-1',
      scope: 'daily',
      mode: 'deepseek',
      features: [
        { id: 'f1', date: today, source: 'JMIR', direction_id: 'psych', direction_name: '精神心理与情感计算', content_kind: 'paper_peer_reviewed', title: '换一套量表，抑郁语音标志物还有效吗？', original_title: 'Cross-Dataset Speech Biomarkers', short: '抑郁语音跨域验证', note: '验证跨队列抑郁量表泛化。', reason: '完整理由 <b>转义</b>', focus_points: '核对量表口径。', caveat: '样本规模有限。', url: 'https://www.jmir.org/2026/1/e105737/', art: 1, cover_url: `./api/frontier-cover/${validCid}`, cover_kind: 'source', corroborated_by: ['openalex', 'pubmed'] },
        { id: 'f2', date: today, source: 'FunAudioLLM', direction_id: 'audio_llm', direction_name: '音频大模型、记忆与可信推理', content_kind: 'model_release', maturity_stage: 'production_release', title: 'Search-ASR 开放权重，支持专名检索', short: '专名检索转写', note: '可用于访谈专名测试。', url: 'https://huggingface.co/FunAudioLLM/Search-ASR', art: 7, cover_url: 'https://evil.example/hotlink.jpg', cover_kind: 'source' },
        { id: 'f3', date: today, source: 'arXiv', direction_id: 'audio_llm', content_kind: 'paper_preprint', title: 'SLP-Bench 语音评测基准', short: '临床语音基准', note: '对齐临床听评标准。', url: 'https://arxiv.org/abs/2611.27810', art: 4 },
        { id: 'f4', date: today, source: 'ClinicalTrials', direction_id: 'psych', content_kind: 'clinical_pilot', title: '语音数字认知干预二期试点', short: '语音干预试点', note: '登记多中心随机对照。', url: 'https://clinicaltrials.gov/study/NCT06891234', art: 8 },
        { id: 'f5', date: today, source: 'Interspeech', direction_id: 'neuro_speech', content_kind: 'paper_peer_reviewed', title: '构音障碍声学表征迁移研究', short: '构音障碍声学', note: '验证跨语种声学特征稳定性。', url: 'https://example.org/speech-dysarthria', art: 5 },
      ],
      news: [
        { id: 'n1', date: today, source: 'Hugging Face Audio', direction_id: 'audio_llm', content_kind: 'leaderboard_update', maturity_stage: 'production_release', title: 'Open ASR 榜单更新', note: '纳入多语种模型。', url: 'https://huggingface.co/spaces/hf-audio/open_asr_leaderboard', brief: true },
        // Duplicate of f1 MUST be excluded from news automatically.
        { id: 'f1', date: today, source: 'JMIR', title: '重复主推不应出现在快讯', url: 'https://www.jmir.org/2026/1/e105737/', brief: true },
      ],
      items: [
        { id: 'old-expired', date: '2025-01-01', source: 'Old', title: '过期条目不应显示', url: 'https://example.org/old' },
      ],
    },
    recent: [],
    team_picks: [
      { id: 'classic-1', date: '2024-01-16', year: 2024, source: 'ICLR 2024', direction_id: 'audio_llm', title: 'SALMONN: Generic Hearing Abilities', note: '早期经典代表作。', url: 'https://openreview.net/forum?id=14rn7HpKVk' },
    ],
  };

  const homeHost = makeNode();
  await RF.home(homeHost, true);
  assert.match(homeHost.innerHTML, /抑郁语音跨域验证/);
  assert.match(homeHost.innerHTML, /Search-ASR 开放权重/);
  assert.match(homeHost.innerHTML, /Open ASR 榜单更新/);
  assert.match(homeHost.innerHTML, /1 \/ 5/, 'Carousel must show adaptive slide counter 1 / 5');
  assert.match(homeHost.innerHTML, /rf-cover-5/, 'Expanded theme cover classes 4-8 must render');
  assert.match(homeHost.innerHTML, /<img class="rf-cover-img" src="\/papers\/api\/frontier-cover\/frt-0123456789abcdef0123"/, 'Safe local cover must render as CSP-compliant same-origin <img>');
  assert.doesNotMatch(homeHost.innerHTML, /style="/, 'Must never emit inline style attributes (portal CSP style-src self)');
  assert.doesNotMatch(homeHost.innerHTML, /evil\.example/, 'Untrusted external cover URLs must be stripped');
  assert.doesNotMatch(homeHost.innerHTML, /重复主推不应出现在快讯/);
  assert.doesNotMatch(homeHost.innerHTML, /过期条目不应显示/);
  assert.equal(swiperCalls.length, 1);

  const pageHost = makeNode();
  await RF.page(pageHost, '', false);
  assert.match(pageHost.innerHTML, /部分来源本轮超时（europepmc）/);
  assert.match(pageHost.innerHTML, /神经认知与多病种语音 <span>1<\/span>/);
  assert.match(pageHost.innerHTML, /全员精选 · 含早期代表作/);
  assert.match(pageHost.innerHTML, /SALMONN/);

  // 2. Detail view renders full editorial blocks + XSS escaped + original title + corroboration.
  const detailHost = makeNode();
  await RF.page(detailHost, 'f1', false);
  assert.match(detailHost.innerHTML, /原标题：Cross-Dataset Speech Biomarkers/);
  assert.match(detailHost.innerHTML, /&lt;b&gt;转义&lt;\/b&gt;/);
  assert.match(detailHost.innerHTML, /阅读重点/);
  assert.match(detailHost.innerHTML, /边界与局限/);
  assert.match(detailHost.innerHTML, /已合并 2 处同源记录/);

  // 3. Empty backend response shows honest empty state (zero hardcoded fallback!).
  RF.clear();
  fetchPayload = { schema_version: 2, edition_at: today + 'T07:15:00+08:00', directions: {}, frontier: { features: [], news: [], items: [] }, recent: [], team_picks: [] };
  const emptyHost = makeNode();
  await RF.home(emptyHost, true);
  assert.match(emptyHost.innerHTML, /近 30 天暂无达标前沿主推/);
  assert.doesNotMatch(emptyHost.innerHTML, /JMIR|SOV-Transcribe|SLP-Bench/);

  console.log('Frontier UI (100% automated v2): all assertions passed.');
}

run().catch(err => { console.error(err); process.exitCode = 1; });
