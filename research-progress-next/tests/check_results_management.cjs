/* Isolated UI fixtures; never published research data. */
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {assets,browserOptions}=require('./browser_fixture.cjs');
const {chromium}=require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const revision='a'.repeat(64), base='http://127.0.0.1/progress/';
const content={algorithm:'先统一语音表征，再以独立数据评价筛查与解释',summary:'用语音帮助筛查风险。',progress:'已完成一批测试。',result:['同一批输入在迁移前后得到一致输出。这项检查覆盖文件完整性与接口行为，还需要独立数据来判断实际表现。','另一组接口测试完成模块调用、报告生成与离线加载的检查。不同实验使用的数据、比较条件和统计单位分别保留，不能把这些结论合成一个准确率。','跨来源评测的结果分别记录在原始表格中。这里保留每一项测试的条件与未完成的验证，供管理者查阅对应实验。'].join('\n'),limits:'尚未换一批数据验证。',next_step:'补做独立验证。',source_ids:['s'],result_refs:[{project_id:'p',result_id:'r'}]};
const catalogue={revision,as_of:'2026-12-02',overview:'测试成果',directions:[{id:'d',name:'测试方向',question:'解决什么问题',method_overview:content.algorithm,method_source_ids:['s'],route:'以独立数据与固定评价方案验证。'}],projects:[{id:'p',direction_id:'d',name:'测试项目',owners:['甲'],results:[{id:'r',title:'测试结果',source_ids:['s']}],source_ids:['s']}],sources:[{id:'s',title:'测试依据',path:'/fixture/result.json'}],assets:[],conflicts:[],actions:[]};
(async()=>{
  const browser=await chromium.launch(browserOptions);
  try {
    for(const width of [1440,390,320]) {
      const page=await browser.newPage({viewport:{width,height:900},acceptDownloads:true});
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      let manual=null,saved=null,canManage=true,conflict=true;
      const shots=process.env.RESEARCH_RESULTS_SCREENSHOTS;if(shots)fs.mkdirSync(shots,{recursive:true});
      await page.route('**/*',route=>{
        const u=new URL(route.request().url()), p=u.pathname;
        if(p==='/progress/')return route.fulfill({path:path.resolve(__dirname,'../web/index.html')});
        if(assets.has(p))return route.fulfill({path:path.resolve(__dirname,'../web',assets.get(p))});
        if(p==='/platform-theme.css')return route.fulfill({path:path.resolve(__dirname,'../../research-data-center-next/static/platform-theme.css')});
        if(p==='/progress/api/research-results')return route.fulfill({json:catalogue});
        if(p==='/progress/api/research-results/management') {
          if(route.request().method()==='POST') {
            if(conflict){conflict=false;return route.fulfill({status:409,json:{error:'另一位管理者已保存修改，请重新读取后再编辑'}});}
            saved=route.request().postDataJSON();
            assert.equal(route.request().headers()['x-requested-with'],'ResearchWeekly');
            manual={...saved.content,version:1,author:'负责人',updated_at:'2026-12-02',catalogue_revision:revision,needs_review:false};
            return route.fulfill({json:{status:'saved',version:1}});
          }
          return route.fulfill({json:{catalogue_revision:revision,can_manage:canManage,items:[{target_type:'direction',target_id:'d',name:'测试方向',automatic:content,manual},{target_type:'project',target_id:'p',name:'测试项目',automatic:content,manual:null}]}});
        }
        if(p.startsWith('/progress/api/')) return route.fulfill({json:{members:[]}});
        return route.fulfill({status:404,body:''});
      });
      await page.goto(base+'#research?direction=d');
      const summary=page.locator('.rr-algorithm-summary').first();
      await summary.getByRole('button',{name:'修改说明',exact:true}).waitFor();
      assert.equal(await summary.locator('.rr-summary-result').count(),0,'direction summary should not repeat associated project links');
      await page.locator('.rr-project-card').getByRole('link',{name:'查看项目完整成果 →',exact:true}).waitFor();
      await summary.locator('.rr-summary-main dt').filter({hasText:'整体方法'}).waitFor();
      assert.equal(await page.locator('.rr-feature').count(),0,'direction must not feature an individual experiment');
      await page.locator('.rr-direction-head').getByText('以独立数据与固定评价方案验证。',{exact:true}).waitFor();
      await summary.locator('.rr-summary-main').getByText(content.algorithm,{exact:true}).waitFor();
      const layout=await page.locator('.rr-direction-card').evaluate(card=>{
        const head=card.querySelector('.rr-direction-head'),summary=card.querySelector('.rr-algorithm-summary');
        return {cols:getComputedStyle(head).gridTemplateColumns.split(' ').length,headWidth:head.getBoundingClientRect().width,summaryWidth:summary.getBoundingClientRect().width};
      });
      assert.equal(layout.cols,1,'direction without feature must not reserve an empty column');
      assert.ok(layout.summaryWidth>=layout.headWidth-2,'summary should span full reading area');
      const readingLayout=await summary.evaluate(block=>{
        const main=block.querySelector('.rr-summary-main').getBoundingClientRect();
        const next=block.querySelector('.rr-summary-next').getBoundingClientRect();
        const columns=block.querySelector('.rr-summary-columns').getBoundingClientRect();
        const panels=[...block.querySelectorAll('.rr-summary-next > dl')].map(el=>({top:el.getBoundingClientRect().top,width:el.getBoundingClientRect().width}));
        return {mainWidth:main.width,columnsWidth:columns.width,mainBottom:main.bottom,nextTop:next.top,panels};
      });
      assert.ok(readingLayout.mainWidth>=readingLayout.columnsWidth-2,'long results should use full reading width');
      assert.ok(readingLayout.nextTop>=readingLayout.mainBottom,'limits and next step must follow long results');
      assert.equal(readingLayout.panels.length,2);
      if(width>700)assert.ok(Math.abs(readingLayout.panels[0].top-readingLayout.panels[1].top)<2,'follow-up sections sit side by side');
      else assert.ok(readingLayout.panels[1].top>readingLayout.panels[0].top,'follow-up sections stack on phones');
      if(shots)await page.screenshot({path:path.join(shots,'direction-'+width+'.png'),fullPage:true});
      await summary.getByRole('button',{name:'修改说明',exact:true}).click();
      await page.getByRole('heading',{name:'修改说明 · 测试方向',exact:true}).waitFor();
      const editor=page.locator('.rr-editor');
      await editor.getByLabel('方向要解决什么问题',{exact:true}).fill('人工核对后的简要说明。');
      assert.equal(await page.locator('.rr-summary-reading').first().isVisible(),false);
      await page.getByRole('button',{name:'返回说明',exact:true}).click();
      await summary.getByRole('button',{name:'上传修订',exact:true}).click();
      assert.equal(await editor.getByLabel('方向要解决什么问题',{exact:true}).inputValue(),'人工核对后的简要说明。');
      if(shots){await page.evaluate(()=>window.scrollTo(0,0));await page.screenshot({path:path.join(shots,'editor-'+width+'.png'),fullPage:true});}
      const downloading=page.waitForEvent('download');
      await editor.getByRole('button',{name:'下载 JSON 模板'}).click();
      const downloaded=await downloading;
      const payload=JSON.parse(fs.readFileSync(await downloaded.path(),'utf8'));
      assert.equal(payload.target_id,'d');assert.equal(payload.expected_version,0);
      payload.content.summary='从上传文件载入的说明。';
      await editor.getByLabel('上传 JSON 修订文件').setInputFiles({name:'summary.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(payload))});
      await page.getByText('已载入，请检查内容后保存。').waitFor();
      await editor.getByRole('button',{name:'保存修改'}).click();
      await editor.getByRole('status').filter({hasText:'可先下载 JSON 保存本次编辑'}).waitFor();
      assert.equal(await editor.getByLabel('方向要解决什么问题',{exact:true}).inputValue(),'从上传文件载入的说明。');
      await editor.getByRole('button',{name:'保存修改'}).click();
      await page.getByText('负责人 · 2026-12-02 · 管理者修订',{exact:true}).waitFor();
      assert.equal(saved.content.summary,'从上传文件载入的说明。');
      assert.equal(saved.content.result_refs[0].result_id,'r');
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,width+'px overflow');
      await page.goto(base+'#research?project=p');
      await page.locator('.rr-algorithm-summary').getByRole('link',{name:'查看项目成果 · 测试项目',exact:true}).waitFor();
      await page.locator('.rr-summary-heading').getByRole('button',{name:'修改说明',exact:true}).click();
      await page.getByRole('heading',{name:'修改说明 · 测试项目',exact:true}).waitFor();
      await page.getByRole('button',{name:'返回说明',exact:true}).click();
      manual.needs_review=true;manual.catalogue_revision='b'.repeat(64);canManage=false;
      await page.goto(base+'#research?direction=d');await page.reload();
      await page.getByText('原始资料已更新，旧修订待核对',{exact:false}).waitFor();
      await page.getByText(content.summary,{exact:true}).waitFor();
      assert.equal(await page.getByRole('button',{name:'修改说明',exact:true}).count(),0);
      await page.getByText('当前为只读。修改需使用已授权的飞书账号；已登录但无法修改时，请联系项目管理者。',{exact:true}).waitFor();
      assert.match(await page.getByRole('link',{name:'登录 / 切换账号'}).getAttribute('href'),/auth\/login\?return_to=/);
      await page.getByText('查看上一版人工说明',{exact:true}).click();
      await page.getByText('从上传文件载入的说明。',{exact:true}).waitFor();
      assert.deepEqual(errors,[]);
      console.log('PASS '+width+'px · full-width detail, top actions, editor return, JSON upload/download, conflict retention and reader permissions');
      await page.close();
    }
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
