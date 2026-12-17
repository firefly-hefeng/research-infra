"use strict";

window.createResearchWorkspace = function ({ api, openAsset }) {
  const $ = (id) => document.getElementById(id);
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
  const normalize = (value) => String(value ?? "").normalize("NFKC").toLocaleLowerCase("zh-CN");
  const number = (value) => value.toLocaleString("zh-CN");
  const list = (value) => Array.isArray(value) ? value : [];
  const pageSize = 12;
  const tabLabels = { dataset: "全部数据资料", model: "全部模型", bench: "全部评测基准", feishu: "全部台账记录" };
  const resourcePriority = new Map([
    ["数据资料", 0], ["语料入口", 0], ["派生录音", 0], ["模型权重", 0], ["派生特征", 1],
    ["特征表", 1], ["子库目录", 2], ["模型目录", 2], ["获取线索", 4],
  ]);
  const library = { data: null, request: null, tab: "dataset", modality: "", theme: "", category: "", subcategory: "", page: 1, query: "", previewOnly:false, filesOnly:false, source:"", sort:"recommended", view:"grid" };
  const documents = { data: null, request: null, selected: "", focusHash: null, rendered: null, expanded: new Set() };
  const homeCards = {
    data: { host: "home-module-data", read: readHomeData, ttl: 600_000 },
    progress: { host: "home-module-progress", read: readHomeProgress, heroHost:"hero-team-content", ttl: 60_000 },
    papers: { read: readHomePaperUpdates, ttl: 300_000 },
    compute: { host: "home-module-compute", read: readHomeCompute, ttl: 60_000 }
  };
  let homeTimer;
  let selectedUpdate = "";
  let fallbackUpdate = {markup:"<p>正在读取团队进展…</p>", url:"#progress/team?section=digest"};
  function teamUpdateScore(row) {
    const ts = Date.parse(row.date);
    const ageDays = Number.isFinite(ts) ? Math.max(0, (Date.now() - ts) / 86_400_000) : 14;
    const weight = Number(row.weight) || 0.8;
    const quantBonus = row.hasQuant ? 0.15 : 0;
    return weight * Math.exp(-(Math.LN2 / 7) * ageDays) + quantBonus;
  }
  function showTeamUpdate(previous = false) {
    const seen = new Set();
    const updates = Object.values(homeCards).flatMap(card => card.updates || [])
      .filter(row => row.text && Number.isFinite(Date.parse(row.date)))
      .sort((a,b) => (teamUpdateScore(b) - teamUpdateScore(a)) || (Date.parse(b.date) - Date.parse(a.date)))
      .filter(row => { if (seen.has(row.text)) return false; seen.add(row.text); return true; });
    let index = Math.max(0, updates.findIndex(row => row.text === selectedUpdate));
    if (previous && updates.length) index = (index + 1) % updates.length;
    const row = updates[index];
    // Preserve an explicitly selected item during polling. Otherwise follow the highest-priority update.
    selectedUpdate = previous || (selectedUpdate && row?.text === selectedUpdate) ? row?.text || "" : "";
    const markup = row ? `<p>${escape(row.text)}</p><p class="hero-source">${escape(row.label)} · ${escape(formatDate(row.date))}</p>` : fallbackUpdate.markup;
    const area = $("hero-team-content");
    if (area.innerHTML !== markup) area.innerHTML = markup;
    const link = $("hero-team-link");
    link.href = row?.url || fallbackUpdate.url;
    link.textContent = row?.action || "查看进展记录 →";
    $("hero-previous").hidden = updates.length < 2;
  }
  $("hero-previous").onclick = () => showTeamUpdate(true);

  function linkURL(value) {
    if (typeof value !== "string" || !value.trim()) return null;
    try {
      const url = new URL(value, location.origin);
      return ["https:", "http:"].includes(url.protocol) ? url.href : null;
    } catch { return null; }
  }

  function formatDate(value, withTime = false) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.valueOf())) return "";
    return new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
      ...(withTime ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" } : {}),
    }).format(date);
  }

  function byTab(item, tab = library.tab) {
    return tab === "feishu" ? item.source === "feishu" : item.kind === tab;
  }

  function tabItems(tab = library.tab) {
    return tab === "feishu" ? (library.data.ledger?.items || library.data.items.filter(i => i.source === "feishu")) : library.data.items;
  }

  function categoryOf(item) {
    return library.data.categories.find((category) => category.id === item.category_id);
  }

  function themeOf(item) {
    return list(library.data.themes).find((theme) => theme.id === item.theme_id);
  }

  function subcategoryOf(item) {
    return list(categoryOf(item)?.children).find((subcategory) => subcategory.id === item.subcategory_id);
  }

  function filterLibrary() {
    const words = normalize(library.query).trim().split(/\s+/).filter(Boolean);
    return tabItems().filter((item) => {
      if (!byTab(item)) return false;
      if (library.previewOnly && !item.card?.preview?.available) return false;
      if (library.filesOnly && !item.card?.files?.length) return false;
      if (library.source && item.source !== library.source) return false;
      if (!words.length) return true;
      const searchable = normalize([item.title, item.id, item.role, item.summary, item.status, item.card?.storage_review?.label, item.card?.storage_review?.state,
        ...list(item.aliases), ...list(item.use_cases), item.usage_note, themeOf(item)?.label, categoryOf(item)?.label, subcategoryOf(item)?.label,
        item.source === "feishu" ? "飞书 公司数据与申请台账" : "服务器目录"].join(" "));
      return words.every((word) => searchable.includes(word));
    });
  }

  function facetButton(attribute, value, label, count, current) {
    return `<button type="button" ${attribute}="${escape(value)}" aria-pressed="${current === value}"><span>${escape(label)}</span><small>${number(count)}</small></button>`;
  }

  // Whole-field matches keep upstream descriptions and provisional media counts out of the facet.
  const modalityLabels = new Map([
    ["audio", "音频"], ["语音", "音频"], ["音频", "音频"], ["空间音频", "音频"], ["音频问答", "音频"],
    ["video", "视频"], ["视频", "视频"], ["text", "文本"], ["文本", "文本"],
    ["image", "图像"], ["图像", "图像"], ["特征数组", "特征数组"],
  ]);

  function modalitiesOf(item) {
    return new Set(list(item.card?.metadata?.modalities)
      .map(value => modalityLabels.get(normalize(value).trim())).filter(Boolean));
  }

  function matchesClassification(item) {
    return (!library.theme || item.theme_id === library.theme)
      && (!library.category || item.category_id === library.category)
      && (!library.subcategory || item.subcategory_id === library.subcategory);
  }

  function renderModalities(base) {
    const candidates = base.filter(matchesClassification);
    const counts = new Map();
    for (const item of candidates) {
      for (const label of modalitiesOf(item)) counts.set(label, (counts.get(label) || 0) + 1);
    }
    const selected = library.modality;
    const section = $("library-modality-filter");
    section.hidden = counts.size < 2 && !selected;
    $("library-modality-title").textContent = library.tab === "model" ? "模型处理模态" : "研究模态";
    if (section.hidden) { $("library-modalities").innerHTML = ""; return; }
    if (selected && !counts.has(selected)) counts.set(selected, 0);
    const choices = [...counts].sort(([labelA, a], [labelB, b]) => b - a || labelA.localeCompare(labelB, "zh-CN"));
    $("library-modalities").innerHTML = [
      facetButton("data-library-modality", "", "全部", candidates.length, selected),
      ...choices.map(([label, count]) => facetButton("data-library-modality", label, label, count, selected)),
    ].join("");
  }

  function renderFacets(base) {
    const themes = list(library.data.themes);
    $("library-themes").innerHTML = [facetButton("data-library-theme", "", "全部标签", base.length, library.theme),
      ...themes.map((theme) => ({ ...theme, count: base.filter((item) => item.theme_id === theme.id).length }))
        .filter((theme) => theme.count || theme.id === library.theme)
        .map((theme) => facetButton("data-library-theme", theme.id, theme.label, theme.count, library.theme))].join("");
    const currentTheme = themes.find((theme) => theme.id === library.theme);
    if (currentTheme) base = base.filter((item) => item.theme_id === currentTheme.id);
    const categories = library.data.categories;
    const withCounts = categories.map((category) => ({ ...category, count: base.filter((item) => item.category_id === category.id).length }));
    const visible = withCounts.filter((category) => category.count || category.id === library.category);
    $("library-categories").hidden = themes.length > 0 && !currentTheme;
    $("library-categories").innerHTML = [facetButton("data-library-category", "", "全部大类", base.length, library.category),
      ...visible.map((category) => facetButton("data-library-category", category.id, category.label, category.count, library.category))].join("");
    const active = visible.find((category) => category.id === library.category);
    const children = list(active?.children).map((subcategory) => ({ ...subcategory, count: base.filter((item) => item.category_id === active.id && item.subcategory_id === subcategory.id).length }));
    const childButtons = children.filter((subcategory) => subcategory.count || subcategory.id === library.subcategory);
    $("library-selection").textContent = active?.label || currentTheme?.label || tabLabels[library.tab];
    $("library-subcategories").hidden = !childButtons.length;
    $("library-subcategories").innerHTML = childButtons.length ? [facetButton("data-library-subcategory", "", "全部细分类", active.count, library.subcategory),
      ...childButtons.map((subcategory) => facetButton("data-library-subcategory", subcategory.id, subcategory.label, subcategory.count, library.subcategory))].join("") : "";
  }

  function renderLedgerSource() {
    $("library-ledger-intro").hidden = library.tab !== "feishu";
    const source = list(library.data.sources).find((entry) => entry.id === "feishu");
    const url = linkURL(source?.url);
    if (url) $("library-ledger-link").href = url;
    const when = formatDate(source?.observed_at, true);
    const mode = { live: "最近同步", cached: "上次同步", snapshot: "台账快照", offline: "台账快照" }[source?.mode] || "来源记录";
    $("library-ledger-freshness").textContent = when ? `${mode} ${when}（北京时间）` : "飞书原表可查看最新变更。";
  }

  const hubIcon = name => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
  const sourceNames = { catalog: "服务器目录", feishu: "飞书台账", inventory: "补充清单", shared: "共享盘" };
  function contentSource(item, field) {
    const source = item.card?.content_sources?.[field];
    if (!source || source.origin === "unknown") return "";
    const references = list(source.sources).map(s => `${s.reference} · ${s.observed_at}${s.sha256 ? ' · SHA-256 '+s.sha256 : ''}`).join("\n");
    const details = [source.model && `模型 / Agent：${source.model}`, `记录时间：${source.recorded_at}`, references,
      source.review && `人工核验：${source.review.reviewer} · ${source.review.reviewed_at}`].filter(Boolean).join("\n");
    return `<span class="hub-content-source" title="${escape(details)}">${escape(source.label)}</span>`;
  }
  function sourceDetails(card) {
    return Object.entries(card.content_sources || {}).filter(([,v])=>v.origin!=="unknown").map(([field,v])=>
      `<details class="hub-field-source"><summary>${escape(field)} · ${escape(v.label)}</summary>
      ${v.model ? `<p>模型 / Agent：${escape(v.model)}</p>` : ""}<p>记录时间：${escape(v.recorded_at)}</p>
      ${list(v.sources).map(s=>`<p>${escape(s.reference)}<br>观测时间：${escape(s.observed_at)}${s.sha256 ? `<br><code>${escape(s.sha256)}</code>` : ""}</p>`).join("")}
      ${v.review ? `<p>核验人：${escape(v.review.reviewer)} · ${escape(v.review.reviewed_at)}</p>` : ""}</details>`).join("");
  }
  function libraryCard(item) {
    const meta = item.card?.metadata || {};
    const tags = [...new Set([themeOf(item)?.label, ...list(meta.modalities), ...list(meta.languages)].filter(Boolean))].slice(0, 3);
    const size = item.count_label || "规模待确认";
    const sourceDate = formatDate(item.card?.reviewed_at || item.observed_at);
    const source = sourceNames[item.source] || "资源目录";
    const stock = item.card?.storage_review?.label;
    const titleId = `library-title-${encodeURIComponent(item.id)}`;
    return `<article class="library-card hub-list-card"><a class="hub-card-link" href="#datasets/${encodeURIComponent(item.id)}" aria-labelledby="${escape(titleId)}">
      <div class="hub-card-title"><span class="hub-card-icon">${hubIcon(item.kind === "model" ? "model" : "database")}</span>
        <h3 id="${escape(titleId)}" title="${escape(item.title)}">${escape(item.title)}</h3>
        <small class="hub-card-source">${escape(source)}</small></div>
      <p class="hub-card-description">${escape(item.summary || "简介待补充")}</p>${contentSource(item,"summary")}
      <div class="hub-card-tags">${tags.map(tag => `<span>${escape(tag)}</span>`).join("")}
        ${item.card?.preview?.available ? '<span class="hub-preview-badge">'+hubIcon('grid')+'可预览</span>' : ''}</div>
      <div class="hub-card-bottom"><span class="hub-card-size" title="${escape(size)}">${hubIcon('layers')}${escape(size)}</span>
        ${stock || item.status ? `<span class="hub-card-status" title="获取状态 · ${escape(item.status || "—")}">${escape(stock || item.status)}</span>` : ""}
        ${sourceDate ? `<small title="资料说明或来源记录日期">${escape(sourceDate)}</small>` : ""}</div>
    </a></article>`;
  }

  const present = value => Array.isArray(value) ? value.length > 0 : Boolean(value);
  const bytesText = value => {
    if (value === null || value === undefined) return "—";
    if (value < 1024) return `${value} B`;
    const unit = Math.min(Math.floor(Math.log(value) / Math.log(1024)), 4);
    return `${(value / (1024 ** unit)).toFixed(2)} ${["B","KiB","MiB","GiB","TiB"][unit]}`;
  };
  function datasetViewer(card, identity) {
    const preview = card.preview || {};
    if (!preview.available) return `<div class="hub-preview-unavailable"><strong>Dataset Viewer</strong><p>${escape(preview.reason || "这份资料暂未提供样例。")}</p></div>`;
    const labels = {sample:"示例",task_file:"录音任务",format:"格式",sample_rate_hz:"采样率 · Hz",channels:"声道",frames:"采样帧数",duration_seconds:"时长 · 秒",bits_per_sample:"位深 · bit",file:"文件",bytes:"文件大小",audio_file:"audio"};
    const rows = list(preview.rows);
    const columns = [...new Set(rows.flatMap(row=>Object.keys(row)))];
    return `<section class="hub-viewer"><header><div><span class="hub-viewer-dot"></span><strong>Dataset Viewer</strong><small>${preview.kind === "files" ? "文件示例" : "真实格式抽样"}</small></div><span>${escape(preview.checked_at || "")}</span></header>
      ${rows.length ? `<div class="hub-table-scroll" role="region" aria-label="数据样例" tabindex="0"><table><thead><tr><th>#</th>${columns.map(key=>`<th>${escape(labels[key] || key)}<small>${typeof rows[0][key] === "number" ? "number" : "string"}</small></th>`).join("")}</tr></thead><tbody>${rows.map((row,n)=>`<tr><td>${n+1}</td>${columns.map(key=>`<td>${key === "audio_file" && row[key] ? `<audio controls preload="metadata" aria-label="咳嗽声音样例" src="/api/platform/library/${encodeURIComponent(identity)}/preview/${encodeURIComponent(row[key])}"></audio>` : escape(key === "bytes" ? bytesText(row[key]) : row[key] ?? "—")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : ""}
      ${list(preview.schemas).map(schema=>`<details class="hub-schema" ${!rows.length ? "open" : ""}><summary>${escape(schema.file)} · ${schema.columns.length} 个字段</summary><div>${schema.columns.map(name=>`<code>${escape(name)}</code>`).join("")}</div></details>`).join("")}
      <footer>${escape(preview.note || "服务器文件的只读观察结果。")}</footer></section>`;
  }
  function renderDatasetRoute() {
    const route = location.hash.slice(1).split("/");
    const active = route[0] === "datasets";
    $("dataset-detail").hidden = !active;
    $("resource-library").hidden = active;
    if (!active) { $("dataset-detail").replaceChildren(); return; }
    if (!library.data) { $("dataset-detail").innerHTML = '<p role="status">正在读取资料…</p>'; return; }
    let id;
    try { id = decodeURIComponent(route[1] || ""); } catch { id = ""; }
    const item = library.data.items.find(value => value.id === id || (Array.isArray(value.merged_ids) && value.merged_ids.includes(id)));
    if (!item) { $("dataset-detail").innerHTML = '<h2>未找到这份资料</h2><a href="#data-platform">返回数据集列表</a>'; return; }
    const tab = ["card","files","preview","usage"].includes(route[2]) ? route[2] : "card";
    const card = item.card || {}, meta = card.metadata || {};
    const base = `#datasets/${encodeURIComponent(item.id)}`;
    const section = (title, value, field) => !present(value) ? "" : `<section class="hub-section"><h2>${title}</h2>${field ? contentSource(item,field) : ""}${(Array.isArray(value) ? [value.join("、")] : String(value).split("\n\n")).map(text=>`<p>${escape(text)}</p>`).join("")}</section>`;
    const fact = (label, value, field) => !present(value) ? "" : `<div><dt>${label}</dt><dd>${escape(Array.isArray(value) ? value.join(" · ") : value)}${field ? contentSource(item,field) : ""}</dd></div>`;
    const sourceLinks = [["原始记录", item.source_url], ["研究来源", item.reference_url], ["来源资料卡",item.detail_url]].filter(([,url])=>linkURL(url));
    const title = item.kind === "bench" ? "评测基准介绍" : item.kind === "model" ? "模型介绍" : "数据集介绍";
    const review = card.storage_review;
    const reviewText = review && [review.checked_at + " · " + review.label, review.note,
      ...review.locations.map(p => p.scope + "  " + p.path)].join("\n\n");
    const files = list(card.files);
    let body;
    if (tab === "card") body = (card.publication?.update_pending ? '<p class="hub-notice">资料更新正在核对中，当前展示上次确认的内容。</p>' : "") + (card.preview?.available ? datasetViewer(card, item.id) : "")
      + `<div class="hub-document-label">${hubIcon("book")} README.md<span>${item.kind === "bench" ? "Benchmark card" : item.kind === "model" ? "Model card" : "Dataset card"}</span></div>` + section(title, meta.description || item.summary, meta.description ? "description" : "summary")
      + section("可以用它做什么", meta.tasks,"tasks")
      + (card.sections ? list(card.sections).filter(s=>s.field!=="description").map(s=>section(s.title,s.value,s.field)).join("")
         : section("来源与采集",meta.collection)+section("字段与标注",meta.annotations)+section("数据划分",meta.splits)+section("评测指标",meta.metric))
      + section("原件与成员读取核对",reviewText) + section("规模与统计口径", [card.size,card.size_detail].filter(Boolean).join("\n\n"),"size") + section("使用时需要注意",meta.limitations,"limitations")
      + section("许可",meta.license,"license") + section("引用",meta.citation,"citation");
    if (tab === "files") body = `<div class="hub-repo-toolbar"><code>${escape(meta.version || "当前登记版本")}</code><span>${files.length} 个已列出条目</span></div>`
      + section("可用版本",card.versions) + (review ? section("原件与成员读取核对",reviewText) : section("存储位置",card.location || "此记录尚无已确认的共享位置。获取方式见原始记录。"))
      + `<div class="hub-table-scroll hub-file-browser" role="region" aria-label="文件清单" tabindex="0"><table><thead><tr><th>文件名称</th><th>格式</th><th>大小</th></tr></thead><tbody>${files.map(f=>`<tr><td><span aria-hidden="true">${f.type === "directory" ? "▱" : "▤"}</span> ${escape(f.name)}</td><td>${escape(f.type)}</td><td>${bytesText(f.bytes)}</td></tr>`).join("") || '<tr><td colspan="3">尚无可展示的文件清单。</td></tr>'}</tbody></table></div><p class="hub-notice">${escape(card.files_note || "")}${card.files_checked_at ? ' · 核对日期 '+escape(card.files_checked_at) : ''}</p>`;
    if (tab === "preview") body = datasetViewer(card, item.id);
    if (tab === "usage") body = section("开始使用",meta.usage || item.usage_note,"usage")
      + section("存储位置",card.location,"location") + section("许可",meta.license,"license")
      + section("注意事项",meta.limitations,"limitations") + section("维护人",meta.maintainer,"maintainer");
    if (tab === "card" && card.quality?.missing?.length) body += `<details class="hub-missing"><summary>还有 ${card.quality.missing.length} 项资料需要补充</summary><p>${escape(card.quality.missing.map(v=>v.label).join("、"))}</p><p>未确认的信息保留为空。使用前请向资料维护人核实。</p></details>`;
    const related = list(card.related_ids).map(id=>library.data.items.find(i=>i.id===id)).filter(Boolean);
    const licenseShort = (meta.license || "").split(/[。；\n]/)[0];
    const tags = [themeOf(item)?.label, ...list(meta.modalities),...list(meta.languages),...list(card.formats)];
    const fromLedger = library.tab === "feishu" && item.source === "feishu";
    const returnHash = fromLedger ? "#feishu-ledger" : item.kind === "bench" ? "#library-bench" : item.kind === "model" ? "#library-models" : "#data-platform";
    const returnLabel = fromLedger ? "飞书台账" : item.kind === "bench" ? "评测基准" : item.kind === "model" ? "模型" : "数据集";
    $("dataset-detail").innerHTML = `<a class="hub-back" href="${returnHash}">← ${returnLabel}</a>
      <header class="hub-header"><div class="hub-repository-name"><span class="hub-resource-icon">${hubIcon(item.kind === "model" ? "model" : "database")}</span><div class="hub-namespace">${escape(meta.maintainer || "research-library")} <span>/</span></div><h1>${escape(item.title)}</h1></div><p>${escape(item.summary)}</p>${contentSource(item,"summary")}
      <div class="hub-tags">${[...new Set(tags.filter(Boolean))].map(t=>`<span>${escape(t)}</span>`).join("")}</div></header>
      <nav class="hub-tabs" aria-label="资料页面">${[["card",title],["files","文件与版本"],["preview","数据预览"],["usage","使用指南"]].map(([key,label])=>`<a href="${base}/${key}" ${tab === key ? 'aria-current="page"' : ""}>${hubIcon({card:"book",files:"layers",preview:"grid",usage:"code"}[key])}${label}</a>`).join("")}</nav>
      <div class="hub-columns"><article class="hub-readme">${body}</article><aside class="hub-sidebar"><h2>资源信息 <small>About</small></h2><dl>${fact("Tasks · 任务",meta.tasks,"tasks")}${fact("Languages · 语言",meta.languages,"languages")}${fact("Modalities · 模态",meta.modalities,"modalities")}${fact("Formats · 格式",card.formats)}${fact("License · 许可",licenseShort,"license")}${fact("规模",card.size,"size")}${fact("研究对象",meta.diseases,"diseases")}${fact("模型架构",meta.model_architectures,"model_architectures")}${fact("版本",meta.version,"version")}${fact("获取状态",item.status)}</dl>
      <h2>参考链接</h2>${sourceLinks.map(([label,url])=>`<a href="${escape(linkURL(url))}" target="_blank" rel="noopener noreferrer">${label} ↗</a>`).join("")}${related.map(i=>`<a href="#datasets/${encodeURIComponent(i.id)}">${escape(i.title)}</a>`).join("")}
      <div class="hub-export"><button type="button" class="button button-secondary" data-card-export="${escape(item.id)}">↓ Metadata JSON</button><a href="/api/platform/library/${encodeURIComponent(item.id)}/README.md" target="_blank" rel="noopener">README.md ↗</a></div><details class="hub-audit"><summary>资料来源与核对说明</summary><p>${escape(card.evidence || "")}</p>${sourceDetails(card)}${card.generation?.unrecorded_fields?.length ? "<p>部分旧资料未记录生成方式，不推定为人工核验。</p>" : ""}${meta.collection ? "" : '<p>采集方法尚未单独填写，请查阅原发布说明。</p>'}<p>来源记录日期：${escape(formatDate(card.observed_at) || "未注明")}<br>本地说明整理：${escape(card.reviewed_at || "未注明")}</p></details></aside></div>`;
  }

  function ledgerTable(items) {
    const rows = items.map((item) => {
      const url = linkURL(item.source_url);
      return `<tr>
        <td>${escape(themeOf(item)?.label || "待核对")}</td>
        <td>${escape(categoryOf(item)?.label || "待归类")}</td>
        <td>${escape(subcategoryOf(item)?.label || "—")}</td>
        <th scope="row">${escape(item.title)}${library.data.items.filter(i=>(i.ledger_refs || i.card?.ledger_refs || [i.id]).includes(item.id)).map(i=>`<br><a class="workspace-link" href="#datasets/${encodeURIComponent(i.id)}">${escape(i.title)} · 资料卡 ↗</a>`).join("")}</th>
        <td>${escape(item.status || "—")}${item.card?.storage_review ? `<br><small>${escape(item.card.storage_review.label)}</small>` : ""}</td>
        <td>${url ? `<a href="${escape(url)}" target="_blank" rel="noopener noreferrer" class="workspace-link" aria-label="在飞书打开 ${escape(item.title)}">原记录 ↗</a>` : "—"}</td>
      </tr>`;
    }).join("");
    return `<div class="library-table-wrap" tabindex="0" role="region" aria-label="飞书台账数据表"><table class="library-table">
      <thead><tr><th scope="col">一级标签</th><th scope="col">研究大类</th><th scope="col">细分类</th><th scope="col">资料名称</th><th scope="col">台账状态</th><th scope="col">来源</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
  }

  function renderLibrary() {
    if (!library.data) return;
    renderDatasetRoute();
    for (const tab of document.querySelectorAll("[data-library-tab]")) {
      const key = tab.dataset.libraryTab;
      tab.querySelector("[data-library-count]").textContent = number(tabItems(key).filter((item) => byTab(item, key)).length);
    }
    const base = filterLibrary();
    renderModalities(base);
    const matchingModality = library.modality ? base.filter(item => modalitiesOf(item).has(library.modality)) : base;
    renderFacets(matchingModality);
    renderLedgerSource();
    const items = matchingModality.filter(matchesClassification);
    if (library.tab !== "feishu") {
      items.sort((left, right) => (Number(Boolean(right.card?.preview?.available)) - Number(Boolean(left.card?.preview?.available))) || (resourcePriority.get(left.role) ?? 3) - (resourcePriority.get(right.role) ?? 3));
    }
    if (library.sort === "name") items.sort((a,b)=>a.title.localeCompare(b.title,"zh-CN"));
    if (library.sort === "updated") items.sort((a,b)=>(Date.parse(b.card?.reviewed_at || b.observed_at) || 0)-(Date.parse(a.card?.reviewed_at || a.observed_at) || 0));
    const totalPages = Math.max(1, Math.ceil(items.length / pageSize));
    library.page = Math.min(library.page, totalPages);
    const start = (library.page - 1) * pageSize;
    const shown = items.slice(start, start + pageSize);
    const quantityLabel = library.tab === "feishu" ? "条台账记录" : "条资料记录";
    const resultCount = items.length > pageSize
      ? `共 ${number(items.length)} ${quantityLabel}，当前显示 ${start + 1}–${start + shown.length}`
      : `共 ${number(items.length)} ${quantityLabel}`;
    const busy = Boolean(library.request);
    $("library-status").textContent = busy ? `正在刷新资料 · ${resultCount}` : resultCount;
    $("library-results").setAttribute("aria-busy", String(busy));
    $("library-results").innerHTML = !items.length
      ? '<p class="workspace-empty">当前筛选没有匹配的资料。</p>'
      : library.tab === "feishu" ? ledgerTable(shown) : `<div class="library-grid ${library.view === "list" ? "is-list" : ""}">${shown.map(libraryCard).join("")}</div>`;
    $("library-reset").hidden = !library.query && !library.modality && !library.theme && !library.category && !library.source && !library.previewOnly && !library.filesOnly;
    $("library-pager").hidden = totalPages === 1;
    $("library-page").textContent = `第 ${library.page} / ${totalPages} 页`;
    $("library-prev").disabled = library.page <= 1;
    $("library-next").disabled = library.page >= totalPages;
  }

  async function loadLibrary(force) {
    if (library.data && !force) { renderLibrary(); return; }
    if (library.request) return;
    const request = new AbortController();
    library.request = request;
    $("library-retry").hidden = true;
    $("library-results").setAttribute("aria-busy", "true");
    $("library-status").textContent = "正在读取资料…";
    try {
      const data = await api("/api/platform/library", { signal: request.signal });
      if (request.signal.aborted) return;
      if (!Array.isArray(data.items) || !Array.isArray(data.categories)) throw new Error("Invalid resource catalog");
      library.data = data;
      library.request = null;
      renderLibrary();
    } catch (error) {
      if (request.signal.aborted || error.code === "unauthenticated") return;
      $("library-status").textContent = library.data ? "刷新失败，当前显示上次读取的资料。" : "";
      $("library-retry").hidden = false;
    } finally {
      if (library.request === request) {
        library.request = null;
        $("library-results").setAttribute("aria-busy", "false");
      }
    }
  }

  function showLibrary(hash, force) {
    renderDatasetRoute();
    const tab = hash.startsWith("datasets/") ? library.tab : hash === "library-models" ? "model" : hash === "library-bench" ? "bench" : hash === "feishu-ledger" ? "feishu" : "dataset";
    $("data-platform-title").innerHTML = {dataset:'Datasets <span>数据集</span>',model:'Models <span>模型库</span>',bench:'Bench <span>评测基准</span>',feishu:'Data ledger <span>资料台账</span>'}[tab];
    if (tab !== library.tab) Object.assign(library, { tab, modality: "", theme: "", category: "", subcategory: "", page: 1 });
    for (const link of document.querySelectorAll("[data-library-tab]")) {
      if (link.dataset.libraryTab === tab) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    $("library-selection").textContent = tabLabels[tab];
    $("library-ledger-intro").hidden = tab !== "feishu";
    return loadLibrary(force);
  }

  $("dataset-detail").addEventListener("click", event => {
    const trigger = event.target.closest("[data-card-export]");
    if (!trigger) return;
    const item = library.data?.items.find(i=>i.id === trigger.dataset.cardExport);
    if (!item) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(item,null,2)],{type:"application/json"}));
    const link = document.createElement("a"); link.href=url; link.download="resource-card.json"; link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  let activeDetailTrigger;
  function openLibraryItem(item, trigger) {
    activeDetailTrigger = trigger;
    location.hash = `datasets/${encodeURIComponent(item.id)}`;
  }

  function focusDocumentReader(scroll = true) {
    const target = $("workspace-documents").querySelector("[data-document-focus]");
    if (!target) return;
    target.focus({ preventScroll: true });
    if (scroll) target.scrollIntoView({ block: "start", behavior: "instant" });
  }

  function revealIndexedDocument(directory) {
    if (!directory || directory.scrollHeight <= directory.clientHeight) return;
    const active = directory.querySelector('[aria-current="page"]')?.getBoundingClientRect();
    if (!active) return;
    const bounds = directory.getBoundingClientRect();
    if (active.top < bounds.top) directory.scrollTop += active.top - bounds.top;
    else if (active.bottom > bounds.bottom) directory.scrollTop += active.bottom - bounds.bottom;
  }

  function documentIndex(items, selectedId) {
    const space = items.find(item => item.source_mode === "wiki_space");
    const entries = items.filter(item => item !== space);
    const byId = new Map(entries.map(item => [item.id, item]));
    const children = new Map(), visited = new Set(), options = [];
    for (const item of entries) {
      const parent = byId.has(item.parent_id) ? item.parent_id : null;
      if (!children.has(parent)) children.set(parent, []);
      children.get(parent).push(item);
    }
    if (space) {
      if (selectedId === space.id) documents.expanded.clear();
      const path = new Set();
      for (let item = byId.get(selectedId); item && !path.has(item.id); item = byId.get(item.parent_id)) {
        path.add(item.id);
        documents.expanded.add(item.id);
      }
    }
    function itemLink(item, title = item.title) {
      const current = item.id === selectedId ? ' aria-current="page"' : "";
      return `<a href="#documents/${encodeURIComponent(item.id)}"${current}>${escape(title)}</a>`;
    }
    function subtree(siblings, depth) {
      const groups = new Map();
      for (const item of siblings) {
        const group = space ? "" : item.group || item.category || "";
        if (!groups.has(group)) groups.set(group, []);
        groups.get(group).push(item);
      }
      return Array.from(groups, ([name, group]) => {
        const entries = [];
        for (const item of group) {
          if (visited.has(item.id)) continue;
          visited.add(item.id);
          const current = item.id === selectedId;
          if (!space) options.push(`<option value="${escape(item.id)}"${current ? " selected" : ""}>${"　".repeat(Math.min(depth, 4))}${escape(item.title)}</option>`);
          const nested = subtree(children.get(item.id) || [], depth + 1);
          if (space && nested) {
            const control = "document-children-" + encodeURIComponent(item.id);
            const open = documents.expanded.has(item.id);
            entries.push(`<li><div class="document-tree-row"><button type="button" class="document-tree-toggle" data-document-branch="${escape(item.id)}"
              aria-label="${escape(item.title)}的子目录" aria-expanded="${open}" aria-controls="${control}"><span aria-hidden="true">›</span></button>${itemLink(item)}</div>
              <div class="document-tree-children" id="${control}"${open ? "" : " hidden"}>${nested}</div></li>`);
          } else {
            entries.push(`<li>${itemLink(item)}${nested}</li>`);
          }
        }
        if (!entries.length) return "";
        const label = groups.size > 1 && name ? `<div class="document-group-name">${escape(name)}</div>` : "";
        return `${label}<ul>${entries.join("")}</ul>`;
      }).join("");
    }
    const roots = children.get(null) || [];
    const tree = subtree(roots, 0) + subtree(entries.filter(item => !visited.has(item.id)), 0);
    if (!space) return { index: `<nav class="document-index" aria-label="文档中心目录"><h2>本栏目录</h2>
      <div class="document-index-groups">${tree}</div><select aria-label="选择文档" data-document-select>${options.join("")}</select></nav>`, overview: "" };
    const index = `<nav class="document-index document-space-tree" aria-label="文档中心目录"><h2>百科目录</h2>
      <button type="button" class="document-mobile-directory" aria-expanded="false" aria-controls="document-space-groups">浏览百科目录<span aria-hidden="true">⌄</span></button>
      <div class="document-index-groups" id="document-space-groups">${itemLink(space, "百科首页")}${tree}</div></nav>`;
    if (selectedId !== space.id) return { index, overview: "" };
    const links = roots.map(item => {
      const count = children.get(item.id)?.length || 0;
      return `<li><a href="#documents/${encodeURIComponent(item.id)}"><svg class="icon" aria-hidden="true"><use href="#${count ? "i-layers" : "i-file"}"/></svg>
        <span>${escape(item.title)}</span>${count ? `<small>${number(count)} 个子页面</small>` : ""}<svg class="icon document-space-arrow" aria-hidden="true"><use href="#i-arrow"/></svg></a></li>`;
    }).join("");
    const overview = `<nav class="document-space-overview" aria-label="百科一级目录"><h3>一级目录</h3><ul>${links}</ul></nav>`;
    return { index, overview };
  }

  function renderDocuments() {
    const items = documents.data;
    const id = documents.selected === "" ? "wwm-wiki" : documents.selected;
    const selected = items.find(item => item.id === id);
    const shelfLinks = document.querySelectorAll(".document-shelves a");
    const activeShelf = Array.from(shelfLinks).find(link => link.dataset.shelf === selected?.shelf);
    for (const link of shelfLinks) {
      if (link === activeShelf) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    const workspace = $("workspace-documents");
    const shouldFocus = !$("documents").hidden && documents.focusHash === location.hash;
    const restoreFocus = selected && !$("documents").hidden
      && workspace.querySelector(".document-index [aria-current]")?.hash === `#documents/${encodeURIComponent(selected.id)}`
      && document.activeElement?.matches("[data-document-focus]");
    documents.focusHash = null;
    if (!selected) {
      documents.rendered = null;
      workspace.replaceChildren();
      const message = !items.length ? "暂无已收录文档。" : "未找到这份文档。";
      $("documents-status").textContent = message + "可从上方栏目选择文档。";
      return;
    }
    const signature = JSON.stringify([selected.id, items]);
    if (signature === documents.rendered && workspace.querySelector(".document-reading")) {
      $("documents-status").textContent = "";
      if (shouldFocus) focusDocumentReader();
      return;
    }
    documents.rendered = signature;
    const { index, overview } = activeShelf ? documentIndex(items.filter(item => item.shelf === selected.shelf), selected.id) : { index: "", overview: "" };
    const articleURL = linkURL(selected.url);
    const source = articleURL ? new URL(articleURL) : null;
    const liveWiki = selected.source_mode === "feishu_live" && source?.origin === "https://wcn5kauqqbj1.feishu.cn"
      && !source.username && !source.password && /^\/wiki\/[A-Za-z0-9]+$/.test(source.pathname) && !source.search && !source.hash;
    const localMarkdown = source?.origin === location.origin && source.pathname.startsWith("/docs/")
      && source.pathname.endsWith(".md") && !source.search && !source.hash;
    const segments = list(selected.sections);
    const content = segments.map((section) => {
      const paragraphs = list(section.paragraphs).map((paragraph) => `<p>${escape(paragraph)}</p>`).join("");
      const actions = list(section.links).map((link) => {
        const url = linkURL(link?.url);
        return url && link.label ? `<li><a class="workspace-link" href="${escape(url)}">${escape(link.label)}</a></li>` : "";
      }).join("");
      return `<section><h3>${escape(section.title)}</h3>${paragraphs}${actions ? `<ul class="document-links">${actions}</ul>` : ""}</section>`;
    }).join("");
    const readDate = selected.updated_at ? `导读更新 ${formatDate(selected.updated_at)}` : "";
    const group = selected.group || selected.category;
    const groupLabel = group === selected.title || group === activeShelf?.textContent.trim() ? "" : group;
    const kicker = selected.source_mode === "wiki_space" ? "" : [groupLabel, readDate].filter(Boolean).join(" · ");
    const reader = liveWiki ? `<div class="document-live">
      <iframe title="${escape(selected.title)} · 飞书原件" src="${escape(articleURL)}" referrerpolicy="no-referrer"
        sandbox="allow-forms allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-downloads" allowfullscreen></iframe>
      </div>` : localMarkdown ? `<details class="document-full-text"><summary>阅读平台原文</summary><pre aria-live="polite" data-document-markdown="${escape(source.pathname)}"></pre></details>` : "";
    const returnLink = activeShelf ? "" : '<a class="document-return" href="#documents">← 返回文档中心目录</a>';
    const header = liveWiki ? `<header class="document-live-toolbar">
      <h2 id="document-live-title" class="sr-only">${escape(selected.title)}</h2>
      <a class="button button-secondary" data-document-focus aria-describedby="document-live-title" target="_blank" rel="noopener noreferrer" href="${escape(articleURL)}">在飞书打开原件 <span aria-hidden="true">↗</span></a>
      </header>` : `<header>${returnLink}
      ${kicker ? `<div class="document-kicker">${escape(kicker)}</div>` : ""}
      <h2 tabindex="-1" data-document-focus>${escape(selected.title)}</h2>${selected.summary ? `<p class="document-lede">${escape(selected.summary)}</p>` : ""}
      ${articleURL ? `<a class="button button-secondary" target="_blank" rel="noopener noreferrer" href="${escape(articleURL)}">查看原文 ↗</a>` : ""}
      </header>`;
    $("documents-status").textContent = "";
    workspace.innerHTML = `${index}<article class="document-reading${liveWiki ? " document-reading-embed" : ""}">
      ${header}${overview}${reader}${content}${liveWiki ? returnLink : ""}</article>`;
    revealIndexedDocument(workspace.querySelector(".document-index-groups"));
    const fullText = workspace.querySelector(".document-full-text");
    if (fullText) fullText.addEventListener("toggle", async () => {
      const body = fullText.querySelector("[data-document-markdown]");
      if (!fullText.open || body.dataset.state === "ready" || body.dataset.state === "loading") return;
      body.dataset.state = "loading";
      body.textContent = "正在读取原文…";
      try {
        const response = await fetch(body.dataset.documentMarkdown, { credentials: "same-origin", redirect: "error", cache: "no-cache" });
        const type = (response.headers.get("Content-Type") || "").split(";")[0].trim();
        if (!response.ok || !["text/plain", "text/markdown", "text/x-markdown"].includes(type)) throw new Error();
        body.textContent = await response.text();
        body.dataset.state = "ready";
      } catch {
        body.dataset.state = "failed";
        body.textContent = "暂时无法读取。可收起后重试，或点上方「查看原文」。";
      }
    });
    if (shouldFocus || restoreFocus) focusDocumentReader(shouldFocus);
  }

  async function loadDocuments(force) {
    if (documents.data && !force) { renderDocuments(); return; }
    if (documents.request) return;
    const request = new AbortController();
    documents.request = request;
    $("documents-reload").hidden = true;
    $("documents-status").textContent = "正在读取文档目录…";
    try {
      const data = await api("/api/workspace-docs", { signal: request.signal });
      if (request.signal.aborted) return;
      documents.data = list(data.items);
      if (!$("documents").hidden) renderDocuments();
    } catch (error) {
      if (request.signal.aborted || error.code === "unauthenticated") return;
      if (documents.data && !$("documents").hidden) renderDocuments();
      $("documents-status").textContent = "暂时无法读取文档中心。";
      $("documents-reload").hidden = false;
    } finally {
      if (documents.request === request) documents.request = null;
    }
  }

  function homeNote(text) {
    return `<p class="home-module-note">${escape(text)}</p>`;
  }

  function homeList(rows) {
    return `<ul class="home-module-list">${rows.map(({title, url, detail}) =>
      `<li><a href="${escape(url)}">${escape(title)}</a>${detail ? `<span>${escape(detail)}</span>` : ""}</li>`
    ).join("")}</ul>`;
  }

  function homeMetrics(rows) {
    return `<dl class="home-module-metrics">${rows.map(([label, value]) =>
      `<div><dt>${escape(label)}</dt><dd>${escape(value)}</dd></div>`
    ).join("")}</dl>`;
  }

  async function readHomeData(signal) {
    // A publication receipt dates an actual release. Card reviews and observations have separate dates.
    const publications = await api("/api/ingestion/published", {signal}).catch(() => null);
    signal.throwIfAborted();
    const released = list(publications?.items).filter(row => row.title && formatDate(row.published_at))
      .sort((a, b) => Date.parse(b.published_at) - Date.parse(a.published_at)).slice(0, 2);
    if (released.length) return {updates: released.map(row => ({text:row.title, date:row.published_at, label:"资源发布", url:"#ingestion", action:"查看发布记录 →", weight:1.0})), card:homeNote("最近发布") + homeList(released.map(row => ({
      title: row.title, url: "#ingestion", detail: formatDate(row.published_at)
    })))};
    const catalog = await api("/api/platform/library?view=recent", {signal});
    if (!Array.isArray(catalog.items)) throw new Error("Invalid recent resources");
    const records = catalog.items.filter(row => row.id && row.title && formatDate(row.when) &&
      ["reviewed", "observed"].includes(row.date_kind));
    if (!records.length) return homeNote("暂无带日期的资料记录。");
    return homeList(records.slice(0, 2).map(row => ({title:row.title, url:`#datasets/${encodeURIComponent(row.id)}`,
      detail:`${row.date_kind === "reviewed" ? "资料卡整理" : "来源观察"} · ${formatDate(row.when)}`})));
  }

  async function readHomeProgress(signal) {
    const digest = await api("/progress/api/progress-digest", {signal}).catch(() => null);
    signal.throwIfAborted();
    const doc = digest?.document;
    const hasText = entry => typeof entry?.text === "string" && entry.text.trim();
    const evidence = [...list(doc?.research_brief?.overview), ...list(doc?.team?.done), ...list(doc?.team?.results), ...list(doc?.research_brief?.findings)].find(hasText);
    if (evidence) {
      const stateLabel = {running:"更新中", stale:"有新记录待整理", failed:"上次成功生成"}[digest.status?.state];
      const label = [doc.engine, formatDate(doc.generated_at), stateLabel].filter(Boolean).join(" · ");
      const highlights = [...list(doc.research_brief?.findings), ...list(doc.team?.results), ...list(doc.team?.done)]
        .filter(row => hasText(row) && row.text.trim() !== evidence.text.trim());
      const sourceDates = new Map(list(doc.sources).filter(s => s?.id && s?.date).map(s => [s.id, s.date]));
      const realDateFor = row => {
        const dates = list(row?.source_ids).map(id => sourceDates.get(id)).filter(Boolean).sort();
        return dates.length ? dates[dates.length - 1] : doc.generated_at;
      };
      const firstSentence = row => {
        const full = row.text.trim();
        return full.match(/^[\s\S]+?[。！？](?:[”」])?/)?.[0] || full;
      };
      const url = "#progress/team?section=digest";
      const serverUpdates = list(digest.team_updates).filter(row => row?.text && (row.event_date || row.date));
      const updates = serverUpdates.length
        ? serverUpdates.map(row => ({
            text: row.text, date: row.event_date || row.date, label: row.label || doc.engine || "团队综述",
            url: row.url || url, action: row.action || "查看进展记录 →",
            weight: row.kind === "finding" || row.kind === "result" ? 0.95 : 0.85,
            hasQuant: Boolean(row.has_quantitative_result),
          }))
        : [...highlights, evidence].map((row, idx) => ({
            text: firstSentence(row), date: realDateFor(row), label: doc.engine || "团队综述",
            url, weight: idx < highlights.length ? 0.95 : 0.85,
          }));
      const excerpt = updates[0]?.text || firstSentence(evidence);
      return {updates, card: homeList([{title:evidence.text.trim(), url}]) + (label ? homeNote(label) : ""),
        hero: `<p>${escape(excerpt)}</p>${label ? `<p class="hero-source">${escape(label)}</p>` : ""}`, url};
    }
    const weekly = await api("/progress/api/team", {signal});
    if (!Array.isArray(weekly?.items)) throw new Error("Invalid weekly archive");
    const latest = weekly.items.filter(row => /^\d{4}-W(?:0[1-9]|[1-4]\d|5[0-3])$/.test(row.week) &&
      Number.isInteger(row.submitted) && row.submitted > 0).sort((a, b) => b.week.localeCompare(a.week))[0];
    if (!latest) {
      const message = digest ? "暂无已生成的团队综述或周报汇总。" : "团队综述暂时无法读取，暂无周报汇总。";
      return {card:homeNote(message), hero:`<p>${message}</p>`};
    }
    const url = `#progress/team?week=${latest.week}&section=weekly`;
    return {card:homeList([{title:`${latest.week} 团队周报`, url, detail:`已汇总 ${number(latest.submitted)} 份周报`}]),
      hero:`<p>最近一期周报汇总（${latest.week}）收录了 <strong>${number(latest.submitted)}</strong> 份周报。</p>`, url};
  }

  async function readHomePaperUpdates(signal) {
    const feed = await api("/papers/api/home", {signal});
    if (!Array.isArray(feed.items) || !["recommended", "recent"].includes(feed.mode)) throw new Error("Invalid paper feed");
    // Only high-star team recommendations (stars >= 2) surface in Team Updates; routine PDF ingestions are excluded.
    const papers = feed.items.filter(p => /^[a-f0-9]{64}$/.test(p.id) && p.title && Number.isInteger(p.stars) && p.stars >= 2);
    const starredMap = feed.starred_at && typeof feed.starred_at === "object" ? feed.starred_at : {};
    const updates = papers
      .map(p => ({p, when: p.starred_at || starredMap[p.id] || p.created}))
      .filter(({when}) => when && Date.parse(when) >= Date.now() - 21 * 86_400_000)
      .map(({p, when}) => ({
        text: p.title, date: when, label: `团队推荐（${number(p.stars)} 人）`,
        url: `#papers/reader?paper=${encodeURIComponent(p.id)}`, action: "查看馆藏论文 →", weight: 0.65,
      }));
    return {updates};
  }

  async function readHomeCompute(signal) {
    const data = await api("/api/platform/servers", {signal});
    const nodes = list(data.servers).filter(node => node.id !== "server-139");
    const active = nodes.filter(node => window.GPUAccounts.isCurrent(node) && Array.isArray(node.gpus));
    const cluster = window.GPUAccounts.clusterSummary(nodes);
    if (!active.length) {
      const last = nodes.map(node => node.last_success_at || node.observed_at).filter(t => formatDate(t)).sort((a,b) => Date.parse(b) - Date.parse(a))[0];
      return homeNote(last ? `暂无有效 GPU 快照，上次采样 ${formatDate(last, true)}。` : "暂无 GPU 采样记录。");
    }
    const spans = active.flatMap(node => node.gpus.map(gpu => gpu.utilization_percent))
      .filter(pct => Number.isFinite(pct) && pct >= 0 && pct <= 100);
    const metrics = [["已观测 GPU", `${number(cluster.cards)} 张`]];
    if (cluster.cards > cluster.unknown) metrics.push([cluster.unknown ? "已确认空闲" : "观测空闲", `${number(cluster.idle)} 张`]);
    if (cluster.memoryCards) {
      const gib = bytes => (bytes / 1024 ** 3).toLocaleString("zh-CN", {maximumFractionDigits:1});
      const label = cluster.memoryCards === cluster.cards ? "显存占用" : `显存占用（${cluster.memoryCards} 张）`;
      metrics.push([label, `${gib(cluster.used)} / ${gib(cluster.capacity)} GiB`]);
    }
    let utilization = "";
    if (spans.length) {
      const mean = Math.round(spans.reduce((sum, value) => sum + value, 0) / spans.length);
      metrics.push([`平均利用率${spans.length < cluster.cards ? `（${spans.length} 张）` : ""}`, `${mean}%`]);
      utilization = `<progress class="home-module-util" max="100" value="${mean}" aria-label="已采样 GPU 的平均利用率">${mean}%</progress>`;
    }
    const times = active.map(node => node.last_success_at || node.observed_at).sort((a,b) => Date.parse(b) - Date.parse(a));
    const coverage = [`${active.length}/${nodes.length} 个节点`, cluster.unknown ? `${cluster.unknown} 张状态未知` : "", `最近采样 ${formatDate(times[0], true)}`];
    return homeMetrics(metrics) + utilization + homeNote(coverage.filter(Boolean).join(" · "));
  }

  function renderCardHero(card, markup, url) {
    if (!card.heroHost) return;
    fallbackUpdate = {markup,url:url || "#progress/team?section=digest"};
    showTeamUpdate();
  }

  async function loadHomeCard(card, force) {
    if (card.request || !force && Date.now() < (card.next || 0)) return;
    const request = new AbortController();
    card.request = request;
    const host = card.host && $(card.host);
    try {
      const result = await card.read(request.signal);
      request.signal.throwIfAborted();
      card.updates = result.updates || [];
      const markup = typeof result === "string" ? result : result.card;
      if (!card.heroHost) showTeamUpdate();
      if (card.heroHost) renderCardHero(card, result.hero, result.url);
      if (host && markup !== card.markup) {
        const focusHref = host.contains(document.activeElement) ? document.activeElement.getAttribute("href") : null;
        host.innerHTML = markup;
        if (focusHref) [...host.querySelectorAll("a")].find(a => a.getAttribute("href") === focusHref)?.focus({preventScroll:true});
        card.markup = markup;
      }
      card.next = Date.now() + card.ttl;
    } catch (error) {
      if (request.signal.aborted || error.code === "unauthenticated") return;
      card.updates = [];
      if (!card.heroHost) showTeamUpdate();
      card.markup = "";
      card.next = Date.now() + 30_000;
      if (host) host.innerHTML = homeNote("暂时无法读取，可进入模块查看。");
      renderCardHero(card, error.code === "module_access_required" ? "<p>当前会话没有此模块的访问权限。</p>" : "<p>暂时无法读取。</p>");
    } finally {
      if (card.request === request) card.request = null;
    }
  }

  function loadHome(force) {
    window.ResearchFrontier?.home($("home-frontier"), force);
    return Promise.all(Object.values(homeCards).map(card => loadHomeCard(card, force)));
  }

  function resetLibrary() {
    Object.assign(library, { modality: "", theme: "", category: "", subcategory: "", query: "", page: 1, source:"", previewOnly:false, filesOnly:false });
    $("library-preview-only").checked = $("library-files-only").checked = false;
    $("library-source").value = "";
    $("library-query").value = "";
    renderLibrary();
  }

  for (const [target, key, attribute] of [["library-themes", "theme", "libraryTheme"], ["library-categories", "category", "libraryCategory"], ["library-subcategories", "subcategory", "librarySubcategory"]]) {
    $(target).addEventListener("click", (event) => {
      const trigger = event.target.closest("button");
      if (!trigger) return;
      library[key] = trigger.dataset[attribute];
      if (key === "theme") library.category = "";
      if (key !== "subcategory") library.subcategory = "";
      library.page = 1;
      renderLibrary();
      $(target).querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
    });
  }
  for (const [id,key] of [["library-preview-only","previewOnly"],["library-files-only","filesOnly"],["library-source","source"],["library-sort","sort"]]) {
    $(id).addEventListener("change", event => { library[key] = event.target.type === "checkbox" ? event.target.checked : event.target.value; library.page=1; renderLibrary(); });
  }
  document.querySelectorAll("[data-library-view]").forEach(button => button.addEventListener("click", () => {
    library.view = button.dataset.libraryView;
    document.querySelectorAll("[data-library-view]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.libraryView===library.view)));
    renderLibrary();
  }));
  $("library-query").addEventListener("input", (event) => {
    library.query = event.target.value;
    library.page = 1;
    renderLibrary();
  });
  $("library-reset").addEventListener("click", resetLibrary);
  $("library-modalities").addEventListener("click", event => {
    const button = event.target.closest("[data-library-modality]");
    if (!button) return;
    library.modality = button.dataset.libraryModality;
    library.page = 1;
    renderLibrary();
    $("library-modalities").querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
  });
  $("library-reload").addEventListener("click", () => loadLibrary(true));
  $("documents-reload").addEventListener("click", () => loadDocuments(true));
  for (const [id, increment] of [["library-prev", -1], ["library-next", 1]]) {
    $(id).addEventListener("click", () => {
      library.page = Math.max(1, library.page + increment);
      renderLibrary();
      $("library-selection").scrollIntoView({ block: "nearest" });
    });
  }
  $("library-results").addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-library-item]");
    if (!trigger) return;
    const item = library.data?.items.find((candidate) => candidate.id === trigger.dataset.libraryItem);
    if (item) openLibraryItem(item, trigger);
  });
  $("close-library-dialog").addEventListener("click", () => $("library-dialog").close());
  $("library-dialog").addEventListener("close", () => activeDetailTrigger?.focus({ preventScroll: true }));
  $("library-dialog").addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-library-asset]");
    if (!trigger) return;
    $("library-dialog").close();
    openAsset(trigger.dataset.libraryAsset, activeDetailTrigger);
  });

  $("workspace-documents").addEventListener("click", (event) => {
    const toggle = event.target.closest(".document-tree-toggle, .document-mobile-directory");
    if (toggle) {
      const expanded = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", String(expanded));
      if (toggle.hasAttribute("data-document-branch")) {
        $(toggle.getAttribute("aria-controls")).hidden = !expanded;
        if (expanded) documents.expanded.add(toggle.dataset.documentBranch);
        else documents.expanded.delete(toggle.dataset.documentBranch);
      } else if (expanded) revealIndexedDocument($(toggle.getAttribute("aria-controls")));
      return;
    }
    const link = event.target.closest(".document-index a, .document-space-overview a");
    if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    if (link.hash === location.hash) {
      event.preventDefault();
      focusDocumentReader();
    } else documents.focusHash = link.hash;
  });
  $("workspace-documents").addEventListener("change", (event) => {
    if (!event.target.matches("[data-document-select]") || !event.target.value) return;
    documents.focusHash = `#documents/${encodeURIComponent(event.target.value)}`;
    location.hash = documents.focusHash;
  });

  document.addEventListener("visibilitychange", () => {
    if (homeTimer && !document.hidden && !$("overview").hidden) loadHome(false);
  });

  return {
    show(view, hash, legacyData, force = false) {
      if (view !== "home") window.ResearchFrontier?.stopHome();
      clearInterval(homeTimer);
      homeTimer = null;
      const frame = $("workspace-documents").querySelector(".document-live iframe");
      if (view !== "documents" && frame) {
        frame.remove();
        documents.rendered = null;
      }
      if (view === "home") homeTimer = setInterval(() => { if (!document.hidden) loadHome(false); }, 60_000);
      if (documents.focusHash !== `#${hash}`) documents.focusHash = null;
      if (view === 'data-platform' && hash === 'resource-review') return window.ResourceReview.show();
      if (view === "data-platform" && !legacyData) return showLibrary(hash, force);
      if (view === "documents") {
        const selection = hash.slice("documents/".length);
        if (!selection && ["#documents", "#documents/"].includes(location.hash)) {
          history.replaceState(history.state, "", "#documents/wwm-wiki");
        }
        try { documents.selected = decodeURIComponent(selection); } catch { documents.selected = null; }
        return loadDocuments(force);
      }
      if (view === "home") return loadHome(force);
    },
    clear() {
      for (const panel of [library, documents, ...Object.values(homeCards)]) { panel.request?.abort(); panel.request = null; }
      library.data = documents.data = null;
      documents.focusHash = documents.rendered = null;
      documents.expanded.clear();
      clearInterval(homeTimer);
      homeTimer = null;
      for (const label of document.querySelectorAll("[data-library-count]")) label.textContent = "";
      for (const id of ["library-categories", "library-subcategories", "library-results", "workspace-documents", "library-dialog-content", "dataset-detail"]) $(id).replaceChildren();
      if ($("library-dialog").open) $("library-dialog").close();
      $("library-pager").hidden = true;
      selectedUpdate = "";
      for (const card of Object.values(homeCards)) card.updates = [];
      for (const card of Object.values(homeCards)) {
        card.markup = "";
        card.next = 0;
        if (card.host) $(card.host).innerHTML = homeNote("登录后查看。");
        renderCardHero(card, "<p>登录后查看。</p>");
      }
      window.ResearchFrontier?.clear();
      $("home-frontier").replaceChildren();
      $("library-status").textContent = "登录后查看资料目录。";
      $("documents-status").textContent = "登录后查看文档中心。";
    },
  };
};
