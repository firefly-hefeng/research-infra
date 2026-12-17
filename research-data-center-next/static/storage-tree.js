/* Saved metadata only; complete scans run in the resumable background queue. */
(() => {
  const $ = id => document.getElementById(id);
  if (!$('storage-panel')) return;
  const labels = {complete:'已扫描', partial:'部分可读 · 仅计下限', limited:'上次未扫完', unscanned:'未扫描', summary_only:'只有概要',
    missing:'路径不存在', unreadable:'无法读取', restricted_total:'受限 · 仅统计总量', link:'软链接 · 不跟随', hardlink:'硬链接 · 已去重', file:'已记录', special:'特殊文件',
    mount_boundary:'跨挂载 · 未扫描', not_directory:'不是目录', changed:'目录在扫描期间被替换', index_error:'索引不可读', mount_unavailable:'挂载不可用'};
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const bytes = n => { if (n == null || !Number.isFinite(n) || n<0) return '待核实'; if (!n) return '0 B'; const k=Math.min(5,Math.max(0,Math.floor(Math.log(n)/Math.log(1024)))); return `${(n/1024**k).toFixed(k ? 1 : 0)} ${['B','KiB','MiB','GiB','TiB','PiB'][k]}`; };
  const date = s => s!=null && Number.isFinite(new Date(s).getTime()) ? new Date(s).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}) : '暂无记录';
  function restrictedNote(n, mode) {
    if(!Number.isSafeInteger(n) || n<=0) return '';
    return mode==='directories' ? `有 ${n} 处受限目录仅展示总量，已计入上级容量。` : `另有 ${n} 处独立统计，未合并入上级容量。`;
  }
  function badge({status,error_code}) {
    const reason=[1,13].includes(error_code) ? '权限不足' : [2,20,116].includes(error_code) ? '路径已变化' : '';
    return `<span class="storage-status ${['complete','file','hardlink'].includes(status)?'':'warn'}">${esc(labels[status] || status)}</span>${reason?`<small>${reason}</small>`:''}`;
  }
  function issueSummary(counts) {
    const reasons=counts?.issue_reasons;
    if(!reasons) return '';
    const names={permission_denied:'权限不足',disappeared:'路径已变化',mount_boundary:'跨挂载',other:'其他异常'};
    const details=Object.keys(names).filter(k=>Number.isInteger(reasons[k]) && reasons[k]>0)
      .map(k=>names[k]+' '+reasons[k].toLocaleString('zh-CN')+' 处');
    return details.length ? details.join('，')+'。' : '';
  }
  let tree={}, chosen='', rel='', page=1, view=null, generation=0, timer=null;
  let directoryRequest, rootsRequest, refreshing=false, capacityAt=0, searchTimer;
  const depth=path=>path ? path.split('/').length : 0;
  const maxDepth=()=>view?.directory_depth || tree.directory_depth;
  const rootRecord=()=>tree.roots?.find(item=>item.id===chosen);
  const currentJob=()=>view?.job || (maxDepth() && rootRecord()?.job);
  function describeScope(limit) {
    $('storage-intro').textContent=limit ? `每个登记根目录下展示 ${limit} 层文件夹。文件计入容量，不显示文件名。` : '按存储位置查看已登记目录的容量。';
    $('storage-file-search').placeholder=limit ? '筛选当前层文件夹' : '筛选当前层文件名';
    for(const id of ['storage-root-sort','storage-sort']) {
      const label=limit ? '逻辑大小' : '文件大小';
      $(id).querySelector('[value="file_size"]').textContent=label+' · 降序';
      $(id).querySelector('[value="file_size_asc"]').textContent=label+' · 升序';
    }
    $('storage-guidance').textContent=(limit
      ? `第 ${limit} 层只显示容量，不再展开。重新统计会更新整个登记根目录。`
      : '补扫子目录不会改写父目录旧的汇总值。')+'未完整读取时，容量仅为已知下限。稀疏文件和硬链接可能导致逻辑大小与实际占用不同。';
  }
  const active = () => !$('storage-panel').hidden && location.hash==='#servers' && !document.hidden;
  function schedule() {
    clearTimeout(timer);
    if (active()) timer=setTimeout(refresh, ['queued','running'].includes(currentJob()?.status)?4000:30000);
  }
  function stop() {
    clearTimeout(timer); clearTimeout(searchTimer); ++generation;
    directoryRequest?.abort(); rootsRequest?.abort();
    document.querySelector('.storage-browser').setAttribute('aria-busy','false');
  }
  async function api(path, options={}) {
    const controller=new AbortController(), abort=()=>controller.abort();
    options.signal?.addEventListener('abort',abort,{once:true});
    if(options.signal?.aborted) controller.abort();
    let timedOut=false;
    const timeout=setTimeout(()=>{timedOut=true;controller.abort();},12000);
    try {
      const response = await fetch(path, {credentials:'same-origin',cache:'no-store',...options,signal:controller.signal});
      if([400,401,403,404].includes(response.status)) {
        const auth=response.status===401 || response.status===403;
        throw Object.assign(new Error(auth?'登录已失效或没有读取权限，请重新登录。':'目录或查询已失效，请刷新后重新选择。'),{clear:true,auth});
      }
      if(!(response.headers.get('content-type')||'').includes('application/json')) throw new Error('服务暂未返回目录数据，请稍后刷新。');
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || '读取失败，请稍后重试');
      return result;
    } catch(error) {if(timedOut) throw new Error('读取超时，保留上次结果；可点击刷新重试。'); throw error;}
    finally {clearTimeout(timeout);options.signal?.removeEventListener('abort',abort);}
  }
  function tabs(storage) {
    $('storage-panel').hidden=!storage; $('server-compute-panel').hidden=storage;
    $('server-storage-tab').setAttribute('aria-pressed',String(storage));
    $('server-compute-tab').setAttribute('aria-pressed',String(!storage));
    const url = new URL(location.href); storage ? url.searchParams.set('storage','1') : url.searchParams.delete('storage');
    history.replaceState(null,'',url);
    if (!storage) stop();
    else refresh();
  }
  const diskKey = r => r.storage_tier==='cold' || /^\/data\/share_cold(?:\/|$)/.test(r.path) ? 'cold' : r.shared ? 'shared' : r.node;
  const diskLabel = r => ({cold:'冷存储',shared:'共享盘',local:'本地演示'}[diskKey(r)] || r.node+' 服务器');
  const rootName = r => r.path.split('/').filter(Boolean).pop() || r.path;
  const collator = new Intl.Collator('zh-CN',{numeric:true});
  // Object sizes are known, but local allocation is not meaningful on OSS.
  function applySort(select, cold) {
    const preferred=select.dataset.preferred || 'size';
    for(const option of select.options) if(option.value.startsWith('size')) option.disabled=cold;
    select.value=cold ? preferred.replace(/^size/,'file_size') : preferred;
  }
  function compareRoots(sort) {
    const ascending=sort.endsWith('_asc') || sort==='name';
    const time=sort.startsWith('modified'), byName=sort.startsWith('name');
    const value=r=>time ? Date.parse(r.observed_at) : sort.startsWith('file_size') ? r.logical_bytes : diskKey(r)==='cold' ? null : r.disk_bytes;
    return (a,b)=>{
      const names=collator.compare(rootName(a),rootName(b)) || collator.compare(a.path,b.path) || collator.compare(a.node,b.node);
      if(byName) return ascending ? names : -names;
      const x=value(a), y=value(b);
      // Unknown measurements belong after every known value, including 0 B.
      if(!Number.isFinite(x) || !Number.isFinite(y)) return Number.isFinite(y)-Number.isFinite(x) || names;
      return (ascending ? x-y : y-x) || names;
    };
  }
  function rootStatus(r) {
    const job=r.job;
    if(job?.status==='queued') return '等待扫描';
    if(job?.status==='running') return '正在扫描';
    if(job?.status==='failed') return (labels[job.scan_status] || '扫描失败') + (r.observed_at?' · 旧快照':'');
    return (labels[r.status] || r.status) + (r.stale && r.observed_at?' · 旧快照':'');
  }
  function rootSize(r, sort) {
    if(diskKey(r)==='cold') return '对象 '+bytes(r.logical_bytes);
    return sort.startsWith('file_size') ? (tree.directory_depth?'逻辑 ':'文件 ')+bytes(r.logical_bytes) : bytes(r.disk_bytes);
  }
  function showMessage(message) {
    $('storage-detail').hidden=true; $('storage-selection').hidden=false;
    $('storage-selection').textContent=message;
  }
  // Invalid or no-longer-authorized locations must not retain a hidden old listing.
  function clearResults(message, all=false) {
    clearTimeout(searchTimer); directoryRequest?.abort(); ++generation;
    view=null; rel=''; page=1;
    $('storage-file-search').value='';
    for(const id of ['entries','breadcrumbs','full-path','metrics','observed','restricted','job','page-info']) $('storage-'+id).replaceChildren();
    document.querySelector('.storage-browser').setAttribute('aria-busy','false');
    if(all) {
      rootsRequest?.abort(); tree={}; chosen=''; capacityAt=0;
      for(const id of ['root-count','root-list','disks','capacity-status']) $('storage-'+id).replaceChildren();
      $('storage-coverage').textContent=message;
    }
    showMessage(message); schedule();
  }
  function renderRoots() {
    const node=$('storage-node').value, q=$('storage-root-search').value.trim().toLowerCase();
    applySort($('storage-root-sort'),node==='cold');
    const sort=$('storage-root-sort').value, list=$('storage-root-list');
    const items=(tree.roots || []).filter(r => (!node || diskKey(r)===node) && `${r.path} ${(r.projects||[]).join(' ')}`.toLowerCase().includes(q));
    items.sort(compareRoots(sort));
    const previous=chosen, focus=document.activeElement?.dataset.root;
    if(!items.some(r=>r.id===chosen)) {
      chosen=items[0]?.id || ''; rel=''; page=1; view=null;
      clearTimeout(searchTimer); $('storage-file-search').value='';
      if(!chosen) clearResults(tree.roots?.length?'没有匹配的目录，请更换存储位置或搜索词。':'当前没有可访问的登记目录。');
    }
    const hasCold=sort.startsWith('size') && items.some(r=>diskKey(r)==='cold');
    $('storage-root-count').textContent=`${items.length} 个已登记目录 · 容量不相加`+(hasCold?'。冷存储仅有对象大小，按占用排序时列在末尾。':'');
    list.innerHTML=items.map(r=>`<button class="storage-root" type="button" data-root="${esc(r.id)}" aria-current="${r.id===chosen}">
      <strong>${esc(rootName(r))}</strong><small>${esc(diskLabel(r))} · ${esc(rootSize(r,sort))} · ${esc(rootStatus(r))}</small>
      <small>${esc(r.path)}</small>${sort.startsWith('modified')?`<small>扫描时间 · ${esc(date(r.observed_at))}</small>`:''}
      ${restrictedNote(r.restricted_count,r.index_mode)?`<small class="storage-restricted">${restrictedNote(r.restricted_count,r.index_mode)}</small>`:''}
    </button>`).join('');
    if(focus) Array.from(list.children).find(b=>b.dataset.root===focus)?.focus({preventScroll:true});
    const current=items.find(r=>r.id===chosen);
    applySort($('storage-sort'),current && diskKey(current)==='cold');
    return previous!==chosen;
  }
  function filterRoots() {
    $('storage-root-list').scrollTop=0;
    if(renderRoots() && chosen) openDirectory();
  }
  function renderCapacity(payload) {
    if(!Array.isArray(payload?.servers)) {$('storage-capacity-status').textContent='容量快照格式不完整，保留上次结果。';return;}
    const disks=new Map();
    for(const server of payload.servers || []) for(const disk of server.disks || []) {
      const network=/^nfs/.test(disk.filesystem || '');
      // Only an observed mount identity permits merging observations across machines.
      const key=network && disk.storage_id ? disk.storage_id : `${server.id}:${disk.mount}`;
      const previous=disks.get(key), nodes=[...(previous?.nodes || []), server.name || server.id];
      if(previous && Date.parse(previous.observed_at)>Date.parse(server.observed_at)) {previous.nodes=nodes;continue;}
      disks.set(key,{...disk,nodes,network,observed_at:server.observed_at,stale:server.stale});
    }
    if(!disks.size) {$('storage-capacity-status').textContent='暂时没有磁盘容量快照；目录明细仍可查看。';return;}
    const renderDisk=d=>{
      const valid=Number.isFinite(d.total_bytes) && d.total_bytes>0 && Number.isFinite(d.available_bytes) && d.available_bytes>=0 && d.available_bytes<=d.total_bytes;
      const occupied=valid?d.total_bytes-d.available_bytes:null, percent=valid?100*occupied/d.total_bytes:0;
      const measured=Number.isFinite(d.used_bytes) && d.used_bytes>=0 && d.used_bytes<=occupied;
      const title=d.mount==='/data/share'?'共享数据盘':d.mount==='/data/share_cold'?'冷存储':d.mount==='/data'?'本地数据盘':'系统盘';
      return `<article class="storage-disk ${percent>=90?'is-full':''}"><div class="storage-disk-title"><h5>${esc(title)}</h5><span>${esc(d.filesystem || '未知文件系统')}</span></div><div class="storage-disk-body"><div class="storage-battery" role="img" aria-label="${valid?'占用 '+percent.toFixed(1)+'%':'容量未提供'}"><svg viewBox="0 0 60 90" preserveAspectRatio="none" aria-hidden="true"><rect x="0" y="${(90*(1-percent/100)).toFixed(2)}" width="60" height="${(90*percent/100).toFixed(2)}"/></svg><strong>${valid?percent.toFixed(1)+'%':'—'}</strong></div><dl><div><dt>可用</dt><dd>${valid?esc(bytes(d.available_bytes)):'—'}</dd></div><div><dt>${measured?'已用':'占用'}</dt><dd>${valid?esc(bytes(measured?d.used_bytes:occupied)):'—'}</dd></div><div><dt>总容量</dt><dd>${valid?esc(bytes(d.total_bytes)):'不适用'}</dd></div>${measured && d.reserved_bytes>0?`<div><dt>系统保留</dt><dd>${esc(bytes(d.reserved_bytes))}</dd></div>`:''}</dl></div><p><code>${esc(d.mount)}</code><br>${esc(d.nodes.join(' · '))}</p><small>${d.capacity_note==='object_storage_capacity_not_applicable'?'对象存储不提供本地磁盘容量。':esc(date(d.observed_at))+(d.stale?' · 旧快照':'')}${d.network && !d.storage_id?' · 共享挂载单机观测':''}</small></article>`;
    };
    const primary=[...disks.values()].filter(d=>d.mount==='/data' || d.mount==='/data/share');
    const other=[...disks.values()].filter(d=>d.mount!=='/data' && d.mount!=='/data/share');
    $('storage-disks').innerHTML=primary.map(renderDisk).join('')+(other.length?`<details class="storage-other-disks"><summary>系统盘与冷存储 · ${other.length} 个观测</summary><div class="storage-disks">${other.map(renderDisk).join('')}</div></details>`:'');
    $('storage-capacity-status').textContent='电池填充表示已占用空间，可用空间单独列出。共享挂载按已核实的存储身份合并；未核实的保留各机观测，不相加。容量快照与目录扫描时间可能不同。';
  }
  async function refresh() {
    if (refreshing || !active()) return;
    refreshing=true; clearTimeout(timer);
    rootsRequest=new AbortController(); const signal=rootsRequest.signal, before=generation;
    $('storage-refresh').disabled=true;
    try {
      const requests=[api('/api/platform/storage',{signal})];
      if(Date.now()-capacityAt>60000) requests.push(api('/api/platform/servers',{signal}));
      const [treeResult,capacityResult]=await Promise.allSettled(requests);
      if(signal.aborted || !active()) return;
      if(capacityResult?.reason?.auth) throw capacityResult.reason;
      if(capacityResult?.status==='fulfilled') {renderCapacity(capacityResult.value);capacityAt=Date.now();}
      else if(capacityResult?.reason?.clear) {$('storage-disks').replaceChildren();$('storage-capacity-status').textContent='容量快照暂不可用。';}
      else if(capacityResult?.status==='rejected') $('storage-capacity-status').textContent=capacityResult.reason.message+' 已有容量保留原观测时间。';
      if(treeResult.status==='rejected') throw treeResult.reason;
      const result=treeResult.value; if(!Array.isArray(result.roots)) throw new Error('目录快照格式不完整，保留上次结果。');
      const scopeChanged=!!tree.roots && (tree.directory_depth || 0)!==(result.directory_depth || 0);
      tree=result;
      if(scopeChanged) clearResults('目录展示范围已更新，正在读取根目录…');
      describeScope(tree.directory_depth);
      $('storage-node').querySelector('[value="local"]').hidden=!result.demo;
      $('storage-coverage').textContent=(result.demo?'本地演示数据。':'')+result.coverage+(result.configured?'':' 尚未配置目录和采集器。');
      if(result.scan_summary && !result.demo){const s=result.scan_summary; $('storage-coverage').textContent+=` 目录统计：${s.complete} 个完成，${s.running} 个运行中，${s.queued} 个等待，${s.issues} 个有异常，${s.not_started} 个未开始。`;}
      const changed=renderRoots();
      if (chosen && (changed || scopeChanged || before===generation)) await openDirectory();
    } catch(error) {
      if(error.clear) clearResults(error.message,true);
      else if(error.name!=='AbortError') $('storage-coverage').textContent=error.message;
    }
    finally { refreshing=false; $('storage-refresh').disabled=false; schedule(); }
  }
  function renderEntries(cold, current) {
    const limit=maxDepth(), bottom=limit && depth(rel)+1>=limit;
    const sizeLabel=cold?'对象大小':limit?'逻辑大小':'文件大小';
    const amount=r=>!cold ? r.disk_bytes : r.status==='restricted_total' ? r.logical_bytes : r.file_bytes??r.logical_bytes;
    const max=Math.max(...view.items.map(r=>amount(r)||0),1);
    const sort=$('storage-sort').value;
    const ascending=sort==='name' || sort.endsWith('_asc');
    const table=document.querySelector('.storage-table');
    table.classList.toggle('is-cold',cold);
    const headers=table.querySelectorAll('th');
    headers[0].textContent=limit ? '子文件夹' : '名称';
    headers[2].textContent=sizeLabel;
    headers[3].textContent=view.items.some(r=>r.status==='restricted_total')?'时间 / 所有者':'修改时间 / 所有者';
    ['name','size','file_size','modified'].forEach((key,i)=>{
      if(sort.startsWith(key)) headers[i].setAttribute('aria-sort',ascending?'ascending':'descending');
      else headers[i].removeAttribute('aria-sort');
    });
    $('storage-entries').innerHTML=view.items.map(r=>{
      const bar=Number.isFinite(amount(r)) ? `<progress class="storage-bar" max="${max}" value="${amount(r)}" aria-label="相对本页最大条目的${cold?'对象大小':'实际占用'}"></progress>` : '';
      // The accounting changed between snapshot formats. Neither permits browsing.
      if(r.status==='restricted_total') return `<tr>
        <td>${esc(r.name && !r.name.includes('/') ? r.name : '受限目录')}</td>
        <td data-label="实际占用">${esc(bytes(r.disk_bytes))}${cold?'':bar}</td>
        <td data-label="${sizeLabel}">${esc(bytes(r.logical_bytes))}${cold?bar:''}</td>
        <td data-label="统计时间">${r.included_in_parent?'已计入上级容量':'独立容量统计'}<small>${esc(date(r.total_observed_at))}</small></td>
        <td data-label="扫描状态">${badge({status:r.status})}</td>
      </tr>`;
      const name=r.kind==='directory' && r.status!=='mount_boundary' && !bottom && (!limit || depth(r.relative)<limit)
        ? `<button type="button" class="storage-entry-name" data-relative="${esc(r.relative)}"><span aria-hidden="true">▸ ▱ </span>${esc(r.name)}</button>`
        : `<span>${r.kind==='link'?'↗':'·'} ${esc(r.name)}</span>`;
      return `<tr>
        <td>${name}${r.target?`<small>指向 ${esc(r.target)}</small>`:''}</td>
        <td data-label="实际占用">${esc(bytes(r.disk_bytes))}${cold?'':bar}</td>
        <td data-label="${sizeLabel}">${esc(bytes(r.file_bytes??r.logical_bytes))}${cold?bar:''}${r.status==='hardlink'?'<small>此入口不重复计入汇总</small>':''}</td>
        <td data-label="修改时间">${r.mtime_ns!=null?esc(date(r.mtime_ns/1e6)):'—'}<small>${r.uid!=null?'UID '+esc(r.uid):'所有者待扫描'}</small>${r.observed_at?`<small>补扫 ${esc(date(r.observed_at))}</small>`:''}</td>
        <td data-label="扫描状态">${badge(r)}</td>
      </tr>`;
    }).join('') || `<tr><td colspan="5" class="storage-empty">${esc(
      current.status==='index_error'?'索引不可读，请重新扫描根目录。':
      current.status==='mount_unavailable'?'挂载不可用，恢复后请重扫。':
      $('storage-file-search').value?'当前已记录的条目中没有匹配结果。':
      !current.listing_complete?'还没有这层目录的完整明细。':limit?'本层没有可显示的子文件夹。':'这个目录下没有条目。'
    )}</td></tr>`;
  }
  function renderDirectory() {
    $('storage-selection').hidden=true; $('storage-detail').hidden=false;
    const r=view.root, c=view.current, path=r.path+(rel?'/'+rel:'');
    $('storage-full-path').textContent=diskLabel(r)+' · '+path+(r.projects?.length?' · 项目 '+r.projects.join('、'):'');
    const crumbs=[{name:r.path.split('/').pop(),path:''}];
    rel.split('/').filter(Boolean).forEach((name,i,a)=>crumbs.push({name,path:a.slice(0,i+1).join('/')}));
    $('storage-breadcrumbs').innerHTML=crumbs.map(c=>`<button type="button" data-relative="${esc(c.path)}">${esc(c.name)}</button>`).join('<span aria-hidden="true">/</span>');
    const cold=diskKey(r)==='cold', limit=maxDepth();
    const mode=view.index_mode || r.index_mode;
    $('storage-metrics').innerHTML=`<div><span>实际占用</span><strong>${cold?'不适用':esc(bytes(c.disk_bytes))}</strong></div>
      <div><span>${cold?'对象大小':limit?'逻辑大小':'文件大小 · 去重后'}</span><strong>${esc(bytes(c.logical_bytes))}</strong></div>
      <div><span>目录覆盖情况</span>${badge(c)}</div>`;
    const notice=restrictedNote(r.restricted_count ?? rootRecord()?.restricted_count,mode);
    $('storage-restricted').hidden=!notice;
    $('storage-restricted').textContent=notice ? '本根目录'+notice : '';
    const source=view.source==='team_progress'?'复用团队进度概要':limit && mode!=='directories'?'历史快照时间':'目录汇总时间';
    const files=limit && !rel && Number.isSafeInteger(view.counts?.files) ? ` · 已统计 ${view.counts.files.toLocaleString('zh-CN')} 个文件` : '';
    $('storage-observed').textContent=`${source}：${date(view.observed_at)}${view.stale?' · 已过 24 小时或尚未扫描':''}${files}`;
    const job=currentJob(), running=job && ['queued','running'].includes(job.status);
    $('storage-job').textContent=job ? ({queued:'已排队，等待对应服务器采集器。',running:'正在扫描，旧结果仍可查看。',complete:job.scan_status==='limited'?'上次统计未完成，请重新统计。':job.scan_status==='partial'?'本次有目录未能完整读取，请查看各项扫描状态。':'本次任务已完成。',failed:job.message,interrupted:job.message||'任务已中断，请重新统计。'}[job.status]||job.status) : (view.worker.available?'可在后台重新统计目录容量。':'采集器暂未上线，当前展示已保存结果。');
    $('storage-scan').disabled=!view.scan_enabled || !view.worker.available || !!running || c.status==='mount_boundary';
    $('storage-scan').textContent=running?'统计中…':limit?'重新统计根目录':c.status==='index_error' && !rel?'重新扫描根目录':'完整扫描此目录';
    if(job?.mode==='full'){
      const p=job.progress||{};
      if(job.status==='queued') $('storage-job').textContent=p.scanned_entries?`已记录 ${p.scanned_entries.toLocaleString()} 个条目，检查点已保存，等待自动续扫。`:limit?'根目录已排队，服务器将自动统计。':'等待完整扫描，服务器将自动处理。';
      if(job.status==='running') $('storage-job').textContent=`${({scanning:'正在遍历目录',aggregating:'正在计算容量',indexing:'正在建立查询索引',publishing:'正在发布完整结果'})[p.phase]||'准备扫描'} · 已记录 ${(p.scanned_entries||0).toLocaleString()} 个条目${p.pending_directories!=null?' · '+p.pending_directories+' 个目录待展开':''}`;
      if(job.status==='complete') $('storage-job').textContent=job.scan_status==='complete'?'容量统计已完成。':'遍历已结束，容量仅为已知下限。'+issueSummary(job.counts);
      if(job.status==='failed') $('storage-job').textContent=`扫描未完成：${labels[job.scan_status]||job.message}`;
    }
    if(!running) {
      const issue=[job?.scan_status,c.status,view.scan_status].find(s=>['index_error','mount_unavailable'].includes(s));
      if(issue==='index_error') $('storage-job').textContent='索引不可读，请重新扫描根目录。';
      if(issue==='mount_unavailable') $('storage-job').textContent='挂载不可用，恢复后请重新扫描。'+(view.observed_at?'下方保留上次结果。':'');
    }
    renderEntries(cold,c);
    const count=limit ? `第 ${depth(rel)+1} 层 · ${view.total} 个文件夹` : `已记录 ${view.total} 项`;
    $('storage-page-info').textContent=`${count} · ${page} / ${Math.max(1,Math.ceil(view.total/100))} 页${c.listing_complete?'':' · 此层清单可能不完整'}`;
    $('storage-prev').disabled=page<=1; $('storage-next').disabled=page*100>=view.total;
  }
  async function openDirectory() {
    if(!chosen) return;
    clearTimeout(timer); const id=++generation;
    directoryRequest?.abort(); directoryRequest=new AbortController();
    const selection={root:chosen,relative:rel,page:String(page),sort:$('storage-sort').value,q:$('storage-file-search').value};
    const sameView=view && view.root.id===chosen && (view.current.relative||'')===rel;
    if(!sameView) showMessage('正在读取这个目录…');
    document.querySelector('.storage-browser').setAttribute('aria-busy','true');
    try {
      const result=await api('/api/platform/storage?'+new URLSearchParams(selection),{signal:directoryRequest.signal});
      if (id!==generation) return;
      if(result.current?.status==='restricted_total') return clearResults('受限目录仅提供总量，请在上级目录查看。');
      if(page>1 && !result.items.length && result.total<=(page-1)*100) {
        page=Math.max(1,Math.ceil(result.total/100)); return openDirectory();
      }
      view={...result,selection}; renderDirectory();
    } catch(error) {
      if(id!==generation || error.name==='AbortError') return;
      if(error.clear) return clearResults(error.message,error.auth);
      if(sameView) {
        // Keep the visible controls consistent with the last successful page.
        page=Number(view.selection.page); $('storage-sort').value=view.selection.sort;
        $('storage-sort').dataset.preferred=view.selection.sort;
        $('storage-file-search').value=view.selection.q;
        renderDirectory();
        $('storage-job').textContent=error.message+' 当前保留上次结果。';
      } else {
        showMessage(error.message+' 请刷新结果或重新选择登记目录。');
      }
    }
    finally {if(id===generation) {document.querySelector('.storage-browser').setAttribute('aria-busy','false');schedule();}}
  }
  function navigate(path) {
    if(maxDepth() && depth(path)>=maxDepth()) return;
    clearTimeout(searchTimer);rel=path;page=1;$('storage-file-search').value='';openDirectory();
  }
  $('server-compute-tab').onclick=()=>tabs(false); $('server-storage-tab').onclick=()=>tabs(true);
  $('storage-refresh').onclick=refresh; $('storage-node').onchange=filterRoots; $('storage-root-search').oninput=filterRoots;
  $('storage-root-list').onclick=e=>{const b=e.target.closest('[data-root]');if(b){chosen=b.dataset.root;renderRoots();navigate('');}};
  for(const id of ['storage-entries','storage-breadcrumbs']) $(id).onclick=e=>{const b=e.target.closest('[data-relative]');if(b) navigate(b.dataset.relative);};
  $('storage-root-sort').onchange=e=>{e.target.dataset.preferred=e.target.value;filterRoots();};
  $('storage-sort').onchange=e=>{e.target.dataset.preferred=e.target.value;clearTimeout(searchTimer);page=1;openDirectory();};
  $('storage-file-search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{page=1;openDirectory();},250);};
  $('storage-prev').onclick=()=>{page--;openDirectory();}; $('storage-next').onclick=()=>{page++;openDirectory();};
  $('storage-copy').onclick=async()=>{try{await navigator.clipboard.writeText(view.root.path+(rel?'/'+rel:''));$('storage-copy').textContent='已复制';setTimeout(()=>$('storage-copy').textContent='复制路径',1500);}catch{$('storage-job').textContent='请选中上方完整路径复制。';}};
  $('storage-scan').onclick=async e=>{
    const button=e.currentTarget, root=chosen, requestedFrom=rel, relative=maxDepth()?'':rel;
    button.disabled=true;
    try {
      const job=await api('/api/platform/storage/scan',{method:'POST',headers:{'Content-Type':'application/json','X-Storage-Request':'scan'},body:JSON.stringify({root,relative})});
      if(root!==chosen || requestedFrom!==rel) return;
      if(!relative) {
        const item=rootRecord();
        if(item) item.job=job;
        renderRoots();
      }
      await openDirectory();
    } catch(error) {
      if(root!==chosen || requestedFrom!==rel) return;
      if(error.clear) return clearResults(error.message,error.auth);
      $('storage-job').textContent=error.message;
      button.disabled=false;
    }
  };
  window.addEventListener('hashchange',()=>{if(!active())stop();else refresh();});
  document.addEventListener('visibilitychange',()=>{if(!active())stop();else refresh();});
  if(new URLSearchParams(location.search).get('storage')==='1')tabs(true);
})();
