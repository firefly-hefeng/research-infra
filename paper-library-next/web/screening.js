/* Literature Initial Screening Agent workspace (#screen) */
(() => {
  'use strict';
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const safeUrl = u => /^https?:\/\/\S+$/i.test(String(u || '').trim()) ? String(u).trim() : '';
  function replaceRunRoute(id) {
    const hash = `#screen?id=${encodeURIComponent(id)}`;
    if (window.location.hash === hash) return;
    if (window.RmpWorkspace?.child) window.RmpWorkspace.setHash(hash, {replace: true, notify: false});
    else window.history?.replaceState?.(null, '', hash);
  }
  const sourceLabel = {
    library: '团队库',
    openalex: 'OpenAlex',
    pubmed: 'PubMed',
    arxiv: 'arXiv',
    europepmc: 'Europe PMC/预印本',
    snowball: '引文扩展',
  };
  const presetMeta = {
    balanced: { label: '均衡模式', desc: '兼顾契合度、临床严谨度、新颖度与时效' },
    clinical: { label: '临床循证优先', desc: '大幅提高综述、RCT、多中心临床队列权重' },
    frontier: { label: '前沿追踪优先', desc: '提高近期预印本时效与方法新颖性权重' },
  };
  const statusMeta = {
    pass: { icon: '✔', cls: 'is-pass', text: '符合' },
    fail: { icon: '✖', cls: 'is-fail', text: '不符' },
    unclear: { icon: '？', cls: 'is-unclear', text: '摘要未披露' },
  };
  const presets = [
    '帕金森病构音障碍的跨语言声学标志物与临床验证队列',
    '多模态音频大语言模型中的长程记忆检索与可答性判断',
    '抑郁症语音识别中的跨语料域泛化与说话人去混杂方法',
  ];

  let ctx = null;
  let pollTimer = null;
  let runs = [];
  let modelInfo = { configured: false, label: '启发式检索' };
  let activeRun = null;
  let busySubmit = false;
  let viewRev = 0;
  let selectedCids = new Set();
  let importingCids = new Set();

  function stop() {
    clearTimeout(pollTimer);
    pollTimer = null;
  }

  const root = () => document.getElementById('screen-view');

  function fmtTime(ts) {
    if (!ts) return '';
    try { return new Date(ts * 1000).toLocaleString('zh-CN', { month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', hour12:false }); }
    catch { return ''; }
  }

  function stepIndex(stage) {
    const m = /^([1-4])\/4/.exec(String(stage || ''));
    return m ? Number(m[1]) : 1;
  }

  function renderRubricDetails(item) {
    const breakdown = Array.isArray(item.score_breakdown) ? item.score_breakdown : [];
    const checks = Array.isArray(item.criteria_checks) ? item.criteria_checks : [];
    if (!breakdown.length && !checks.length) return '';
    const pct = Math.round((typeof item.coverage === 'number' ? item.coverage : 1) * 100);
    const barsHtml = breakdown.length ? `<div class="screen-rubric-grid">${breakdown.map(b => {
      const hasVal = b.score !== null && b.score !== undefined;
      const valNum = hasVal ? Number(b.score) : 0;
      const barWidth = Math.max(0, Math.min(100, valNum * 10));
      return `<div class="screen-rubric-row">
        <div class="screen-rubric-meta">
          <span>${esc(b.label || b.key)}</span>
          <small class="screen-dim-src ${b.source === 'model' ? 'is-model' : 'is-script'}">${b.source === 'model' ? '模型' : '脚本'} · ${Number(b.weight || 0)}%</small>
          <strong>${hasVal ? `${esc(valNum)} / 10` : '免罚未计'}</strong>
        </div>
        <div class="screen-rubric-track" aria-hidden="true"><span class="screen-rubric-fill ${hasVal ? '' : 'is-null'}" style="width:${hasVal ? barWidth : 0}%"></span></div>
      </div>`;
    }).join('')}</div>` : '';

    const checksHtml = checks.length ? `<div class="screen-criteria-block">
      <h5>纳入 / 排除准则逐条核对</h5>
      <ul class="screen-criteria-list">${checks.map(c => {
        const st = statusMeta[c.status] || statusMeta.unclear;
        const kindTag = c.kind === 'exclude' ? '排除项' : '纳入项';
        return `<li class="${st.cls}">
          <span class="screen-crit-badge">${st.icon} ${esc(st.text)}</span>
          <div><strong>[${esc(kindTag)}] ${esc(c.criterion)}</strong>${c.evidence ? `<p>${esc(c.evidence)}</p>` : ''}</div>
        </li>`;
      }).join('')}</ul>
    </div>` : '';

    return `<details class="screen-rubric-details">
      <summary>查看 7 维量化打分拆解与准则核对（有效维度覆盖率 ${pct}%）</summary>
      <div class="screen-rubric-body">${barsHtml}${checksHtml}</div>
    </details>`;
  }

  function renderMainContent() {
    if (!activeRun) {
      return `<section class="screen-empty-card">
        <h3>从一个研究问题开始文献初筛</h3>
        <p>输入你想了解的临床病种、声学信号或模型方向。Agent 会自动拆解纳入/排除标准，并发检索<strong>团队现有文献库</strong>及 <strong>OpenAlex / PubMed / arXiv / Europe PMC（含 bioRxiv·medRxiv 预印本）</strong>并做 1 跳引文扩展，结合 7 维量化量表输出阅读优先级、推荐理由与横向对比表。</p>
        <p class="screen-empty-hint">所有外部检索结果<strong>均不会擅自加入团队库</strong>；确认值得深入后再在卡片下方点击「导入文献库」或批量建为专题。</p>
      </section>`;
    }

    if (activeRun.status === 'running') {
      const idx = stepIndex(activeRun.stage);
      const steps = [
        '1. 需求拆解与纳入/排除标准',
        '2. 五源并发召回与实体去重',
        '3. Flash 初筛与 OpenAlex 引文扩展',
        '4. V4 Pro 7 维精排与调研简报',
      ];
      return `<section class="screen-progress-card" role="status" aria-live="polite">
        <div class="screen-progress-head"><span class="screen-spinner" aria-hidden="true"></span><div><h3>正在运行初筛调研 Agent</h3><p>${esc(activeRun.stage || '正在调度检索与筛查…')}</p></div></div>
        <ol class="screen-steps">${steps.map((label, i) => `<li class="${i + 1 < idx ? 'is-done' : i + 1 === idx ? 'is-active' : ''}">${esc(label)}</li>`).join('')}</ol>
        <p class="screen-progress-note">完整五源检索、引文滚雪球与深度精排简报通常需要 15–60 秒；你可以随时切换标签页，稍后回到左侧历史记录打开本次结果。</p>
      </section>`;
    }

    if (activeRun.status === 'error') {
      return `<section class="screen-error-card" role="alert">
        <h3>本次初筛未能完成</h3>
        <p>${esc(activeRun.result?.message || activeRun.stage || '请调整关键词或稍后重试。')}</p>
      </section>`;
    }

    const r = activeRun.result || {};
    const stats = r.retrieval || {};
    const counts = stats.counts_by_source || {};
    const errors = stats.source_errors || {};
    const recs = r.recommendations || [];
    const plan = r.plan || {};
    const roadmap = r.reading_roadmap || [];
    const excluded = r.excluded_highlights || [];
    const cal = r.calibration || {};
    const byCid = new Map(recs.map((item, i) => [item.candidate_id, { item, rank: i + 1 }]));
    const folderOptions = (ctx?.folders?.() || []).filter(f => !f.archived && f.kind !== 'archived');

    const sourceSummary = Object.entries(counts)
      .map(([k, n]) => `${sourceLabel[k] || k} ${n}`)
      .join(' · ');
    const errorChips = Object.entries(errors)
      .map(([k, msg]) => `<span class="screen-warn-chip" title="${esc(msg)}">${esc(sourceLabel[k] || k)} 暂不可达已跳过</span>`)
      .join('');
    const snowballAdded = Number(stats.snowball_added || 0);
    const presetChip = cal.preset_label ? `<span class="screen-preset-pill">${esc(cal.preset_label)}</span>` : '';

    const overviewHtml = `<section class="screen-brief-card">
      <div class="screen-brief-head">
        <div><span class="screen-eyebrow">${esc(r.mode === 'deepseek' ? (r.models?.label || 'DeepSeek 分层精排简报') : '检索启发式初筛简报')}</span>
        <h3>方向全景速览</h3></div>
        <div class="screen-brief-pills">
          ${presetChip}
          <div class="screen-funnel-pill">召回 ${Number(stats.raw_count || 0)} → 去重 ${Number(stats.deduped_count || 0)}${snowballAdded ? `（含 +${snowballAdded} 引文扩展）` : ''} → 精选 ${recs.length} 篇</div>
        </div>
      </div>
      <p class="screen-overview-text">${esc(r.landscape_overview || '')}</p>
      ${cal.warning ? `<p class="screen-calibration-warn">${esc(cal.warning)}</p>` : ''}
      <div class="screen-funnel-meta">
        ${sourceSummary ? `<span>来源命中：${esc(sourceSummary)}</span>` : ''}
        ${errorChips}
      </div>
      <p class="screen-disclaimer">${esc(cal.disclaimer || '评分仅反映当前调研的阅读优先级，不代表同行评议质量终判。')}</p>
    </section>`;

    if (!recs.length) {
      return overviewHtml + renderAudit(plan, counts, errors, excluded);
    }

    const roadmapHtml = roadmap.length ? `<section class="screen-roadmap-card">
      <h3>分时长阅读路线</h3>
      <div class="screen-roadmap-grid">${roadmap.map(step => `
        <div class="screen-roadmap-phase">
          <strong>${esc(step.phase)}</strong>
          <p>${esc(step.goal)}</p>
          <div class="screen-roadmap-links">${(step.candidate_ids || []).map(cid => {
            const hit = byCid.get(cid);
            return hit ? `<button type="button" class="screen-jump-chip" data-jump-cid="${esc(cid)}">#${hit.rank} ${esc(hit.item.title.slice(0, 36))}${hit.item.title.length > 36 ? '…' : ''}</button>` : '';
          }).join('')}</div>
        </div>`).join('')}
      </div>
    </section>` : '';

    const batchBar = `<div class="screen-batch-bar">
      <label class="screen-select-all"><input type="checkbox" id="screen-select-all" ${recs.length && selectedCids.size === recs.length ? 'checked' : ''}>全选推荐论文（已选 <strong id="screen-selected-count">${selectedCids.size}</strong> 篇）</label>
      <div class="screen-batch-actions">
        <select id="screen-target-folder" aria-label="导入目标专题">
          <option value="">自动归入团队研究方向（不建自定义专题）</option>
          ${folderOptions.map(f => `<option value="${esc(f.id)}">${esc(f.name)}${f.kind === 'core' ? '（团队方向）' : '（成员专题）'}</option>`).join('')}
        </select>
        <button type="button" id="screen-batch-import" class="secondary" ${selectedCids.size ? '' : 'disabled'}>导入所选入库</button>
        <button type="button" id="screen-batch-topic" class="primary" ${selectedCids.size ? '' : 'disabled'}>所选建专题</button>
      </div>
    </div>`;

    const cardsHtml = recs.map((item, idx) => {
      const cid = item.candidate_id;
      const checked = selectedCids.has(cid);
      const isBusy = importingCids.has(cid);
      const link = safeUrl(item.landing_url) || (item.doi ? `https://doi.org/${encodeURIComponent(item.doi)}` : '');
      const oaPdf = safeUrl(item.oa_pdf_url);
      const tier = item.tier ? String(item.tier) : '';
      const scoreBadge = tier
        ? `<span class="screen-tier-pill is-tier-${esc(tier)}">${esc(tier)} 级 · ${Number(item.score || 0)} 分</span>`
        : `<span class="screen-tier-pill">契合度 ${Number(item.score || 0)}</span>`;
      const srcBadges = (item.sources || []).map(s => `<span class="screen-src-badge is-${esc(s)}">${esc(sourceLabel[s] || s)}</span>`).join('');
      const authorsText = (item.authors || []).slice(0, 4).join(' · ') + ((item.authors || []).length > 4 ? ' 等' : '');
      return `<article class="screen-rec-card" id="screen-rec-${esc(cid)}" data-cid="${esc(cid)}" data-tier="${esc(tier || 'A')}">
        <div class="screen-rec-top">
          <label class="screen-rec-check"><input type="checkbox" data-check-cid="${esc(cid)}" ${checked ? 'checked' : ''} aria-label="选中 ${esc(item.title)}"><span class="screen-rank">#${idx + 1}</span></label>
          <div class="screen-rec-badges">
            ${scoreBadge}
            ${item.evidence_type ? `<span class="screen-evidence-badge">${esc(item.evidence_type)}</span>` : ''}
            <span class="screen-role-badge">${esc(item.role || '推荐论文')}</span>
            ${srcBadges}
            ${item.snowball_relation ? `<span class="screen-src-badge is-snowball">${esc(item.snowball_relation)}</span>` : ''}
            ${oaPdf ? '<span class="screen-src-badge is-pdf">含开放 PDF</span>' : ''}
            ${item.has_reading ? '<span class="screen-src-badge is-read">已全文精读</span>' : ''}
          </div>
        </div>
        <h4>${esc(item.title)}</h4>
        <p class="screen-rec-meta">
          ${authorsText ? `<span>${esc(authorsText)}</span>` : ''}
          ${item.published_date || item.year ? `<span>${esc(item.published_date || `${item.year} 年`)}</span>` : ''}
          ${item.venue ? `<span>${esc(item.venue)}</span>` : ''}
          ${item.cited_by_count ? `<span>被引 ${Number(item.cited_by_count)} 次</span>` : ''}
        </p>
        <blockquote class="screen-reason"><strong>推荐理由：</strong>${esc(item.reason || '')}</blockquote>
        ${item.focus_points ? `<p class="screen-detail-line"><strong>阅读抓手：</strong>${esc(item.focus_points)}</p>` : ''}
        ${item.caveat ? `<p class="screen-detail-line is-caveat"><strong>边界提醒：</strong>${esc(item.caveat)}</p>` : ''}
        ${renderRubricDetails(item)}
        ${item.abstract ? `<details class="screen-abs"><summary>查看原始摘要</summary><p>${esc(item.abstract)}</p></details>` : ''}
        <footer class="screen-rec-foot">
          <div class="screen-rec-actions">
            ${item.in_library && item.paper_id
              ? `<button type="button" class="primary" data-screen-open="${esc(item.paper_id)}">已入库 · 打开详情精读 →</button>`
              : `<button type="button" class="primary" data-screen-import="${esc(cid)}" ${isBusy ? 'disabled' : ''}>${isBusy ? '正在导入…' : (oaPdf ? '导入 PDF 入库' : '导入题录入库')}</button>`}
            ${link ? `<a class="secondary" href="${esc(link)}" target="_blank" rel="noopener noreferrer">查看原文来源 ↗</a>` : ''}
            ${oaPdf ? `<a class="text-button" href="${esc(oaPdf)}" target="_blank" rel="noopener noreferrer">开放 PDF ↗</a>` : ''}
          </div>
        </footer>
      </article>`;
    }).join('');

    const matrixHtml = `<section class="screen-matrix-card">
      <h3>横向对比矩阵</h3>
      <div class="pi-table-wrap"><table>
        <thead><tr><th>#</th><th>论文</th><th>档位与定位</th><th>研究对象 / 语料</th><th>核心方法 / 特征</th><th>关键结果</th><th>开源与入库状态</th></tr></thead>
        <tbody>${recs.map((item, idx) => `<tr>
          <td>#${idx + 1}</td>
          <td class="screen-matrix-title">${esc(item.title)}</td>
          <td>${esc(item.tier ? `${item.tier} 级 ${Number(item.score || 0)} · ` : '')}${esc(item.role || '')}${item.evidence_type ? ` (${esc(item.evidence_type)})` : ''}</td>
          <td>${esc(item.matrix?.dataset_cohort || '—')}</td>
          <td>${esc(item.matrix?.method_signal || '—')}</td>
          <td>${esc(item.matrix?.key_result || '—')}</td>
          <td>${esc(item.in_library ? '已在文献库' : (item.matrix?.open_status || '未入库'))}</td>
        </tr>`).join('')}</tbody>
      </table></div>
    </section>`;

    return overviewHtml + roadmapHtml + `<section class="screen-recs-section">${batchBar}${cardsHtml}</section>` + matrixHtml + renderAudit(plan, counts, errors, excluded);
  }

  function renderAudit(plan, counts, errors, excluded) {
    return `<details class="screen-audit">
      <summary>检索式、纳入排除口径与筛除日志（透明审计）</summary>
      <div class="screen-audit-body">
        ${(plan.english_queries || []).length ? `<p><strong>英文检索式：</strong>${plan.english_queries.map(q => `<code>${esc(q)}</code>`).join(' ')}</p>` : ''}
        ${(plan.chinese_terms || []).length ? `<p><strong>中文扩展词：</strong>${plan.chinese_terms.map(t => `<code>${esc(t)}</code>`).join(' ')}</p>` : ''}
        ${(plan.inclusion_criteria || []).length ? `<p><strong>纳入标准：</strong>${esc(plan.inclusion_criteria.join('；'))}</p>` : ''}
        ${(plan.exclusion_criteria || []).length ? `<p><strong>排除标准：</strong>${esc(plan.exclusion_criteria.join('；'))}</p>` : ''}
        ${Object.keys(errors || {}).length ? `<p><strong>异常来源说明：</strong>${Object.entries(errors).map(([k, m]) => `${esc(sourceLabel[k] || k)}: ${esc(m)}`).join('；')}</p>` : ''}
        ${excluded.length ? `<div><strong>代表性筛除文献：</strong><ul>${excluded.map(ex => `<li><strong>${esc(ex.title || ex.candidate_id)}</strong>${ex.year ? ` (${esc(ex.year)})` : ''} — ${esc(ex.reason)}</li>`).join('')}</ul></div>` : ''}
      </div>
    </details>`;
  }

  function renderView() {
    const el = root();
    if (!el) return;
    const savedQuery = el.querySelector('#screen-query')?.value;
    const queryVal = savedQuery !== undefined ? savedQuery : (activeRun?.query || '');
    const opts = activeRun?.options || {};
    const scopeVal = opts.scope || 'hybrid';
    const presetVal = opts.preset || 'balanced';
    const snowballDisabled = scopeVal === 'library';
    const snowballChecked = !snowballDisabled && (opts.snowball !== false);

    el.innerHTML = `
      <header class="screen-header">
        <div>
          <h2 id="screen-title" tabindex="-1">文献初筛 Agent</h2>
          <p>说出想调研的临床病种、声学方法或数据集方向，Agent 联合检索团队文献库与 OpenAlex / PubMed / arXiv / Europe PMC，并结合 7 维可解释量表给出阅读优先级与对照表；库外文章按需点击再入库。</p>
        </div>
        <span class="screen-model-pill" data-live="${modelInfo.configured ? 'true' : 'false'}"><i></i>${esc(modelInfo.label || '初筛通道')}</span>
      </header>
      <form id="screen-form" class="screen-composer">
        <label class="sr-only" for="screen-query">输入文献调研需求</label>
        <textarea id="screen-query" rows="3" maxlength="600" placeholder="例如：我想调研帕金森病构音障碍的跨语言声学标志物，优先近三年临床队列验证较充分的文章…">${esc(queryVal)}</textarea>
        <div class="screen-presets">
          <span>示例方向：</span>
          ${presets.map(p => `<button type="button" class="screen-preset-btn" data-preset="${esc(p)}">${esc(p)}</button>`).join('')}
        </div>
        <div class="screen-composer-bar">
          <div class="screen-options">
            <label>检索范围
              <select id="screen-scope">
                <option value="hybrid" ${scopeVal === 'hybrid' ? 'selected' : ''}>库内 + 外部学术库（推荐）</option>
                <option value="library" ${scopeVal === 'library' ? 'selected' : ''}>仅团队现有文献库</option>
                <option value="external" ${scopeVal === 'external' ? 'selected' : ''}>仅外部公开库（含预印本）</option>
              </select>
            </label>
            <label>打分权重模式
              <select id="screen-preset">
                <option value="balanced" ${presetVal === 'balanced' ? 'selected' : ''}>均衡模式（默认）</option>
                <option value="clinical" ${presetVal === 'clinical' ? 'selected' : ''}>临床循证优先</option>
                <option value="frontier" ${presetVal === 'frontier' ? 'selected' : ''}>前沿追踪优先</option>
              </select>
            </label>
            <label>年份范围
              <select id="screen-year">
                <option value="">不限年份</option>
                ${[2024, 2023, 2021, 2019].map(y => `<option value="${y}" ${Number(opts.year_from) === y ? 'selected' : ''}>${y} 年至今</option>`).join('')}
              </select>
            </label>
            <label>推荐篇数
              <select id="screen-limit">
                ${[6, 8, 5, 10].map(n => `<option value="${n}" ${Number(opts.limit || 6) === n ? 'selected' : ''}>精选 ${n} 篇</option>`).join('')}
              </select>
            </label>
          </div>
          <div class="screen-submit-group">
            <label class="screen-snowball-toggle" title="从初筛高分种子沿 OpenAlex 引用与参考文献 1 跳扩展">
              <input type="checkbox" id="screen-snowball" ${snowballChecked ? 'checked' : ''} ${snowballDisabled ? 'disabled' : ''}>
              <span>启用 OpenAlex 1 跳引文扩展</span>
            </label>
            <button type="submit" id="screen-submit" class="primary" ${busySubmit ? 'disabled' : ''}>${busySubmit ? '正在启动…' : '开始 AI 初筛'}</button>
          </div>
        </div>
      </form>
      <div class="screen-grid">
        <aside class="screen-history" aria-label="我的历史初筛记录">
          <h3>我的初筛记录</h3>
          ${runs.length ? `<ul class="screen-history-list">${runs.map(item => `
            <li class="${activeRun?.id === item.id ? 'is-active' : ''}">
              <button type="button" class="screen-history-item" data-open-run="${esc(item.id)}">
                <strong>${esc(item.query)}</strong>
                <small>${esc(item.status === 'ready' ? `精选 ${item.count} 篇` : item.status === 'running' ? '正在运行…' : '失败')} · ${esc(fmtTime(item.created_at))}</small>
              </button>
              <button type="button" class="screen-history-del" data-del-run="${esc(item.id)}" aria-label="删除此条初筛记录" title="删除记录">×</button>
            </li>`).join('')}</ul>` : '<p class="screen-history-empty">暂无历史记录（按飞书账号各自独立保存）。</p>'}
        </aside>
        <div class="screen-main">${renderMainContent()}</div>
      </div>`;
  }

  async function loadRun(runId, keepPolling = true) {
    stop();
    if (!ctx || !runId) return;
    const rev = viewRev;
    try {
      const data = await ctx.api('/api/community/screening?id=' + encodeURIComponent(runId));
      if (rev !== viewRev) return;
      if (activeRun?.id !== data.id) selectedCids.clear();
      activeRun = data;
      const idx = runs.findIndex(r => r.id === data.id);
      const summary = {
        id: data.id,
        query: data.query,
        options: data.options,
        status: data.status,
        stage: data.stage,
        count: (data.result?.recommendations || []).length,
        mode: data.result?.mode || '',
        created_at: data.created_at,
        updated_at: data.updated_at,
      };
      if (idx >= 0) runs[idx] = summary; else runs.unshift(summary);
      renderView();
      if (data.status === 'running' && keepPolling) {
        pollTimer = setTimeout(() => loadRun(runId, true), 1500);
      }
    } catch (err) {
      if (rev === viewRev) ctx.toast?.(err.message || '读取初筛记录失败');
    }
  }

  async function show(options, requestedRunId = '') {
    stop();
    ctx = options;
    const rev = ++viewRev;
    const el = root();
    if (!el) return;
    bindEventsOnce();
    if (!runs.length && !activeRun) renderView();
    try {
      const data = await ctx.api('/api/community/screening');
      if (rev !== viewRev) return;
      runs = Array.isArray(data.runs) ? data.runs : [];
      if (data.model_info) modelInfo = data.model_info;
      const targetId = requestedRunId || (activeRun && runs.some(r => r.id === activeRun.id) ? activeRun.id : runs[0]?.id || '');
      if (targetId) {
        await loadRun(targetId);
      } else {
        activeRun = null;
        renderView();
      }
    } catch (err) {
      if (rev === viewRev) {
        renderView();
        ctx.toast?.(err.message || '请先完成登录后使用文献初筛');
      }
    }
  }

  async function handleImport(cids, { folderId = '', newTopic = null } = {}) {
    if (!activeRun || !cids.length) return;
    cids.forEach(cid => importingCids.add(cid));
    renderView();
    try {
      const res = await ctx.api('/api/community/screening/import', {
        method: 'POST',
        body: JSON.stringify({
          run_id: activeRun.id,
          candidate_ids: cids,
          folder_id: folderId,
          new_topic: newTopic,
        }),
      });
      const items = res.items || [];
      const byCid = new Map(items.map(i => [i.candidate_id, i]));
      for (const rec of (activeRun.result?.recommendations || [])) {
        const hit = byCid.get(rec.candidate_id);
        if (hit) {
          rec.in_library = true;
          rec.paper_id = hit.paper_id;
          selectedCids.delete(rec.candidate_id);
        }
      }
      const pdfCount = items.filter(i => i.import_mode === 'pdf').length;
      const bibCount = items.filter(i => i.import_mode === 'bibliography').length;
      const existingCount = items.filter(i => i.import_mode === 'existing').length;
      const warn = items.find(i => i.warning)?.warning || '';
      await ctx.refresh?.(true);
      ctx.toast?.(
        warn || `已处理 ${items.length} 篇` +
        [pdfCount && `PDF ${pdfCount} 篇`, bibCount && `题录 ${bibCount} 篇`, existingCount && `库内复用 ${existingCount} 篇`]
          .filter(Boolean).join(' · ')
      );
    } catch (err) {
      ctx.toast?.(err.message || '导入文献失败');
    } finally {
      cids.forEach(cid => importingCids.delete(cid));
      renderView();
    }
  }

  let wired = false;
  function bindEventsOnce() {
    const el = root();
    if (!el || wired) return;
    wired = true;

    el.addEventListener('submit', async event => {
      if (event.target.id !== 'screen-form') return;
      event.preventDefault();
      const query = el.querySelector('#screen-query')?.value.trim() || '';
      if (query.length < 3) {
        ctx.toast?.('请至少输入 3 个字描述你的调研方向');
        return;
      }
      const scope = el.querySelector('#screen-scope')?.value || 'hybrid';
      const preset = el.querySelector('#screen-preset')?.value || 'balanced';
      const yearRaw = el.querySelector('#screen-year')?.value || '';
      const limit = Number(el.querySelector('#screen-limit')?.value || 6);
      const snowEl = el.querySelector('#screen-snowball');
      const snowball = scope === 'library' ? false : (snowEl ? Boolean(snowEl.checked) : true);
      busySubmit = true;
      selectedCids.clear();
      renderView();
      try {
        const started = await ctx.api('/api/community/screening', {
          method: 'POST',
          body: JSON.stringify({
            query,
            options: { scope, preset, year_from: yearRaw ? Number(yearRaw) : null, limit, snowball },
          }),
        });
        activeRun = started;
        replaceRunRoute(started.id);
        await loadRun(started.id, true);
      } catch (err) {
        ctx.toast?.(err.message || '发起初筛失败');
      } finally {
        busySubmit = false;
        renderView();
      }
    });

    el.addEventListener('change', event => {
      const target = event.target;
      if (target.id === 'screen-scope') {
        const snowEl = el.querySelector('#screen-snowball');
        if (snowEl) {
          const libOnly = target.value === 'library';
          snowEl.disabled = libOnly;
          if (libOnly) snowEl.checked = false;
          else snowEl.checked = true;
        }
      } else if (target.id === 'screen-select-all') {
        const recs = activeRun?.result?.recommendations || [];
        if (target.checked) recs.forEach(r => selectedCids.add(r.candidate_id));
        else selectedCids.clear();
        renderView();
      } else if (target.dataset?.checkCid) {
        const cid = target.dataset.checkCid;
        if (target.checked) selectedCids.add(cid);
        else selectedCids.delete(cid);
        renderView();
      }
    });

    el.addEventListener('click', async event => {
      const presetBtn = event.target.closest('[data-preset]');
      if (presetBtn) {
        const input = el.querySelector('#screen-query');
        if (input) {
          input.value = presetBtn.dataset.preset;
          input.focus();
        }
        return;
      }
      const openRun = event.target.closest('[data-open-run]');
      if (openRun) {
        const id = openRun.dataset.openRun;
        replaceRunRoute(id);
        await loadRun(id);
        return;
      }
      const delRun = event.target.closest('[data-del-run]');
      if (delRun) {
        const id = delRun.dataset.delRun;
        try {
          await ctx.api('/api/community/screening/delete', { method: 'POST', body: JSON.stringify({ id }) });
          runs = runs.filter(r => r.id !== id);
          if (activeRun?.id === id) {
            activeRun = null;
            if (runs[0]) await loadRun(runs[0].id);
            else renderView();
          } else {
            renderView();
          }
          ctx.toast?.('已删除初筛记录');
        } catch (err) {
          ctx.toast?.(err.message || '删除记录失败');
        }
        return;
      }
      const jump = event.target.closest('[data-jump-cid]');
      if (jump) {
        const card = el.querySelector('#screen-rec-' + CSS.escape(jump.dataset.jumpCid));
        card?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        return;
      }
      const openDetail = event.target.closest('[data-screen-open]');
      if (openDetail) {
        ctx.openPaper?.(openDetail.dataset.screenOpen);
        return;
      }
      const importOne = event.target.closest('[data-screen-import]');
      if (importOne) {
        const folderId = el.querySelector('#screen-target-folder')?.value || '';
        await handleImport([importOne.dataset.screenImport], { folderId });
        return;
      }
      if (event.target.closest('#screen-batch-import')) {
        const folderId = el.querySelector('#screen-target-folder')?.value || '';
        await handleImport([...selectedCids], { folderId });
        return;
      }
      if (event.target.closest('#screen-batch-topic')) {
        const defaultName = activeRun?.result?.plan?.topic_summary?.slice(0, 28) || '初筛调研专题';
        const topicName = window.prompt ? window.prompt('输入要新建的成员专题名称：', defaultName) : defaultName;
        if (topicName && topicName.trim()) {
          await handleImport([...selectedCids], {
            newTopic: { name: topicName.trim(), scope_rule: activeRun?.query || '' },
          });
        }
      }
    });
  }

  window.PaperScreening = { show, stop };
})();
