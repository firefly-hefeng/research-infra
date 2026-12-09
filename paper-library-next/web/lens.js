(() => {
  'use strict';
  let active;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null && text !== '') node.textContent = text;
    return node;
  }

  function externalUrl(url) {
    return /^https?:\/\/\S+$/i.test(String(url || '').trim()) ? String(url).trim() : '';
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

  function isLikelyMath(tex) {
    const t = String(tex || '').trim();
    if (!t) return false;
    if (/[=+\-*/^_\\{}<>|]/.test(t)) return true;
    return !/\s+[a-z\u4e00-\u9fff]{2,}\s+/i.test(t);
  }

  function renderMathNode(tex, displayMode) {
    const clean = String(tex || '').trim();
    if (!clean) return document.createTextNode('');
    if (typeof window.katex?.renderToString === 'function') {
      const wrap = element(displayMode ? 'div' : 'span', displayMode ? 'pi-math-block' : 'pi-math-inline');
      wrap.innerHTML = window.katex.renderToString(clean, {
        displayMode,
        throwOnError: false,
        strict: 'ignore',
        trust: false,
      });
      return wrap;
    }
    return element(displayMode ? 'pre' : 'code', 'pi-math-fallback', clean);
  }

  function appendInlineRich(parent, line, depth = 0) {
    const tokenRe = /(`[^`\n]+`|\$(?!\s)(?:[^$\n]*?\S|\S)\$|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|\*\*[^*\n]+\*\*|\*(?!\s)[^*\n]*?\S\*|https?:\/\/[^\s)<>\]"']+|[（(]p\.\s*\d+(?:\s*[-–—,，]\s*(?:p\.\s*)?\d+)*[）)])/gi;
    let cursor = 0;
    for (const match of line.matchAll(tokenRe)) {
      if (match.index > cursor) parent.append(document.createTextNode(line.slice(cursor, match.index)));
      const token = match[0];
      if (token.startsWith('`') && token.endsWith('`')) {
        parent.append(element('code', '', token.slice(1, -1)));
      } else if (token.startsWith('$') && token.endsWith('$')) {
        const tex = token.slice(1, -1);
        if (isLikelyMath(tex)) parent.append(renderMathNode(tex, false));
        else parent.append(document.createTextNode(token));
      } else if (match[2] && match[3]) {
        const href = externalUrl(match[3]);
        if (href) {
          const a = element('a', '', match[2]);
          a.href = href;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          parent.append(a);
        } else {
          parent.append(document.createTextNode(token));
        }
      } else if (token.startsWith('**') && token.endsWith('**')) {
        const strong = element('strong');
        const inner = token.slice(2, -2);
        if (depth < 3) appendInlineRich(strong, inner, depth + 1);
        else strong.textContent = inner;
        parent.append(strong);
      } else if (token.startsWith('*') && token.endsWith('*') && token.length > 2) {
        const em = element('em');
        const inner = token.slice(1, -1);
        if (depth < 3) appendInlineRich(em, inner, depth + 1);
        else em.textContent = inner;
        parent.append(em);
      } else if (/^[（(]p\./i.test(token)) {
        parent.append(element('span', 'pi-page-ref', token));
      } else if (/^https?:\/\//i.test(token)) {
        const cleanUrl = token.replace(/[.,;。；，）]+$/, '');
        const trailing = token.slice(cleanUrl.length);
        const href = externalUrl(cleanUrl);
        if (href) {
          const a = element('a', '', cleanUrl);
          a.href = href;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          parent.append(a);
          if (trailing) parent.append(document.createTextNode(trailing));
        } else {
          parent.append(document.createTextNode(token));
        }
      } else {
        parent.append(document.createTextNode(token));
      }
      cursor = match.index + token.length;
    }
    if (cursor < line.length) parent.append(document.createTextNode(line.slice(cursor)));
  }

  function splitTableCells(rowLine) {
    return rowLine.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(cell => cell.trim());
  }

  function isTableSeparator(line) {
    return /^\|?(?:\s*:?-{2,}:?\s*\|)+\s*(?::?-{2,}:?\s*\|?)?$/.test(line.trim()) && line.includes('|');
  }

  function renderMarkdownArticle(container, rawText) {
    const text = String(rawText || '').trim();
    if (!text) return;
    const lines = text.replace(/\r\n?/g, '\n').split('\n');
    let i = 0;

    const addDivider = () => {
      if (container.children.length && !container.lastElementChild?.classList?.contains('pi-hr')) {
        container.append(element('hr', 'pi-hr'));
      }
    };

    while (i < lines.length) {
      const trimmed = lines[i].trim();
      if (!trimmed) { i++; continue; }

      // Fenced code block
      if (trimmed.startsWith('```')) {
        const codeLines = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith('```')) {
          codeLines.push(lines[i]);
          i++;
        }
        if (i < lines.length) i++;
        const pre = element('pre', 'pi-code-block');
        pre.append(element('code', '', codeLines.join('\n')));
        container.append(pre);
        continue;
      }

      // Display math block ($$...$$ single line or multi-line $$ ... $$)
      if (trimmed.startsWith('$$')) {
        if (trimmed.length > 4 && trimmed.endsWith('$$')) {
          container.append(renderMathNode(trimmed.slice(2, -2), true));
          i++;
          continue;
        }
        const mathLines = [];
        const restFirst = trimmed.slice(2).trim();
        if (restFirst) mathLines.push(restFirst);
        i++;
        while (i < lines.length) {
          const t = lines[i].trim();
          const closeIdx = t.indexOf('$$');
          if (closeIdx !== -1) {
            const before = t.slice(0, closeIdx).trim();
            if (before) mathLines.push(before);
            i++;
            break;
          }
          mathLines.push(lines[i]);
          i++;
        }
        container.append(renderMathNode(mathLines.join('\n'), true));
        continue;
      }

      // Horizontal rule
      if (/^(?:---+|\*\*\*+|___+)$/.test(trimmed)) {
        addDivider();
        i++;
        continue;
      }

      // Headings
      const heading = /^(#{1,4})\s+(.+)$/.exec(trimmed);
      if (heading) {
        const level = heading[1].length;
        if (level <= 2) addDivider();
        const tag = level <= 2 ? 'h2' : level === 3 ? 'h3' : 'h4';
        const h = element(tag);
        appendInlineRich(h, heading[2].trim());
        container.append(h);
        i++;
        continue;
      }

      // Blockquote (keep distinct lines as separate paragraphs for crisp readability)
      if (/^>\s?/.test(trimmed)) {
        const bq = element('blockquote', container.children.length === 0 ? 'pi-callout' : '');
        while (i < lines.length && /^>\s?/.test(lines[i].trim())) {
          const inner = lines[i].trim().replace(/^>\s?/, '').trim();
          if (inner) {
            const p = element('p');
            appendInlineRich(p, inner);
            bq.append(p);
          }
          i++;
        }
        if (bq.children.length) container.append(bq);
        continue;
      }

      // GFM Table
      if (trimmed.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
        const headers = splitTableCells(trimmed);
        i += 2;
        const wrap = element('div', 'pi-table-wrap');
        const table = element('table');
        const thead = element('thead');
        const htr = element('tr');
        headers.forEach(cell => {
          const th = element('th');
          appendInlineRich(th, cell);
          htr.append(th);
        });
        thead.append(htr);
        table.append(thead);
        const tbody = element('tbody');
        while (i < lines.length && lines[i].trim().includes('|') && !isTableSeparator(lines[i])) {
          const cells = splitTableCells(lines[i]);
          const tr = element('tr');
          headers.forEach((_, colIdx) => {
            const td = element('td');
            appendInlineRich(td, cells[colIdx] || '');
            tr.append(td);
          });
          tbody.append(tr);
          i++;
        }
        table.append(tbody);
        wrap.append(table);
        container.append(wrap);
        continue;
      }

      // Unordered list
      if (/^(?:[-*•])\s+/.test(trimmed)) {
        const ul = element('ul');
        while (i < lines.length && /^(?:[-*•])\s+/.test(lines[i].trim())) {
          const li = element('li');
          appendInlineRich(li, lines[i].trim().replace(/^(?:[-*•])\s+/, ''));
          ul.append(li);
          i++;
        }
        container.append(ul);
        continue;
      }

      // Ordered list
      if (/^\d+\.\s+/.test(trimmed)) {
        const ol = element('ol');
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          const li = element('li');
          appendInlineRich(li, lines[i].trim().replace(/^\d+\.\s+/, ''));
          ol.append(li);
          i++;
        }
        container.append(ol);
        continue;
      }

      // Paragraph
      const para = [];
      while (i < lines.length) {
        const t = lines[i].trim();
        if (!t || t.startsWith('```') || t.startsWith('$$') || /^(#{1,4})\s+/.test(t) ||
            /^>\s?/.test(t) || /^(?:[-*•])\s+/.test(t) || /^\d+\.\s+/.test(t) ||
            /^(?:---+|\*\*\*+|___+)$/.test(t) ||
            (t.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))) {
          break;
        }
        para.push(t);
        i++;
      }
      if (para.length) {
        const p = element('p');
        appendInlineRich(p, para.join(' '));
        container.append(p);
      }
    }
  }

  function appendFallbackSummary(container, paper, restricted, label = '馆内已有导读') {
    const summaryText = paper.insight?.summary?.overview || paper.card?.reading?.takeaway || paper.card?.summary || paper.bibliography?.summary || '';
    if (!summaryText.trim()) return;
    if (container.children.length) container.append(element('hr', 'pi-hr'));
    const sec = element('section', 'pi-section');
    sec.append(element('h2', '', label));
    const p = element('p');
    appendInlineRich(p, restricted ? summaryText : summaryText);
    sec.append(p);
    container.append(sec);
  }

  function requestFailure(code, payload) {
    const detail = payload?.message || payload?.error?.message || payload?.error;
    const message = typeof detail === 'string' && !/^[a-z_]+$/i.test(detail) ? detail : '';
    if (code === 401) {
      const libraryLogin = payload?.login_required === true;
      return { status: 'login', libraryLogin, message: libraryLogin
        ? '请登录文献库后继续精读。' : '请重新登录飞书，再查看本篇精读。' };
    }
    if (code === 403) return { status: 'forbidden', message: message || '当前账号没有此篇精读的访问权限。' };
    if (code === 429 || code === 408 || code >= 500) {
      return { status: 'offline', message: `精读服务暂时无法响应（HTTP ${code}），请稍后再查看。` };
    }
    return { status: 'rejected', message: message || `精读请求未能完成（HTTP ${code}）。` };
  }

  function render(view, data) {
    const { paper, body, subtitle, modelBadge, modelLabel, actionButton } = view;
    body.replaceChildren();
    const ready = data.status === 'ready';

    const modelHttp = data.status === 'error' && /^阅读模型返回 HTTP (\d{3})$/.exec(data.message || '');
    const modelRejected = modelHttp && /^4/.test(modelHttp[1]) && !['408', '429'].includes(modelHttp[1]);
    const needsSource = data.status === 'error' && /PDF|文字层|OCR|乱码|原件缺少|原件状态|原件内容/.test(data.message || '');
    const modelOffline = data.status === 'error' && /阅读模型暂时无法连接|阅读模型返回 HTTP 5\d\d/.test(data.message || '');

    if (ready && (data.model_label || data.model)) {
      modelBadge.dataset.live = 'true';
      modelLabel.textContent = data.model_label || ('当前模型 ' + data.model);
    } else if (data.status === 'unconfigured') {
      modelBadge.dataset.live = 'false';
      modelLabel.textContent = '本地模型未配置';
    } else if (data.status === 'queued' || data.status === 'running') {
      modelBadge.dataset.live = 'idle';
      modelLabel.textContent = (data.model_label || 'DeepSeek') + ' 通读中';
    } else {
      modelBadge.dataset.live = 'idle';
      modelLabel.textContent = {
        loading: '正在加载',
        unavailable: '原件不可用',
        offline: '连接异常',
        login: '需要登录',
        forbidden: '访问受限',
        rejected: '请求无效',
        error: modelRejected ? '模型请求被拒绝' : needsSource ? '需要补充可读原件' : modelOffline ? '模型连接失败' : '需要重试',
        available: '准备通读',
      }[data.status] || 'AI 阅读通道';
    }

    const action = {
      offline: '重新加载',
      error: '重试分析',
      login: data.libraryLogin ? '登录文献库' : '登录飞书',
    }[data.status];
    actionButton.hidden = actionButton.disabled = !action || Boolean(modelRejected || needsSource);
    actionButton.textContent = action || '';
    actionButton.onclick = actionButton.disabled ? null : () => {
      if (active !== view || actionButton.disabled) return;
      if (data.status === 'login') {
        if (data.libraryLogin) {
          const dialog = document.getElementById('login');
          if (dialog && !dialog.open) {
            dialog.addEventListener('close', () => refresh(view), { once: true });
            dialog.showModal();
          }
        } else {
          const { pathname, search, hash } = window.location;
          const embedded = window.RmpWorkspace?.child;
          const returnTo = embedded ? window.RmpWorkspace.returnTo() : pathname + search + hash;
          const loginLocation = embedded ? window.top.location : window.location;
          loginLocation.assign('/auth/login?' + new URLSearchParams({ return_to: returnTo }));
        }
      } else if (data.status === 'offline') {
        render(view, { status: 'loading' });
        refresh(view);
      } else {
        refresh(view, true);
      }
    };

    if (ready) {
      const parts = [];
      if (data.coverage === 'abstract_only') parts.push('基于公开摘要与元数据整理（来源未开放 PDF 全文）');
      else if (data.source_mode === 'arxiv_html') parts.push('已通读 arXiv HTML 全文');
      else if (data.total_pages) parts.push(`已通读全文 ${data.total_pages} 页`);
      else parts.push('基于论文全文完成深度精读');
      if (data.matched_paper_id) parts.push('复用馆内精读');
      if (data.references_trimmed) parts.push('已精简末尾参考文献');
      if (data.truncated) parts.push('超长正文按首尾保留');
      if (data.cached) parts.push('缓存直读');
      if (data.restricted) parts.push('原件限阅');
      subtitle.textContent = parts.join(' · ');
    } else {
      subtitle.textContent = data.stage || data.message || ({
        queued: '正在提取 PDF 全文并由 DeepSeek 通读分析，完成后自动缓存…',
        running: '正在由 DeepSeek 通读分析…',
        loading: '正在检查论文精读缓存…',
        unconfigured: '请联系管理员配置 DeepSeek 阅读模型。',
        unavailable: '论文原件缺失，仅展示题录与已有导读。',
      }[data.status] || '');
    }

    if (data.status === 'loading') {
      body.append(element('p', 'pi-state-note', '正在读取精读分析记录…'));
      return;
    }

    const article = element('div', 'markdown-body analysis-markdown pi-markdown');

    if (data.status === 'queued' || data.status === 'running') {
      const box = element('div', 'pi-reading-progress');
      const spin = element('span', 'pi-spinner');
      spin.setAttribute('aria-hidden', 'true');
      const copy = element('div', 'pi-progress-copy');
      copy.append(
        element('strong', '', data.stage || '正在由 DeepSeek 通读整篇论文并撰写精读分析…'),
        element('p', '', '首次打开会完整阅读正文并写入永久缓存；完成后以后每次打开均直接秒开，离开页面不会中断后台分析。'),
      );
      box.append(spin, copy);
      article.append(box);
      appendFallbackSummary(article, paper, Boolean(data.restricted), view.fallbackLabel);
      body.append(article);
      return;
    }

    if (ready && data.markdown) {
      renderMarkdownArticle(article, data.markdown);
    } else {
      if (['error', 'offline', 'forbidden', 'rejected', 'login', 'unconfigured', 'unavailable'].includes(data.status)) {
        const note = element('p', 'pi-state-note', data.message || subtitle.textContent || '暂时无法生成全文精读。');
        article.append(note);
      }
      appendFallbackSummary(article, paper, Boolean(data.restricted), view.fallbackLabel);
    }

    if (!article.children.length) {
      article.append(element('p', 'pi-state-note', '当前暂无精读正文；配置 DeepSeek 模型并保证 PDF 文字可提取后会自动全文精读。'));
    }
    body.append(article);
  }

  async function refresh(view, generate = false) {
    const { paper, controller, body, endpoint, idParam, idValue } = view;
    const current = () => active === view && body.isConnected && !controller.signal.aborted;
    if (!current()) return;
    const params = { [idParam]: idValue };
    const query = new URLSearchParams({ [idParam]: idValue });
    const options = {
      signal: controller.signal,
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    };
    if (generate) {
      render(view, { status: 'queued', stage: '正在提交 DeepSeek 全文精读任务…' });
      Object.assign(options, { method: 'POST', body: JSON.stringify(params) });
      Object.assign(options.headers, { 'Content-Type': 'application/json', 'X-Paper-Library': '1' });
    }
    try {
      const res = await fetch(apiRoot + endpoint + '?' + query, options);
      if (!current()) return;
      const data = await res.json().catch(() => null);
      if (!current()) return;
      if (!res.ok) return render(view, requestFailure(res.status, data));
      if (!data || typeof data.status !== 'string') {
        return render(view, { status: 'offline', message: '精读接口未返回有效的分析状态，请稍后重新加载。' });
      }
      // Older servers can return a saved report alongside a failed regeneration attempt.
      if (data.status === 'error' && data.has_cached && data.markdown) {
        data.status = 'ready';
        data.cached = true;
      }
      document.dispatchEvent(new CustomEvent('paper-lens-state', {
        detail: { paperId: paper.id, status: data.status },
      }));
      if (data.status === 'available' && !generate) {
        return refresh(view, true);
      }
      render(view, data);
      if (data.status === 'queued' || data.status === 'running') {
        view.timer = setTimeout(() => refresh(view), 2000);
      }
    } catch {
      if (current()) render(view, { status: 'offline', message: '未能连接到文献精读服务，请检查网络后重新加载。' });
    }
  }

  function open(paper, opts = {}) {
    stop();
    const host = opts.host || document.getElementById('paper-lens');
    const idValue = String(opts.idValue || paper?.id || '').trim();
    if (!host || !idValue) return;
    host.replaceChildren();
    host.hidden = false;

    const header = element('div', 'pi-ai-head');
    const titleWrap = element('div', 'pi-ai-title-wrap');
    titleWrap.append(sparkleSvg());
    const headingBox = element('div');
    headingBox.append(element('h3', '', opts.heading || 'AI 精读分析'));
    const subtitle = element('p', 'pi-ai-sub', '');
    subtitle.setAttribute('role', 'status');
    headingBox.append(subtitle);
    titleWrap.append(headingBox);

    const tools = element('div', 'pi-ai-tools');
    const modelBadge = element('span', 'pi-model-badge');
    const modelLabel = element('span', '', 'AI 阅读通道');
    const dot = element('span', 'pi-dot');
    dot.setAttribute('aria-hidden', 'true');
    modelBadge.append(modelLabel, dot);
    const actionButton = element('button', 'pi-reanalyze');
    actionButton.type = 'button';
    actionButton.hidden = true;
    tools.append(modelBadge, actionButton);
    header.append(titleWrap, tools);

    const body = element('div', 'pi-ai-body');
    host.append(header, body);

    const view = {
      paper: paper || { id: idValue },
      body,
      subtitle,
      modelBadge,
      modelLabel,
      actionButton,
      endpoint: opts.endpoint || '/community/lens',
      idParam: opts.idParam || 'paper_id',
      idValue,
      fallbackLabel: opts.fallbackLabel || '馆内已有导读',
      controller: new AbortController(),
    };
    active = view;
    render(view, { status: 'loading' });
    refresh(view);
  }

  function openFrontier(item, host) {
    if (!item || !host) return;
    const summary = item.reason || item.note || item.takeaway || '';
    if (item.in_library && item.paper_id) {
      open({ id: item.paper_id, card: { summary } }, {
        host,
        heading: 'AI 精读分析',
        fallbackLabel: '馆内已有导读',
      });
      return;
    }
    open({ id: item.id, card: { summary } }, {
      host,
      endpoint: '/community/frontier-lens',
      idParam: 'item_id',
      idValue: item.id,
      heading: 'AI 精读分析',
      fallbackLabel: '前沿导读摘要',
    });
  }

  window.PaperLens = { open, openFrontier, stop };
})();
