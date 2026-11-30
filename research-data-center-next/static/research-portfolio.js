const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const icon = (name) => `<svg class="icon" aria-hidden="true"><use href="#i-${escape(name)}"/></svg>`;
const textList = (value) => Array.isArray(value) ? value.filter((entry) => typeof entry === "string" && entry.trim()) : [];
const dateText = (value) => {
  if (!value) return "未记录";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
};
const sizeText = (value) => {
  if (!known(value) || !Number.isFinite(Number(value)) || Number(value) < 0) return "未记录";
  let size = Number(value), unit = 0;
  const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit += 1; }
  return `${size.toLocaleString("zh-CN", { maximumFractionDigits: unit ? 2 : 0 })} ${units[unit]}`;
};
const safeURL = (value) => {
  if (typeof value !== "string" || !value.trim()) return null;
  try {
    const url = new URL(value, window.location.origin);
    return ["http:", "https:"].includes(url.protocol) ? url.href : null;
  } catch { return null; }
};
const metricValue = (value) => typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
const known = (value) => value !== null && value !== undefined && value !== "";

function academicReport(report) {
  const value = report || {};
  const effects = Array.isArray(value.core_effects) ? value.core_effects : [];
  const roles = Array.isArray(value.partner_roles) ? value.partner_roles : [];
  const outcomes = Array.isArray(value.outcomes) ? value.outcomes : [];
  return `<div class="academic-question"><span>RESEARCH QUESTION / 研究问题</span><p>${escape(value.question)}</p></div>
    <div class="academic-method-grid"><section><h5><span>01</span>方法路线</h5><ol class="academic-numbered-list">${textList(value.methods).map((item) => `<li>${escape(item)}</li>`).join("")}</ol></section><section><h5><span>02</span>核心效果</h5><div class="academic-effects">${effects.length ? effects.map((item) => `<div><strong>${escape(item.label)}</strong><p>${escape(item.detail)}</p><small>${escape(item.evidence)}</small></div>`).join("") : '<p class="academic-empty">尚无已核实核心效果；当前只展示研究设计。</p>'}</div></section></div>
    <section class="academic-contributions"><h5><span>03</span>学术贡献</h5><ul>${textList(value.contributions).map((item) => `<li>${escape(item)}</li>`).join("")}</ul></section>
    <div class="academic-translation-grid"><section><h5><span>04</span>合作角色</h5>${roles.map((item) => `<div class="academic-role"><strong>${escape(item.organization)}</strong><span>${escape(item.role)}</span><p>${escape(item.detail)}</p></div>`).join("")}</section><section><h5><span>05</span>落地效果</h5>${outcomes.map((item) => `<div class="academic-outcome"><span>${escape(item.status)}</span><strong>${escape(item.label)}</strong><p>${escape(item.detail)}</p></div>`).join("")}</section></div>
    <div class="academic-boundaries"><p><strong>研究边界</strong>${escape(value.limitations)}</p><p><strong>下一步</strong>${escape(value.next_step)}</p></div>`;
}

