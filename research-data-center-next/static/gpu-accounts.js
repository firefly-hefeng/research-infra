"use strict";
(() => {
  const readableStatuses = new Set(["online", "partial"]);
  const compareNames = new Intl.Collator("zh-CN", {numeric: true}).compare;
  const timestamp = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", dateStyle: "short", timeStyle: "short",
  });

  function isCurrent(server) {
    return server.stale === false && readableStatuses.has(server.status)
      && Number.isFinite(Date.parse(server.last_success_at || server.observed_at));
  }

  function gpuActivity(gpu) {
    // A high engine counter without any compute memory or process is inconclusive.
    if (gpu.utilization_percent >= 90 && gpu.memory_used_bytes === 0
        && Array.isArray(gpu.processes) && gpu.processes.length === 0 && gpu.processes_omitted === 0) return "unknown";
    if (gpu.processes?.length || gpu.processes_omitted > 0 || gpu.memory_used_bytes > 0 || gpu.utilization_percent > 0) return "busy";
    if (Array.isArray(gpu.processes) && gpu.processes_omitted === 0 && gpu.memory_used_bytes === 0 && gpu.utilization_percent === 0) return "idle";
    return "unknown";
  }

  function clusterSummary(servers) {
    const current = servers.filter(server => isCurrent(server) && Array.isArray(server.gpus));
    const cluster = {nodes: current.length, cards: 0, idle: 0, unknown: 0, processes: 0,
      memoryCards: 0, used: 0, capacity: 0, incompleteProcesses: current.length < servers.length};
    for (const node of current) {
      const pids = new Set();
      for (const gpu of node.gpus) {
        cluster.cards++;
        const activity = gpuActivity(gpu);
        if (activity === "idle") cluster.idle++;
        if (activity === "unknown") cluster.unknown++;
        if (Number.isFinite(gpu.memory_used_bytes) && gpu.memory_used_bytes >= 0
            && Number.isFinite(gpu.memory_total_bytes) && gpu.memory_total_bytes > 0
            && gpu.memory_used_bytes <= gpu.memory_total_bytes) {
          cluster.used += gpu.memory_used_bytes;
          cluster.capacity += gpu.memory_total_bytes;
          cluster.memoryCards++;
        }
        if (!Array.isArray(gpu.processes) || gpu.processes_omitted !== 0) cluster.incompleteProcesses = true;
        for (const proc of gpu.processes || []) {
          if (Number.isInteger(proc.pid) && proc.pid > 0) pids.add(proc.pid);
          else cluster.incompleteProcesses = true;
        }
      }
      cluster.processes += pids.size;
    }
    return cluster;
  }

  function bytes(value) {
    if (!Number.isFinite(value) || value < 0) return "未记录";
    if (value === 0) return "0 B";
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    const unit = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1);
    return `${Number((value / 1024 ** unit).toFixed(1))} ${units[unit]}`;
  }

  function summarize(snapshot) {
    const live = new Map();
    const nodes = [];
    const retained = [];
    let currentCards = 0, currentRead = 0, currentOmitted = 0;
    for (const server of snapshot.servers || []) {
      const observed = Date.parse(server.last_success_at || server.observed_at);
      const when = Number.isFinite(observed) ? timestamp.format(observed) : "";
      const current = isCurrent(server);
      const accounts = current ? live : new Map();
      const node = {
        id: server.id, name: server.name || server.id, status: server.status, current, when,
        cards: Array.isArray(server.gpus) ? server.gpus.length : null, read: 0, omitted: 0, unknownCoverage: 0,
      };

      for (const gpu of server.gpus || []) {
        if (!Array.isArray(gpu.processes)) continue;
        node.read++;
        if (Number.isInteger(gpu.processes_omitted) && gpu.processes_omitted >= 0) node.omitted += gpu.processes_omitted;
        else node.unknownCoverage++;
        const card = JSON.stringify([server.id, gpu.uuid || gpu.index]);
        const processes = new Map();
        for (const process of gpu.processes) {
          const previous = processes.get(process.pid);
          if (!previous || (previous.user === process.user && previous.used_memory_bytes == null
              && Number.isFinite(process.used_memory_bytes))) {
            processes.set(process.pid, process);
          }
        }
        for (const process of processes.values()) {
          const user = (process.user || "").trim();
          const machineScoped = !user || /^\d+$/.test(user);
          const key = JSON.stringify(machineScoped ? [server.id, user] : [user]);
          if (!accounts.has(key)) {
            const name = machineScoped ? `${user ? "UID " + user : "未识别账号"} · ${node.name}` : user;
            accounts.set(key, {
              key, name, identified: Boolean(user), cards: new Set(), pids: new Set(),
              tasks: [], memory: 0, memoryKnown: 0,
            });
          }
          const account = accounts.get(key);
          account.cards.add(card);
          account.pids.add(JSON.stringify([server.id, process.pid]));
          const used = process.used_memory_bytes;
          if (Number.isFinite(used) && used >= 0) {
            account.memory += used;
            account.memoryKnown++;
          }
          account.tasks.push({server: node.name, index: gpu.index, model: gpu.name, process});
        }
      }
      nodes.push(node);
      if (current) {
        currentCards += node.cards || 0;
        currentRead += node.read;
        currentOmitted += node.omitted;
      } else if (accounts.size) {
        retained.push({node, rows: sortedRows(accounts)});
      }
    }
    return {rows: sortedRows(live), nodes, retained, currentCards, currentRead, currentOmitted};
  }

  function sortedRows(accounts) {
    return [...accounts.values()].sort((a, b) => b.memory - a.memory
      || Number(b.memoryKnown > 0) - Number(a.memoryKnown > 0) || compareNames(a.name, b.name));
  }

  function el(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function nodeSummary(node) {
    let coverage;
    if (node.cards === null) coverage = "无 GPU 快照";
    else if (!node.cards) coverage = "未报告 GPU";
    else if (!node.read) coverage = `${node.cards} 张卡均无进程清单`;
    else coverage = `已获取 ${node.read}/${node.cards} 张卡的进程清单`;
    if (node.omitted) coverage += `，另有 ${node.omitted} 条进程记录未展开`;
    if (node.unknownCoverage) coverage += `，${node.unknownCoverage} 张卡缺少遗漏统计`;
    const state = node.status === "unreachable" ? "不可达" : node.status === "not_configured" ? "未配置"
      : !node.current ? "快照已过期" : node.status === "partial" ? "部分指标可读" : "近期快照";
    return `${state} · ${coverage}${node.when ? " · " + node.when : ""}`;
  }

  function taskTable(account) {
    const wrapper = el("div", undefined, "gpu-account-tasks");
    const table = el("table");
    table.setAttribute("aria-label", account.name + "的 GPU 进程");
    const labels = table.createTHead().insertRow();
    for (const label of ["服务器", "GPU", "任务", "PID", "进程显存"]) {
      const cell = el("th", label);
      cell.scope = "col";
      labels.append(cell);
    }
    const body = table.createTBody();
    for (const task of account.tasks) {
      const {process} = task;
      const tr = body.insertRow();
      tr.insertCell().textContent = task.server;
      const gpu = tr.insertCell();
      gpu.append(el("strong", "GPU " + task.index));
      if (task.model) gpu.append(el("small", task.model));
      const job = tr.insertCell();
      job.append(el("strong", process.job || process.process || "未记录"));
      if (process.job && process.process && process.job !== process.process) job.append(el("small", process.process));
      tr.insertCell().textContent = String(process.pid);
      tr.insertCell().textContent = bytes(process.used_memory_bytes);
    }
    wrapper.append(table);
    return wrapper;
  }

  function accountRows(rows, scope, open) {
    const fragment = document.createDocumentFragment();
    const columns = el("div", undefined, "gpu-account-columns");
    columns.setAttribute("aria-hidden", "true");
    for (const label of ["成员账号", "占用 GPU", "已观测显存", "所在节点", "当前任务"]) columns.append(el("span", label));
    fragment.append(columns);
    const largest = rows[0].memory;
    for (const account of rows) {
      const row = el("details", undefined, "gpu-account-row");
      row.dataset.accountKey = JSON.stringify([scope, account.key]);
      const summary = el("summary");
      const known = account.memoryKnown > 0;
      const partial = known && account.memoryKnown < account.tasks.length;
      const memory = el("span", known ? (partial ? "≥ " : "") + bytes(account.memory) : "未记录", "gpu-account-memory");
      if (known && largest > 0) {
        const meter = el("meter");
        meter.max = largest;
        meter.value = account.memory;
        meter.setAttribute("aria-hidden", "true");
        memory.append(meter);
      }
      const servers = [...new Set(account.tasks.map(task => task.server))].join("、");
      const jobs = [...new Set(account.tasks.map(({process}) => process.job || process.process).filter(Boolean))];
      const tasks = el("span", jobs[0] || "未记录", "account-jobs");
      tasks.append(el("small", account.pids.size + " 个进程"));
      summary.append(el("strong", account.name), el("span", account.cards.size + " 张卡"), memory, el("span", servers, "account-nodes"), tasks);
      row.append(summary);
      // Restore expanded content before insertion so a refresh preserves the reading position.
      if (open.has(row.dataset.accountKey)) {
        row.open = true;
        row.append(taskTable(account));
      }
      row.addEventListener("toggle", () => {
        if (row.open && !row.querySelector(".gpu-account-tasks")) row.append(taskTable(account));
      });
      fragment.append(row);
    }
    return fragment;
  }

  function render(host, snapshot) {
    const oldDetails = [...host.querySelectorAll("details[data-account-key]")];
    const open = new Set(oldDetails.filter(row => row.open).map(row => row.dataset.accountKey));
    const active = oldDetails.find(row => row.firstElementChild === document.activeElement)?.dataset.accountKey;
    const {rows, nodes, retained, currentCards, currentRead, currentOmitted} = summarize(snapshot);
    const fragment = document.createDocumentFragment();
    if (rows.length) {
      const count = rows.filter(row => row.identified).length;
      fragment.append(el("p", `已观测 ${count} 个账号 · 已取得 ${currentRead}/${currentCards} 张卡的进程清单。条长相对于表内最高显存。`, "gpu-account-coverage"));
      fragment.append(accountRows(rows, "current", open));
    } else {
      const text = currentRead ? `已读取 ${currentRead}/${currentCards} 张卡的进程清单，未取得可列出的账号记录。`
        : "暂无近期 GPU 进程清单，无法判断账号占用。";
      fragment.append(el("p", text, "gpu-account-empty"));
    }
    if (currentOmitted) fragment.append(el("p", `另有 ${currentOmitted} 条观察记录未纳入账号统计。`, "gpu-account-coverage"));
    if (nodes.length) {
      const list = el("ul", undefined, "gpu-account-nodes");
      list.setAttribute("aria-label", "各服务器的进程采集情况");
      for (const node of nodes) {
        const item = el("li");
        item.dataset.state = node.current && node.cards > 0 && node.read === node.cards && !node.omitted && !node.unknownCoverage
          ? "observed" : "partial";
        item.append(el("strong", node.name), el("span", nodeSummary(node)));
        list.append(item);
      }
      fragment.append(list);
    }
    if (retained.length) {
      const archive = el("details", undefined, "gpu-account-archive");
      archive.dataset.accountKey = "archive";
      archive.open = open.has("archive");
      archive.append(el("summary", "查看过期快照的账号记录"));
      archive.append(el("p", "按服务器分别展示上次采样，条长相对于该机快照中的最高账号显存。", "gpu-account-coverage"));
      for (const {node, rows: previous} of retained) {
        archive.append(el("h4", `${node.name} · ${node.when || "采样时间未记录"}`));
        archive.append(accountRows(previous, node.id, open));
      }
      fragment.append(archive);
    }
    host.replaceChildren(fragment);
    if (active) {
      const currentDetails = [...host.querySelectorAll("details[data-account-key]")];
      const target = currentDetails.find(row => row.dataset.accountKey === active) || currentDetails[0];
      if (!target) host.tabIndex = -1;
      (target?.firstElementChild || host).focus({preventScroll: true});
    }
  }

  window.GPUAccounts = {summarize, render, isCurrent, gpuActivity, clusterSummary};
})();
