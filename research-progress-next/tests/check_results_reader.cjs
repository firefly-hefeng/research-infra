/* The example values below are isolated reader fixtures, never published research data. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {assets, browserOptions} = require('./browser_fixture.cjs');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const base = 'http://127.0.0.1/progress/';
const data = {
  as_of:'2026-12-01', overview:'合成审阅结论。', directions:[{id:'d',name:'示例方向',conclusion:'条件相同的记录待核对。',stage:'探索',gaps:['核对划分']}],
  projects:[{id:'p',name:'示例项目',owners:['甲同学'],direction_id:'d',stage:'探索',conclusion:'合成项目结论。',best:'目前无法可靠判定。',
    source_ids:['s'],results:[{title:'单次评估',metric:'3/4',source_ids:['s']}],gaps:['核对划分'],
    physical:[{roots:[{host:'lab',path:'/data/example',status:'ok',files:3,directories:1}],
      figures:[{title:'测试图片',url:'api/fixture.png',path:'/data/example/image.png',caption:'测试用图注'}],
      sources:[{path:'/data/example/evaluation.csv',table:{headers:['分组','次数'],rows:[['对照',4]]}}]}]}],
  sources:[{id:'s',title:'登记来源',path:'/data/example/result.csv',url:'#directions?item=sample'}],
  assets:[{type:'报告',name:'合成报告',source_ids:['s'],project_ids:['p']}], conflicts:[{title:'划分版本待核实',detail:'两个记录的分组不同。',project_ids:['p'],source_ids:['s']}],
  actions:[{priority:1,title:'核对划分',detail:'请核对版本。',project_ids:['p']}],scope:{'取证范围':'仅测试夹具'},records:[{id:'raw',name:'合成原始行',owner:'甲同学',project_id:'p'}],
  discovery:{summary:{root_count:2},urls:['api/workspaces/1','api/workspaces/2']}
};
const publicConfig = {members:[{id:'a',name:'甲'}],week:'2026-W49',date:'2026-12-01',timezone:'Asia/Shanghai',max_daily_attachments:8,max_daily_attachment_bytes:100,max_report_bytes:100,max_upload_bytes:100};
async function main() {
  const browser = await chromium.launch(browserOptions);
  try {
    for (const width of [1440,390,320]) {
      const page = await browser.newPage({viewport:{width,height:900},acceptDownloads:true});
      const errors = [];
      page.on('pageerror',e=>errors.push(e.message));
      page.setDefaultTimeout(6000);
      let attempts = 0, detailsRead = 0, workspaceReads = 0;
      await page.route('**/*',async route=>{
        const u = new URL(route.request().url());
        const json = body => route.fulfill({json:body});
        if (u.pathname === '/progress/') return route.fulfill({path:path.resolve(__dirname,'../web/index.html')});
        if (assets.has(u.pathname)) return route.fulfill({path:path.resolve(__dirname,'../web',assets.get(u.pathname))});
        if (u.pathname === '/platform-theme.css') return route.fulfill({path:path.resolve(__dirname,'../../research-data-center-next/static/platform-theme.css')});
        if (u.pathname === '/progress/api/public') return json(publicConfig);
        if (u.pathname === '/progress/api/research-results') {
          if (++attempts === 1) return route.fulfill({status:503,json:{error:'临时失败'}});
          return json({...data,projects:data.projects.map(p=>({...p,detail_url:'api/test-project',physical:p.physical.map(g=>({...g,sources:[]}))}))});
        }
        if (u.pathname === '/progress/api/test-project') {
          if (++detailsRead === 1) return route.fulfill({status:503,json:{error:'来源暂不可用'}});
          return json({physical:data.projects[0].physical});
        }
        if (u.pathname.startsWith('/progress/api/workspaces/')) {
          workspaceReads++;
          const id = u.pathname.split('/').pop();
          return json({rows:[{host:id,path:'/data/workspace'+id,state:'scanned',files:3,refs:['盘点!'+id],
            sources:[{relative_path:'sample'+id+'.csv',aggregate_fields:[['n',4]]}]}]});
        }
        if (u.pathname === '/progress/api/research-results/report.md') return route.fulfill({contentType:'text/markdown',body:'合成报告'});
        if (u.pathname === '/progress/api/directions/sample') return json({title:'旧引文',markdown:'# 原文\n\n已存档的证据原文。'});
        if (u.pathname === '/progress/api/fixture.png') return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j1S0AAAAASUVORK5CYII=','base64')});
        return json({});
      });
      await page.goto(base+'#directions');
      await page.getByRole('button',{name:'重新读取',exact:true}).click();
      await page.getByRole('heading',{name:'成果地图'}).waitFor();
      assert.equal(new URL(page.url()).hash,'#research');
      const firstResult = page.locator('.rr-outcome').first();
      await firstResult.getByRole('heading',{name:'单次评估'}).waitFor();
      assert.equal(await firstResult.locator('.rr-outcome-metric').innerText(),'3/4');
      await page.getByRole('searchbox',{name:'搜索成果'}).fill('不存在');
      await page.getByText('没有符合筛选条件的成果。').waitFor();
      await page.getByRole('searchbox',{name:'搜索成果'}).fill('3/4');
      await firstResult.getByText('原始证据（1）').click();
      await firstResult.getByRole('link',{name:'登记来源'}).waitFor();
      await page.getByRole('link',{name:'整体研究情况与方向目录'}).click();
      await page.getByRole('heading',{name:'核心研究方向'}).waitFor();
      const nav = page.getByRole('navigation',{name:'科研进度导航'});
      assert.equal(await nav.getByRole('link',{name:'成果管理'}).getAttribute('aria-current'),'page');
      assert.equal(await nav.getByRole('link',{name:'研究方向'}).count(),0);
      assert.equal(await page.evaluate(()=>new Set([...document.querySelectorAll('[id]')].map(e=>e.id)).size === document.querySelectorAll('[id]').length),true,'duplicate HTML IDs');
      const search = page.getByRole('searchbox',{name:'查找项目或负责人'});
      await search.fill('无此项目'); await page.getByText('没有匹配的项目或成员。').waitFor();
      assert.equal(await page.locator('.rr-direction-card').count(),0);
      await search.fill('甲同学'); await page.locator('.rr-direction-card h3').getByRole('link',{name:'示例方向'}).click();
      await page.getByRole('heading',{name:'所属项目 · 1'}).waitFor();
      await page.locator('.rr-project-card').getByRole('link',{name:'示例项目',exact:true}).click();
      const project = page.locator('#research-results');
      await project.getByRole('heading',{name:'示例项目',level:2,exact:true}).waitFor();
      await project.getByRole('button',{name:'重新读取项目证据'}).click();
      await project.getByRole('heading',{name:'原始图表与结果文件'}).waitFor();
      assert.match(await project.innerText(),/目前无法可靠判定/);
      assert.match(await project.innerText(),/3\/4/);
      await project.getByText('/data/example/evaluation.csv',{exact:true}).first().click();
      await project.getByRole('cell',{name:'对照'}).waitFor();
      await project.getByRole('img',{name:'测试图片'}).scrollIntoViewIfNeeded();
      await page.waitForFunction(()=>document.querySelector('.rr-figure img')?.naturalWidth>0);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,width+'px overflow');
      await project.getByText('定位原始证据（1）',{exact:true}).first().click();
      await project.getByRole('link',{name:'登记来源'}).first().click();
      await page.getByText('已存档的证据原文。').waitFor();
      assert.equal(await nav.getByRole('link',{name:'成果管理'}).getAttribute('aria-current'),'page');
      await page.getByRole('link',{name:'返回成果总览'}).click();
      for (const [section,heading] of [['comparison','跨方向验证进展'],['assets','成果资产'],['issues','证据缺口与冲突'],['actions','优先补做的工作'],['sources','取证范围与来源']]) {
        await page.getByText('资产、待核事项与完整证据索引',{exact:true}).click();
        await page.getByRole('link',{name:heading,exact:true}).click();
        await project.getByRole('heading',{name:heading,exact:true}).waitFor();
        assert.equal(new URL(page.url()).hash,'#research?section='+section);
        if (section==='sources') {
          assert.equal(workspaceReads,0);
          assert.equal(await project.getByRole('link',{name:'下载完整证据索引'}).getAttribute('href'),'api/research-results/evidence.zip');
          const workspaces = project.locator('details').filter({has:page.getByText('原表其余工作区',{exact:true})});
          await workspaces.locator('summary').first().click();
          await workspaces.getByText(/\/data\/workspace1/).click();
          await workspaces.getByText('sample1.csv',{exact:true}).waitFor();
          await workspaces.getByRole('button',{name:'下一页工作区'}).click();
          await workspaces.getByText(/\/data\/workspace2/).waitFor();
          await workspaces.getByRole('searchbox',{name:'搜索全部工作区'}).fill('sample1');
          await workspaces.getByText(/\/data\/workspace1/).waitFor();
          assert.equal(workspaceReads,2);
        }
        await project.getByRole('link',{name:'成果总览',exact:true}).click();
      }
      const download = page.waitForEvent('download');
      await page.getByRole('link',{name:'下载完整总结'}).click(); await download;
      await page.goto(base+'#research?project=missing');
      await project.getByRole('heading',{name:'没有找到对应的成果记录'}).waitFor();
      assert.deepEqual(errors,[]);
      console.log('PASS '+width+'px · results, attribution, evidence, raw figure/table, legacy citation, appendices and download');
      await page.close();
    }
    if (process.env.RESEARCH_RESULTS_EDITION) await realEdition(browser,process.env.RESEARCH_RESULTS_EDITION);
  } finally { await browser.close(); }
}
async function realEdition(browser,file) {
  const snapshot = JSON.parse(fs.readFileSync(file,'utf8'));
  const report = path.join(path.dirname(file),'report.md');
  const evidence = path.join(path.dirname(file),'evidence.zip');
  const server = http.createServer((request,response)=>{
    if (request.url === '/progress/api/research-results/report.md' && fs.existsSync(report)) {
      response.writeHead(200,{'Content-Type':'text/markdown','Content-Disposition':'attachment; filename=report.md'});
      fs.createReadStream(report).pipe(response);
    } else if (request.url === '/progress/api/research-results/evidence.zip' && fs.existsSync(evidence)) {
      response.writeHead(200,{'Content-Type':'application/zip','Content-Disposition':'attachment; filename=evidence.zip'});
      fs.createReadStream(evidence).pipe(response);
    } else { response.writeHead(404); response.end(); }
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const base = 'http://127.0.0.1:'+server.address().port+'/progress/';
  try {
    const images = new Map();
    const detailFiles = new Map();
    for (const project of snapshot.projects) {
      if (project.detail_url) detailFiles.set(new URL(project.detail_url,base).pathname,path.join(path.dirname(file),'projects',project.id+'.json'));
      for (const group of project.physical || []) for (const f of group.figures || []) {
        images.set(new URL(f.url,base).pathname,path.join(path.dirname(file),'figures',path.basename(f.asset)));
      }
    }
    const screenshots = process.env.RESEARCH_RESULTS_SCREENSHOTS;
    if (screenshots) fs.mkdirSync(screenshots,{recursive:true});
    for (const width of [1440,390,320]) {
      const page = await browser.newPage({viewport:{width,height:900},acceptDownloads:true});
      await page.route('**/*', route=>{
        const pathname = new URL(route.request().url()).pathname;
        if (pathname === '/progress/') return route.fulfill({path:path.resolve(__dirname,'../web/index.html')});
        if (assets.has(pathname)) return route.fulfill({path:path.resolve(__dirname,'../web',assets.get(pathname))});
        if (pathname === '/platform-theme.css') return route.fulfill({path:path.resolve(__dirname,'../../research-data-center-next/static/platform-theme.css')});
        if (pathname === '/progress/api/public') return route.fulfill({json:publicConfig});
        if (pathname === '/progress/api/research-results') return route.fulfill({json:snapshot});
        if ((snapshot.discovery?.urls || []).some(ref=>new URL(ref,base).pathname===pathname)) {
          return route.fulfill({path:path.join(path.dirname(file),'discovery',path.basename(pathname))});
        }
        if (pathname === '/progress/api/research-results/report.md' || pathname === '/progress/api/research-results/evidence.zip') return route.continue();
        if (detailFiles.has(pathname)) return route.fulfill({path:detailFiles.get(pathname)});
        if (images.has(pathname)) return route.fulfill({path:images.get(pathname)});
        return route.fulfill({status:404,body:''});
      });
      const errors=[]; page.on('pageerror',e=>errors.push(e.message));
      await page.goto(base+'#research');
      const expectedResults = snapshot.projects.flatMap(p=>p.results);
      await page.getByRole('heading',{name:'成果地图'}).waitFor();
      const cards = page.locator('.rr-outcome');
      assert.equal(await cards.count(),Math.min(9,expectedResults.length));
      while (await page.getByRole('button',{name:'显示更多成果'}).isVisible()) {
        await page.getByRole('button',{name:'显示更多成果'}).click();
      }
      assert.equal(await cards.count(),expectedResults.length);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      await page.getByRole('link',{name:'整体研究情况与方向目录'}).click();
      await page.getByRole('heading',{name:'核心研究方向'}).waitFor();
      assert.equal(await page.locator('.rr-direction-card').count(),snapshot.directions.length);
      assert.equal(await page.locator('.rr-direction-card .rr-project-card').count(),snapshot.projects.length);
      assert.ok(await page.locator('.rr-feature').count()>=1);
      const pictures = page.locator('.rr-feature img');
      const shown = await pictures.count();
      if (shown) {
        await pictures.evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
        await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
        assert.ok(await page.locator('.rr-direction-nav').evaluate(el=>el.compareDocumentPosition(document.querySelector('.rr-direction-card')) & Node.DOCUMENT_POSITION_FOLLOWING));
      }
      const overview = await page.screenshot(screenshots ? {path:path.join(screenshots,'overview-'+width+'.png')} : {});
      const ink = await page.evaluate(async data=>{
        const shot = new Image(); shot.src='data:image/png;base64,'+data; await shot.decode();
        const canvas=document.createElement('canvas'); canvas.width=shot.width; canvas.height=shot.height;
        const ctx=canvas.getContext('2d',{willReadFrequently:true}); ctx.drawImage(shot,0,0);
        return [...document.querySelectorAll('.rr-feature img')].map(img=>{
          const b=img.getBoundingClientRect(), x=Math.ceil(b.left), y=Math.max(0,Math.ceil(b.top));
          const w=Math.floor(b.width), h=Math.floor(Math.min(b.bottom,innerHeight)-y);
          if (w<=0 || h<15) return null;
          const pixels=ctx.getImageData(x,y,w,h).data;
          let marked=0;
          for (let i=0;i<pixels.length;i+=4) if (Math.min(pixels[i],pixels[i+1],pixels[i+2])<205) marked++;
          return marked/(w*h);
        });
      },overview.toString('base64'));
      assert.ok(ink.filter(v=>v!==null).every(v=>v>.002),'visible original contains ink '+JSON.stringify(ink));
      for (const [i,direction] of snapshot.directions.entries()) {
        const card = page.locator('.rr-direction-card').nth(i);
        assert.deepEqual(await card.locator('.rr-project-card h4 a').allTextContents(),
          snapshot.projects.filter(p=>p.direction_id===direction.id).map(p=>p.name));
      }
      for (const img of await pictures.all()) {
        await img.scrollIntoViewIfNeeded();
        await img.evaluate(el=>el.decode());
      }
      if (screenshots) await page.locator('.rr-direction-head').first().screenshot({path:path.join(screenshots,'evidence-'+width+'.png')});
      const reviewed = snapshot.projects.find(p=>p.detail_url && p.evidence_review?.tables?.length);
      if (reviewed) {
        const projectCard = page.locator('.rr-project-card').filter({has:page.getByRole('heading',{name:reviewed.name,exact:true})});
        await projectCard.getByText('查看最优判定、实验结果与原始文件',{exact:true}).click();
        await projectCard.getByRole('heading',{name:'实验原件复核'}).waitFor();
        await projectCard.getByRole('heading',{name:reviewed.evidence_review.tables[0].title,exact:true}).waitFor();
        assert.equal(new URL(page.url()).hash,'#research?section=directions');
      }
      if (fs.existsSync(report)) {
        const downloaded = page.waitForEvent('download');
        await page.getByRole('link',{name:'下载完整总结'}).click();
        assert.equal(fs.readFileSync(await (await downloaded).path(),'utf8'),fs.readFileSync(report,'utf8'));
      }
      const example = snapshot.projects.find(p=>p.physical?.some(g=>g.figures?.length)) || snapshot.projects[0];
      for (const project of width===1440 ? snapshot.projects : [example]) {
        await page.goto(base+'#research?project='+encodeURIComponent(project.id));
        await page.getByRole('heading',{name:project.name,level:2,exact:true}).waitFor();
        assert.equal(await page.locator('.rr-result').count(),project.results.length);
        if (project.evidence_review) {
          const review = project.evidence_review;
          for (const t of review.tables) {
            await page.getByRole('heading',{name:t.title,exact:true}).waitFor();
            assert.equal(await page.getByRole('region',{name:t.title,exact:true}).getByRole('row').count(),t.rows.length+1);
          }
          const firstSource = snapshot.sources.find(s=>s.id===review.source_ids[0]);
          await page.getByText([firstSource.host,firstSource.path].filter(Boolean).join(' · '),{exact:true}).first().waitFor();
        }
        const originals = page.locator('.rr-figure img');
        const expected = (project.physical || []).flatMap(g=>g.figures || []);
        assert.equal(await originals.count(),expected.length);
        for (const img of await originals.all()) { await img.scrollIntoViewIfNeeded(); await img.evaluate(el=>el.decode()); }
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      }
      await page.goto(base+'#research?section=sources');
      const filter = page.getByRole('searchbox',{name:'查找源文件、路径或引文'});
      await filter.waitFor();
      assert.equal(await page.locator('.rr-source').count(),Math.min(25,snapshot.sources.length));
      if (snapshot.sources.length>25) await page.getByRole('button',{name:'下一页',exact:true}).click();
      const changed = snapshot.sources.find(s=>s.observed_sha256 && s.sha256 && s.sha256!==s.observed_sha256);
      if (changed) {
        await filter.fill(changed.id);
        await page.getByText('归档 SHA-256 '+changed.sha256,{exact:true}).first().waitFor();
        await page.getByText('本次读取 SHA-256 '+changed.observed_sha256,{exact:true}).first().waitFor();
      }
      if (snapshot.discovery) {
        await page.getByText('原表其余工作区',{exact:true}).click();
        await page.getByText(/本页 \d+ 处工作区/).waitFor();
        const parts = (snapshot.discovery.urls || []).map(u=>JSON.parse(fs.readFileSync(path.join(path.dirname(file),'discovery',path.basename(u)),'utf8')).rows);
        if (parts.length) {
          assert.equal(parts.flat().length,snapshot.discovery.summary.root_count);
          const last = parts.at(-1);
          const sample = last.find(r=>r.sources.some(s=>s.aggregate_fields?.length)) || last.find(r=>r.sources.length) || last[0];
          const search = page.getByRole('searchbox',{name:'搜索全部工作区'});
          await search.fill(sample.path);
          const workspace = page.locator('[data-workspace='+JSON.stringify(sample.host+':'+sample.path)+']');
          await workspace.locator('summary').click();
          if (sample.sources.length) await workspace.getByText(sample.sources[0].relative_path,{exact:true}).first().waitFor();
        }
      }
      if (fs.existsSync(evidence)) {
        const downloaded = page.waitForEvent('download');
        await page.getByRole('link',{name:'下载完整证据索引'}).click();
        assert.deepEqual(fs.readFileSync(await (await downloaded).path()),fs.readFileSync(evidence));
      }
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      await page.goto(base+'#research?section=issues');
      const unassigned = snapshot.conflicts.filter(c=>!(c.project_ids || []).length && ((c.related_project_ids || []).length || String(c.title).startsWith('待归属')));
      if (unassigned.length) {
        await page.getByRole('heading',{name:'待归属的现场观察',exact:true}).waitFor();
        for (const observation of unassigned) await page.getByRole('heading',{name:observation.title,exact:true}).waitFor();
      }
      assert.deepEqual(errors,[]);
      console.log('PASS reviewed edition '+width+'px · '+snapshot.directions.length+' directions, '+snapshot.projects.length+' projects, '+snapshot.sources.length+' sources; selected '+shown+' images; first viewport ink '+ink.filter(v=>v!==null).map(v=>(v*100).toFixed(2)+'%').join(', '));
      await page.close();
    }
  } finally { server.close(); }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