function researchModelCard(model, index) {
  const metrics = Array.isArray(model.metrics) ? model.metrics : [];
  const paths = Array.isArray(model.artifact_paths) ? model.artifact_paths : [];
  const components = textList(model.components);
  const io = model.interface || {};
  const code = model.code || {};
  const download = code.url ? safeURL(code.url) : null;
  return `<article class="research-model-card${model.recommended ? " is-primary" : ""}">
    <div class="research-model-heading"><div><span class="platform-number">PROJECT ${String(index + 1).padStart(2, "0")} · ${escape(model.task)}</span><h4>${escape(model.name)}</h4></div><span class="research-status" data-status="${escape(model.status)}">${escape(model.status_label)}</span></div>
    <p class="research-model-summary">${escape(model.summary)}</p>
    <div class="research-metrics">${metrics.map((metric) => `<div><span>${escape(metric.label)}</span><strong>${escape(metric.display)}</strong><small>${escape(metric.scope)}</small></div>`).join("")}</div>
    ${academicReport(model.report)}
    <p class="research-validation">${icon("shield")}<span>${escape(model.validation)}</span></p>
    <details class="research-details"><summary>模型位置与组成 <span aria-hidden="true">＋</span></summary><div class="research-detail-content"><div class="research-paths">${paths.map((item) => `<div><span>${escape(item.label)}</span><code>${escape(item.path)}</code><button class="icon-button" type="button" data-copy-research-path="${escape(item.path)}" aria-label="复制${escape(item.label)}路径">${icon("copy")}</button></div>`).join("")}</div><div class="resource-task-labels">${components.map((item) => `<span>${escape(item)}</span>`).join("")}</div></div></details>
    <details class="research-details research-interface"><summary>基础模型接口 <span>${escape(io.availability || "接口说明")}</span></summary><div class="research-detail-content"><dl><div><dt>输入</dt><dd>${escape(io.input)}</dd></div><div><dt>输出</dt><dd>${escape(io.output)}</dd></div><div><dt>入口</dt><dd><code>${escape(io.entrypoint)}</code></dd></div></dl><p>${escape(io.notes)}</p>${download ? `<a class="button button-secondary" href="${escape(download)}" download>${icon("download")}${escape(code.label || "下载代码")}</a><small class="research-code-hash">ZIP ${escape(sizeText(code.bytes))} · SHA-256 ${escape(String(code.sha256 || "").slice(0, 12))}…</small>` : ""}</div></details>
  </article>`;
}

function researchTrackCard(track) {
  const stateLabels = { done: "已有进展", blocked: "当前阻塞", planned: "方案规划" };
  return `<article class="research-track" data-status="${escape(track.status)}"><div class="research-track-heading"><div><span class="research-status" data-status="${escape(track.status)}">${escape(track.status_label)}</span><h4>${escape(track.name)}</h4></div><button class="icon-button" type="button" data-copy-research-path="${escape(track.path)}" aria-label="复制${escape(track.name)}开发路径">${icon("copy")}</button></div><p class="research-track-intro">${escape(track.summary)}</p><code class="research-track-path">${escape(track.path)}</code>${academicReport(track.report)}<ol class="research-milestones">${(track.milestones || []).map((item) => `<li data-state="${escape(item.state)}"><span>${escape(stateLabels[item.state] || item.state)}</span><div><strong>${escape(item.label)}</strong><p>${escape(item.detail)}</p></div></li>`).join("")}</ol></article>`;
}

function renderDiseasePortfolio(models, tracks) {
  const groups = [
    { id: "mood", label: "抑郁与情绪健康", tasks: { "depression-severity": "访谈与语音严重度", "text-severity": "中文文本严重度", "daily-text-risk": "日常文本风险" } },
    { id: "emotion", label: "情绪与副语言表达", tasks: { "voice-emotion": "声音情绪识别" } },
    { id: "cross-disease", label: "跨疾病与通用表征", tasks: { "universal-encoder": "通用疾病声音 Encoder" } },
  ];
  const items = [...models, ...tracks].sort((a, b) => (a.sort_order || 999) - (b.sort_order || 999));
  return groups.map((group, groupIndex) => {
    const tasks = Object.entries(group.tasks).map(([taskId, label]) => {
      const matches = items.filter((item) => item.disease_category === group.id && item.task_category === taskId);
      if (!matches.length) return "";
      return `<section class="disease-task"><h4><span>${String(groupIndex + 1).padStart(2, "0")}.${Object.keys(group.tasks).indexOf(taskId) + 1}</span>${label}<small>${matches.length} 项</small></h4><div class="disease-task-content">${matches.map((item) => item.status === "candidate" || item.status === "research_plan" ? researchTrackCard(item) : researchModelCard(item, item.sort_order || 0)).join("")}</div></section>`;
    }).join("");
    return `<details class="disease-group" open><summary><span>${String(groupIndex + 1).padStart(2, "0")}</span><strong>${group.label}</strong><small>展开课题</small></summary><div class="disease-task-list">${tasks}</div></details>`;
  }).join("");
}

