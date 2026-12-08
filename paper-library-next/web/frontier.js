/* Team-wide automated research frontier. Both home and #frontier share the same dated backend edition. */
(() => {
  'use strict';
  const assets = new URL('.', document.currentScript.src);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const shanghaiDay = () => new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Shanghai'}).format(new Date());
  const stamp = date => Date.parse(String(date || '').slice(0, 10) + 'T00:00:00Z');
  const KIND_LABELS = {
    paper_peer_reviewed: '期刊论文',
    paper_preprint: '预印本',
    model_release: '开源模型',
    dataset_benchmark: '语料基准',
    leaderboard_update: '评测榜单',
    clinical_pilot: '临床试点',
    regulatory_approval: '获批监管',
    research_blog: '研究报告',
  };
  const STAGE_LABELS = {
    research_prototype: '研究原型',
    pilot_trial: '临床试点',
    production_release: '正式发布',
  };
  const kindGroup = kind => {
    if (['model_release', 'dataset_benchmark', 'leaderboard_update'].includes(kind)) return 'artifact';
    if (['clinical_pilot', 'regulatory_approval'].includes(kind)) return 'translation';
    return 'paper';
  };
  function safeLocalCover(value) {
    const text = String(value || '').trim();
    if (!text) return '';
    if (/^(?:\.\/)?api\/frontier-cover\/frt-[0-9a-f]{20}$/.test(text)) {
      return new URL(text.replace(/^\.\//, ''), assets).pathname;
    }
    return '';
  }
  function publicURL(value) {
    try {
      const url = new URL(value);
      return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password ? url : null;
    } catch { return null; }
  }
  function normalizeEntry(raw, directions = {}, picksSet = new Set(), requireRecent = true, today = shanghaiDay()) {
    if (!raw || typeof raw !== 'object') return null;
    const url = publicURL(raw.url || raw.landing_url) || (raw.doi && publicURL('https://doi.org/' + raw.doi));
    const date = String(raw.date || raw.published_date || '').slice(0, 10);
    const id = String(raw.id || raw.canonical_id || '').trim();
    const title = String(raw.title || '').trim();
    if (!id || !title || !url) return null;
    if (requireRecent) {
      const age = (stamp(today) - stamp(date)) / 86400000;
      if (!(age >= 0 && age < 30)) return null;
    }
    const dirId = String(raw.direction_id || raw.core_folder_id || '').trim();
    const kind = String(raw.content_kind || (raw.is_preprint ? 'paper_preprint' : 'paper_peer_reviewed'));
    const stage = String(raw.maturity_stage || 'research_prototype');
    return {
      id,
      date,
      year: raw.year || (date.slice(0, 4) || ''),
      source: String(raw.source || raw.venue || url.hostname),
      doi: String(raw.doi || ''),
      url: url.href,
      title,
      original_title: String(raw.original_title || ''),
      short: String(raw.short || title.slice(0, 14)),
      note: String(raw.note || raw.reason || ''),
      reason: String(raw.reason || raw.note || ''),
      focus_points: String(raw.focus_points || ''),
      caveat: String(raw.caveat || ''),
      direction_id: dirId,
      direction: String(raw.direction_name || directions[dirId] || ''),
      content_kind: kind,
      content_kind_label: String(raw.content_kind_label || KIND_LABELS[kind] || '研究动态'),
      maturity_stage: stage,
      maturity_stage_label: String(raw.maturity_stage_label || STAGE_LABELS[stage] || ''),
      corroborated_by: Array.isArray(raw.corroborated_by) ? raw.corroborated_by : (Array.isArray(raw.sources) ? raw.sources : []),
      score: Number(raw.score) || 0,
      pick: Boolean(raw.pick || picksSet.has(id)),
      brief: Boolean(raw.brief),
      art: Number(raw.art) || 0,
      cover_url: safeLocalCover(raw.cover_url),
      cover_kind: String(raw.cover_kind || 'theme'),
    };
  }
  function dedupeEntries(rows) {
    const seen = new Set(), out = [];
    for (const row of rows) {
      if (!row) continue;
      const url = publicURL(row.url);
      if (!url) continue;
      const keys = [row.id, url.hostname.toLowerCase() + url.pathname.replace(/\/$/, ''), row.title.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')];
      const doi = (row.doi || (/^(?:dx\.)?doi\.org$/i.test(url.hostname) && url.pathname.slice(1)) || '').toLowerCase().replace(/^https?:\/\/(?:dx\.)?doi\.org\//, '');
      if (doi) keys.push('doi:' + doi);
      const arxiv = url.href.match(/arxiv\.org\/(?:abs|pdf)\/(\d{4}\.\d{4,5})/i) || doi.match(/arxiv\.(\d{4}\.\d{4,5})/i);
      if (arxiv) keys.push('arxiv:' + arxiv[1]);
      if (keys.some(key => seen.has(key))) continue;
      keys.forEach(key => seen.add(key));
      out.push(row);
    }
    return out;
  }
  function edition(data, today = shanghaiDay()) {
    const directions = data?.directions && typeof data.directions === 'object' ? data.directions : {};
    const picksSet = new Set((data?.team_picks || []).map(row => row.id));
    const v2 = data?.frontier && typeof data.frontier === 'object' ? data.frontier : null;
    const hasV2Slots = v2 && (Array.isArray(v2.features) && v2.features.length > 0 || Array.isArray(v2.news) && v2.news.length > 0);
    let features, news, all;

    if (hasV2Slots) {
      features = dedupeEntries((v2.features || []).map(r => normalizeEntry(r, directions, picksSet, true, today))).slice(0, 7);
      const featIds = new Set(features.map(r => r.id));
      news = dedupeEntries((v2.news || []).map(r => normalizeEntry(r, directions, picksSet, true, today)).filter(r => r && !featIds.has(r.id))).slice(0, 4);
      const itemPool = dedupeEntries([
        ...features,
        ...news,
        ...(v2.items || []).map(r => normalizeEntry(r, directions, picksSet, true, today)),
      ]);
      all = itemPool;
    } else {
      const sourceRows = (v2 && Array.isArray(v2.items) && v2.items.length) ? v2.items : (data?.recent || []);
      const entries = dedupeEntries(sourceRows.map(r => normalizeEntry(r, directions, picksSet, true, today)));
      const ranked = entries.filter(row => !row.brief).sort((a, b) => Number(Boolean(b.art)) - Number(Boolean(a.art)) || Number(Boolean(b.pick)) - Number(Boolean(a.pick)) || (b.score || 0) - (a.score || 0) || b.date.localeCompare(a.date));
      const featLimit = ranked.length > 4 ? Math.min(7, ranked.length - 1) : Math.min(4, ranked.length);
      features = ranked.slice(0, Math.max(1, featLimit));
      const featSet = new Set(features.map(r => r.id));
      const others = entries.filter(row => !featSet.has(row.id)).sort((a, b) => b.date.localeCompare(a.date) || (b.score || 0) - (a.score || 0));
      news = others.filter(row => row.brief).slice(0, 3);
      if (news.length < 3) {
        const newsIds = new Set(news.map(r => r.id));
        const rest = others.filter(row => !newsIds.has(row.id)).sort((a, b) => Number(Boolean(b.pick)) - Number(Boolean(a.pick)) || b.date.localeCompare(a.date));
        news.push(...rest.slice(0, 3 - news.length));
      }
      news.sort((a, b) => b.date.localeCompare(a.date));
      all = [...features, ...others];
    }

    const recentIds = new Set(all.map(r => r.id));
    const picks = dedupeEntries((data?.team_picks || []).map(r => normalizeEntry(r, directions, picksSet, false, today)))
      .filter(r => !recentIds.has(r.id));
    const directionCounts = {};
    for (const key of Object.keys(directions)) directionCounts[key] = 0;
    for (const row of all) {
      if (row.direction_id) directionCounts[row.direction_id] = (directionCounts[row.direction_id] || 0) + 1;
    }
    return {
      features,
      news,
      all,
      picks,
      directions,
      directionCounts,
      failedSources: Array.isArray(data?.failed_sources) ? data.failed_sources : [],
      mode: v2?.mode || data?.mode || '',
    };
  }

  let cache, pending, reading;
  async function read(force = false) {
    if (!force && cache && Date.now() < cache.expires && cache.day === shanghaiDay()) return cache;
    if (pending) return pending;
    const request = new AbortController();
    reading = request;
    pending = (async () => {
      const response = await fetch(new URL('api/literature-digest', assets), {credentials:'same-origin', signal:request.signal, headers:{Accept:'application/json'}});
      if (!response.ok) throw new Error(String(response.status));
      const data = await response.json();
      if (!Array.isArray(data.recent) || !Array.isArray(data.team_picks)) throw new Error('无效简报');
      request.signal.throwIfAborted();
      cache = {...edition(data), day:shanghaiDay(), expires:Date.now() + 3600000, date:data.edition_at?.slice(0, 10), stale:data.stale};
      return cache;
    })().finally(() => { if (reading === request) { pending = null; reading = null; } });
    return pending;
  }

  const meta = row => [row.date, row.source, row.direction].filter(Boolean).map(esc).join(' · ');
  const cover = (row, index) => {
    const slot = row.art >= 1 && row.art <= 8 ? row.art : ((index % 8) + 1);
    return 'rf-cover-' + slot + (row.cover_url ? ' rf-real-cover' : '');
  };
  const coverImg = (row, eager = false) => row.cover_url
    ? `<img class="rf-cover-img" src="${esc(row.cover_url)}" alt="" loading="${eager ? 'eager' : 'lazy'}" decoding="async">`
    : '';
  const bindCoverFallbacks = root => {
    root.querySelectorAll?.('img.rf-cover-img').forEach(img => {
      img.addEventListener?.('error', () => {
        const parent = img.parentElement;
        img.remove?.();
        parent?.classList?.remove?.('rf-real-cover');
      });
    });
  };
  const external = (row, label = '打开原始来源 ↗') => '<a class="rf-source" data-rf-ext="' + esc(row.id) + '" href="' + esc(row.url) + '" target="_blank" rel="noopener noreferrer">' + esc(label) + '</a>';
  const toArticle = (row, home) => (home ? '#papers/frontier' : '#frontier') + '?item=' + encodeURIComponent(row.id);
  const badgesHTML = row => {
    const stageCls = row.maturity_stage === 'pilot_trial' ? ' rf-stage-pilot' : (row.maturity_stage === 'production_release' ? ' rf-stage-prod' : '');
    const parts = [];
    if (row.content_kind_label) parts.push('<span class="rf-badge">' + esc(row.content_kind_label) + '</span>');
    if (row.maturity_stage_label && row.maturity_stage !== 'research_prototype') {
      parts.push('<span class="rf-badge' + stageCls + '">' + esc(row.maturity_stage_label) + '</span>');
    }
    return parts.length ? '<span class="rf-badges">' + parts.join('') + '</span>' : '';
  };

  let slider, activeHome, mountedHome, pauseByUser = false;
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  function stopHome() { activeHome = null; slider?.autoplay.stop(); }
  function drawHome(host, data) {
    const focused = host.contains(document.activeElement);
    const focusKey = focused && document.activeElement.dataset.rfKey;
    slider?.destroy(true, true);
    slider = null;
    const slides = data.features.map((row, i) => `<article class="swiper-slide rf-slide ${cover(row, i)}">${coverImg(row, i === 0)}<div><small>${meta(row)}</small><h3>${esc(row.title)}</h3><p>${esc(row.note)}</p><a data-rf-key="slide-${i}" href="${esc(toArticle(row, true))}">查看前沿 →</a></div></article>`).join('');
    const thumbs = data.features.map((row, i) => `<button type="button" data-rf-key="thumb-${i}" data-slide="${i}" aria-label="切换到${esc(row.short || row.title)}"><span class="rf-thumb ${cover(row, i)}">${coverImg(row, false)}</span><span>${esc(row.short || row.title)}</span></button>`).join('');
    const news = data.news.map(row => `<li><a href="${esc(row.url)}" target="_blank" rel="noopener noreferrer"><strong>${esc(row.title)}</strong><small>${esc(row.date)} · ${esc(row.source)}${row.content_kind_label ? ' · ' + esc(row.content_kind_label) : ''} ↗</small></a></li>`).join('');
    host.innerHTML = `<header class="rf-head"><h2>研究前沿</h2><a href="#papers/frontier">全部前沿 →</a></header><div class="rf-layout"><div class="rf-feature"><div class="swiper rf-swiper" aria-label="研究前沿推荐"><div class="swiper-wrapper">${slides}</div></div>${slides ? '' : '<p class="rf-empty">近 30 天暂无达标前沿主推，等待下一轮自动出刊。</p>'}${data.features.length > 1 ? '<div class="rf-controls"><button data-rf-key="prev" aria-label="上一条">‹</button><span class="rf-counter" aria-live="polite">1 / ' + data.features.length + '</span><button data-rf-key="play" aria-label="暂停轮播">Ⅱ</button><button data-rf-key="next" aria-label="下一条">›</button></div><div class="rf-thumbs" role="group" aria-label="切换前沿条目">' + thumbs + '</div>' : ''}</div><aside class="rf-brief"><h3>领域快讯</h3><ul>${news || '<li>近期暂无其他快讯。</li>'}</ul></aside></div>`;
    bindCoverFallbacks(host);
    if (data.features.length > 1) {
      const play = host.querySelector('[data-rf-key=play]');
      const counter = host.querySelector('.rf-counter');
      function controls() {
        const stopped = pauseByUser || reduced?.matches;
        play.textContent = stopped ? '▷' : 'Ⅱ';
        play.setAttribute('aria-label', stopped ? '播放轮播' : '暂停轮播');
        if (counter) counter.textContent = (slider.activeIndex + 1) + ' / ' + data.features.length;
        for (const [i, b] of [...host.querySelectorAll('[data-slide]')].entries()) {
          const on = i === slider.activeIndex;
          b.setAttribute('aria-pressed', String(on));
          if (on && b.parentElement) {
            const strip = b.parentElement;
            const viewport = strip.getBoundingClientRect();
            const thumb = b.getBoundingClientRect();
            const left = Math.min(0, thumb.left - viewport.left) + Math.max(0, thumb.right - viewport.right);
            if (left) strip.scrollBy({left, behavior: reduced?.matches ? 'instant' : 'smooth'});
          }
        }
        slider.slides.forEach((s, i) => s.inert = i !== slider.activeIndex);
      }
      function playback() {
        if (!slider) return;
        if (activeHome && !document.hidden && !pauseByUser && !reduced?.matches && !host.matches(':hover,:focus-within')) slider.autoplay.start();
        else slider.autoplay.stop();
        controls();
      }
      slider = new Swiper(host.querySelector('.rf-swiper'), {rewind:true, speed:reduced?.matches ? 0 : 350, autoplay:{delay:8500, disableOnInteraction:false}, a11y:{enabled:true}});
      const step = fn => { pauseByUser = true; fn(); playback(); };
      host.querySelector('[data-rf-key=prev]').onclick = () => step(() => slider.slidePrev());
      host.querySelector('[data-rf-key=next]').onclick = () => step(() => slider.slideNext());
      play.onclick = () => { if (reduced?.matches) { slider.slideNext(); return; } pauseByUser = !pauseByUser; playback(); };
      host.querySelectorAll('[data-slide]').forEach((b, i) => b.onclick = () => step(() => slider.slideTo(i)));
      host.onmouseenter = host.onmouseleave = host.onfocusin = playback;
      host.onfocusout = () => queueMicrotask(playback);
      slider.on('slideChange', controls);
      slider.on('sliderFirstMove', () => { pauseByUser = true; playback(); });
      if (reduced?.matches) play.hidden = true;
      playback();
    }
    if (focusKey) [...host.querySelectorAll('[data-rf-key]')].find(b => b.dataset.rfKey === focusKey)?.focus({preventScroll:true});
  }
  async function home(host, force = false) {
    if (!host) return;
    const resume = !activeHome;
    activeHome = host;
    try {
      const data = await read(force);
      if (activeHome !== host || host.hidden) return;
      if (mountedHome !== data) { drawHome(host, data); mountedHome = data; }
      else if (resume) host.onmouseleave?.();
    } catch { if (activeHome === host) failure(host, () => home(host, true)); mountedHome = null; }
  }
  function failure(host, retry) {
    host.innerHTML = '<p role="status">研究前沿暂时无法读取。 <button type="button">重新读取</button></p>';
    host.querySelector('button').onclick = retry;
  }

  let pageRequest = 0, pageKey = '', activeDir = '', activeKind = '', lastOpenedId = '';
  function renderPageList(host, data) {
    const dirEntries = Object.entries(data.directions || {});
    const filtered = data.all.filter(row => (!activeDir || row.direction_id === activeDir) && (!activeKind || kindGroup(row.content_kind) === activeKind));
    const dirPills = dirEntries.length ? `<div class="rf-pills" role="group" aria-label="按研究方向筛选"><button type="button" class="rf-pill" data-rf-dir="" aria-pressed="${!activeDir}">全部方向 <span>${data.all.length}</span></button>${dirEntries.map(([k, label]) => {
      const cnt = data.directionCounts[k] || 0;
      return `<button type="button" class="rf-pill${cnt === 0 ? ' is-empty' : ''}" data-rf-dir="${esc(k)}" aria-pressed="${activeDir === k}">${esc(label)} <span>${cnt || '空缺'}</span></button>`;
    }).join('')}</div>` : '';
    const kindPills = `<div class="rf-pills rf-kind-pills" role="group" aria-label="按内容类型筛选">${[
      ['', '全部类型'], ['paper', '研究论文'], ['artifact', '模型与评测'], ['translation', '临床与转化'],
    ].map(([k, lbl]) => `<button type="button" class="rf-pill" data-rf-kind="${k}" aria-pressed="${activeKind === k}">${lbl}</button>`).join('')}</div>`;
    const warn = data.failedSources.length ? `<p class="rf-warn" role="status">部分来源本轮超时（${esc(data.failedSources.join('、'))}），当前已保留最近成功快照。</p>` : '';
    const lead = (!activeDir && !activeKind) ? data.features[0] : null;
    const leadHTML = lead ? `<article class="rf-lead"><div class="rf-jacket ${cover(lead, 0)}" aria-hidden="true">${coverImg(lead, true)}</div><div class="rf-lead-copy"><small>本期主推 · ${meta(lead)}</small>${badgesHTML(lead)}<h3><a href="${esc(toArticle(lead, false))}">${esc(lead.title)}</a></h3><p>${esc(lead.note)}</p><a class="rf-source" href="${esc(toArticle(lead, false))}">查看前沿 →</a></div></article>` : '';
    const remaining = filtered.filter(row => row !== lead).sort((a, b) => b.date.localeCompare(a.date) || (b.score || 0) - (a.score || 0));
    const list = remaining.map(row => `<li class="${lastOpenedId === row.id ? 'rf-reading' : ''}" data-rf-row="${esc(row.id)}"><div><small>${meta(row)}${lastOpenedId === row.id ? ' · <b>刚打开原文核实</b>' : ''}</small>${badgesHTML(row)}<h3><a href="${esc(toArticle(row, false))}">${esc(row.title)}</a></h3><p>${esc(row.note)}</p></div><a class="rf-out" data-rf-ext="${esc(row.id)}" aria-label="打开来源：${esc(row.title)}" href="${esc(row.url)}" target="_blank" rel="noopener noreferrer">原文 ↗</a></li>`).join('');
    const picksFiltered = (data.picks || []).filter(row => !activeDir || row.direction_id === activeDir);
    const picksHTML = picksFiltered.length ? `<section class="rf-picks"><h3 class="rf-more">全员精选 · 含早期代表作</h3><ul class="rf-list">${picksFiltered.map(row => `<li><div><small>${esc(row.year || row.date)} · ${esc(row.source)}${row.direction ? ' · ' + esc(row.direction) : ''}</small><h3><a href="${esc(toArticle(row, false))}">${esc(row.title)}</a></h3><p>${esc(row.note)}</p></div><a class="rf-out" data-rf-ext="${esc(row.id)}" href="${esc(row.url)}" target="_blank" rel="noopener noreferrer">原文 ↗</a></li>`).join('')}</ul></section>` : '';
    host.innerHTML = `<header class="rf-head"><h2>研究前沿</h2><small>近 30 天${data.date ? ' · 简报 ' + esc(data.date) : ''}${data.stale && data.date ? ' · 最近一期' : ''}</small></header>${warn}<div class="rf-toolbar">${dirPills}${kindPills}</div>${leadHTML}${list ? '<h3 class="rf-more">' + (activeDir ? esc(data.directions[activeDir] || '本方向') + ' · 近 30 天' : '更多近期前沿') + '</h3><ul class="rf-list">' + list + '</ul>' : (lead ? '' : '<p class="rf-empty">该筛选条件下近 30 天暂无达标进展（空缺不强塞低质条目）。</p>')}${picksHTML}`;
    bindCoverFallbacks(host);
    host.querySelectorAll('[data-rf-dir]').forEach(btn => {
      btn.onclick = () => { activeDir = btn.dataset.rfDir; renderPageList(host, data); };
    });
    host.querySelectorAll('[data-rf-kind]').forEach(btn => {
      btn.onclick = () => { activeKind = btn.dataset.rfKind; renderPageList(host, data); };
    });
    host.querySelectorAll('[data-rf-ext]').forEach(link => {
      link.addEventListener('click', () => {
        lastOpenedId = link.dataset.rfExt;
        host.querySelectorAll('[data-rf-row]').forEach(li => li.classList.toggle('rf-reading', li.dataset.rfRow === lastOpenedId));
      });
    });
  }

  async function page(host, id = '', force = false) {
    const seq = ++pageRequest;
    try {
      const data = await read(force);
      if (seq !== pageRequest || host.hidden) return;
      const key = [data.expires, id].join(':');
      if (key === pageKey) return;
      pageKey = key;
      if (id) {
        const selected = data.all.find(row => row.id === id) || (data.picks || []).find(row => row.id === id);
        if (!selected) {
          host.innerHTML = '<a href="#frontier">← 全部研究前沿</a><p class="rf-empty">这条内容已移出近期简报。</p>';
          return;
        }
        const orig = selected.original_title && selected.original_title !== selected.title
          ? `<p class="rf-orig">原标题：${esc(selected.original_title)}</p>` : '';
        const focus = selected.focus_points ? `<div class="rf-story-block"><h4>阅读重点</h4><p>${esc(selected.focus_points)}</p></div>` : '';
        const caveat = selected.caveat ? `<div class="rf-story-block"><h4>边界与局限</h4><p>${esc(selected.caveat)}</p></div>` : '';
        const corrob = selected.corroborated_by.length > 1
          ? `<small class="rf-corrob">已合并 ${selected.corroborated_by.length} 处同源记录（${esc(selected.corroborated_by.join(' / '))}）</small>` : '';
        host.innerHTML = `<a href="#frontier">← 全部研究前沿</a><article class="rf-story"><small>${meta(selected)}</small>${badgesHTML(selected)}<h2>${esc(selected.title)}</h2>${orig}<p class="rf-story-lead">${esc(selected.reason || selected.note)}</p>${focus}${caveat}${corrob}<div class="rf-story-foot">${external(selected, '打开权威原始来源 ↗')}</div></article>`;
        return;
      }
      renderPageList(host, data);
    } catch { if (seq === pageRequest && !host.hidden) { pageKey = ''; failure(host, () => page(host, id, true)); } }
  }
  document.addEventListener('visibilitychange', () => activeHome?.onmouseleave?.());
  reduced?.addEventListener('change', () => { mountedHome = null; if (activeHome) home(activeHome); });
  window.ResearchFrontier = {
    home,
    stopHome,
    page,
    clear() {
      reading?.abort(); reading = null; pending = null; cache = null; mountedHome = null;
      pageRequest++; pageKey = ''; activeDir = ''; activeKind = ''; lastOpenedId = '';
      stopHome(); slider?.destroy(true, true); slider = null;
    },
  };
})();
