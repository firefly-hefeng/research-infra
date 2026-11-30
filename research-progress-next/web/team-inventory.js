'use strict';

window.teamInventory = (() => {
  const mount = document.getElementById('team-inventory');
  const pageSize = 15;
  let dataRequest, manifestRequest, selected, sheetRequest, offset = 0, query = '';
  let mounted = false, pageGeneration = 0;
  const el = selector => mount.querySelector(selector);
  function element(tag, value) {
    const node = document.createElement(tag);
    if (value != null) node.textContent = value;
    return node;
  }

  function build() {
    if (mounted) return;
    mounted = true;
    mount.innerHTML = `
      <header class="inventory-heading"><div class="inventory-heading-title">
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M4 10h16M10 10v9"/></svg>
        <h2 id="inventory-heading" tabindex="-1">科研项目与成果盘点</h2></div>
        <a class="text-link" href="api/team-inventory/workbook" download hidden>下载 Excel 原件 ↓</a></header>
      <p class="inventory-notice" role="status">正在读取工作簿…</p>
      <button class="secondary inventory-retry" type="button" hidden>重新读取工作簿</button>
      <div class="inventory-browser" hidden>
        <nav class="inventory-sheets" aria-label="选择工作表"></nav>
        <div class="inventory-tools">
          <div class="inventory-sheet-info"><h3 class="inventory-sheet-title"></h3><span class="inventory-dimensions"></span>
            <details class="inventory-notes"><summary>工作表说明</summary><p class="inventory-description"></p></details></div>
          <form role="search" class="inventory-search">
            <label><span class="inventory-sr">在当前工作表中搜索</span>
              <input type="search" maxlength="200" placeholder="搜索当前工作表" /></label>
            <button type="submit" class="secondary">查找</button>
          </form>
        </div>
        <div class="inventory-viewport" role="region" aria-label="工作表内容，可横向和纵向滚动" tabindex="0">
          <table class="inventory-table"></table>
        </div>
        <footer class="inventory-pager">
          <div class="inventory-pager-info"><span class="inventory-range" aria-live="polite"></span><small>点行号查看完整记录</small></div>
          <div><button class="secondary inventory-prev" type="button">上一页</button>
            <button class="secondary inventory-next" type="button">下一页</button></div>
        </footer>
      </div>
      <dialog class="inventory-row-dialog" aria-labelledby="inventory-row-title">
        <header><div><p class="inventory-row-sheet"></p><h3 id="inventory-row-title"></h3></div>
          <button type="button" class="secondary" autofocus>关闭</button></header>
        <dl></dl>
      </dialog>`;
    const dialog = el('.inventory-row-dialog');
    dialog.querySelector('button').onclick = () => dialog.close();
    el('.inventory-retry').onclick = () => load(true).catch(() => {});
    el('form').onsubmit = event => {
      event.preventDefault();
      query = el('input').value.trim();
      readPage(0);
    };
    el('input').addEventListener('input', () => {
      if (!el('input').value && query) {
        query = '';
        readPage(0);
      }
    });
    el('.inventory-prev').onclick = () => readPage(Math.max(0, offset - pageSize));
    el('.inventory-next').onclick = () => readPage(offset + pageSize);
  }

  function choose(sheet, targetRow = null) {
    selected = sheet;
    el('input').value = query = '';
    el('.inventory-sheet-title').textContent = sheet.name;
    el('.inventory-dimensions').textContent = sheet.count.toLocaleString() + ' 行 · ' + sheet.columns.length + ' 列';
    el('.inventory-notes').open = false;
    el('.inventory-notes').hidden = !sheet.description;
    el('.inventory-description').textContent = sheet.description || '';
    el('.inventory-sheets').querySelectorAll('button').forEach(button => {
      button.setAttribute('aria-pressed', String(Number(button.dataset.sheet) === sheet.index));
    });
    return readPage(0, targetRow);
  }

  function openRecord(row, columns) {
    const dialog = el('.inventory-row-dialog');
    el('.inventory-row-sheet').textContent = selected.name;
    el('#inventory-row-title').textContent = '原表第 ' + row.number + ' 行';
    const fields = document.createDocumentFragment();
    columns.forEach((label, i) => {
      const pair = element('div');
      const value = row.values[i];
      pair.append(element('dt', label), element('dd', value == null || value === '' ? '—' : value));
      fields.append(pair);
    });
    dialog.querySelector('dl').replaceChildren(fields);
    dialog.showModal();
  }

  function drawRows(page, targetRow) {
    const table = el('table');
    table.replaceChildren();
    table.setAttribute('aria-label', selected.name);
    const head = table.createTHead().insertRow();
    ['行号', ...page.columns].forEach((col, i) => {
      const cell = element('th', col);
      cell.scope = 'col';
      if (i && /说明|概述|证据|目标|结论|实验|进展|问题|下一步|限制|摘要|来源路径|用途|内容|成果|描述/.test(col)) cell.className = 'inventory-wide';
      head.append(cell);
    });
    const body = table.createTBody();
    for (const row of page.rows) {
      const tr = body.insertRow();
      const number = element('th');
      number.scope = 'row';
      const open = element('button', row.number);
      open.type = 'button';
      open.setAttribute('aria-label', '查看原表第 ' + row.number + ' 行完整记录');
      open.setAttribute('aria-haspopup', 'dialog');
      open.onclick = () => openRecord(row, page.columns);
      number.append(open);
      tr.append(number);
      for (const value of row.values) {
        const cell = tr.insertCell();
        cell.append(element('span', value));
      }
      if (row.number === targetRow) {
        tr.className = 'inventory-target';
        tr.setAttribute('aria-label', '来源行 ' + targetRow);
      }
    }
    if (!page.rows.length) {
      const cell = body.insertRow().insertCell();
      cell.colSpan = head.cells.length;
      cell.className = 'inventory-empty';
      cell.textContent = query ? '当前工作表没有匹配记录。' : '这张工作表暂无数据。';
    }
  }

  async function readPage(start, targetRow = null) {
    sheetRequest?.abort();
    sheetRequest = new AbortController();
    const turn = ++pageGeneration;
    const params = new URLSearchParams({offset: start, limit: pageSize});
    if (query) params.set('q', query);
    if (targetRow != null) params.set('row', targetRow);
    const viewport = el('.inventory-viewport');
    viewport.setAttribute('aria-busy', 'true');
    el('table').replaceChildren();
    el('.inventory-range').textContent = '正在读取…';
    el('.inventory-prev').disabled = el('.inventory-next').disabled = true;
    try {
      const page = await api('/api/team-inventory/sheets/' + selected.index + '?' + params, {signal:sheetRequest.signal});
      if (turn !== pageGeneration) return;
      offset = page.offset;
      drawRows(page, targetRow);
      viewport.scrollTop = viewport.scrollLeft = 0;
      el('.inventory-prev').disabled = offset === 0;
      el('.inventory-next').disabled = offset + page.rows.length >= page.total;
      const range = page.rows.length ? `第 ${offset + 1}–${offset + page.rows.length} 条 · ` : '';
      el('.inventory-range').textContent = range + (query ? '匹配 ' : '共 ') + page.total + ' 条';
      if (targetRow != null) {
        const target = el('.inventory-target');
        if (target) {
          // Scroll inside the table, keeping the sheet name and source controls visible.
          viewport.scrollTop = target.getBoundingClientRect().top - viewport.getBoundingClientRect().top - el('thead').offsetHeight;
        }
      }
    } catch (error) {
      if (turn !== pageGeneration || error.name === 'AbortError') return;
      el('.inventory-range').textContent = '工作表读取失败。' + error.message;
      const retry = element('button', '重试');
      retry.type = 'button';
      retry.className = 'text-link';
      retry.onclick = () => readPage(start, targetRow);
      el('.inventory-range').append(' ', retry);
    } finally {
      if (turn === pageGeneration) viewport.removeAttribute('aria-busy');
    }
  }

  function manifest(force = false) {
    if (!dataRequest || force) {
      const next = api('/api/team-inventory').catch(error => {
        if (dataRequest === next) dataRequest = null;
        throw error;
      });
      dataRequest = next;
    }
    return dataRequest;
  }

  function load(force = false) {
    if (!mount) return Promise.reject(new Error('找不到盘点表。'));
    if (manifestRequest && !force) return manifestRequest;
    build();
    const request = manifest(force).then(data => {
      if (manifestRequest !== request) return data;
      if (!Array.isArray(data.sheets) || !data.sheets.length) throw new Error('工作簿中没有可展示的工作表。');
      const tabs = el('.inventory-sheets');
      tabs.replaceChildren();
      for (const sheet of data.sheets) {
        const button = element('button', sheet.name);
        button.type = 'button';
        button.dataset.sheet = sheet.index;
        button.onclick = () => choose(sheet);
        tabs.append(button);
      }
      el('.inventory-notice').hidden = el('.inventory-retry').hidden = true;
      el('header a').download = data.filename;
      el('.inventory-browser').hidden = el('header a').hidden = false;
      const preferred = data.sheets.find(s => s.index === selected?.index)
        || data.sheets.find(s => s.name.includes('项目总表')) || data.sheets[0];
      choose(preferred);
      window.dispatchEvent(new CustomEvent('team-inventory-loaded', {detail: data}));
      return data;
    }).catch(error => {
      if (manifestRequest === request) {
        manifestRequest = null;
        ++pageGeneration;
        sheetRequest?.abort();
        el('.inventory-browser').hidden = el('header a').hidden = true;
        el('.inventory-notice').hidden = el('.inventory-retry').hidden = false;
        el('.inventory-notice').textContent = '无法读取盘点原表。' + error.message;
      }
      throw error;
    });
    manifestRequest = request;
    return request;
  }

  async function showRow(sheetIndex, row) {
    const data = await load();
    const sheet = data.sheets.find(s => s.index === Number(sheetIndex));
    if (!sheet) return;
    await choose(sheet, Number(row));
    el('h2').focus({preventScroll:true});
    mount.scrollIntoView({block:'start'});
  }
  function onTeam() {
    if (!mount) return;
    if (['', 'team'].includes(location.hash.slice(1).split('?')[0])) load().catch(() => {});
    else if (el('dialog[open]')) el('dialog').close();
  }
  document.addEventListener('DOMContentLoaded', onTeam);
  window.addEventListener('hashchange', onTeam);
  return {load, manifest, showRow};
})();
