(() => {
  'use strict';
  let active;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null && text !== '') node.textContent = text;
    return node;
  }

  function sparkleSvg() {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('class', 'pi-sparkle');
    svg.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', 'm12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Zm6.5 11 .9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9.9-2.1Z');
    svg.append(path);
    return svg;
  }

  const apiRoot = window.location.pathname.startsWith('/papers/') ? '/papers/api' : '/api';
  function stop() {
    if (!active) return;
    active.controller.abort();
    clearTimeout(active.timer);
    active = null;
  }

  function proof(paper, fact, restricted) {
    if (!fact || !Number.isSafeInteger(fact.page) || fact.page < 1) return null;
    if (restricted || !fact.quote) return element('span', 'pi-page-chip', '原文第 ' + fact.page + ' 页');
    const evidence = element('details', 'pi-cite');
    const summary = element('summary', '', '原文第 ' + fact.page + ' 页依据');
    const quote = element('blockquote', '', fact.quote);
    evidence.append(summary, quote);
    if (paper.fulltext_available === true) {
      const link = element('a', '', '打开 PDF 第 ' + fact.page + ' 页 ↗');
      link.href = apiRoot + '/papers/' + encodeURIComponent(paper.id) + '/pdf#page=' + fact.page;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      evidence.append(link);
    }
    return evidence;
  }

  function publicSourceLink(value) {
    try {
      const url = new URL(value);
      if (url.protocol !== 'https:' || url.username || url.password) return null;
      const a = element('a', '', '查看出版方公开摘要 ↗');
      a.href = url.href;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      return a;
    } catch {
      return null;
    }
  }

  function appendInlineRich(parent, line) {
    const tokenRe = /(`[^`\n]+`|\*\*[^*\n]+\*\*|https?:\/\/[^\s)<>]+)/g;
    let cursor = 0;
    for (const match of line.matchAll(tokenRe)) {
      if (match.index > cursor) parent.append(document.createTextNode(line.slice(cursor, match.index)));
      const token = match[0];
      if (token.startsWith('`') && token.endsWith('`')) {
        parent.append(element('code', '', token.slice(1, -1)));
      } else if (token.startsWith('**') && token.endsWith('**')) {
        parent.append(element('strong', '', token.slice(2, -2)));
      } else {
        const a = element('a', '', token);
        a.href = token;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        parent.append(a);
      }
      cursor = match.index + token.length;
    }
    if (cursor < line.length) parent.append(document.createTextNode(line.slice(cursor)));
  }

  function renderRichProse(container, rawText) {
    const text = String(rawText || '').trim();
    if (!text) return;
    const lines = text.replace(/\r\n?/g, '\n').split('\n');
    let list = null;
    let para = [];
    const flushPara = () => {
      if (!para.length) return;
      const p = element('p');
      appendInlineRich(p, para.join(' '));
      container.append(p);
      para = [];
    };
    const flushList = () => { list = null; };

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) {
        flushPara();
        flushList();
        continue;
      }
      if (/^>\s?/.test(line)) {
        flushPara();
        flushList();
        const bq = element('blockquote');
        appendInlineRich(bq, line.replace(/^>\s?/, ''));
        container.append(bq);
        continue;
      }
      if (/^(?:[-*•])\s+/.test(line)) {
        flushPara();
        if (!list) {
          list = element('ul');
          container.append(list);
        }
        const li = element('li');
        appendInlineRich(li, line.replace(/^(?:[-*•])\s+/, ''));
        list.append(li);
        continue;
      }
      if (/^\d+\.\s+/.test(line)) {
        flushPara();
        flushList();
        const item = element('p');
        appendInlineRich(item, line);
        container.append(item);
        continue;
      }
      flushList();
      para.push(line);
    }
    flushPara();
  }

  function buildFactsCallout(paper, facts, restricted, publicAbstract) {
    const entries = [];
    const resources = publicAbstract ? [] : (paper.card?.reading?.resources || []);
    const code = resources.find(r => r.kind === 'code' && /^https?:\/\//i.test(r.url || ''));
    const dataRes = resources.find(r => r.kind === 'data' && /^https?:\/\//i.test(r.url || ''));
    if (code) entries.push({ label: '开源代码', url: code.url, text: code.url });
    if (dataRes) entries.push({ label: '公开数据', url: dataRes.url, text: dataRes.url });
    const factLabels = {
      population: '研究对象',
      sample: '样本规模',
      modality: '分析模态',
      availability: '代码/数据声明',
    };
    for (const [key, label] of Object.entries(factLabels)) {
      const f = facts[key];
      if (f?.answer && !(key === 'availability' && code)) {
        entries.push({ label, text: f.answer, page: f.page, quote: f.quote });
      }
    }
    if (!entries.length) return null;
    const callout = element('blockquote', 'pi-callout');
    entries.forEach(item => {
      const row = element('div', 'pi-callout-line');
      row.append(element('strong', '', item.label + '：'));
      if (item.url) {
        const a = element('a', '', item.text);
        a.href = item.url;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        row.append(a);
      } else {
        row.append(document.createTextNode(item.text));
      }
      const p = publicAbstract ? null : proof(paper, item, restricted);
      if (p) row.append(document.createTextNode(' '), p);
      callout.append(row);
    });
    return callout;
  }

  function addSection(markdownBody, headingText, answerText, evidenceNode) {
    const sec = element('section', 'pi-section');
    sec.append(element('h2', '', headingText));
    renderRichProse(sec, answerText);
    if (evidenceNode) sec.append(evidenceNode);
    markdownBody.append(sec);
  }

  function appendDivider(markdownBody) {
    if (markdownBody.children.length) markdownBody.append(element('hr', 'pi-hr'));
  }

  function fallbackSectionsFromPaper(paper, restricted) {
    const summary = paper.insight?.summary || {};
    const reading = paper.card?.reading || {};
    const evidenceFor = field => {
      const ref = paper.insight?.evidence?.find(e => e.field === 'summary.' + field);
      return ref ? proof(paper, ref, restricted) : null;
    };
    const items = [];
    const q1 = summary.problem || summary.overview || reading.problem || reading.takeaway || paper.card?.summary;
    if (q1?.trim()) {
      items.push({
        heading: '1. 这篇论文要解决什么任务？',
        text: q1,
        proof: evidenceFor(summary.problem ? 'problem' : 'overview'),
      });
    }
    const q2 = summary.method || reading.method;
    if (q2?.trim()) {
      items.push({
        heading: '2. 论文采用了什么核心方法与设计？',
        text: q2,
        proof: evidenceFor('method'),
      });
    }
    const q3 = [summary.findings || reading.results, summary.limitations].filter(v => v && v.trim()).join('\n\n');
    if (q3?.trim()) {
      items.push({
        heading: '3. 任务的评估指标与最终效果如何？',
        text: q3,
        proof: evidenceFor('findings'),
      });
    }
    return items;
  }

  function render(view, data) {
    const { paper, folder, body, subtitle, modelBadge, modelLabel, reanalyze } = view;
    body.replaceChildren();
    const ready = data.status === 'ready';
    const restricted = data.restricted || paper.bibliography?.fulltext_policy === 'restricted';
    const publicAbstract = data.coverage === 'public_abstract';
    const answerProof = item => publicAbstract ? null : proof(paper, item, restricted);

    if (ready && data.model) {
      modelBadge.dataset.live = 'true';
      modelLabel.textContent = '当前模型 ' + data.model;
    } else if (data.status === 'unconfigured') {
      modelBadge.dataset.live = 'false';
      modelLabel.textContent = '阅读模型未配置';
    } else {
      modelBadge.dataset.live = 'idle';
      modelLabel.textContent = {
        queued: '队列生成中', loading: '正在加载', unavailable: publicAbstract ? '暂无公开摘要' : '原件不可用',
        offline: '服务暂不可用', error: '需要重试', available: '等待分析'
      }[data.status] || '论文导读';
    }

    reanalyze.disabled = data.status === 'loading' || data.status === 'queued' || data.status === 'unconfigured' || data.status === 'unavailable';
    reanalyze.title = reanalyze.disabled ? modelLabel.textContent : (publicAbstract ? '基于出版方公开摘要重新生成导读' : '重新分析本篇论文');

    if (publicAbstract) {
      subtitle.textContent = data.message || (ready ? 'DeepSeek 导读仅依据出版方公开摘要。' : 'DeepSeek 将依据出版方公开摘要生成导读。');
      const link = publicSourceLink(data.public_source_url);
      if (link) subtitle.append(document.createTextNode(' '), link);
    } else if (ready) {
      const coverage = data.coverage === 'full_text' ? '基于 PDF 全文文本' : '基于选读页面';
      subtitle.textContent = coverage + (restricted ? ' · 原件限阅，仅附核对页码' : ' · 已关联原文依据');
    } else {
      subtitle.textContent = data.message || ({
        queued: '已加入本机 DeepSeek 精读队列…',
        loading: '正在读取论文精读分析…',
        unconfigured: '当前展示已提取中文导读；配置本机 DeepSeek 后支持全篇深度分析与专题追问。',
        unavailable: '论文原件缺失，仅展示题录与已有导读。'
      }[data.status] || '');
    }

    if (data.status === 'loading') {
      const loading = element('p', 'pi-state-note', '正在获取分析内容…');
      body.append(loading);
      return;
    }

    const article = element('div', 'markdown-body analysis-markdown pi-markdown');
    const callout = buildFactsCallout(paper, data.facts || {}, restricted, publicAbstract);
    if (callout) article.append(callout);

    // Keep the library's previously stored guide separate from this analysis.
    const baseAnswers = Array.isArray(data.base_answers) ? data.base_answers : [];
    const baseHeadings = [
      '1. 这篇论文要解决什么任务？',
      '2. 论文采用了什么核心方法与设计？',
      '3. 任务的评估指标与最终效果如何？',
    ];
    if (baseAnswers.length) {
      baseAnswers.forEach((item, index) => {
        appendDivider(article);
        addSection(article, baseHeadings[index] || item.question, item.answer, answerProof(item));
      });
    }

    // Layer 2: Topic-Specific Domain Focus & Innovation
    if (ready && Array.isArray(data.answers) && data.answers.length) {
      const startIndex = baseAnswers.length + 1;
      data.answers.forEach((item, idx) => {
        appendDivider(article);
        addSection(
          article,
          `${startIndex + idx}. ${item.question}`,
          item.answer,
          answerProof(item),
        );
      });
    } else if (data.status === 'queued') {
      appendDivider(article);
      const sec = element('section', 'pi-section');
      sec.append(element('h2', '', `专题视角分析：${folder.name}`), element('p', 'pi-state-note',
        publicAbstract ? '正在分析出版方公开摘要…' : '正在后台阅读 PDF 并生成专题分析…'));
      article.append(sec);
    } else if (data.status === 'error' || data.status === 'offline') {
      appendDivider(article);
      const errBox = element('div', 'pi-error-box');
      errBox.append(element('p', '', data.message || '本次深读分析未能完成，请重试。'));
      const retry = element('button', 'pi-pill pi-pill-outline', '重试分析');
      retry.type = 'button';
      retry.addEventListener('click', () => refresh(view, true, true));
      errBox.append(retry);
      article.append(errBox);
    } else if (!publicAbstract) {
      const qs = Array.isArray(folder.reading_questions) && folder.reading_questions.length ? folder.reading_questions : [];
      if (qs.length || folder.scope_rule) {
        appendDivider(article);
        const sec = element('section', 'pi-section');
        sec.append(element('h2', '', `专题聚焦要点 · ${folder.name}`));
        if (folder.scope_rule) {
          const scope = element('blockquote', '', `专题范围：${folder.scope_rule}`);
          sec.append(scope);
        }
        if (qs.length) {
          const ul = element('ul');
          qs.forEach(q => ul.append(element('li', '', q)));
          sec.append(ul);
        } else {
          sec.append(element('p', '', '启用本机 DeepSeek 后，将结合本专题范围自动提炼 1–2 个领域关注与创新问题并逐句溯源原文。'));
        }
        article.append(sec);
      }
    }

    if (article.children.length) body.append(article);
    if (publicAbstract || !baseAnswers.length) {
      const existing = fallbackSectionsFromPaper(paper, restricted);
      if (existing.length) {
        const libraryGuide = element('details', 'markdown-body pi-markdown');
        libraryGuide.open = !ready && data.status !== 'queued';
        libraryGuide.append(element('summary', '', '馆内已有导读'));
        existing.forEach(item => addSection(libraryGuide, item.heading, item.text, item.proof));
        body.append(libraryGuide);
      }
    }
    if (!body.children.length && !subtitle.textContent) body.append(element('p', 'pi-state-note', '暂无可展示的导读。'));
  }

  async function refresh(view, generate = false, force = false) {
    const { paper, folder, controller, body } = view;
    const current = () => active === view && body.isConnected && !controller.signal.aborted;
    if (!current()) return;
    const params = { paper_id: paper.id, folder_id: folder.id };
    if (force) params.force = true;
    const query = new URLSearchParams({ paper_id: paper.id, folder_id: folder.id });
    const options = {
      signal: controller.signal,
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    };
    if (generate) {
      render(view, { status: 'loading' });
      Object.assign(options, { method: 'POST', body: JSON.stringify(params) });
      Object.assign(options.headers, { 'Content-Type': 'application/json', 'X-Paper-Library': '1' });
    }
    try {
      const res = await fetch(apiRoot + '/community/lens?' + query, options);
      if (!current()) return;
      if (res.status === 401 || res.status === 403) throw new Error('当前会话无法读取本篇精读分析。');
      if (!res.ok) throw new Error('暂时无法连接精读分析服务。');
      const data = await res.json();
      if (!current()) return;
      document.dispatchEvent(new CustomEvent('paper-lens-state', {
        detail: { paperId: paper.id, folderId: folder.id, status: data.status }
      }));
      if (data.status === 'available' && !generate) {
        return refresh(view, true, false);
      }
      render(view, data);
      if (data.status === 'queued') {
        view.timer = setTimeout(() => refresh(view, false, false), 1800);
      }
    } catch (error) {
      if (current()) render(view, { status: 'offline', message: error.message || '精读分析暂时不可用。' });
    }
  }

  function open(paper, folders, preferredFolderId, _summaryContainer, _introduction, onLensChange) {
    stop();
    const host = document.getElementById('paper-lens');
    if (!host) return;
    host.replaceChildren();
    const choices = Array.isArray(folders) ? folders.filter(f => f && f.id && f.name) : [];
    if (!choices.length) {
      host.hidden = true;
      return;
    }
    host.hidden = false;

    const header = element('div', 'pi-ai-head');
    const titleWrap = element('div', 'pi-ai-title-wrap');
    titleWrap.append(sparkleSvg());
    const headingBox = element('div');
    headingBox.append(element('h3', '', 'AI 精读分析'));
    const subtitle = element('p', 'pi-ai-sub', '');
    headingBox.append(subtitle);
    titleWrap.append(headingBox);

    const tools = element('div', 'pi-ai-tools');
    const modelBadge = element('span', 'pi-model-badge');
    const dot = element('span', 'pi-dot');
    dot.setAttribute('aria-hidden', 'true');
    const modelLabel = element('span', '', '论文导读');
    modelBadge.append(modelLabel, dot);
    const reanalyze = element('button', 'pi-reanalyze', '重新分析');
    reanalyze.type = 'button';
    tools.append(modelBadge, reanalyze);
    header.append(titleWrap, tools);

    const perspBar = element('div', 'pi-perspective-bar');
    perspBar.append(element('span', 'pi-perspective-label', '研究视角'));
    const tabs = element('div', 'pi-perspective-tabs');
    tabs.setAttribute('role', 'group');
    tabs.setAttribute('aria-label', '选择精读视角');
    perspBar.append(tabs);

    const body = element('div', 'pi-ai-body');
    host.append(header, perspBar, body);

    function select(folder) {
      stop();
      for (const button of tabs.children) {
        button.setAttribute('aria-pressed', String(button.dataset.folder === String(folder.id)));
      }
      const view = {
        paper, folder, body, subtitle, modelBadge, modelLabel, reanalyze,
        controller: new AbortController(),
      };
      active = view;
      reanalyze.onclick = () => {
        if (active === view && !reanalyze.disabled) refresh(view, true, true);
      };
      render(view, { status: 'loading' });
      refresh(view);
    }

    for (const folder of choices) {
      const button = element('button', '', folder.name);
      button.type = 'button';
      button.dataset.folder = folder.id;
      button.addEventListener('click', () => {
        if (active?.folder.id !== folder.id) {
          select(folder);
          onLensChange?.(folder.id);
        }
      });
      tabs.append(button);
    }
    select(choices.find(f => f.id === preferredFolderId) || choices[0]);
  }
  window.PaperLens = { open, stop };
})();
