/* Isolated UI fixtures; never published research data. */
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {assets,browserOptions}=require('./browser_fixture.cjs');
const {chromium}=require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const revision='a'.repeat(64), base='http://127.0.0.1/progress/';
const content={algorithm:'算法甲',summary:'用语音帮助筛查风险。',progress:'已完成一批测试。',result:'同一批测试中通过了 3 项。',limits:'尚未换一批数据验证。',next_step:'补做独立验证。',source_ids:['s'],result_refs:[{project_id:'p',result_id:'r'}]};
const catalogue={revision,as_of:'2026-12-02',overview:'测试成果',directions:[{id:'d',name:'测试方向',question:'解决什么问题'}],projects:[{id:'p',direction_id:'d',name:'测试项目',owners:['甲'],results:[{id:'r',title:'测试结果',source_ids:['s']}],source_ids:['s']}],sources:[{id:'s',title:'测试依据',path:'/fixture/result.json'}],assets:[],conflicts:[],actions:[]};
(async()=>{
  const browser=await chromium.launch(browserOptions);
  try {
    for(const width of [1440,390]) {
      const page=await browser.newPage({viewport:{width,height:900},acceptDownloads:true});
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      let manual=null,saved=null,canManage=true;
      await page.route('**/*',route=>{
        const u=new URL(route.request().url()), p=u.pathname;
        if(p==='/progress/')return route.fulfill({path:path.resolve(__dirname,'../web/index.html')});
        if(assets.has(p))return route.fulfill({path:path.resolve(__dirname,'../web',assets.get(p))});
        if(p==='/platform-theme.css')return route.fulfill({path:path.resolve(__dirname,'../../research-data-center-next/static/platform-theme.css')});
        if(p==='/progress/api/research-results')return route.fulfill({json:catalogue});
        if(p==='/progress/api/research-results/management') {
          if(route.request().method()==='POST') {
            saved=route.request().postDataJSON();
            assert.equal(route.request().headers()['x-requested-with'],'ResearchWeekly');
            manual={...saved.content,version:1,author:'负责人',updated_at:'2026-12-02',catalogue_revision:revision,needs_review:false};
            return route.fulfill({json:{status:'saved',version:1}});
          }
          return route.fulfill({json:{catalogue_revision:revision,can_manage:canManage,items:[{target_type:'direction',target_id:'d',name:'测试方向',automatic:content,manual}]}});
        }
        return route.fulfill({json:{members:[]}});
      });
      await page.goto(base+'#research?direction=d');
      await page.getByText('修改说明或上传修订',{exact:true}).click();
      const editor=page.locator('.rr-editor');
      await editor.getByLabel('项目要解决什么问题',{exact:true}).fill('人工核对后的简要说明。');
      const downloading=page.waitForEvent('download');
      await editor.getByRole('button',{name:'下载 JSON 模板'}).click();
      const downloaded=await downloading;
      const payload=JSON.parse(fs.readFileSync(await downloaded.path(),'utf8'));
      assert.equal(payload.target_id,'d');assert.equal(payload.expected_version,0);
      payload.content.summary='从上传文件载入的说明。';
      await editor.getByLabel('上传 JSON 修订文件').setInputFiles({name:'summary.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(payload))});
      await page.getByText('已载入，请检查内容后保存。').waitFor();
      await editor.getByRole('button',{name:'保存修改'}).click();
      await page.getByText('负责人 · 2026-12-02 · 管理者修订',{exact:true}).waitFor();
      assert.equal(saved.content.summary,'从上传文件载入的说明。');
      assert.equal(saved.content.result_refs[0].result_id,'r');
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,width+'px overflow');
      manual.needs_review=true;manual.catalogue_revision='b'.repeat(64);canManage=false;
      await page.reload();
      await page.getByText('原始资料已更新，旧修订待核对',{exact:false}).waitFor();
      await page.getByText(content.summary,{exact:true}).waitFor();
      assert.equal(await page.getByText('修改说明或上传修订',{exact:true}).count(),0);
      await page.getByText('查看上一版人工说明',{exact:true}).click();
      await page.getByText('从上传文件载入的说明。',{exact:true}).waitFor();
      assert.deepEqual(errors,[]);
      console.log('PASS '+width+'px · manager editing, JSON upload/download, source references, human revision retention and reader permissions');
      await page.close();
    }
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
