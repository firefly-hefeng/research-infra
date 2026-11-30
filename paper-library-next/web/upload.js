(() => {
  'use strict';
  let host, dialog, rows = [], busy = false, revision = 0;
  const byId = id => dialog.querySelector('#' + id);
  const limit = 64 * 1024 * 1024;
  const zipLimit = 128 * 1024 * 1024;

  function mount() {
    if (dialog) return;
    dialog = document.createElement('dialog');
    dialog.className = 'paper-upload-dialog';
    dialog.setAttribute('aria-labelledby', 'upload-title');
    dialog.innerHTML = `<form method="dialog"><button aria-label="关闭上传" class="text-button">关闭</button></form>
      <h2 id="upload-title">上传论文</h2>
      <p>选择或拖入 PDF、整个文件夹或 .zip 压缩包。上传后自动归入对应团队研究方向；已有论文也会关联所选专题。</p>
      <div class="upload-pickers"><button type="button" class="secondary" id="pick-pdf">选择 PDF</button><button type="button" class="secondary" id="pick-directory">选择文件夹</button><button type="button" class="secondary" id="pick-zip">上传 ZIP</button></div>
      <input id="input-pdf" type="file" multiple accept=".pdf,application/pdf" hidden>
      <input id="input-directory" type="file" multiple webkitdirectory hidden>
      <input id="input-zip" type="file" accept=".zip,application/zip,application/x-zip-compressed" hidden>
      <label>归入专题<select id="upload-destination"></select></label>
      <div id="upload-topic-fields" hidden><label>专题名称<input id="upload-topic-name" maxlength="70"></label>
      <label>收录范围<textarea id="upload-scope" rows="2" maxlength="500" placeholder="描述这个专题收录哪些研究？AI 将据此自动提炼精读问题"></textarea></label></div>
      <div class="upload-options">
        <label class="pc-check"><input id="upload-star" type="checkbox"><span>上传后同时推荐给团队（★ Star）</span></label>
        <div id="upload-note-row" hidden><label>推荐理由（选填）<input id="upload-note" maxlength="140" placeholder="一句话说明这篇文献值得关注的原因"></label></div>
        <label class="pc-check"><input id="upload-restricted" type="checkbox"><span>原件仅限阅（不勾选则默认团队成员可在线阅读）</span></label>
      </div>
      <ul id="upload-file-list"></ul><p id="upload-status" role="status"></p>
      <button type="button" id="upload-submit" class="primary" disabled>确认导入</button>`;
    document.body.append(dialog);
    byId('pick-pdf').onclick = () => byId('input-pdf').click();
    byId('pick-directory').onclick = () => byId('input-directory').click();
    byId('pick-zip').onclick = () => byId('input-zip').click();
    for (const key of ['pdf', 'directory', 'zip']) byId('input-' + key).onchange = event => preview([...event.target.files], key === 'directory');
    byId('upload-destination').onchange = destinationChanged;
    byId('upload-star').onchange = () => { byId('upload-note-row').hidden = !byId('upload-star').checked; };
    byId('upload-submit').onclick = submit;
    dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
  }

  function destinationChanged() {
    byId('upload-topic-fields').hidden = byId('upload-destination').value !== 'new';
  }
  function list() {
    const entries = rows.map(row => {
      const li = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = row.path || row.file.webkitRelativePath || row.file.name;
      const status = document.createElement('small');
      status.textContent = row.message;
      li.append(label, status);
      return li;
    });
    byId('upload-file-list').replaceChildren(...entries);
  }
  async function preview(files, directory, paths = new Map(), directoryName = '') {
    const nonce = ++revision;
    rows = [];
    byId('upload-submit').disabled = true;
    const known = new Set(host.getPapers().map(p => p.id));
    if (!byId('upload-destination').value) {
      if (directory && files.length) {
        byId('upload-destination').value = 'new';
        byId('upload-topic-name').value = directoryName || files[0].webkitRelativePath.split('/')[0];
        destinationChanged();
      } else if (files.length === 1 && /\.zip$/i.test(files[0].name)) {
        byId('upload-destination').value = 'new';
        byId('upload-topic-name').value = files[0].name.replace(/\.zip$/i, '');
        destinationChanged();
      }
    }
    byId('upload-status').textContent = '正在核对文件…';
    for (const file of files) {
      if (nonce !== revision) return;
      const isZip = /\.zip$/i.test(file.name);
      const isPdf = /\.pdf$/i.test(file.name);
      const row = {file, isZip, path: paths.get(file), state: 'pending', message: isZip ? 'ZIP 压缩包 · 待解压导入' : '待导入'};
      if (!isPdf && !isZip) {
        row.state = 'skip'; row.message = '已跳过（仅支持 PDF 或 .zip 压缩包）';
      } else if (!file.size || (isPdf && file.size > limit) || (isZip && file.size > zipLimit)) {
        row.state = 'skip'; row.message = isZip ? '已跳过（ZIP 须在 128 MiB 以内且非空）' : '已跳过（PDF 须在 64 MiB 以内且非空）';
      } else if (isPdf && window.crypto?.subtle) {
        try {
          const hash = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
          if (nonce !== revision) return;
          const id = [...new Uint8Array(hash)].map(x => x.toString(16).padStart(2,'0')).join('');
          row.message = known.has(id) ? '已有内容，将复用原件' : '新增 PDF';
          known.add(id);
        } catch { row.message = '待服务端核对'; }
      }
      rows.push(row);
    }
    list();
    const count = rows.filter(row => row.state === 'pending').length;
    byId('upload-status').textContent = `共 ${files.length} 份文件，${count} 份可导入。`;
    byId('upload-submit').disabled = count === 0;
  }
  async function collectEntry(entry, files, paths) {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      files.push(file);
      paths.set(file, entry.fullPath.replace(/^\//, ''));
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      while (true) {
        const entries = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
        if (!entries.length) break;
        for (const child of entries) await collectEntry(child, files, paths);
      }
    }
  }

  function acceptsDrop(event) {
    if (!Array.from(event.dataTransfer?.types || []).includes('Files')) return false;
    const openDialog = document.querySelector('dialog[open]');
    return openDialog ? openDialog === dialog : Boolean(event.target.closest?.('#discovery-view, #library-view'));
  }

  async function drop(event) {
    if (!acceptsDrop(event)) return;
    event.preventDefault();
    if (busy) return;
    const transfer = event.dataTransfer;
    const entries = Array.from(transfer.items || [], item => item.webkitGetAsEntry?.()).filter(Boolean);
    const fallback = Array.from(transfer.files);
    if (!dialog?.open) window.PaperUpload.open(host.currentFilters().folder);
    const token = ++revision;
    byId('upload-status').textContent = '正在读取文件…';
    byId('upload-submit').disabled = true;
    try {
      const files = [], paths = new Map();
      for (const entry of entries) await collectEntry(entry, files, paths);
      if (token !== revision || !dialog.open) return;
      const directory = entries.length === 1 && entries[0].isDirectory;
      await preview(entries.length ? files : fallback, directory, paths, directory ? entries[0].name : '');
    } catch {
      if (token === revision) byId('upload-status').textContent = '无法读取拖入的内容，请用上方按钮选择文件。';
    }
  }
  function lockForm(locked) {
    busy = locked;
    dialog.querySelectorAll('button,input,select,textarea').forEach(control => { control.disabled = locked; });
  }
  async function submit() {
    if (busy) return;
    lockForm(true);
    let folderId = byId('upload-destination').value;
    const restricted = byId('upload-restricted').checked;
    const star = byId('upload-star').checked;
    const note = byId('upload-note').value.trim();
    try {
      if (folderId === 'new') {
        const name = byId('upload-topic-name').value.trim(), scope = byId('upload-scope').value.trim();
        if (!name || !scope) throw new Error('请填写专题名称和收录范围。');
        const created = await host.api('/api/community/folder', {method:'POST',body:JSON.stringify({name,scope_rule:scope,lens_type:'auto',reading_questions:[]})});
        folderId = created.id;
        byId('upload-destination').add(new Option(name,folderId));
        byId('upload-destination').value = folderId;
        destinationChanged();
      }
      for (const row of rows.filter(item => ['pending','error'].includes(item.state))) {
        row.message = row.isZip ? '正在解压并逐篇导入…' : '正在导入…';
        list();
        try {
          const query = new URLSearchParams({filename:row.file.name,folder_id:folderId});
          if (restricted) query.set('restricted', '1');
          if (star) {
            query.set('star', '1');
            if (note) query.set('note', note);
          }
          const result = await host.api('/api/community/upload?' + query, {
            method:'POST',
            headers:{'Content-Type': row.isZip ? 'application/zip' : 'application/pdf'},
            body:row.file
          });
          row.state = 'done';
          row.message = result.archive
            ? `压缩包已处理：新增 ${result.added} 篇、复用 ${result.reused} 篇${result.skipped ? '、跳过 ' + result.skipped + ' 份' : ''}`
            : (result.warning || (result.added ? '已收录并分配研究方向' : '已复用库中论文'));
        } catch (error) { row.state = 'error'; row.message = error.message; }
        list();
      }
      await host.refresh(true);
      const failed = rows.filter(row => row.state === 'error').length;
      byId('upload-status').textContent = `已处理 ${rows.filter(row => row.state === 'done').length} 项，失败 ${failed} 项。`;
      if (folderId && !failed) host.navigateCatalog({folder:folderId});
    } catch (error) { byId('upload-status').textContent = error.message; }
    finally {
      lockForm(false);
      byId('upload-note-row').hidden = !byId('upload-star').checked;
      const pending = rows.some(row => ['pending','error'].includes(row.state));
      byId('upload-submit').disabled = !pending;
      byId('upload-submit').textContent = pending ? '重试待导入文件' : '导入完成';
    }
  }
  window.PaperUpload = {
    init(context) {
      host = context;
      document.addEventListener('dragover', event => { if (acceptsDrop(event)) event.preventDefault(); });
      document.addEventListener('drop', drop);
    },
    open(folderId = '') {
      mount();
      if (dialog.open || busy) return;
      revision++;
      rows = [];
      for (const id of ['input-directory','input-pdf','input-zip','upload-topic-name','upload-scope','upload-note']) byId(id).value = '';
      byId('upload-star').checked = false;
      byId('upload-restricted').checked = false;
      byId('upload-note-row').hidden = true;
      const select = byId('upload-destination');
      select.replaceChildren(new Option('自动分发至团队研究方向',''), new Option('创建新专题并归入','new'));
      host.folders().filter(f => !f.archived).forEach(f => select.add(new Option(f.name,f.id)));
      select.value = folderId || '';
      byId('upload-submit').disabled = true; byId('upload-submit').textContent = '确认导入';
      byId('upload-status').textContent = ''; list(); destinationChanged(); dialog.showModal();
    }
  };
})();
