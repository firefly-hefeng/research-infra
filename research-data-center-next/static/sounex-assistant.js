"use strict";

(() => {
  const dialog = document.getElementById("sounex-dialog");
  const open = document.getElementById("sounex-open");
  const question = document.getElementById("sounex-question");
  const form = document.getElementById("sounex-form");
  const send = document.getElementById("sounex-send");
  const status = document.getElementById("sounex-status");
  const log = document.getElementById("sounex-log");
  const examples = document.getElementById("sounex-examples");
  const history = [];
  let request = null;

  function updateSend() {
    send.disabled = Boolean(request) || !question.value.trim();
  }

  function scrollToLatest() {
    const scroll = log.parentElement;
    scroll.scrollTop = scroll.scrollHeight;
  }

  function message(label, content, className) {
    const row = document.createElement("article");
    row.className = "sounex-message " + className;
    const author = document.createElement("strong");
    author.textContent = label;
    const body = document.createElement("p");
    body.textContent = content;
    row.append(author, body);
    log.append(row);
    return row;
  }

  function sourceURL(value) {
    if (typeof value !== "string") return null;
    const raw = value.trim();
    if (!raw || raw.startsWith("//") || /[\\\u0000-\u001f\u007f]/.test(raw)) return null;
    try {
      const url = new URL(raw, window.location.origin + "/");
      const absolute = /^[a-z][a-z\d+.-]*:/i.test(raw);
      if (url.origin !== window.location.origin || url.username || url.password ||
          (absolute && url.protocol !== "https:")) return null;
      return url.href;
    } catch {
      return null;
    }
  }

  function appendSources(row, items) {
    if (!Array.isArray(items)) return;
    const list = document.createElement("ul");
    const seen = new Set();
    for (const source of items) {
      const href = sourceURL(source?.url);
      if (!href || seen.has(href) || typeof source?.title !== "string" || !source.title.trim()) continue;
      seen.add(href);
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = href;
      link.textContent = source.title.trim();
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.append(link);
      list.append(item);
    }
    if (!list.children.length) return;
    const label = document.createElement("strong");
    label.textContent = "资料来源";
    const sources = document.createElement("div");
    sources.className = "sounex-sources";
    sources.append(label, list);
    row.append(sources);
  }

  open.addEventListener("click", () => {
    if (!dialog.open) dialog.showModal();
    question.focus();
    scrollToLatest();
  });
  document.getElementById("sounex-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => open.focus());
  function clearConversation() {
    request?.abort();
    request = null;
    history.length = 0;
    log.replaceChildren();
    examples.hidden = false;
    question.value = "";
    question.readOnly = false;
    status.textContent = "";
    updateSend();
  }
  document.addEventListener("platform-session-expired", () => {
    clearConversation();
    if (dialog.open) dialog.close();
  });
  examples.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    question.value = button.textContent;
    updateSend();
    question.focus();
  });
  question.addEventListener("input", updateSend);
  question.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      if (!send.disabled) form.requestSubmit();
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = question.value.trim();
    if (!text || request) return;
    const controller = new AbortController();
    request = controller;
    question.readOnly = true;
    question.value = "";
    updateSend();
    examples.hidden = true;
    status.classList.remove("sounex-error");
    status.textContent = "正在查询团队资料…";
    const asked = message("你", text, "sounex-user");
    scrollToLatest();
    try {
      const response = await fetch("/api/sounex-assistant", {
        method: "POST",
        signal: controller.signal,
        credentials: "same-origin",
        redirect: "error",
        headers: {"Content-Type": "application/json", "Accept": "application/json"},
        body: JSON.stringify({question: text, history})
      });
      const data = await response.json().catch(() => null);
      if (controller.signal.aborted) return;
      if (!response.ok) {
        if (response.status === 401) {
          clearConversation();
          status.classList.add("sounex-error");
          status.textContent = "登录已过期，请重新登录平台。";
          return;
        }
        const detail = typeof data?.error === "string" && data.error.trim();
        const hint = response.status === 403
          ? "请重新登录平台后再试。" : "暂时无法获取回答，请稍后重试。";
        throw new Error(detail || hint);
      }
      if (typeof data?.answer !== "string" || !data.answer.trim()) {
        throw new Error("未收到有效回答，请重试。");
      }
      const reply = message("Sounex 小助手", data.answer, "sounex-reply");
      appendSources(reply, data.sources);
      history.push({role: "user", content: text}, {role: "assistant", content: Array.from(data.answer).slice(0, 1000).join("")});
      if (history.length > 6) history.splice(0, 2);
      status.textContent = "";
    } catch (error) {
      if (controller.signal.aborted) return;
      asked.remove();
      examples.hidden = history.length > 0;
      question.value = text;
      status.classList.add("sounex-error");
      status.textContent = error instanceof TypeError ? "连接失败，请检查网络后重试。" : error.message;
    } finally {
      if (request === controller) {
        request = null;
        question.readOnly = false;
        updateSend();
        if (dialog.open) {
          scrollToLatest();
          if (document.activeElement === send || document.activeElement === dialog) question.focus();
        }
      }
    }
  });
})();
