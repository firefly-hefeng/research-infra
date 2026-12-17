/* Offline browser test. Serve real static assets through Playwright's router. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const asset = name => path.join(__dirname,'../static',name);
const html = fs.readFileSync(asset('index.html'),'utf8')
  .replace(/<script (?!src="\/storage-tree\.js").*?<\/script>/g,'')
  .replace(/<div id="module-workspace"[\s\S]*?<section id="servers"[^>]*>/,'<section id="servers" class="platform-view section-anchor">')
  .split('<section id="literature"')[0] + '</main></div></body></html>';
const roots = [
  ['a','101','/data/users/alice',0,1024,'2026-12-17'],
  ['b','101','/data/users/bob',4096,32,'2026-12-16'],
  ['c','101','/data/users/carol',null,null,null,'index_error'],
  ['d','47','/data/users/bob',8192,16,'2026-12-16','partial'],
  ['e','101','/data/share/models',512,8192,'2026-12-16'],
  ['f','101','/data/share_cold/datasets',null,1048576,'2026-12-16'],
  ['g','101','/data/share_cold/models',null,null,null,'mount_unavailable'],
].map(([id,node,path,disk_bytes,logical_bytes,observed_at,status='complete'])=>
  ({id,node,path,disk_bytes,logical_bytes,observed_at,status,shared:path.startsWith('/data/share'),restricted_count:id==='d'?1:0}));
const worker={available:true};
const index={configured:true,enabled:true,coverage:'仅限登记目录。',roots,workers:{101:worker,47:worker}};

async function check(browser,width) {
  const page=await browser.newPage({viewport:{width,height:900}});
  page.setDefaultTimeout(5000);
  const errors=[],queries=[],posts=[];
  let fail=0, failIndex=0, folders=false;
  const folderRoots=roots.map(r=>r.id==='d'?{...r,index_mode:'directories',disk_bytes:131072,logical_bytes:65536}:r);
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
    const request=route.request(), url=new URL(request.url()), file=url.pathname;
    if(file==='/') return route.fulfill({body:html,contentType:'text/html;charset=utf-8'});
    if(/^\/[\w-]+\.css$/.test(file) || file==='/storage-tree.js') return route.fulfill({path:asset(path.basename(file))});
    if(file==='/api/platform/servers') return route.fulfill({json:{servers:[{id:'101',disks:[{mount:'/data',total_bytes:1099511627776,available_bytes:1048576}]}]}});
    if(file==='/api/platform/storage/scan') {
      posts.push(request.postDataJSON());
      return route.fulfill({status:202,json:{status:'queued',mode:'full'}});
    }
    if(file!=='/api/platform/storage') return route.abort();
    if(!url.search) return failIndex ? route.fulfill({status:failIndex,body:'Unavailable'}) :
      route.fulfill({json:folders?{...index,directory_depth:3,roots:folderRoots}:index});
    const query=Object.fromEntries(url.searchParams);
    queries.push(query);
    if(fail) return route.fulfill({status:fail,json:{error:{message:'暂时无法读取'}}});
    const root=(folders?folderRoots:roots).find(r=>r.id===query.root);
    const relative=query.relative, name='研究资料-'+('abc'.repeat(30));
    const current={...root,relative,listing_complete:true};
    if(relative==='test') Object.assign(current,{status:'partial',error_code:1});
    let items=['mount_unavailable','index_error'].includes(root.status) ? [] : [
      {kind:'directory',name:'test',relative:relative ? relative+'/test' : 'test',status:'complete',disk_bytes:1024,logical_bytes:4096},
      {kind:'file',name,status:'file',mtime_ns:1736000000000000000,uid:12345,disk_bytes:0,logical_bytes:0},
      {kind:'directory',name:'restricted',status:'unreadable',relative:'restricted',error_code:13},
      {kind:'file',name:'gone',status:'unreadable',error_code:116},
      {kind:'file',name:'legacy',status:'unreadable'}
    ];
    if(root.id==='d' && !relative) {
      const restricted={kind:'directory',status:'restricted_total',name:'archive',relative:'archive',
        disk_bytes:65536,logical_bytes:32768,total_observed_at:'2026-12-17T10:11:12+08:00',
        target:'hidden-child.bin',uid:98765,error_code:13,observed_at:'2000-01-01'};
      items.splice(query.sort.endsWith('_asc') ? 2 : 0,0,restricted);
    }
    if(folders) {
      items=items.filter(r=>r.kind==='directory' && r.name!=='restricted');
      if(root.id==='a') items=[];
      for(const row of items) if(row.status==='restricted_total') row.included_in_parent=true;
    }
    const job=posts.some(p=>p.root===root.id) ? {status:'queued',mode:'full'} : root.status==='partial' ? {status:'complete',mode:'full',scan_status:'partial',
      counts:{issue_reasons:{permission_denied:2,disappeared:1,mount_boundary:3,other:4}}} : null;
    const scope=folders?{directory_depth:3,index_mode:root.index_mode,counts:{files:241}}:{};
    return route.fulfill({json:{...scope,root,current,items,total:folders?items.length:items.length?101:0,worker,scan_enabled:true,job,observed_at:root.observed_at}});
  });
  const ready=()=>page.locator('.storage-browser[aria-busy="false"]').waitFor();
  const ordered=()=>page.locator('[data-root]').evaluateAll(buttons=>buttons.map(b=>b.dataset.root).join(''));
  const select=async (id,value)=>{await page.selectOption('#storage-'+id,value);await ready();};
  const fits=async()=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1
      && [...document.querySelectorAll('.storage-table-wrap,.storage-file-tools,.storage-roots,.storage-metrics,.storage-browser')]
        .every(el=>el.scrollWidth<=el.clientWidth+1)), 'Content overflows '+width+'px');
  };
  await page.goto('http://storage.invalid/?storage=1#servers');
  await page.locator('#storage-detail').waitFor();
  assert.match(await page.innerText('#storage-metrics'),/仅计下限/);
  assert.match(await page.innerText('#storage-job'),/权限不足 2 处，路径已变化 1 处，跨挂载 3 处，其他异常 4 处/);
  assert.match(await page.innerText('#storage-entries'),/权限不足[\s\S]*路径已变化/);
  assert.doesNotMatch(await page.locator('#storage-entries tr').last().innerText(),/权限不足|路径已变化/);
  const restricted=page.locator('#storage-entries tr').filter({hasText:'受限 · 仅统计总量'});
  assert.match(await restricted.innerText(),/archive[\s\S]*64.0 KiB[\s\S]*32.0 KiB[\s\S]*独立容量统计[\s\S]*10:11:12/);
  assert.doesNotMatch(await restricted.innerHTML(),/hidden-child|98765|2000|权限不足|data-relative|button|href/);
  assert.match(await page.innerText('[data-root="d"]'),/另有 1 处独立统计，未合并入上级容量/);
  assert.match(await page.innerText('#storage-restricted'),/另有 1 处独立统计，未合并入上级容量/);
  assert.match(await page.innerText('#storage-metrics'),/8.0 KiB/);
  assert.match(await page.locator('#storage-entries tr').first().innerText(),/archive/);
  await fits();
  if(process.env.STORAGE_PREVIEW_DIR) await page.screenshot({fullPage:true,path:path.join(process.env.STORAGE_PREVIEW_DIR,'storage-'+width+'.png')});
  await select('node','101');
  const orders={size:'bac',size_asc:'abc',file_size:'abc',file_size_asc:'bac',modified:'abc',modified_asc:'bac',name:'abc',name_desc:'cba'};
  for(const [sort,order] of Object.entries(orders)) {
    await select('root-sort',sort);
    assert.equal(await ordered(),order,sort);
    await select('sort',sort);
    assert.equal(queries.at(-1).sort,sort);
    assert.equal(await page.locator('th[aria-sort]').count(),1);
  }
  await page.click('#storage-next'); await ready();
  assert.equal(queries.at(-1).page,'2');
  await select('sort','size_asc');
  assert.equal(queries.at(-1).page,'1');
  for(const relative of ['test','test/test']) {
    await page.click('.storage-entry-name'); await ready();
    assert.equal(queries.at(-1).relative,relative);
    assert.equal(queries.at(-1).sort,'size_asc');
    if(relative==='test') assert.match(await page.innerText('#storage-metrics'),/权限不足/);
  }
  fail=503;
  await select('sort','name_desc');
  assert.match(await page.innerText('#storage-job'),/保留上次结果/);
  assert.equal(await page.inputValue('#storage-sort'),'size_asc');
  fail=0;
  await select('root-sort','size');
  await select('node','shared');
  assert.equal(await ordered(),'e');
  await select('node','cold');
  assert.equal(await ordered(),'fg');
  assert.equal(await page.inputValue('#storage-root-sort'),'file_size');
  assert.equal(queries.at(-1).sort,'file_size_asc');
  assert.match(await page.innerText('#storage-metrics'),/不适用/);
  await fits();
  await page.click('[data-root="g"]'); await ready();
  assert.match(await page.innerText('#storage-job'),/挂载不可用/);
  await select('node','47');
  assert.equal(await ordered(),'d');
  assert.equal(queries.at(-1).sort,'size_asc');
  assert.match(await page.locator('#storage-entries tr').nth(2).innerText(),/archive/);
  for(const status of [400,404,401,403]) {
    fail=status;
    await select('sort','name_desc');
    assert(await page.isHidden('#storage-detail'));
    assert.equal(await page.textContent('#storage-entries'),'');
    assert.equal(await page.textContent('#storage-full-path'),'');
    if([401,403].includes(status)) assert.equal(await ordered(),'');
    fail=0;
    await page.click('#storage-refresh');
    await page.locator('#storage-detail').waitFor();
  }
  failIndex=403;
  await page.click('#storage-refresh');
  await page.locator('#storage-selection').filter({hasText:'读取权限'}).waitFor();
  assert.equal(await ordered(),'');
  assert.equal(await page.textContent('#storage-entries'),'');
  failIndex=0;
  await page.click('#storage-refresh');
  await page.locator('#storage-detail').waitFor();
  await page.fill('#storage-root-search','impossible');
  assert(await page.isHidden('#storage-detail'));
  await page.fill('#storage-root-search','');
  await select('node','101');
  await page.click('[data-root="c"]');
  await page.locator('#storage-scan').filter({hasText:'重新扫描根目录'}).waitFor();
  assert.match(await page.innerText('#storage-job'),/索引不可读/);
  assert.deepEqual(posts,[]);
  await page.click('#storage-scan');
  await page.locator('#storage-job').filter({hasText:'等待完整扫描'}).waitFor();
  assert.deepEqual(posts,[{root:'c',relative:''}]);

  // Reuse the same markup for a mixed rollout with historical and folder-only snapshots.
  folders=true;
  await page.reload();
  await page.locator('#storage-detail').waitFor();
  await select('node','47');
  await select('sort','size');
  assert.match(await page.innerText('#storage-intro'),/3 层文件夹/);
  assert.match(await page.innerText('#storage-observed'),/241 个文件/);
  assert.match(await page.innerText('#storage-restricted'),/已计入上级容量/);
  assert.match(await page.innerText('[data-root="d"]'),/已计入上级容量/);
  assert.match(await restricted.innerText(),/已计入上级容量/);
  assert.doesNotMatch(await restricted.innerHTML(),/hidden-child|98765|2000|权限不足|data-relative|button|href|独立容量统计/);
  assert.match(await page.locator('#storage-entries tr').first().innerText(),/archive/);
  assert.equal(await page.locator('#storage-entries tr').count(),2);
  assert.doesNotMatch(await page.innerText('#storage-entries'),/研究资料-/);
  await fits();
  if(process.env.STORAGE_PREVIEW_DIR) await page.screenshot({fullPage:true,path:path.join(process.env.STORAGE_PREVIEW_DIR,'folders-'+width+'.png')});
  for(const relative of ['test','test/test']) {
    await page.locator('.storage-entry-name').press('Enter'); await ready();
    assert.equal(queries.at(-1).relative,relative);
    assert.equal(queries.at(-1).sort,'size');
  }
  await select('sort','file_size');
  assert.equal(queries.at(-1).sort,'file_size');
  assert.match(await page.innerText('#storage-page-info'),/第 3 层 · 1 个文件夹/);
  assert.match(await page.innerText('#storage-entries'),/4.0 KiB/);
  assert.equal(await page.locator('#storage-entries [data-relative]').count(),0);
  await fits();
  await page.click('#storage-scan');
  await page.locator('#storage-job').filter({hasText:'根目录已排队'}).waitFor();
  assert.deepEqual(posts.at(-1),{root:'d',relative:''});
  assert.equal(queries.at(-1).relative,'test/test');
  assert(!queries.some(q=>q.relative.split('/').length>=3));
  await select('node','101');
  await page.click('[data-root="a"]'); await ready();
  assert.match(await page.innerText('#storage-observed'),/历史快照时间/);
  assert.match(await page.innerText('#storage-entries'),/没有可显示的子文件夹/);
  assert.deepEqual(errors,[]);
  await page.close();
}

(async()=>{
  const browser=await chromium.launch({headless:true,...(process.env.RESEARCH_CHROME_PATH ? {executablePath:process.env.RESEARCH_CHROME_PATH} : {})});
  try {
    for(const width of [1440,820,390,320]) await check(browser,width);
    console.log('PASS: four disk filters, eight root and directory orders, depth, paging, cold storage, restricted totals, access revocation, failed reads, repair and responsive layout.');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
