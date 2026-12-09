/* Team-wide automated research frontier: Homepage domain-news covers + Internal Newsletter reader (#frontier). */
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
    const inLibrary = Boolean(raw.in_library && raw.paper_id);
    const url = publicURL(raw.url || raw.landing_url) || (raw.doi && publicURL('https://doi.org/' + raw.doi));
    const date = String(raw.date || raw.published_date || '').slice(0, 10);
    const id = String(raw.id || raw.canonical_id || '').trim();
    const title = String(raw.title || '').trim();
    if (!id || !title || (!url && !inLibrary)) return null;
    if (requireRecent) {
      const age = (stamp(today) - stamp(date)) / 86400000;
      if (!(age >= 0 && age < 30)) return null;
    }
    const dirId = String(raw.direction_id || raw.core_folder_id || '').trim();
    const kind = String(raw.content_kind || (raw.is_preprint ? 'paper_preprint' : 'paper_peer_reviewed'));
    const stage = String(raw.maturity_stage || 'research_prototype');
    const role = String(raw.literature_role || (raw.brief ? 'news' : 'frontier'));
    const oaPdf = publicURL(raw.oa_pdf_url);
    const verified = {};
    if (raw.verified_resources && typeof raw.verified_resources === 'object') {
      for (const k of ['code_url', 'weights_url', 'demo_url', 'trial_url']) {
        const u = publicURL(raw.verified_resources[k]);
        if (u) verified[k] = u.href;
      }
    }
    const resBadges = Array.isArray(raw.resource_badges)
      ? raw.resource_badges.filter(b => ['code', 'weights', 'demo', 'trial'].includes(b))
      : [];
    return {
      id,
      ref_id: String(raw.ref_id || ''),
      date,
      year: raw.year || (date.slice(0, 4) || ''),
      source: String(raw.source || raw.venue || (url ? url.hostname : '团队文献库')),
      doi: String(raw.doi || ''),
      url: url ? url.href : (oaPdf ? oaPdf.href : ''),
      oa_pdf_url: oaPdf ? oaPdf.href : '',
      authors: Array.isArray(raw.authors) ? raw.authors.map(String).filter(Boolean).slice(0, 8) : [],
      title,
      original_title: String(raw.original_title || ''),
      short: String(raw.short || title.slice(0, 14)),
      note: String(raw.note || raw.reason || raw.role_statement || ''),
      reason: String(raw.reason || raw.note || raw.role_statement || ''),
      highlight: String(raw.highlight || ''),
      drawback: String(raw.drawback || ''),
      takeaway: String(raw.takeaway || raw.note || ''),
      team_usage: String(raw.team_usage || raw.focus_points || ''),
      focus_points: String(raw.focus_points || raw.team_usage || ''),
      caveat: String(raw.caveat || raw.drawback || ''),
      role_statement: String(raw.role_statement || raw.note || ''),
      contrast_with_frontier: String(raw.contrast_with_frontier || ''),
      rep_basis: String(raw.rep_basis || ''),
      in_library: inLibrary,
      paper_id: String(raw.paper_id || ''),
      stars: Number(raw.stars) || 0,
      has_deep_reading: Boolean(raw.has_deep_reading),
      cited_by_count: Number(raw.cited_by_count) || 0,
      direction_id: dirId,
      direction: String(raw.direction_name || directions[dirId] || ''),
      content_kind: kind,
      content_kind_label: String(raw.content_kind_label || KIND_LABELS[kind] || '研究动态'),
      maturity_stage: stage,
      maturity_stage_label: String(raw.maturity_stage_label || STAGE_LABELS[stage] || ''),
      literature_role: role,
      literature_role_label: String(raw.literature_role_label || (role === 'representative' ? '代表性文献' : (role === 'news' ? '领域资讯' : '领域前沿'))),
      corroborated_by: Array.isArray(raw.corroborated_by) ? raw.corroborated_by : (Array.isArray(raw.sources) ? raw.sources : []),
      score: Number(raw.score) || 0,
      tier: String(raw.tier || ''),
      verified_resources: verified,
      resource_badges: resBadges,
      pick: Boolean(raw.pick || picksSet.has(id)),
      brief: Boolean(raw.brief),
      art: Number(raw.art) || 0,
      cover_url: safeLocalCover(raw.cover_url),
      cover_kind: String(raw.cover_kind || 'theme'),
      cover_caption: String(raw.cover_caption || ''),
      cover_credit: String(raw.cover_credit || ''),
    };
  }
  function dedupeEntries(rows) {
    const seen = new Set(), out = [];
    for (const row of rows) {
      if (!row) continue;
      const url = row.url ? publicURL(row.url) : null;
      const keys = [row.id, row.title.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')];
      if (row.paper_id) keys.push('lib:' + row.paper_id);
      if (url) keys.push(url.hostname.toLowerCase() + url.pathname.replace(/\/$/, ''));
      const doi = (row.doi || (url && /^(?:dx\.)?doi\.org$/i.test(url.hostname) && url.pathname.slice(1)) || '').toLowerCase().replace(/^https?:\/\/(?:dx\.)?doi\.org\//, '');
      if (doi) keys.push('doi:' + doi);
      const arxiv = (url ? url.href.match(/arxiv\.org\/(?:abs|pdf)\/(\d{4}\.\d{4,5})/i) : null) || doi.match(/arxiv\.(\d{4}\.\d{4,5})/i);
      if (arxiv) keys.push('arxiv:' + arxiv[1]);
      if (keys.some(key => seen.has(key))) continue;
      keys.forEach(key => seen.add(key));
      out.push(row);
    }
    return out;
  }
  function normalizeColumn(raw, directions = {}, picksSet = new Set(), today = shanghaiDay()) {
    if (!raw || typeof raw !== 'object') return null;
    const id = String(raw.id || '').trim();
    const dirId = String(raw.direction_id || '').trim();
    const headline = String(raw.headline || '').trim();
    if (!id || !headline) return null;
    const frontierItems = (Array.isArray(raw.frontier_items) ? raw.frontier_items : [])
      .map(r => normalizeEntry({...r, literature_role: 'frontier'}, directions, picksSet, false, today))
      .filter(Boolean);
    const repItems = (Array.isArray(raw.representative_items) ? raw.representative_items : [])
      .map(r => normalizeEntry({...r, literature_role: 'representative'}, directions, picksSet, false, today))
      .filter(Boolean);
    const newsItems = (Array.isArray(raw.news_items) ? raw.news_items : [])
      .map(r => normalizeEntry({...r, literature_role: 'news', brief: true}, directions, picksSet, false, today))
      .filter(Boolean);
    const sections = (Array.isArray(raw.sections) ? raw.sections : [])
      .filter(s => s && typeof s === 'object' && s.heading && s.body)
      .map(s => ({
        heading: String(s.heading).trim(),
        body: String(s.body).trim(),
        cited_ids: Array.isArray(s.cited_ids) ? s.cited_ids.map(String) : [],
      }));
    const compRows = (Array.isArray(raw.comparison_rows) ? raw.comparison_rows : [])
      .filter(r => r && typeof r === 'object' && r.ref_id)
      .map(r => ({
        ref_id: String(r.ref_id),
        title: String(r.title || ''),
        literature_role: String(r.literature_role || 'frontier'),
        literature_role_label: String(r.literature_role_label || '领域前沿'),
        focus: String(r.focus || ''),
        cohort_or_data: String(r.cohort_or_data || '原文未披露'),
        breakthrough: String(r.breakthrough || ''),
        open_resource: String(r.open_resource || ''),
      }));
    return {
      id,
      direction_id: dirId,
      direction_name: String(raw.direction_name || directions[dirId] || '研究前沿'),
      date: String(raw.date || '').slice(0, 10),
      issue_label: String(raw.issue_label || '本期专栏'),
      mode: String(raw.mode || ''),
      headline,
      subheadline: String(raw.subheadline || ''),
      short_label: String(raw.short_label || raw.direction_name || headline.slice(0, 10)),
      summary: String(raw.summary || ''),
      tldr: (Array.isArray(raw.tldr) ? raw.tldr : []).map(String).filter(Boolean),
      sections,
      comparison_rows: compRows,
      team_takeaways: (Array.isArray(raw.team_takeaways) ? raw.team_takeaways : []).map(String).filter(Boolean),
      frontier_items: frontierItems,
      representative_items: repItems,
      news_items: newsItems,
      counts: {
        frontier: frontierItems.length || Number(raw.counts?.frontier) || 0,
        representative: repItems.length || Number(raw.counts?.representative) || 0,
        news: newsItems.length || Number(raw.counts?.news) || 0,
      },
      reading_minutes: Number(raw.reading_minutes) || 3,
      art: Number(raw.art) || 0,
      cover_url: safeLocalCover(raw.cover_url),
      cover_kind: String(raw.cover_kind || 'theme'),
      cover_credit: String(raw.cover_credit || ''),
      cover_caption: String(raw.cover_caption || ''),
    };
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
      all = dedupeEntries([
        ...features,
        ...news,
        ...(v2.items || []).map(r => normalizeEntry(r, directions, picksSet, true, today)),
      ]);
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

    const columns = (v2 && Array.isArray(v2.columns) ? v2.columns : [])
      .map(c => normalizeColumn(c, directions, picksSet, today))
      .filter(Boolean)
      .slice(0, 4);
    const archivedColumns = (v2 && Array.isArray(v2.archived_columns) ? v2.archived_columns : [])
      .map(c => normalizeColumn(c, directions, picksSet, today))
      .filter(Boolean)
      .slice(0, 8);
    const rawReps = (v2 && Array.isArray(v2.representatives) && v2.representatives.length)
      ? v2.representatives
      : (data?.team_picks || []);
    const representatives = dedupeEntries(
      rawReps.map(r => normalizeEntry({...r, literature_role: 'representative'}, directions, picksSet, false, today))
    );
    const recentIds = new Set(all.map(r => r.id));
    const picks = dedupeEntries((data?.team_picks || []).map(r => normalizeEntry(r, directions, picksSet, false, today)))
      .filter(r => !recentIds.has(r.id));
    const directionCounts = {};
    for (const key of Object.keys(directions)) directionCounts[key] = 0;
    for (const row of all) {
      if (row.direction_id) directionCounts[row.direction_id] = (directionCounts[row.direction_id] || 0) + 1;
    }
    const rawDaily = v2 && v2.daily_briefing && typeof v2.daily_briefing === 'object' ? v2.daily_briefing : null;
    const dailyBriefing = rawDaily ? normalizeDailyBriefing(rawDaily, directions) : null;
    const dailyArchive = (v2 && Array.isArray(v2.daily_archive) ? v2.daily_archive : [])
      .filter(r => r && typeof r === 'object' && r.day)
      .slice(0, 30);
    return {
      columns,
      archivedColumns,
      representatives,
      dailyBriefing,
      dailyArchive,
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

  function normalizeDailyEntry(raw, directions = {}) {
    if (!raw || typeof raw !== 'object') return null;
    const url = publicURL(raw.url || raw.landing_url);
    const id = String(raw.id || '').trim();
    const title = String(raw.title || '').trim();
    if (!id || !title) return null;
    const verified = {};
    if (raw.verified_resources && typeof raw.verified_resources === 'object') {
      for (const k of ['code_url', 'weights_url', 'demo_url', 'trial_url']) {
        const u = publicURL(raw.verified_resources[k]);
        if (u) verified[k] = u.href;
      }
    }
    const badges = Array.isArray(raw.resource_badges) ? raw.resource_badges.filter(b => ['code', 'weights', 'demo', 'trial'].includes(b)) : [];
    const relRep = raw.related_rep && typeof raw.related_rep === 'object' && raw.related_rep.title ? {
      id: String(raw.related_rep.id || ''),
      title: String(raw.related_rep.title || ''),
      rep_basis: String(raw.related_rep.rep_basis || '代表性文献'),
      in_library: Boolean(raw.related_rep.in_library && raw.related_rep.paper_id),
      paper_id: String(raw.related_rep.paper_id || ''),
      url: publicURL(raw.related_rep.url)?.href || '',
      year: raw.related_rep.year || '',
    } : null;
    const dirId = String(raw.direction_id || '');
    const oaPdf = publicURL(raw.oa_pdf_url);
    return {
      rank: Number(raw.rank) || 0,
      id,
      title,
      original_title: String(raw.original_title || ''),
      url: url ? url.href : (oaPdf ? oaPdf.href : ''),
      oa_pdf_url: oaPdf ? oaPdf.href : '',
      authors: Array.isArray(raw.authors) ? raw.authors.map(String).filter(Boolean).slice(0, 8) : [],
      doi: String(raw.doi || ''),
      date: String(raw.date || '').slice(0, 10),
      source: String(raw.source || ''),
      direction_id: dirId,
      direction_name: String(raw.direction_name || directions[dirId] || ''),
      score: Number(raw.score) || 0,
      tier: String(raw.tier || 'B'),
      reading_tier: ['must_read', 'focus', 'skim'].includes(raw.reading_tier) ? raw.reading_tier : 'skim',
      literature_role: raw.literature_role === 'news' ? 'news' : 'frontier',
      literature_role_label: String(raw.literature_role_label || (raw.literature_role === 'news' ? '领域资讯' : '领域前沿')),
      content_kind_label: String(raw.content_kind_label || '研究论文'),
      maturity_stage: String(raw.maturity_stage || 'research_prototype'),
      maturity_stage_label: String(raw.maturity_stage_label || ''),
      is_preprint: Boolean(raw.is_preprint),
      verified_resources: verified,
      resource_badges: badges,
      highlight: String(raw.highlight || raw.takeaway || ''),
      drawback: String(raw.drawback || ''),
      takeaway: String(raw.takeaway || ''),
      team_usage: String(raw.team_usage || ''),
      reason: String(raw.reason || ''),
      related_rep: relRep,
      column_id: String(raw.column_id || ''),
      art: Number(raw.art) || 1,
      cover_url: safeLocalCover(raw.cover_url),
      cover_kind: String(raw.cover_kind || 'theme'),
      cover_caption: String(raw.cover_caption || ''),
      cover_credit: String(raw.cover_credit || ''),
    };
  }

  function normalizeDailyBriefing(raw, directions = {}) {
    const entries = (Array.isArray(raw.entries) ? raw.entries : []).map(e => normalizeDailyEntry(e, directions)).filter(Boolean);
    const leaderboard = (Array.isArray(raw.leaderboard) ? raw.leaderboard : entries).map(e => normalizeDailyEntry(e, directions)).filter(Boolean);
    const spotlight = raw.spotlight ? normalizeDailyEntry(raw.spotlight, directions) : (entries[0] || null);
    const tierGroups = { must_read: [], focus: [], skim: [] };
    for (const row of leaderboard) tierGroups[row.reading_tier].push(row);
    const dirStats = (Array.isArray(raw.direction_stats) ? raw.direction_stats : []).map(d => ({
      id: String(d.id || ''),
      name: String(d.name || directions[d.id] || ''),
      count: Number(d.count) || 0,
      max_score: Number(d.max_score) || 0,
      pct: Number(d.pct) || 0,
    }));
    const rc = raw.resource_counts && typeof raw.resource_counts === 'object' ? raw.resource_counts : {};
    return {
      day: String(raw.day || '').slice(0, 10),
      issue_no: Number(raw.issue_no) || 1,
      edition_id: String(raw.edition_id || ''),
      mode: String(raw.mode || ''),
      total_count: entries.length || Number(raw.total_count) || 0,
      pulse_summary: String(raw.pulse_summary || ''),
      tier_counts: {
        must_read: tierGroups.must_read.length,
        focus: tierGroups.focus.length,
        skim: tierGroups.skim.length,
      },
      tier_groups: tierGroups,
      direction_stats: dirStats,
      resource_counts: {
        code: Number(rc.code) || 0,
        weights: Number(rc.weights) || 0,
        demo: Number(rc.demo) || 0,
        trial: Number(rc.trial) || 0,
      },
      spotlight,
      leaderboard,
      entries,
    };
  }

  let cache, pending, reading;
  const dayCache = new Map();
  async function read(force = false, day = '') {
    const cleanDay = /^\d{4}-\d{2}-\d{2}$/.test(String(day || '')) ? String(day) : '';
    if (cleanDay) {
      if (!force && dayCache.has(cleanDay)) return dayCache.get(cleanDay);
      const url = new URL('api/literature-digest', assets);
      url.searchParams.set('day', cleanDay);
      const response = await fetch(url, {credentials:'same-origin', headers:{Accept:'application/json'}});
      if (!response.ok) throw new Error(String(response.status));
      const data = await response.json();
      if (!Array.isArray(data.recent) || !Array.isArray(data.team_picks)) throw new Error('无效简报');
      const parsed = {...edition(data), day:shanghaiDay(), expires:Date.now() + 3600000, date:data.edition_at?.slice(0, 10), stale:data.stale};
      dayCache.set(cleanDay, parsed);
      return parsed;
    }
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

  const meta = row => [row.date || row.year, row.source, row.direction].filter(Boolean).map(esc).join(' · ');
  const isPaperFigure = row => Boolean(
    row && row.cover_url && ['arxiv_figure', 'pdf_figure', 'pdf_fig1'].includes(row.cover_kind)
  );
  const cover = (row, index) => {
    const slot = row.art >= 1 && row.art <= 8 ? row.art : ((index % 8) + 1);
    return 'rf-cover-' + slot + (row.cover_url ? (isPaperFigure(row) ? ' rf-diagram-cover' : ' rf-real-cover') : '');
  };
  const coverImg = (row, eager = false) => row.cover_url
    ? `<img class="rf-cover-img" src="${esc(row.cover_url)}" alt="" loading="${eager ? 'eager' : 'lazy'}" decoding="${eager ? 'sync' : 'async'}">`
    : '';
  const heroDiagramHTML = (row, eager = false) => isPaperFigure(row)
    ? `<figure class="rf-hero-diagram"><img class="rf-hero-diagram-img" src="${esc(row.cover_url)}" alt="${esc(row.cover_caption || row.headline || row.title || '')}" loading="${eager ? 'eager' : 'lazy'}" decoding="${eager ? 'sync' : 'async'}"><figcaption>${esc(row.cover_credit || '原论文主图')}</figcaption></figure>`
    : '';
  const bindCoverFallbacks = root => {
    root.querySelectorAll?.('img.rf-cover-img').forEach(img => {
      img.addEventListener?.('error', () => {
        const parent = img.parentElement;
        img.remove?.();
        parent?.classList?.remove?.('rf-real-cover', 'rf-diagram-cover');
      });
    });
    root.querySelectorAll?.('img.rf-hero-diagram-img').forEach(img => {
      img.addEventListener?.('error', () => {
        const slide = img.closest?.('.rf-slide-diagram, .rf-art-hero-diagram');
        img.closest?.('figure')?.remove?.();
        slide?.classList?.remove?.('rf-slide-diagram', 'rf-art-hero-diagram', 'rf-diagram-cover');
      });
    });
  };
  const external = (row, label = '打开原文 ↗') => row.url
    ? '<a class="rf-source" data-rf-ext="' + esc(row.id) + '" href="' + esc(row.url) + '" target="_blank" rel="noopener noreferrer">' + esc(label) + '</a>'
    : '';
  const toArticle = (row, home) => (home ? '#papers/frontier' : '#frontier') + '?item=' + encodeURIComponent(row.id);
  const toIssue = (col, home) => (home ? '#papers/frontier' : '#frontier') + '?issue=' + encodeURIComponent(col.id);
  const badgesHTML = row => {
    const stageCls = row.maturity_stage === 'pilot_trial' ? ' rf-stage-pilot' : (row.maturity_stage === 'production_release' ? ' rf-stage-prod' : '');
    const parts = [];
    if (row.literature_role === 'representative') parts.push('<span class="rf-role-badge rf-role-rep">代表性文献</span>');
    else if (row.literature_role === 'news') parts.push('<span class="rf-role-badge rf-role-news">领域资讯</span>');
    else parts.push('<span class="rf-role-badge rf-role-frontier">领域前沿</span>');
    if (row.rep_basis) parts.push('<span class="rf-basis-badge">' + esc(row.rep_basis) + '</span>');
    else if (row.content_kind_label) parts.push('<span class="rf-badge">' + esc(row.content_kind_label) + '</span>');
    if (row.maturity_stage_label && row.maturity_stage !== 'research_prototype' && row.literature_role !== 'representative') {
      parts.push('<span class="rf-badge' + stageCls + '">' + esc(row.maturity_stage_label) + '</span>');
    }
    return '<span class="rf-badges">' + parts.join('') + '</span>';
  };
  function renderInlineRefs(text, validRefIds) {
    return esc(text).replace(/\[([FRN])(\d+)\]/g, (full, kind, num) => {
      const refId = kind + num;
      if (validRefIds && !validRefIds.has(refId)) return '';
      const label = kind === 'F' ? `前沿${num}` : (kind === 'R' ? `代表${num}` : `资讯${num}`);
      const cls = kind === 'F' ? 'rf-cite-f' : (kind === 'R' ? 'rf-cite-r' : 'rf-cite-n');
      return `<button type="button" class="rf-cite ${cls}" data-rf-jump="${esc(refId)}" title="查看对应文献 ${esc(refId)}">${label}</button>`;
    });
  }

  const RES_META = {
    code: ['💻', '代码', 'code_url'],
    weights: ['🤗', '权重', 'weights_url'],
    demo: ['🔊', '试听', 'demo_url'],
    trial: ['🏥', '临床', 'trial_url'],
  };
  const resourceBadgesHTML = (badges = [], verified = null, compact = false) => {
    if (!badges || !badges.length) return compact ? '<span class="rf-res-none">-</span>' : '';
    return badges.map(b => {
      const cfg = RES_META[b];
      if (!cfg) return '';
      const [icon, lbl, key] = cfg;
      const href = verified && verified[key];
      const text = compact ? icon : `${icon} ${lbl}`;
      return href
        ? `<a class="rf-res-pill rf-res-${b}" href="${esc(href)}" target="_blank" rel="noopener noreferrer" title="实测可达：${esc(lbl)}">${text}</a>`
        : `<span class="rf-res-pill rf-res-${b}" title="实测可达：${esc(lbl)}">${text}</span>`;
    }).join('');
  };
  const rankBadge = rank => (rank === 1 ? '🥇' : rank === 2 ? '🥈' : rank === 3 ? '🥉' : `${rank}.`);

  let slider, activeHome, mountedHome, pauseByUser = false;
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  function stopHome() { activeHome = null; slider?.autoplay?.stop?.(); }

  function drawHomeColumns(host, data) {
    const cols = data.columns;
    const db = data.dailyBriefing;
    const slides = cols.map((col, i) => {
      const diag = isPaperFigure(col);
      const stats = [
        `<span class="rf-stat-pill rf-stat-frontier">领域前沿 ${col.counts.frontier} 篇</span>`,
        col.counts.representative ? `<span class="rf-stat-pill rf-stat-rep">代表性文献 ${col.counts.representative} 篇</span>` : '',
        col.counts.news ? `<span class="rf-stat-pill rf-stat-news">领域资讯 ${col.counts.news} 条</span>` : '',
      ].filter(Boolean).join('');
      const visualBadge = diag
        ? '<span class="rf-vis-tag rf-vis-fig">原论文主图</span>'
        : '<span class="rf-vis-tag rf-vis-iconic">领域标志图</span>';
      return `<article class="swiper-slide rf-slide rf-col-slide ${cover(col, i)}${diag ? ' rf-slide-diagram' : ''}">${diag ? '' : coverImg(col, i === 0)}<div class="rf-slide-copy"><div class="rf-kicker-row"><small class="rf-kicker">${esc(col.direction_name)} · ${esc(col.issue_label)} · ${esc(col.date || data.date || '')}</small>${visualBadge}</div><h3><a class="rf-headline-link" href="${esc(toIssue(col, true))}">${esc(col.headline)}</a></h3><p>${esc(col.summary)}</p><div class="rf-stat-row">${stats}</div><a class="rf-read-cta" data-rf-key="col-${i}" href="${esc(toIssue(col, true))}">阅读本期专栏全文 →</a></div>${diag ? heroDiagramHTML(col, i === 0) : ''}</article>`;
    }).join('');
    const rail = cols.map((col, i) => `<li><button type="button" class="rf-col-card" data-rf-key="rail-${i}" data-slide="${i}" aria-pressed="${i === 0}"><span class="rf-col-thumb ${cover(col, i)}${isPaperFigure(col) ? ' rf-thumb-diagram' : ''}">${coverImg(col, false)}</span><span class="rf-col-body"><small>${esc(col.direction_name)} · 前沿 ${col.counts.frontier}${col.counts.representative ? ' · 代表 ' + col.counts.representative : ''}</small><strong>${esc(col.headline)}</strong></span></button><a class="rf-col-go" href="${esc(toIssue(col, true))}" aria-label="阅读专栏：${esc(col.headline)}">全文 →</a></li>`).join('');

    const dailyPill = db
      ? `<a class="rf-daily-pill" href="#papers/frontier?tab=daily">📅 每日简报 · ${esc(db.day.slice(5))} · ${db.total_count} 篇${db.tier_counts.must_read ? ' · 精读必看 ' + db.tier_counts.must_read : ''} →</a>`
      : '';
    const dailyTopPicks = db ? [...db.tier_groups.must_read, ...db.tier_groups.focus].slice(0, 2) : [];
    const dailyRowHTML = dailyTopPicks.length
      ? `<div class="rf-ticker-row"><span class="rf-ticker-label rf-ticker-daily">每日简报 ${esc(db.day.slice(5))}</span><div class="rf-ticker-list">${dailyTopPicks.map(row => `<a href="${esc(toArticle(row, true))}"><span class="rf-tier-mini rf-tier-${row.reading_tier}">${row.reading_tier === 'must_read' ? '精读必看' : '重点关注'}</span><b>${esc(row.title)}</b><small>${row.score}分 ${resourceBadgesHTML(row.resource_badges, null, true)}</small></a>`).join('')}</div><a class="rf-ticker-more" href="#papers/frontier?tab=daily">完整日报 →</a></div>`
      : '';
    const tickerItems = data.news.slice(0, 4).map(row => `<a href="${esc(row.url)}" target="_blank" rel="noopener noreferrer"><b>${esc(row.title)}</b><small>${esc(row.source)} ↗</small></a>`).join('');
    const newsRowHTML = tickerItems ? `<div class="rf-ticker-row"><span class="rf-ticker-label">领域快讯</span><div class="rf-ticker-list">${tickerItems}</div></div>` : '';
    const tickerHTML = (dailyRowHTML || newsRowHTML) ? `<div class="rf-ticker" aria-label="每日简报与领域快讯">${dailyRowHTML}${newsRowHTML}</div>` : '';
    host.innerHTML = `<header class="rf-head"><div class="rf-head-title"><h2>研究前沿</h2><span class="rf-head-sub">Sonic Lab 内部专栏 · 本期聚焦 ${cols.length} 个领域${data.date ? ' · ' + esc(data.date) : ''}</span></div><div class="rf-head-actions">${dailyPill}<a href="#papers/frontier">全部专栏与文献 →</a></div></header><div class="rf-newsroom"><div class="rf-feature rf-col-stage"><div class="swiper rf-swiper" aria-label="本期领域专栏头条"><div class="swiper-wrapper">${slides}</div></div>${cols.length > 1 ? '<div class="rf-controls"><button type="button" data-rf-key="prev" aria-label="上一领域">‹</button><span class="rf-counter" aria-live="polite">1 / ' + cols.length + '</span><button type="button" data-rf-key="play" aria-label="暂停轮播">Ⅱ</button><button type="button" data-rf-key="next" aria-label="下一领域">›</button></div>' : ''}</div><aside class="rf-col-rail" aria-label="本期聚焦领域专栏"><div class="rf-rail-head"><h3>本期领域头条</h3><span>${cols.length} 篇深度总结</span></div><ul class="rf-col-list">${rail}</ul></aside></div>${tickerHTML}`;
    bindCoverFallbacks(host);

    if (cols.length > 1 && typeof Swiper === 'function') {
      const play = host.querySelector('[data-rf-key=play]');
      const counter = host.querySelector('.rf-counter');
      function controls() {
        const stopped = pauseByUser || reduced?.matches;
        if (play) {
          play.textContent = stopped ? '▷' : 'Ⅱ';
          play.setAttribute('aria-label', stopped ? '播放轮播' : '暂停轮播');
        }
        if (counter) counter.textContent = (slider.activeIndex + 1) + ' / ' + cols.length;
        for (const [i, b] of [...host.querySelectorAll('[data-slide]')].entries()) {
          const on = i === slider.activeIndex;
          b.setAttribute('aria-pressed', String(on));
          b.closest?.('li')?.classList?.toggle?.('is-active', on);
        }
        slider.slides.forEach((s, i) => s.inert = i !== slider.activeIndex);
      }
      function playback() {
        if (!slider) return;
        if (activeHome && !document.hidden && !pauseByUser && !reduced?.matches && !host.matches(':hover,:focus-within')) slider.autoplay.start();
        else slider.autoplay.stop();
        controls();
      }
      slider = new Swiper(host.querySelector('.rf-swiper'), {rewind:true, speed:reduced?.matches ? 0 : 360, autoplay:{delay:9500, disableOnInteraction:false}, a11y:{enabled:true}});
      const step = fn => { pauseByUser = true; fn(); playback(); };
      host.querySelector('[data-rf-key=prev]').onclick = () => step(() => slider.slidePrev());
      host.querySelector('[data-rf-key=next]').onclick = () => step(() => slider.slideNext());
      if (play) {
        play.onclick = () => { if (reduced?.matches) { slider.slideNext(); return; } pauseByUser = !pauseByUser; playback(); };
        if (reduced?.matches) play.hidden = true;
      }
      host.querySelectorAll('[data-slide]').forEach((b, i) => {
        b.onclick = () => step(() => slider.slideTo(i));
      });
      host.onmouseenter = host.onmouseleave = host.onfocusin = playback;
      host.onfocusout = () => queueMicrotask(playback);
      slider.on('slideChange', controls);
      slider.on('sliderFirstMove', () => { pauseByUser = true; playback(); });
      playback();
    }
  }

  function drawHomeLegacy(host, data) {
    const slides = data.features.map((row, i) => {
      const diag = isPaperFigure(row);
      return `<article class="swiper-slide rf-slide ${cover(row, i)}${diag ? ' rf-slide-diagram' : ''}">${diag ? '' : coverImg(row, i === 0)}<div class="rf-slide-copy"><small>${meta(row)}</small><h3>${esc(row.title)}</h3><p>${esc(row.note)}</p><a data-rf-key="slide-${i}" href="${esc(toArticle(row, true))}">查看前沿 →</a></div>${diag ? heroDiagramHTML(row, i === 0) : ''}</article>`;
    }).join('');
    const thumbs = data.features.map((row, i) => `<button type="button" data-rf-key="thumb-${i}" data-slide="${i}" aria-label="切换到${esc(row.short || row.title)}"><span class="rf-thumb ${cover(row, i)}${isPaperFigure(row) ? ' rf-thumb-diagram' : ''}">${coverImg(row, false)}</span><span>${esc(row.short || row.title)}</span></button>`).join('');
    const news = data.news.map(row => `<li><a href="${esc(row.url)}" target="_blank" rel="noopener noreferrer"><strong>${esc(row.title)}</strong><small>${esc(row.date)} · ${esc(row.source)}${row.content_kind_label ? ' · ' + esc(row.content_kind_label) : ''} ↗</small></a></li>`).join('');
    host.innerHTML = `<header class="rf-head"><h2>研究前沿</h2><a href="#papers/frontier">全部前沿 →</a></header><div class="rf-layout"><div class="rf-feature"><div class="swiper rf-swiper" aria-label="研究前沿推荐"><div class="swiper-wrapper">${slides}</div></div>${slides ? '' : '<p class="rf-empty">近 30 天暂无达标前沿主推，等待下一轮自动出刊。</p>'}${data.features.length > 1 ? '<div class="rf-controls"><button type="button" data-rf-key="prev" aria-label="上一条">‹</button><span class="rf-counter" aria-live="polite">1 / ' + data.features.length + '</span><button type="button" data-rf-key="play" aria-label="暂停轮播">Ⅱ</button><button type="button" data-rf-key="next" aria-label="下一条">›</button></div><div class="rf-thumbs" role="group" aria-label="切换前沿条目">' + thumbs + '</div>' : ''}</div><aside class="rf-brief"><h3>领域快讯</h3><ul>${news || '<li>近期暂无其他快讯。</li>'}</ul></aside></div>`;
    bindCoverFallbacks(host);
    if (data.features.length > 1 && typeof Swiper === 'function') {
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
          if (on) b.scrollIntoView?.({behavior: reduced?.matches ? 'instant' : 'smooth', inline: 'nearest', block: 'nearest'});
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
  }

  function drawHome(host, data) {
    const focused = host.contains(document.activeElement);
    const focusKey = focused && document.activeElement.dataset.rfKey;
    slider?.destroy?.(true, true);
    slider = null;
    if (data.columns && data.columns.length > 0) drawHomeColumns(host, data);
    else drawHomeLegacy(host, data);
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

  let pageRequest = 0, pageKey = '', activeDir = '', activeKind = '', activeRole = '', activeDailyDir = '', lastOpenedId = '';
  const pubModesHTML = (activeTab, data) => {
    const hasCols = Boolean(data.columns && data.columns.length);
    const hasDaily = Boolean(data.dailyBriefing);
    if (!hasCols && !hasDaily) return '';
    return `<div class="rf-pub-modes" role="group" aria-label="前沿视图切换">${hasCols ? `<a class="rf-mode-btn${activeTab === 'columns' ? ' is-active' : ''}" href="#frontier"${activeTab === 'columns' ? ' aria-current="page"' : ''}>内部专栏</a>` : ''}${hasDaily ? `<a class="rf-mode-btn${activeTab === 'daily' ? ' is-active' : ''}" href="#frontier?tab=daily"${activeTab === 'daily' ? ' aria-current="page"' : ''}>每日研究简报</a>` : ''}<a class="rf-mode-btn${activeTab === 'stream' ? ' is-active' : ''}" href="#frontier?tab=stream"${activeTab === 'stream' ? ' aria-current="page"' : ''}>全量文献与代表库</a></div>`;
  };
  const rssMenuHTML = data => {
    const feedBase = new URL('api/frontier/feed.xml', assets).pathname;
    const dirLinks = Object.entries(data.directions || {}).map(([k, lbl]) => `<li><a href="${esc(feedBase + '?direction=' + encodeURIComponent(k))}" target="_blank" rel="noopener">${esc(lbl)} · RSS ↗</a></li>`).join('');
    return `<details class="rf-archive-menu rf-rss-menu"><summary>RSS 订阅</summary><ul><li><a href="${esc(feedBase)}" target="_blank" rel="noopener"><b>全量前沿与每日简报</b> <small>Atom XML ↗</small></a></li><li><a href="${esc(feedBase + '?scope=columns')}" target="_blank" rel="noopener"><b>仅内部领域专栏</b> <small>深度长文 ↗</small></a></li><li><a href="${esc(feedBase + '?scope=daily')}" target="_blank" rel="noopener"><b>仅每日声学研究简报</b> <small>按日归档 ↗</small></a></li><li><a href="${esc(feedBase + '?tier=S')}" target="_blank" rel="noopener"><b>高分 S 档精读必看</b> <small>高信噪比 ↗</small></a></li>${dirLinks}</ul></details>`;
  };
  function bindOpenPaper(host, openPaper) {
    host.querySelectorAll?.('[data-rf-paper]').forEach(btn => {
      btn.onclick = () => {
        const pid = btn.dataset.rfPaper;
        if (pid && typeof openPaper === 'function') openPaper(pid);
        else if (pid && typeof window !== 'undefined' && window.location) window.location.hash = '#reader?paper=' + encodeURIComponent(pid);
      };
    });
  }
  function bindCitationJumps(host) {
    host.querySelectorAll?.('[data-rf-jump]').forEach(btn => {
      btn.onclick = () => {
        const refId = btn.dataset.rfJump;
        const target = host.querySelector?.(`[data-rf-ref="${refId}"]`);
        if (!target) return;
        target.scrollIntoView?.({behavior: reduced?.matches ? 'instant' : 'smooth', block: 'center'});
        target.classList?.add?.('is-flash');
        setTimeout(() => target.classList?.remove?.('is-flash'), 1800);
      };
    });
  }

  function renderColumnReader(host, data, issueId, openPaper) {
    const allCols = [...(data.columns || []), ...(data.archivedColumns || [])];
    const current = allCols.find(c => c.id === issueId) || data.columns[0];
    if (!current) {
      renderPageList(host, data, openPaper);
      return;
    }
    const colIdx = data.columns.findIndex(c => c.id === current.id);
    const validRefs = new Set([
      ...current.frontier_items.map(x => x.ref_id),
      ...current.representative_items.map(x => x.ref_id),
      ...current.news_items.map(x => x.ref_id),
    ].filter(Boolean));

    const issueTabs = data.columns.map(col => `<a class="rf-pub-tab${col.id === current.id ? ' is-current' : ''}" href="${esc(toIssue(col, false))}"${col.id === current.id ? ' aria-current="page"' : ''}>${esc(col.direction_name)}</a>`).join('');
    const archiveMenu = data.archivedColumns.length
      ? `<details class="rf-archive-menu"><summary>往期专栏 (${data.archivedColumns.length})</summary><ul>${data.archivedColumns.map(c => `<li><a href="${esc(toIssue(c, false))}"><b>${esc(c.direction_name)}</b> · ${esc(c.headline)} <small>${esc(c.date)}</small></a></li>`).join('')}</ul></details>`
      : '';
    const warn = data.failedSources.length ? `<p class="rf-warn" role="status">部分来源本轮超时（${esc(data.failedSources.join('、'))}），当前已保留最近成功快照。</p>` : '';

    const tldrHTML = current.tldr.length
      ? `<section class="rf-tldr" aria-label="本期30秒速览"><h3>本期 30 秒速览（TL;DR）</h3><ul>${current.tldr.map(t => `<li>${renderInlineRefs(t, validRefs)}</li>`).join('')}</ul></section>`
      : '';

    const sectionsHTML = current.sections.map((sec, idx) => `<section class="rf-art-sec"><h3><span class="rf-sec-num">0${idx + 1}</span>${esc(sec.heading)}</h3><p>${renderInlineRefs(sec.body, validRefs)}</p></section>`).join('');

    const compHTML = current.comparison_rows.length
      ? `<section class="rf-comp" aria-label="核心文献横向对照"><h3>核心文献横向对照</h3><div class="rf-comp-wrap"><table><thead><tr><th>文献</th><th>角色标注</th><th>聚焦问题</th><th>队列与数据</th><th>核心突破 / 定位</th><th>公开资源</th></tr></thead><tbody>${current.comparison_rows.map(r => {
        const badgeCls = r.literature_role === 'representative' ? 'rf-role-rep' : (r.literature_role === 'news' ? 'rf-role-news' : 'rf-role-frontier');
        return `<tr><td><button type="button" class="rf-cite-link" data-rf-jump="${esc(r.ref_id)}">${esc(r.ref_id)}</button> <span>${esc(r.title)}</span></td><td><span class="rf-role-badge ${badgeCls}">${esc(r.literature_role_label)}</span></td><td>${esc(r.focus)}</td><td>${esc(r.cohort_or_data)}</td><td>${esc(r.breakthrough)}</td><td>${esc(r.open_resource)}</td></tr>`;
      }).join('')}</tbody></table></div></section>`
      : '';

    const frontierCards = current.frontier_items.map(item => `<article class="rf-ref-card rf-card-frontier" data-rf-ref="${esc(item.ref_id)}"><div class="rf-ref-top"><span class="rf-ref-code">${esc(item.ref_id)}</span>${badgesHTML(item)}<small>${esc(item.date)} · ${esc(item.source)}</small></div><h4>${item.url ? `<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item.title)} ↗</a>` : esc(item.title)}</h4>${item.original_title && item.original_title !== item.title ? `<p class="rf-ref-orig">原标题：${esc(item.original_title)}</p>` : ''}<dl class="rf-ref-grid"><div><dt>核心结论</dt><dd>${esc(item.takeaway || item.note)}</dd></div>${item.team_usage ? `<div><dt>团队用法</dt><dd>${esc(item.team_usage)}</dd></div>` : ''}${item.caveat ? `<div><dt>边界局限</dt><dd>${esc(item.caveat)}</dd></div>` : ''}</dl><div class="rf-ref-foot"><a href="${esc(toArticle(item, false))}">精读与详情 →</a>${item.url ? `<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">打开原文 ↗</a>` : ''}</div></article>`).join('');

    const repCards = current.representative_items.map(rep => `<article class="rf-ref-card rf-card-rep" data-rf-ref="${esc(rep.ref_id)}"><div class="rf-ref-top"><span class="rf-ref-code rf-ref-code-rep">${esc(rep.ref_id)}</span>${badgesHTML(rep)}<small>${esc(rep.year || rep.date)} · ${esc(rep.source)}</small></div><h4>${esc(rep.title)}</h4>${rep.original_title && rep.original_title !== rep.title ? `<p class="rf-ref-orig">原标题：${esc(rep.original_title)}</p>` : ''}<dl class="rf-ref-grid"><div><dt>代表性定位</dt><dd>${renderInlineRefs(rep.role_statement || rep.note, validRefs)}</dd></div>${rep.contrast_with_frontier ? `<div><dt>前沿对照</dt><dd>${renderInlineRefs(rep.contrast_with_frontier, validRefs)}</dd></div>` : ''}</dl><div class="rf-ref-foot">${rep.in_library && rep.paper_id ? `<button type="button" class="rf-open-lib" data-rf-paper="${esc(rep.paper_id)}">打开站内 DeepSeek 全文精读 →</button>` : ''}${rep.url ? `<a href="${esc(rep.url)}" target="_blank" rel="noopener noreferrer">打开原文 ↗</a>` : ''}</div></article>`).join('');

    const newsRows = current.news_items.map(item => `<li data-rf-ref="${esc(item.ref_id)}"><div><span class="rf-ref-code rf-ref-code-news">${esc(item.ref_id)}</span>${badgesHTML(item)}<small>${esc(item.date)} · ${esc(item.source)}</small><h4>${esc(item.title)}</h4><p>${esc(item.note)}</p></div>${item.url ? `<a class="rf-out" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">来源 ↗</a>` : ''}</li>`).join('');

    const takeawaysHTML = current.team_takeaways.length
      ? `<section class="rf-takeaways" aria-label="给 Sonic Lab 的实操启发"><h3>给 Sonic Lab 的实操启发</h3><ol>${current.team_takeaways.map(t => `<li>${renderInlineRefs(t, validRefs)}</li>`).join('')}</ol></section>`
      : '';

    const prevCol = colIdx > 0 ? data.columns[colIdx - 1] : null;
    const nextCol = colIdx >= 0 && colIdx < data.columns.length - 1 ? data.columns[colIdx + 1] : null;
    const pagerHTML = (prevCol || nextCol)
      ? `<nav class="rf-col-pager" aria-label="切换其他领域专栏">${prevCol ? `<a href="${esc(toIssue(prevCol, false))}">← 上一篇：${esc(prevCol.direction_name)}</a>` : '<span></span>'}${nextCol ? `<a href="${esc(toIssue(nextCol, false))}">下一篇：${esc(nextCol.direction_name)} →</a>` : ''}</nav>`
      : '';

    const colDiag = isPaperFigure(current);
    host.innerHTML = `<div class="rf-pub-bar">${pubModesHTML('columns', data)}<nav class="rf-pub-tabs" aria-label="本期聚焦领域">${issueTabs}</nav>${archiveMenu}${rssMenuHTML(data)}</div>${warn}<article class="rf-article"><div class="rf-art-hero ${cover(current, Math.max(0, colIdx))}${colDiag ? ' rf-art-hero-diagram' : ''}">${colDiag ? '' : coverImg(current, true)}<div class="rf-art-hero-cap"><span class="rf-masthead">Sonic Lab 前沿内参 · ${esc(current.direction_name)} · ${esc(current.issue_label)}</span>${colDiag ? '<span class="rf-vis-tag rf-vis-fig">原论文主图</span>' : (current.cover_credit ? `<small class="rf-credit">${esc(current.cover_credit)}</small>` : '')}</div>${colDiag ? heroDiagramHTML(current, true) : ''}</div><header class="rf-art-head"><h1>${esc(current.headline)}</h1>${current.subheadline ? `<p class="rf-art-sub">${esc(current.subheadline)}</p>` : ''}<div class="rf-art-byline"><span>${esc(current.date || data.date || '')}</span><span>预计阅读 ${current.reading_minutes} 分钟</span><span class="rf-stat-pill rf-stat-frontier">领域前沿 ${current.counts.frontier} 篇</span>${current.counts.representative ? `<span class="rf-stat-pill rf-stat-rep">代表性文献 ${current.counts.representative} 篇</span>` : ''}${current.counts.news ? `<span class="rf-stat-pill rf-stat-news">领域资讯 ${current.counts.news} 条</span>` : ''}</div></header>${tldrHTML}<div class="rf-art-body">${sectionsHTML}</div>${compHTML}<section class="rf-ref-section" aria-label="本期领域前沿文献"><h3 class="rf-ref-heading"><span class="rf-role-badge rf-role-frontier">领域前沿</span> 本期领域前沿文献（${current.frontier_items.length}）</h3><div class="rf-ref-list">${frontierCards || '<p class="rf-empty">本期本方向暂无达标前沿论文。</p>'}</div></section>${current.representative_items.length ? `<section class="rf-ref-section" aria-label="方向代表性文献"><h3 class="rf-ref-heading"><span class="rf-role-badge rf-role-rep">代表性文献</span> 方向代表性文献 · 基线对照（${current.representative_items.length}）</h3><div class="rf-ref-list">${repCards}</div></section>` : ''}${newsRows ? `<section class="rf-ref-section" aria-label="本领域关联资讯"><h3 class="rf-ref-heading"><span class="rf-role-badge rf-role-news">领域资讯</span> 关联开源与行业动态（${current.news_items.length}）</h3><ul class="rf-list rf-news-sublist">${newsRows}</ul></section>` : ''}${takeawaysHTML}${pagerHTML}</article>`;
    bindCoverFallbacks(host);
    bindOpenPaper(host, openPaper);
    bindCitationJumps(host);
  }

  function renderDailyBriefing(host, data, openPaper) {
    const db = data.dailyBriefing;
    if (!db) {
      renderPageList(host, data, openPaper);
      return;
    }
    const archiveMenu = data.dailyArchive.length > 1
      ? `<details class="rf-archive-menu"><summary>往期简报 (${data.dailyArchive.length})</summary><ul>${data.dailyArchive.map(a => `<li><a href="#frontier?tab=daily&day=${encodeURIComponent(a.day)}"><b>第 ${a.issue_no} 期 · ${esc(a.day)}</b> <small>${a.total_count} 篇 · 精读必看 ${a.must_read_count}</small></a></li>`).join('')}</ul></details>`
      : '';
    const warn = data.failedSources.length ? `<p class="rf-warn" role="status">部分来源本轮超时（${esc(data.failedSources.join('、'))}），当前已保留最近成功快照。</p>` : '';

    const filteredEntries = activeDailyDir ? db.entries.filter(e => e.direction_id === activeDailyDir) : db.entries;
    const filteredBoard = activeDailyDir ? db.leaderboard.filter(e => e.direction_id === activeDailyDir) : db.leaderboard;
    const maxDirCount = Math.max(1, ...db.direction_stats.map(d => d.count));

    const sp = db.spotlight;
    const spDiag = isPaperFigure(sp);
    const spotlightHTML = sp ? `<section class="rf-spotlight" aria-label="本期选读"><div class="rf-spot-head"><span>🌟 本期选读 · PAPER SPOTLIGHT</span><span class="rf-score-pill">${sp.score} 分 · ${esc(sp.tier)} 档</span></div><div class="rf-spot-body"><div class="rf-spot-media ${cover(sp, 0)}">${coverImg(sp, true)}${sp.cover_url ? `<button type="button" class="rf-fig-zoom-btn" data-rf-zoom="1">${spDiag ? '放大原论文主图 ⤢' : '查看大图 ⤢'}</button>` : `<span class="rf-spot-iconic-tag">${esc(sp.direction_name || '领域标志图')}</span>`}</div><div class="rf-spot-copy"><div class="rf-ref-top">${badgesHTML(sp)}<small>${esc(sp.date)} · ${esc(sp.source)}</small>${resourceBadgesHTML(sp.resource_badges, sp.verified_resources)}</div><h3><a href="${esc(toArticle(sp, false))}">${esc(sp.title)}</a></h3>${sp.cover_credit ? `<p class="rf-spot-credit">${esc(sp.cover_credit)}${sp.cover_caption ? ' — ' + esc(sp.cover_caption) : ''}</p>` : ''}<dl class="rf-sharp-grid"><div><dt class="rf-dt-hi">亮点</dt><dd>${esc(sp.highlight)}</dd></div><div><dt class="rf-dt-dr">短板</dt><dd>${esc(sp.drawback)}</dd></div></dl><div class="rf-ref-foot"><a href="${esc(toArticle(sp, false))}">阅读单篇精读 →</a>${sp.url ? `<a href="${esc(sp.url)}" target="_blank" rel="noopener noreferrer">打开原文 ↗</a>` : ''}${sp.column_id ? `<a href="#frontier?issue=${encodeURIComponent(sp.column_id)}">查看所属领域专栏 →</a>` : ''}</div></div></div></section>` : '';

    const dirDistHTML = `<aside class="rf-dir-dist" aria-label="今日六方向分布"><div class="rf-dist-head"><h3>🏷️ 今日方向分布</h3>${activeDailyDir ? '<button type="button" class="rf-clear-dir" data-rf-daily-dir="">显示全部</button>' : '<span>点击筛选</span>'}</div><ul class="rf-dist-list">${db.direction_stats.map(d => `<li><button type="button" class="rf-dist-btn${activeDailyDir === d.id ? ' is-selected' : ''}${d.count === 0 ? ' is-zero' : ''}" data-rf-daily-dir="${esc(d.id)}" aria-pressed="${activeDailyDir === d.id}"><span class="rf-dist-name">${esc(d.name)}</span><progress class="rf-dir-bar" value="${d.count}" max="${maxDirCount}"></progress><span class="rf-dist-num">${d.count ? d.count + ' 篇 · 最高' + d.max_score : '空缺'}</span></button></li>`).join('')}</ul></aside>`;

    const tierListHTML = (items, cls) => items.length
      ? items.map(r => `<button type="button" class="rf-tier-chip ${cls}" data-rf-jump-daily="${esc(r.id)}">${rankBadge(r.rank)} ${esc(r.title)} <small>${r.score}分</small></button>`).join('')
      : '<span class="rf-tier-empty">本期无该档条目</span>';
    const tiersHTML = `<section class="rf-tiers" aria-label="三档阅读分级"><h3>🎯 三档阅读分级</h3><div class="rf-tier-rows"><div class="rf-tier-row"><span class="rf-tier-tag rf-tier-must_read">🔥 精读必看 ≥84分 (${db.tier_counts.must_read})</span><div class="rf-tier-chips">${tierListHTML(db.tier_groups.must_read, 'rf-chip-s')}</div></div><div class="rf-tier-row"><span class="rf-tier-tag rf-tier-focus">📌 重点关注 76–83分 (${db.tier_counts.focus})</span><div class="rf-tier-chips">${tierListHTML(db.tier_groups.focus, 'rf-chip-a')}</div></div><div class="rf-tier-row"><span class="rf-tier-tag rf-tier-skim">⚡ 速览参考 68–75分 (${db.tier_counts.skim})</span><div class="rf-tier-chips">${tierListHTML(db.tier_groups.skim, 'rf-chip-b')}</div></div></div></section>`;

    const boardHTML = filteredBoard.length
      ? `<section class="rf-comp rf-daily-board" aria-label="今日评分排行榜"><h3>📊 今日论文与动态评分排行榜（${filteredBoard.length} 条，按综合分降序）</h3><div class="rf-comp-wrap"><table><thead><tr><th>排名</th><th>标题与中文导览</th><th>角色</th><th>总分 / 档</th><th>研究方向</th><th>实测资源</th></tr></thead><tbody>${filteredBoard.map(r => {
        const roleCls = r.literature_role === 'news' ? 'rf-role-news' : 'rf-role-frontier';
        return `<tr><td><button type="button" class="rf-cite-link" data-rf-jump-daily="${esc(r.id)}">${rankBadge(r.rank)}</button></td><td><a class="rf-board-link" href="${esc(toArticle(r, false))}">${esc(r.title)}</a></td><td><span class="rf-role-badge ${roleCls}">${esc(r.literature_role_label)}</span></td><td class="rf-score-cell"><b>${r.score}</b> · ${esc(r.tier)}</td><td>${esc(r.direction_name)}</td><td>${resourceBadgesHTML(r.resource_badges, r.verified_resources, true)}</td></tr>`;
      }).join('')}</tbody></table></div></section>`
      : '';

    const renderDailyCard = e => {
      const repBar = e.related_rep
        ? `<div class="rf-daily-rep"><span class="rf-role-badge rf-role-rep">对照代表作</span><span class="rf-basis-badge">${esc(e.related_rep.rep_basis)}</span><strong>${esc(e.related_rep.title)}</strong>${e.related_rep.in_library && e.related_rep.paper_id ? `<button type="button" class="rf-open-lib" data-rf-paper="${esc(e.related_rep.paper_id)}">站内全文精读 →</button>` : (e.related_rep.url ? `<a href="${esc(e.related_rep.url)}" target="_blank" rel="noopener noreferrer">原址 ↗</a>` : '')}</div>`
        : '';
      return `<article class="rf-ref-card ${e.reading_tier === 'must_read' ? 'rf-card-must' : 'rf-card-frontier'}" data-rf-daily-card="${esc(e.id)}"><div class="rf-ref-top"><span class="rf-ref-code">${rankBadge(e.rank)} · ${e.score}分</span>${badgesHTML(e)}<small>${esc(e.date)} · ${esc(e.source)} · ${esc(e.direction_name)}</small>${resourceBadgesHTML(e.resource_badges, e.verified_resources)}</div><h4>${e.url ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title)} ↗</a>` : esc(e.title)}</h4>${e.original_title && e.original_title !== e.title ? `<p class="rf-ref-orig">原标题：${esc(e.original_title)}</p>` : ''}<dl class="rf-sharp-grid"><div><dt class="rf-dt-hi">亮点</dt><dd>${esc(e.highlight)}</dd></div><div><dt class="rf-dt-dr">短板</dt><dd>${esc(e.drawback)}</dd></div>${e.team_usage ? `<div><dt>团队用法</dt><dd>${esc(e.team_usage)}</dd></div>` : ''}</dl>${repBar}<div class="rf-ref-foot"><a href="${esc(toArticle(e, false))}">AI 全文精读 →</a>${e.column_id ? `<a href="#frontier?issue=${encodeURIComponent(e.column_id)}">所属领域专栏 →</a>` : ''}${e.url ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">打开原文 ↗</a>` : ''}</div></article>`;
    };

    const priorityEntries = filteredEntries.filter(e => e.reading_tier !== 'skim');
    const skimEntries = filteredEntries.filter(e => e.reading_tier === 'skim');
    const entriesHTML = `<section class="rf-daily-entries" aria-label="逐篇硬核速读"><h3>📋 逐篇硬核速读（亮点 / 短板与基线对照）</h3><div class="rf-ref-list">${priorityEntries.map(renderDailyCard).join('') || '<p class="rf-empty">该筛选下暂无 S/A 档精读条目。</p>'}</div>${skimEntries.length ? `<details class="rf-skim-fold"><summary>展开其余 ${skimEntries.length} 篇速览参考（B 档 68–75 分）</summary><div class="rf-ref-list">${skimEntries.map(renderDailyCard).join('')}</div></details>` : ''}</section>`;

    const figDialogHTML = sp && sp.cover_url
      ? `<dialog class="rf-fig-dialog" aria-label="原图查看器"><div class="rf-fig-head"><strong>${esc(sp.cover_credit || sp.title)}</strong><button type="button" class="rf-fig-close" aria-label="关闭原图">×</button></div><img src="${esc(sp.cover_url)}" alt="${esc(sp.cover_caption || sp.title)}">${sp.cover_caption ? `<p class="rf-fig-cap">${esc(sp.cover_caption)}</p>` : ''}</dialog>`
      : '';

    host.innerHTML = `<div class="rf-pub-bar">${pubModesHTML('daily', data)}${archiveMenu}${rssMenuHTML(data)}</div>${warn}<div class="rf-daily-shell"><header class="rf-daily-hero"><div class="rf-daily-meta"><span class="rf-masthead">Sonic Lab 每日声学研究简报 · 第 ${db.issue_no} 期</span><time>${esc(db.day)}</time></div><h2>${esc(db.day)} 音频与临床语音研究简报（共 ${db.total_count} 篇）</h2><p class="rf-daily-pulse">${esc(db.pulse_summary)}</p><div class="rf-daily-kpis"><span class="rf-tier-tag rf-tier-must_read">🔥 精读必看 ${db.tier_counts.must_read}</span><span class="rf-tier-tag rf-tier-focus">📌 重点关注 ${db.tier_counts.focus}</span><span class="rf-tier-tag rf-tier-skim">⚡ 速览参考 ${db.tier_counts.skim}</span><span class="rf-res-summary">实测资源：💻 代码 ${db.resource_counts.code} · 🤗 权重 ${db.resource_counts.weights} · 🔊 试听 ${db.resource_counts.demo} · 🏥 临床 ${db.resource_counts.trial}</span></div></header><div class="rf-daily-cockpit">${spotlightHTML}${dirDistHTML}</div>${tiersHTML}${boardHTML}${entriesHTML}</div>${figDialogHTML}`;
    bindCoverFallbacks(host);
    bindOpenPaper(host, openPaper);
    host.querySelectorAll('[data-rf-daily-dir]').forEach(btn => {
      btn.onclick = () => {
        const next = btn.dataset.rfDailyDir;
        activeDailyDir = activeDailyDir === next ? '' : next;
        renderDailyBriefing(host, data, openPaper);
      };
    });
    host.querySelectorAll('[data-rf-jump-daily]').forEach(btn => {
      btn.onclick = () => {
        const id = btn.dataset.rfJumpDaily;
        const target = host.querySelector(`[data-rf-daily-card="${id}"]`);
        if (!target) return;
        const fold = target.closest?.('details');
        if (fold) fold.open = true;
        target.scrollIntoView?.({behavior: reduced?.matches ? 'instant' : 'smooth', block: 'center'});
        target.classList?.add?.('is-flash');
        setTimeout(() => target.classList?.remove?.('is-flash'), 1800);
      };
    });
    const zoomBtn = host.querySelector('[data-rf-zoom]');
    const dlg = host.querySelector('.rf-fig-dialog');
    if (zoomBtn && dlg) {
      zoomBtn.onclick = () => dlg.showModal?.();
      dlg.querySelector('.rf-fig-close').onclick = () => dlg.close?.();
    }
  }

  function renderPageList(host, data, openPaper) {
    const dirEntries = Object.entries(data.directions || {});
    const showRepsOnly = activeRole === 'representative';
    const filtered = showRepsOnly ? [] : data.all.filter(row => {
      if (activeDir && row.direction_id !== activeDir) return false;
      if (activeKind && kindGroup(row.content_kind) !== activeKind) return false;
      if (activeRole === 'frontier' && row.brief) return false;
      if (activeRole === 'news' && !row.brief) return false;
      return true;
    });
    const modeBar = (data.columns.length || data.dailyBriefing)
      ? `<div class="rf-pub-bar">${pubModesHTML('stream', data)}${rssMenuHTML(data)}</div>`
      : '';
    const dirPills = dirEntries.length ? `<div class="rf-pills" role="group" aria-label="按研究方向筛选"><button type="button" class="rf-pill" data-rf-dir="" aria-pressed="${!activeDir}">全部方向 <span>${data.all.length}</span></button>${dirEntries.map(([k, label]) => {
      const cnt = data.directionCounts[k] || 0;
      return `<button type="button" class="rf-pill${cnt === 0 ? ' is-empty' : ''}" data-rf-dir="${esc(k)}" aria-pressed="${activeDir === k}">${esc(label)} <span>${cnt || '空缺'}</span></button>`;
    }).join('')}</div>` : '';
    const rolePills = `<div class="rf-pills rf-role-pills" role="group" aria-label="按文献角色筛选">${[
      ['', '全部角色'], ['frontier', '领域前沿文献'], ['representative', '代表性文献'], ['news', '领域资讯'],
    ].map(([k, lbl]) => `<button type="button" class="rf-pill" data-rf-role="${k}" aria-pressed="${activeRole === k}">${lbl}</button>`).join('')}</div>`;
    const kindPills = showRepsOnly ? '' : `<div class="rf-pills rf-kind-pills" role="group" aria-label="按内容类型筛选">${[
      ['', '全部类型'], ['paper', '研究论文'], ['artifact', '模型与评测'], ['translation', '临床与转化'],
    ].map(([k, lbl]) => `<button type="button" class="rf-pill" data-rf-kind="${k}" aria-pressed="${activeKind === k}">${lbl}</button>`).join('')}</div>`;
    const warn = data.failedSources.length ? `<p class="rf-warn" role="status">部分来源本轮超时（${esc(data.failedSources.join('、'))}），当前已保留最近成功快照。</p>` : '';
    const lead = (!activeDir && !activeKind && !activeRole) ? data.features[0] : null;
    const leadHTML = lead ? `<article class="rf-lead"><div class="rf-jacket ${cover(lead, 0)}" aria-hidden="true">${coverImg(lead, true)}</div><div class="rf-lead-copy"><small>本期主推 · ${meta(lead)}</small>${badgesHTML(lead)}<h3><a href="${esc(toArticle(lead, false))}">${esc(lead.title)}</a></h3><p>${esc(lead.note)}</p><a class="rf-source" href="${esc(toArticle(lead, false))}">查看前沿 →</a></div></article>` : '';
    const remaining = filtered.filter(row => row !== lead).sort((a, b) => b.date.localeCompare(a.date) || (b.score || 0) - (a.score || 0));
    const list = remaining.map(row => `<li class="${lastOpenedId === row.id ? 'rf-reading' : ''}" data-rf-row="${esc(row.id)}"><div><small>${meta(row)}${lastOpenedId === row.id ? ' · <b>刚打开原文核实</b>' : ''}</small>${badgesHTML(row)}<h3><a href="${esc(toArticle(row, false))}">${esc(row.title)}</a></h3><p>${esc(row.note)}</p></div>${row.url ? `<a class="rf-out" data-rf-ext="${esc(row.id)}" aria-label="打开来源：${esc(row.title)}" href="${esc(row.url)}" target="_blank" rel="noopener noreferrer">原文 ↗</a>` : ''}</li>`).join('');

    const repPool = (data.representatives && data.representatives.length ? data.representatives : data.picks)
      .filter(row => !activeDir || row.direction_id === activeDir);
    const showRepsSection = activeRole === '' || activeRole === 'representative';
    const picksHTML = (showRepsSection && repPool.length) ? `<section class="rf-picks"><h3 class="rf-more">代表性文献 · 方向基线与全员精选</h3><ul class="rf-list">${repPool.map(row => `<li><div><small>${esc(row.year || row.date)} · ${esc(row.source)}${row.direction ? ' · ' + esc(row.direction) : ''}</small>${badgesHTML({...row, literature_role: 'representative'})}<h3>${row.in_library && row.paper_id ? `<button type="button" class="rf-lib-title" data-rf-paper="${esc(row.paper_id)}">${esc(row.title)}</button>` : `<a href="${esc(toArticle(row, false))}">${esc(row.title)}</a>`}</h3><p>${esc(row.role_statement || row.note)}</p></div><div class="rf-row-actions">${row.in_library && row.paper_id ? `<button type="button" class="rf-open-lib" data-rf-paper="${esc(row.paper_id)}">站内精读 →</button>` : ''}${row.url ? `<a class="rf-out" data-rf-ext="${esc(row.id)}" href="${esc(row.url)}" target="_blank" rel="noopener noreferrer">原文 ↗</a>` : ''}</div></li>`).join('')}</ul></section>` : '';

    host.innerHTML = `${modeBar}<header class="rf-head"><h2>研究前沿</h2><small>近 30 天${data.date ? ' · 简报 ' + esc(data.date) : ''}${data.stale && data.date ? ' · 最近一期' : ''}</small></header>${warn}<div class="rf-toolbar">${dirPills}${rolePills}${kindPills}</div>${leadHTML}${!showRepsOnly ? (list ? '<h3 class="rf-more">' + (activeDir ? esc(data.directions[activeDir] || '本方向') + ' · 近 30 天' : '更多近期前沿') + '</h3><ul class="rf-list">' + list + '</ul>' : (lead ? '' : '<p class="rf-empty">该筛选条件下近 30 天暂无达标进展（空缺不强塞低质条目）。</p>')) : ''}${picksHTML}`;
    bindCoverFallbacks(host);
    bindOpenPaper(host, openPaper);
    host.querySelectorAll('[data-rf-dir]').forEach(btn => {
      btn.onclick = () => { activeDir = btn.dataset.rfDir; renderPageList(host, data, openPaper); };
    });
    host.querySelectorAll('[data-rf-role]').forEach(btn => {
      btn.onclick = () => { activeRole = btn.dataset.rfRole; renderPageList(host, data, openPaper); };
    });
    host.querySelectorAll('[data-rf-kind]').forEach(btn => {
      btn.onclick = () => { activeKind = btn.dataset.rfKind; renderPageList(host, data, openPaper); };
    });
    host.querySelectorAll('[data-rf-ext]').forEach(link => {
      link.addEventListener('click', () => {
        lastOpenedId = link.dataset.rfExt;
        host.querySelectorAll('[data-rf-row]').forEach(li => li.classList.toggle('rf-reading', li.dataset.rfRow === lastOpenedId));
      });
    });
  }

  function mergeDetailEntry(data, id) {
    const pools = [
      ...(data.all || []),
      ...(data.dailyBriefing?.spotlight ? [data.dailyBriefing.spotlight] : []),
      ...(data.dailyBriefing?.entries || []),
      ...(data.columns || []).flatMap(c => [...(c.frontier_items || []), ...(c.representative_items || []), ...(c.news_items || [])]),
      ...(data.representatives || []),
      ...(data.picks || []),
    ];
    const matches = pools.filter(row => row && row.id === id);
    if (!matches.length) return null;
    const merged = { ...matches[0] };
    for (const extra of matches.slice(1)) {
      for (const key of [
        'url', 'oa_pdf_url', 'doi', 'original_title', 'direction', 'direction_id',
        'reason', 'note', 'highlight', 'drawback', 'focus_points', 'team_usage', 'caveat',
        'cover_url', 'cover_caption', 'cover_credit', 'paper_id', 'tier',
      ]) {
        if (!merged[key] && extra[key]) merged[key] = extra[key];
      }
      if ((!merged.cover_kind || merged.cover_kind === 'theme') && extra.cover_url) {
        merged.cover_url = extra.cover_url;
        merged.cover_kind = extra.cover_kind || 'source';
      }
      if (!merged.authors?.length && extra.authors?.length) merged.authors = extra.authors;
      if (!merged.corroborated_by?.length && extra.corroborated_by?.length) merged.corroborated_by = extra.corroborated_by;
      if (!merged.resource_badges?.length && extra.resource_badges?.length) merged.resource_badges = extra.resource_badges;
      if (!Object.keys(merged.verified_resources || {}).length && Object.keys(extra.verified_resources || {}).length) {
        merged.verified_resources = extra.verified_resources;
      }
      if (!merged.score && extra.score) merged.score = extra.score;
      if (!merged.in_library && extra.in_library && extra.paper_id) {
        merged.in_library = true;
        merged.paper_id = extra.paper_id;
      }
    }
    return merged;
  }

  function renderItemDetail(host, data, id, openPaper) {
    const selected = mergeDetailEntry(data, id);
    if (!selected) {
      window.PaperLens?.stop?.();
      host.innerHTML = '<a href="#frontier">← 全部研究前沿</a><p class="rf-empty">这条内容已移出近期简报。</p>';
      return;
    }
    const parentCol = (data.columns || []).find(c =>
      c.frontier_items.some(x => x.id === selected.id) || c.representative_items.some(x => x.id === selected.id)
    );
    const orig = selected.original_title && selected.original_title !== selected.title
      ? `<p class="rf-orig">原标题：${esc(selected.original_title)}</p>` : '';
    const authorsLine = selected.authors?.length
      ? `<p class="rf-story-authors">${esc(selected.authors.join(' · '))}</p>` : '';
    const scorePill = selected.score
      ? `<span class="rf-story-score">${selected.score} 分${selected.tier ? ' · ' + esc(selected.tier) + ' 档' : ''}</span>` : '';
    const resPills = resourceBadgesHTML(selected.resource_badges, selected.verified_resources);
    const figureHTML = selected.cover_url
      ? `<figure class="rf-story-fig"><img class="rf-story-fig-img" src="${esc(selected.cover_url)}" alt="${esc(selected.cover_caption || selected.title)}" loading="eager" decoding="sync"><figcaption><span><b class="rf-fig-kind-pill">${isPaperFigure(selected) ? '原论文主图' : '来源配图'}</b> ${esc(selected.cover_credit || '')}${selected.cover_caption ? ' — ' + esc(selected.cover_caption) : ''}</span><button type="button" class="rf-fig-zoom-inline" data-rf-zoom="1">放大查看 ⤢</button></figcaption></figure>`
      : '';
    const iconicHeaderHTML = !selected.cover_url
      ? `<div class="rf-story-iconic ${cover(selected, 0)}" aria-hidden="true"><span class="rf-story-iconic-pill">${esc(selected.direction || selected.content_kind_label || '研究前沿')} · 标志性主题视觉</span></div>`
      : '';
    const figDialogHTML = selected.cover_url
      ? `<dialog class="rf-fig-dialog" aria-label="原图查看器"><div class="rf-fig-head"><strong>${esc(selected.cover_credit || selected.title)}</strong><button type="button" class="rf-fig-close" aria-label="关闭原图">×</button></div><img src="${esc(selected.cover_url)}" alt="${esc(selected.cover_caption || selected.title)}">${selected.cover_caption ? `<p class="rf-fig-cap">${esc(selected.cover_caption)}</p>` : ''}</dialog>`
      : '';
    const focusText = selected.focus_points || selected.highlight || '';
    const caveatText = selected.caveat || selected.drawback || '';
    const summaryBlocks = (focusText || caveatText)
      ? `<div class="rf-story-grid">${focusText ? `<div class="rf-story-block"><h4>阅读重点</h4><p>${esc(focusText)}</p></div>` : ''}${caveatText ? `<div class="rf-story-block"><h4>边界与局限</h4><p>${esc(caveatText)}</p></div>` : ''}</div>`
      : '';
    const corrob = (selected.corroborated_by || []).length > 1
      ? `<small class="rf-corrob">已合并 ${selected.corroborated_by.length} 处同源记录（${esc(selected.corroborated_by.join(' / '))}）</small>` : '';
    const backCol = parentCol ? `<a class="rf-back-col" href="${esc(toIssue(parentCol, false))}">返回所属专栏：${esc(parentCol.direction_name)} →</a>` : '';
    const pdfBtn = selected.oa_pdf_url && selected.oa_pdf_url !== selected.url
      ? `<a class="rf-source-sec" href="${esc(selected.oa_pdf_url)}" target="_blank" rel="noopener noreferrer">查看 PDF ↗</a>` : '';
    const libAction = selected.in_library && selected.paper_id
      ? `<button type="button" class="rf-open-lib" data-rf-paper="${esc(selected.paper_id)}">在文献库打开 →</button>`
      : `<button type="button" class="rf-import-btn" data-rf-import="${esc(selected.id)}">收录到团队文献库</button><span class="rf-import-status" role="status"></span>`;

    host.innerHTML = `<div class="rf-story-nav"><a href="#frontier">← 全部研究前沿</a>${backCol}</div><article class="rf-story${selected.cover_url ? '' : ' rf-story-has-iconic'}">${iconicHeaderHTML}<div class="rf-story-inner"><div class="rf-story-meta"><small>${meta(selected)}</small>${scorePill}${badgesHTML(selected)}${resPills}</div><h2>${esc(selected.title)}</h2>${orig}${authorsLine}<p class="rf-story-lead">${esc(selected.reason || selected.note)}</p>${figureHTML}${summaryBlocks}${corrob}<div class="rf-story-foot">${external(selected, '打开原文 ↗')}${pdfBtn}${libAction}</div></div></article><section id="frontier-paper-lens" class="rf-lens-card" aria-label="AI 精读分析"></section>${figDialogHTML}`;

    bindOpenPaper(host, openPaper);
    const figImg = host.querySelector('.rf-story-fig-img');
    if (figImg) {
      figImg.addEventListener?.('error', () => figImg.closest?.('figure')?.remove?.());
    }
    const zoomBtn = host.querySelector('[data-rf-zoom]');
    const dlg = host.querySelector('.rf-fig-dialog');
    if (zoomBtn && dlg) {
      zoomBtn.onclick = () => dlg.showModal?.();
      dlg.querySelector('.rf-fig-close').onclick = () => dlg.close?.();
    }
    const importBtn = host.querySelector('[data-rf-import]');
    const importStatus = host.querySelector('.rf-import-status');
    if (importBtn) {
      importBtn.onclick = async () => {
        if (importBtn.disabled) return;
        importBtn.disabled = true;
        importBtn.textContent = '正在收录…';
        if (importStatus) importStatus.textContent = '';
        try {
          const res = await fetch(new URL('api/community/frontier-import', assets), {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Paper-Library': '1' },
            body: JSON.stringify({ item_id: selected.id }),
          });
          const payload = await res.json().catch(() => null);
          if (!res.ok || !payload?.paper_id) {
            throw new Error(payload?.error || payload?.message || `收录失败（HTTP ${res.status}）`);
          }
          selected.in_library = true;
          selected.paper_id = payload.paper_id;
          importBtn.disabled = false;
          importBtn.className = 'rf-open-lib';
          importBtn.textContent = payload.added ? '已收录 · 在文献库打开 →' : '已在馆内 · 打开 →';
          importBtn.onclick = () => {
            if (typeof openPaper === 'function') openPaper(payload.paper_id);
            else if (window.location) window.location.hash = '#reader?paper=' + encodeURIComponent(payload.paper_id);
          };
          if (importStatus && payload.warning) importStatus.textContent = payload.warning;
        } catch (err) {
          importBtn.disabled = false;
          importBtn.textContent = '重试收录';
          if (importStatus) importStatus.textContent = err?.message || '暂时无法收录，请稍后再试';
        }
      };
    }

    const lensHost = host.querySelector('#frontier-paper-lens');
    if (lensHost && window.PaperLens?.openFrontier) {
      window.PaperLens.openFrontier(selected, lensHost);
    } else if (lensHost) {
      lensHost.hidden = true;
    }
  }

  async function page(host, id = '', force = false, opts = {}) {
    const seq = ++pageRequest;
    const issueId = String(opts?.issue || '').trim();
    const tab = String(opts?.tab || '').trim();
    const day = String(opts?.day || '').trim();
    const openPaper = typeof opts?.openPaper === 'function' ? opts.openPaper : null;
    try {
      const data = await read(force, tab === 'daily' ? day : '');
      if (seq !== pageRequest || host.hidden) return;
      const key = [data.expires, id, issueId, tab, day].join(':');
      if (key === pageKey) return;
      pageKey = key;
      if (id) {
        renderItemDetail(host, data, id, openPaper);
        return;
      }
      window.PaperLens?.stop?.();
      if (tab === 'daily' && data.dailyBriefing) {
        activeDailyDir = '';
        renderDailyBriefing(host, data, openPaper);
        return;
      }
      if (tab !== 'stream' && data.columns && data.columns.length > 0) {
        renderColumnReader(host, data, issueId, openPaper);
        return;
      }
      renderPageList(host, data, openPaper);
    } catch { if (seq === pageRequest && !host.hidden) { pageKey = ''; failure(host, () => page(host, id, true, opts)); } }
  }
  document.addEventListener('visibilitychange', () => activeHome?.onmouseleave?.());
  reduced?.addEventListener('change', () => { mountedHome = null; if (activeHome) home(activeHome); });
  window.ResearchFrontier = {
    home,
    stopHome,
    page,
    clear() {
      reading?.abort(); reading = null; pending = null; cache = null; dayCache.clear(); mountedHome = null;
      pageRequest++; pageKey = ''; activeDir = ''; activeKind = ''; activeRole = ''; activeDailyDir = ''; lastOpenedId = '';
      stopHome(); window.PaperLens?.stop?.(); slider?.destroy?.(true, true); slider = null;
    },
  };
})();