function renderResearch(root, data) {
  const $ = (id) => root.getElementById(id);
  const models = Array.isArray(data?.models) ? data.models : [];
  const tracks = Array.isArray(data?.research_tracks) ? data.research_tracks : [];
  const comparison = data?.comparison || {};
  const rows = Array.isArray(comparison.rows) ? comparison.rows : [];
  const maximum = Math.max(...rows.map((row) => metricValue(row.value) ?? 0), 1);
  const brand = data?.brand || {};
  $("research-title").textContent = data?.title || "语音智能与认知健康研究档案";
  $("research-summary").textContent = data?.summary || "关键研究与模型成果。";
  $("research-brand-name").textContent = brand.name || "SOUNEX LAB · 守忆科技";
  $("research-brand-product").textContent = brand.product || "勿忘我 / 心度 Mind°";
  $("research-brand-statement").textContent = brand.statement || "";
  $("research-brand-websites").innerHTML = (brand.websites || []).map((site) => { const url = safeURL(site.url); return url ? `<a href="${escape(url)}" target="_blank" rel="noopener noreferrer">${escape(site.label)}${icon("external")}</a>` : ""; }).join("");
  root.querySelector(".academic-cover-index>strong").textContent = String(models.length + tracks.length).padStart(2, "0");
  $("research-reviewed").textContent = `人工审核快照：${dateText(data?.reviewed_at)} · ${models.length + tracks.length} 项关键课题 · 不包含实时训练状态或公网推理`;
  $("research-models").innerHTML = models.length + tracks.length ? renderDiseasePortfolio(models, tracks) : '<p class="platform-empty">尚未登记研究课题。</p>';
  $("research-comparison-title").textContent = comparison.title || "同协议结果对比";
  $("research-comparison-metric").textContent = `${comparison.metric || "MAE"} · ${comparison.direction || "越低越好"}`;
  $("research-comparison-scope").textContent = comparison.scope || "仅在相同任务与协议下比较。";
  $("research-comparison").innerHTML = rows.map((row) => `<div class="research-bar-row${row.primary ? " is-primary" : ""}"><div><span>${escape(row.label)}</span><strong>${escape(row.display)}</strong></div><div class="research-bar-track" role="img" aria-label="${escape(row.label)} ${escape(comparison.metric || "MAE")} ${escape(row.display)}"><span></span></div></div>`).join("");
  root.querySelectorAll(".research-bar-track > span").forEach((bar, index) => {
    const value = metricValue(rows[index].value) ?? 0;
    bar.style.width = `${Math.max(2, (value / maximum) * 100)}%`;
  });
  $("research-notes").innerHTML = textList(data?.notes).map((note) => `<li>${escape(note)}</li>`).join("");
  $("research-common-root").textContent = data?.common_root || "未记录";
  $("research-impact-grid").innerHTML = (data?.impact || []).map((item) => `<article><span>${escape(item.kind)}</span><strong>${escape(item.value)}</strong><h4>${escape(item.label)}</h4><p>${escape(item.scope)}</p></article>`).join("");
  const groups = [["ethics", "研究伦理已通过", "项目方医学资源材料；不等于模型临床验证"], ["clinical", "紧密联系与医学支持", "合作与联系网络，不推定共同开发"], ["hongkong", "香港合作与联系节点", "保留机构全名和服务边界"], ["academic", "高校科研与人才生态", "联合实验室按原材料口径，不扩写合作层级"]];
  $("research-partner-groups").innerHTML = groups.map(([category, title, note]) => {
    const partners = (data?.partners || []).filter((partner) => partner.category === category);
    return `<section class="research-partner-group" data-category="${category}"><div class="research-partner-group-heading"><h4>${title}</h4><span>${partners.length} 个节点</span><p>${note}</p></div><div class="research-partner-cards">${partners.map((partner) => { const url = safeURL(partner.official_url); const dark = ["zhongda", "ustc"].includes(partner.id); return `<article class="research-partner-card${dark ? " is-dark" : ""}"><div class="research-logo"><img src="${escape(safeURL(partner.logo) || "")}" alt="${escape(partner.name)}标识" loading="eager"></div><div><h5>${escape(partner.name)}</h5><span>${escape(partner.relationship)}</span><p>${escape(partner.note)}</p>${url ? `<a href="${escape(url)}" target="_blank" rel="noopener noreferrer">机构官网${icon("external")}</a>` : ""}</div></article>`; }).join("")}</div></section>`;
  }).join("");
  $("research-source-list").innerHTML = (data?.sources || []).map((source) => { const url = source.url ? safeURL(source.url) : null; return `<article><span>EVIDENCE</span><h4>${escape(source.label)}</h4><p>${escape(source.detail)}</p>${url ? `<a href="${escape(url)}" target="_blank" rel="noopener noreferrer">访问公开来源${icon("external")}</a>` : ""}</article>`; }).join("");
  root.querySelector('[data-research-target="research-tracks-title"]').disabled = !root.querySelector(".research-track");
}

