"use strict";
// Behavioral test for automated web/frontier.js without Playwright or network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('web/frontier.js', 'utf8');
assert.ok(!source.includes('const edited = ['), 'frontier.js must not contain hardcoded edited items');
assert.ok(!/打开权威原始来源|打开权威原文|打开权威原址/.test(source), 'frontier.js must use concise 打开原文 label');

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
      if (sel === '#frontier-paper-lens') return makeNode();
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

  const lensCalls = [];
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
    window: {
      matchMedia: () => ({ matches: false, addEventListener() {} }),
      PaperLens: {
        openFrontier(item, host) { lensCalls.push({ id: item.id, host }); },
        stop() {},
      },
    },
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
        { id: 'f1', date: today, source: 'JMIR', direction_id: 'psych', direction_name: '精神心理与情感计算', content_kind: 'paper_peer_reviewed', title: '换一套量表，抑郁语音标志物还有效吗？', original_title: 'Cross-Dataset Speech Biomarkers', short: '抑郁语音跨域验证', note: '验证跨队列抑郁量表泛化。', reason: '完整理由 <b>转义</b>', focus_points: '核对量表口径。', caveat: '样本规模有限。', url: 'https://www.jmir.org/2026/1/e105737/', oa_pdf_url: 'https://arxiv.org/pdf/2611.27810.pdf', authors: ['Alice Chen', 'Bob Li'], art: 1, cover_url: `./api/frontier-cover/${validCid}`, cover_kind: 'arxiv_figure', cover_credit: 'arXiv:2611.27810 原论文图示', corroborated_by: ['openalex', 'pubmed'] },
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
  assert.match(homeHost.innerHTML, /class="rf-hero-diagram-img" src="\/papers\/api\/frontier-cover\/frt-0123456789abcdef0123"/, 'Paper main figure must render in dedicated diagram showcase card');
  assert.match(homeHost.innerHTML, /rf-slide-diagram/, 'Paper main figure slide must use differentiated diagram layout');
  assert.doesNotMatch(homeHost.innerHTML, /style="/, 'Must never emit inline style attributes (portal CSP style-src self)');
  assert.doesNotMatch(homeHost.innerHTML, /evil\.example/, 'Untrusted external cover URLs must be stripped');
  assert.doesNotMatch(homeHost.innerHTML, /重复主推不应出现在快讯/);
  assert.doesNotMatch(homeHost.innerHTML, /过期条目不应显示/);
  assert.equal(swiperCalls.length, 1);

  const pageHost = makeNode();
  await RF.page(pageHost, '', false);
  assert.match(pageHost.innerHTML, /部分来源本轮超时（europepmc）/);
  assert.match(pageHost.innerHTML, /神经认知与多病种语音 <span>1<\/span>/);
  assert.match(pageHost.innerHTML, /代表性文献 · 方向基线与全员精选/);
  assert.match(pageHost.innerHTML, /SALMONN/);

  // 2. Detail view renders full editorial blocks + real figure + 打开原文 + inline PaperLens reuse!
  const detailHost = makeNode();
  await RF.page(detailHost, 'f1', false);
  assert.match(detailHost.innerHTML, /原标题：Cross-Dataset Speech Biomarkers/);
  assert.match(detailHost.innerHTML, /Alice Chen · Bob Li/);
  assert.match(detailHost.innerHTML, /&lt;b&gt;转义&lt;\/b&gt;/);
  assert.match(detailHost.innerHTML, /阅读重点/);
  assert.match(detailHost.innerHTML, /边界与局限/);
  assert.match(detailHost.innerHTML, /已合并 2 处同源记录/);
  assert.match(detailHost.innerHTML, /打开原文 ↗/);
  assert.match(detailHost.innerHTML, /查看 PDF ↗/);
  assert.match(detailHost.innerHTML, /收录到团队文献库/);
  assert.match(detailHost.innerHTML, /class="rf-story-fig"/);
  assert.match(detailHost.innerHTML, /id="frontier-paper-lens"/);
  assert.equal(lensCalls.length, 1, 'Detail view must invoke PaperLens.openFrontier directly');
  assert.equal(lensCalls[0].id, 'f1');
  assert.doesNotMatch(detailHost.innerHTML, /style="/, 'Detail view must never emit inline styles (strict CSP)');

  // 2b. Detail view WITHOUT a main figure renders distinctive iconic topic header strip instead of title screenshot!
  const iconicDetailHost = makeNode();
  await RF.page(iconicDetailHost, 'f3', false);
  assert.match(iconicDetailHost.innerHTML, /class="rf-story-iconic rf-cover-4"/);
  assert.match(iconicDetailHost.innerHTML, /标志性主题视觉/);
  assert.doesNotMatch(iconicDetailHost.innerHTML, /class="rf-story-fig"/);
  assert.doesNotMatch(iconicDetailHost.innerHTML, /style="/);

  // 3. Empty backend response shows honest empty state (zero hardcoded fallback!).
  RF.clear();
  fetchPayload = { schema_version: 2, edition_at: today + 'T07:15:00+08:00', directions: {}, frontier: { features: [], news: [], items: [] }, recent: [], team_picks: [] };
  const emptyHost = makeNode();
  await RF.home(emptyHost, true);
  assert.match(emptyHost.innerHTML, /近 30 天暂无达标前沿主推/);
  assert.doesNotMatch(emptyHost.innerHTML, /JMIR|SOV-Transcribe|SLP-Bench/);

  // 4. Schema v3: Domain-Column Homepage Newsroom + Internal Official Account Reader (#frontier?issue=...).
  RF.clear();
  const libPaperId = 'c'.repeat(64);
  fetchPayload = {
    schema_version: 3,
    edition_at: today + 'T07:15:00+08:00',
    stale: false,
    mode: 'deepseek',
    failed_sources: [],
    directions: { psych: '精神心理与情感计算', audio_llm: '音频大模型、记忆与可信推理', representation: '通用语音表征与副语言生成' },
    frontier: {
      edition_id: 'test-v3',
      scope: 'daily',
      mode: 'deepseek',
      columns: [
        {
          id: 'col-psych-' + today,
          direction_id: 'psych',
          direction_name: '精神心理与情感计算',
          date: today,
          issue_label: '第 2026-W50 期',
          mode: 'deepseek',
          headline: '抑郁语音标志物迎来跨量表大考：转向多中心泛化验证',
          subheadline: '对比近 30 天前瞻研究与团队库内多中心元分析基线',
          short_label: '抑郁语音跨域',
          summary: '多项跨队列研究揭示单中心高分跨量表衰减，量表口径校准正成为落地前置条件。',
          tldr: ['跨量表验证揭示单中心声学模型泛化衰减 [F1]。', '对照库内多中心元分析，新研究补齐了前瞻队列 [R1]。'],
          sections: [
            { heading: '为什么单中心高分正在失效？', body: '近期多项跨量表研究 [F1] 与库内基线 [R1] 共同指出混杂控制缺口。', cited_ids: ['F1', 'R1'] },
          ],
          comparison_rows: [
            { ref_id: 'F1', title: '跨量表抑郁语音研究', literature_role: 'frontier', literature_role_label: '领域前沿', focus: '抑郁量表泛化', cohort_or_data: '420 例', breakthrough: '量化跨量表衰减', open_resource: '期刊原文' },
            { ref_id: 'R1', title: '多中心抑郁语音元分析', literature_role: 'representative', literature_role_label: '代表性文献', focus: '混杂控制基线', cohort_or_data: '2024 年', breakthrough: '确立跨院验证范式', open_resource: '站内精读' },
          ],
          team_takeaways: ['心理语音跨院测试须把量表版本纳入消融对照 [F1]。'],
          frontier_items: [
            { id: 'f1', ref_id: 'F1', date: today, source: 'JMIR', direction_id: 'psych', content_kind: 'paper_peer_reviewed', title: '换一套量表，抑郁语音标志物还有效吗？', original_title: 'Cross-Dataset Speech Biomarkers', takeaway: '跨量表验证发现效应量显著衰减。', team_usage: '复用于多中心量表校准。', caveat: '单语种样本。', url: 'https://www.jmir.org/2026/1/e105737/' },
          ],
          representative_items: [
            { id: 'rep-lib-1', ref_id: 'R1', paper_id: libPaperId, in_library: true, stars: 4, has_deep_reading: true, year: 2024, source: '团队文献库', direction_id: 'psych', rep_basis: '团队高星入库 · ★4', title: '抑郁语音多中心系统综述与元分析', role_statement: '定义该方向混杂控制与跨院验证基准。', contrast_with_frontier: '本期前沿在既有元分析上推进了前瞻验证。' },
          ],
          news_items: [
            { id: 'n-psych', ref_id: 'N1', date: today, source: 'ClinicalTrials', direction_id: 'psych', content_kind: 'clinical_pilot', title: '多中心语音认知干预二期试验启动', note: '纳入 12 周随访终点。', url: 'https://clinicaltrials.gov/study/NCT06891234', brief: true },
          ],
          counts: { frontier: 1, representative: 1, news: 1 },
          reading_minutes: 4,
          art: 1,
          cover_url: `./api/frontier-cover/${validCid}`,
          cover_kind: 'arxiv_figure',
          cover_credit: 'arXiv:2611.27810 原论文主图',
        },
        {
          id: 'col-audio-' + today,
          direction_id: 'audio_llm',
          direction_name: '音频大模型、记忆与可信推理',
          date: today,
          issue_label: '第 2026-W50 期',
          mode: 'deepseek',
          headline: '音频大模型评测开始对齐临床听评标准',
          summary: 'SLP-Bench 揭示通用音频模型在病理语音细节上的幻觉问题。',
          tldr: ['临床听评对齐成为音频 LLM 新基准 [F1]。'],
          sections: [{ heading: '临床听评一致性', body: '评测结果显示音频大模型需显式拒答校准 [F1]。', cited_ids: ['F1'] }],
          frontier_items: [{ id: 'f2', ref_id: 'F1', date: today, source: 'arXiv', direction_id: 'audio_llm', title: 'SLP-Bench 评测基准', url: 'https://arxiv.org/abs/2611.27810' }],
          representative_items: [],
          news_items: [],
          counts: { frontier: 1, representative: 0, news: 0 },
          reading_minutes: 3,
          art: 4,
        },
        {
          id: 'col-rep-' + today,
          direction_id: 'representation',
          direction_name: '通用语音表征与副语言生成',
          date: today,
          issue_label: '第 2026-W50 期',
          mode: 'deepseek',
          headline: '开源 ASR 引入检索增强，临床专名误识显著下降',
          summary: 'FunAudioLLM 开源权重支持解码期实体核对。',
          tldr: ['检索增强专名转写已开源可测 [F1]。'],
          sections: [{ heading: '工程落地进展', body: '可直接接入临床访谈转写管线压测 [F1]。', cited_ids: ['F1'] }],
          frontier_items: [{ id: 'f3', ref_id: 'F1', date: today, source: 'FunAudioLLM', direction_id: 'representation', title: 'Search-ASR 开源权重', url: 'https://huggingface.co/FunAudioLLM/Search-ASR' }],
          representative_items: [],
          news_items: [],
          counts: { frontier: 1, representative: 0, news: 0 },
          reading_minutes: 2,
          art: 3,
        },
      ],
      archived_columns: [],
      representatives: [
        { id: 'rep-lib-1', paper_id: libPaperId, in_library: true, stars: 4, year: 2024, source: '团队文献库', direction_id: 'psych', rep_basis: '团队高星入库 · ★4', title: '抑郁语音多中心系统综述与元分析', role_statement: '定义该方向混杂控制基准。' },
      ],
      daily_briefing: {
        day: today,
        issue_no: 12,
        edition_id: 'test-v3',
        mode: 'deepseek',
        total_count: 3,
        pulse_summary: '今日聚焦跨量表抑郁语音验证、临床听评基准与检索增强开源转写。',
        tier_counts: { must_read: 1, focus: 1, skim: 1 },
        direction_stats: [
          { id: 'psych', name: '精神心理与情感计算', count: 1, max_score: 88, pct: 33 },
          { id: 'audio_llm', name: '音频大模型、记忆与可信推理', count: 1, max_score: 80, pct: 33 },
          { id: 'representation', name: '通用语音表征与副语言生成', count: 1, max_score: 72, pct: 33 },
        ],
        resource_counts: { code: 2, weights: 1, demo: 0, trial: 0 },
        spotlight: {
          rank: 1, id: 'f1', title: '换一套量表，抑郁语音标志物还有效吗？', date: today, source: 'JMIR',
          direction_id: 'psych', direction_name: '精神心理与情感计算', score: 88, tier: 'S', reading_tier: 'must_read',
          literature_role: 'frontier', literature_role_label: '领域前沿',
          url: 'https://www.jmir.org/2026/1/e105737/',
          cover_url: `./api/frontier-cover/${validCid}`, cover_kind: 'arxiv_figure',
          cover_credit: 'arXiv:2611.27810 原论文 Figure 1', cover_caption: 'Figure 1: Cross-scale alignment.',
          verified_resources: { code_url: 'https://github.com/soniclab/dep-speech' }, resource_badges: ['code'],
          highlight: '首次在 420 例前瞻队列量化跨量表衰减。', drawback: '限于单一语种，未覆盖双相鉴别。',
          column_id: 'col-psych-' + today,
        },
        leaderboard: [
          { rank: 1, id: 'f1', title: '换一套量表，抑郁语音标志物还有效吗？', url: 'https://www.jmir.org/2026/1/e105737/', score: 88, tier: 'S', reading_tier: 'must_read', literature_role: 'frontier', literature_role_label: '领域前沿', direction_id: 'psych', direction_name: '精神心理与情感计算', resource_badges: ['code'] },
          { rank: 2, id: 'f2', title: 'SLP-Bench 评测基准', url: 'https://arxiv.org/abs/2611.27810', score: 80, tier: 'A', reading_tier: 'focus', literature_role: 'frontier', literature_role_label: '领域前沿', direction_id: 'audio_llm', direction_name: '音频大模型、记忆与可信推理', resource_badges: ['code', 'weights'] },
          { rank: 3, id: 'f3', title: 'Search-ASR 开源权重', url: 'https://huggingface.co/FunAudioLLM/Search-ASR', score: 72, tier: 'B', reading_tier: 'skim', literature_role: 'news', literature_role_label: '领域资讯', direction_id: 'representation', direction_name: '通用语音表征与副语言生成', resource_badges: ['weights'] },
        ],
        entries: [
          {
            rank: 1, id: 'f1', title: '换一套量表，抑郁语音标志物还有效吗？', date: today, source: 'JMIR',
            direction_id: 'psych', direction_name: '精神心理与情感计算', score: 88, tier: 'S', reading_tier: 'must_read',
            literature_role: 'frontier', literature_role_label: '领域前沿', url: 'https://www.jmir.org/2026/1/e105737/',
            verified_resources: { code_url: 'https://github.com/soniclab/dep-speech' }, resource_badges: ['code'],
            highlight: '首次在 420 例前瞻队列量化跨量表衰减。', drawback: '限于单一语种，未覆盖双相鉴别。', team_usage: '复用于多中心量表校准。',
            related_rep: { id: 'rep-lib-1', title: '抑郁语音多中心系统综述与元分析', rep_basis: '团队高星入库 · ★4', in_library: true, paper_id: libPaperId },
          },
          { rank: 2, id: 'f2', title: 'SLP-Bench 评测基准', date: today, source: 'arXiv', direction_id: 'audio_llm', direction_name: '音频大模型、记忆与可信推理', score: 80, tier: 'A', reading_tier: 'focus', literature_role: 'frontier', literature_role_label: '领域前沿', url: 'https://arxiv.org/abs/2611.27810', resource_badges: ['code'], highlight: '对齐临床听评标准。', drawback: '预印本尚未同行评议。' },
          { rank: 3, id: 'f3', title: 'Search-ASR 开源权重', date: today, source: 'FunAudioLLM', direction_id: 'representation', direction_name: '通用语音表征与副语言生成', score: 72, tier: 'B', reading_tier: 'skim', literature_role: 'news', literature_role_label: '领域资讯', url: 'https://huggingface.co/FunAudioLLM/Search-ASR', resource_badges: ['weights'], highlight: '支持专名检索核对。', drawback: '需验证中文词表。' },
        ],
      },
      daily_archive: [
        { day: today, issue_no: 12, total_count: 3, must_read_count: 1, focus_count: 1, top_title: '换一套量表，抑郁语音标志物还有效吗？' },
        { day: '2026-12-08', issue_no: 11, total_count: 5, must_read_count: 2, focus_count: 2, top_title: '前一日精选' },
      ],
      features: [],
      news: [
        { id: 'n1', date: today, source: 'Hugging Face Audio', direction_id: 'audio_llm', content_kind: 'leaderboard_update', title: 'Open ASR 榜单更新', url: 'https://huggingface.co/spaces/hf-audio/open_asr_leaderboard', brief: true },
      ],
      items: [],
    },
    recent: [],
    team_picks: [],
  };

  const v3HomeHost = makeNode();
  await RF.home(v3HomeHost, true);
  assert.match(v3HomeHost.innerHTML, /Sonic Lab 内部专栏 · 本期聚焦 3 个领域/);
  assert.match(v3HomeHost.innerHTML, /抑郁语音标志物迎来跨量表大考/);
  assert.match(v3HomeHost.innerHTML, /音频大模型评测开始对齐临床听评标准/);
  assert.match(v3HomeHost.innerHTML, /开源 ASR 引入检索增强/);
  assert.match(v3HomeHost.innerHTML, /领域前沿 1 篇/);
  assert.match(v3HomeHost.innerHTML, /代表性文献 1 篇/);
  assert.match(v3HomeHost.innerHTML, /#papers\/frontier\?issue=col-psych-/);
  assert.match(v3HomeHost.innerHTML, /#papers\/frontier\?tab=daily/, 'Homepage must expose Daily Briefing entry pill & ticker');
  assert.match(v3HomeHost.innerHTML, /精读必看/);
  assert.match(v3HomeHost.innerHTML, /Open ASR 榜单更新/);
  assert.match(v3HomeHost.innerHTML, /rf-slide-diagram/, 'Column with paper main figure must use differentiated diagram slide');
  assert.match(v3HomeHost.innerHTML, /原论文主图/);
  assert.match(v3HomeHost.innerHTML, /领域标志图/, 'Columns without paper figure must show iconic theme badge');
  assert.match(v3HomeHost.innerHTML, /rf-thumb-diagram/);
  assert.doesNotMatch(v3HomeHost.innerHTML, /style="/, 'v3 newsroom must never emit inline styles (strict CSP)');

  const openedPapers = [];
  const newsletterHost = makeNode();
  await RF.page(newsletterHost, '', false, { issue: 'col-psych-' + today, openPaper: pid => openedPapers.push(pid) });
  assert.match(newsletterHost.innerHTML, /Sonic Lab 前沿内参 · 精神心理与情感计算/);
  assert.match(newsletterHost.innerHTML, /每日研究简报/, 'Top bar must expose 3-view navigation including Daily Briefing');
  assert.match(newsletterHost.innerHTML, /RSS 订阅/);
  assert.match(newsletterHost.innerHTML, /本期 30 秒速览（TL;DR）/);
  assert.match(newsletterHost.innerHTML, /核心文献横向对照/);
  assert.match(newsletterHost.innerHTML, /本期领域前沿文献（1）/);
  assert.match(newsletterHost.innerHTML, /方向代表性文献 · 基线对照（1）/);
  assert.match(newsletterHost.innerHTML, /团队高星入库 · ★4/);
  assert.match(newsletterHost.innerHTML, /打开站内 DeepSeek 全文精读 →/);
  assert.match(newsletterHost.innerHTML, /给 Sonic Lab 的实操启发/);
  assert.match(newsletterHost.innerHTML, /data-rf-jump="F1"/, 'Inline [F1] must become clickable citation pill');
  assert.doesNotMatch(newsletterHost.innerHTML, /style="/, 'Newsletter reader must never emit inline styles (strict CSP)');

  // 5. Daily Acoustic Research Briefing view (#frontier?tab=daily).
  const dailyHost = makeNode();
  await RF.page(dailyHost, '', false, { tab: 'daily', openPaper: pid => openedPapers.push(pid) });
  assert.match(dailyHost.innerHTML, /Sonic Lab 每日声学研究简报 · 第 12 期/);
  assert.match(dailyHost.innerHTML, /本期选读 · PAPER SPOTLIGHT/);
  assert.match(dailyHost.innerHTML, /放大原论文主图/);
  assert.match(dailyHost.innerHTML, /打开原文 ↗/);
  assert.match(dailyHost.innerHTML, /<progress class="rf-dir-bar"/, 'Direction bars must use native <progress> without inline styles');
  assert.match(dailyHost.innerHTML, /三档阅读分级/);
  assert.match(dailyHost.innerHTML, /今日论文与动态评分排行榜/);
  assert.match(dailyHost.innerHTML, /首次在 420 例前瞻队列量化跨量表衰减/);
  assert.match(dailyHost.innerHTML, /限于单一语种，未覆盖双相鉴别/);
  assert.match(dailyHost.innerHTML, /\/papers\/api\/frontier\/feed\.xml/);
  assert.match(dailyHost.innerHTML, /往期简报 \(2\)/);
  assert.doesNotMatch(dailyHost.innerHTML, /style="/, 'Daily briefing must never emit inline styles (strict CSP)');

  console.log('Frontier UI (100% automated v2 + v3 newsletter + daily briefing): all assertions passed.');
}

run().catch(err => { console.error(err); process.exitCode = 1; });