let templateRequest;

async function loadTemplate() {
  const response = await fetch(new URL("./research-portfolio.html", import.meta.url), {
    credentials: "same-origin",
    redirect: "error",
  });
  if (!response.ok) throw new Error("成果页面载入失败");
  const template = document.createElement("template");
  template.innerHTML = await response.text();
  if (!template.content.getElementById("research")) throw new Error("成果页面格式不正确");
  return template;
}

async function copyPath(value, section) {
  if (!value) return "此字段尚未记录";
  try {
    if (window.isSecureContext && navigator.clipboard) {
      await navigator.clipboard.writeText(value);
    } else {
      const field = document.createElement("textarea");
      field.className = "clipboard-fallback";
      field.value = value;
      section.append(field);
      try {
        field.focus({ preventScroll: true });
        field.select();
        if (!document.execCommand("copy")) throw new Error("Clipboard unavailable");
      } finally {
        field.remove();
      }
    }
    return "已复制到剪贴板";
  } catch {
    return "自动复制不可用，请选中文本后复制。";
  }
}

function bindControls(fragment, data) {
  const section = fragment.getElementById("research");
  const feedback = fragment.getElementById("copy-feedback");
  let feedbackTimer;
  section.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.hasAttribute("data-copy-research-root") || button.hasAttribute("data-copy-research-path")) {
      const path = button.dataset.copyResearchPath ?? data.common_root;
      feedback.textContent = await copyPath(path, section);
      feedback.hidden = false;
      clearTimeout(feedbackTimer);
      feedbackTimer = setTimeout(() => { feedback.hidden = true; }, 3500);
      button.focus({ preventScroll: true });
      return;
    }
    const targetId = button.dataset.researchTarget;
    if (!targetId) return;
    // Research tracks now appear under their associated disease groups.
    const target = targetId === "research-tracks-title"
      ? section.querySelector(".research-track")
      : section.getRootNode().getElementById(targetId);
    if (!target) return;
    const group = target.closest("details");
    if (group) group.open = true;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    target.scrollIntoView({ block: "start", behavior: reducedMotion ? "instant" : "smooth" });
  });
}

export async function mountResearch(host, data, { signal } = {}) {
  templateRequest ??= loadTemplate().catch((error) => {
    templateRequest = null;
    throw error;
  });
  const template = await templateRequest;
  signal?.throwIfAborted();
  const fragment = document.importNode(template.content, true);
  renderResearch(fragment, data);
  bindControls(fragment, data);
  const root = host.shadowRoot || host.attachShadow({ mode: "open" });
  root.replaceChildren(fragment);
}
