/* The weekly banner and workspace cards against controlled, read-only API responses. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');

const staticRoot = path.resolve(__dirname, '../static');
const paperId = 'a'.repeat(64);
const observed = '2026-12-05T08:00:00+08:00';
const resource = (id,title,date) => ({id,title,kind:'dataset',source:'catalog',card:{reviewed_at:date},observed_at:'2026-10-01'});
const serverNode = (id,stale,utilization) => ({
  id,name:id,status:'online',stale,last_success_at:observed,gpus:utilization.map((percent,index) => ({
    index,utilization_percent:percent,processes:[],processes_omitted:0,
    memory_used_bytes:percent ? 2**30 : 0,memory_total_bytes:4*2**30
  }))
});
const requests = [];
let data;
let heldDigest;
let heldPapers;
const server = http.createServer((req,res) => {
  const url = new URL(req.url,'http://localhost');
  requests.push([req.method,url.pathname+url.search]);
  const json = (value,status=200) => {
    res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});
    res.end(JSON.stringify(value));
  };
  switch (url.pathname) {
    case '/api/session': return json({auth_enabled:false,authenticated:true});
    case '/api/summary': return json({total:0,by_kind:{},by_status:{},by_server:{},categories:[],sources:[],scope:{}});
    case '/api/platform/library':
      if (url.searchParams.get('view')==='recent') return json({items:[
        {id:'new',title:'最近整理的资料',when:'2026-12-01',date_kind:'reviewed'},
        {id:'old',title:'已观察的来源',when:'2026-09-15',date_kind:'observed'}]});
      return json({items:[resource('old','旧资料','2026-09-15'),resource('new','最近整理的资料','2026-12-01')],categories:[],themes:[]});
    case '/api/ingestion/published': return json({items:data.published});
    case '/progress/api/progress-digest':
      if (data.delayDigest) { heldDigest=()=>json(data.digest); return; }
      return json(data.digest);
    case '/progress/api/team': return json({items:data.noArchive?[]:[{week:'2026-W48',submitted:4}]});
    case '/progress/api/team/activity': {
      const week = url.searchParams.get('week');
      if (data.activityFails) return json({},503);
      const records = data.emptyWeek ? [] : [{member_id:'a',week},{member_id:'a',week},{member_id:'b',week:'2026-W48'}];
      return json({week,members:data.noRoster?[]:[{id:'a'},{id:'b'}],weekly_timetable:{weeks:[week],records},
        daily_records:data.emptyWeek?[]:[
          {member_id:'a',date:'2026-12-03',fields:{body:'内部表单原文'}},{member_id:'a',date:'2026-12-03'},
          {member_id:'b',date:'2026-12-04',content_deferred:true},{member_id:'b',date:'2026-12-05',shared:false},
          {member_id:'a',date:'2026-11-29'}]});
    }
    case '/api/platform/servers': return json({servers:data.nodes});
    case '/papers/api/home': {
      if (data.paper401) return json({error:{code:data.paper401}},401);
      const response={items:[{id:paperId,title:'题名 <img src=x> 有原件',stars:data.starred?2:0,created:observed}],mode:data.starred?'recommended':'recent',week:data.paperWeek};
      if (data.delayPapers) { heldPapers=()=>json(response); return; }
      return json(response,data.paperFails?503:200);
    }
    case '/papers/':
      res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});
      return res.end('<script src="/workspace-navigation.js"></script><h1>测试文献模块</h1>');
  }
  const filename = url.pathname==='/'?'index.html':url.pathname.slice(1);
  if (/^[\w-]+\.(js|css|html)$/.test(filename) && fs.existsSync(path.join(staticRoot,filename))) {
    res.writeHead(200,{'Content-Type':({'js':'text/javascript','css':'text/css','html':'text/html'})[filename.split('.').pop()]+'; charset=utf-8'});
    return res.end(fs.readFileSync(path.join(staticRoot,filename)));
  }
  res.writeHead(404); res.end();
});

async function main() {
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const base='http://127.0.0.1:'+server.address().port;
  const browser=await chromium.launch({headless:true,executablePath:process.env.RESEARCH_BROWSER_EXECUTABLE});
  try {
    for (const width of [1440,390,320]) {
      const page=await browser.newPage({viewport:{width,height:900},hasTouch:width<600,timezoneId:'America/Los_Angeles'});
      await page.clock.setFixedTime(new Date('2026-12-05T03:00:00+08:00'));
      const errors=[];
      page.on('pageerror',error=>errors.push(error.message));
      data={delayDigest:true,digest:{document:{engine:'DeepSeek',generated_at:observed,research_brief:{overview:[{text:'本期团队完成一轮声学基线核验。'}],findings:[{text:'声学指标仍待 <b> 独立验证。其余细节很长。'}]}},status:{state:'ready'}},
        paperWeek:{id:'2026-W49',new_count:12,recommended_count:4},
        published:[],nodes:[serverNode('server-47',false,[0,80]),serverNode('server-101',true,[95]),serverNode('server-139',false,[100])],starred:true,paperFails:false};
      heldDigest=null;
      const count = endpoint => requests.filter(([,p])=>p===endpoint).length;
      const refresh=()=>page.locator('#refresh').click();
      const before=count('/api/platform/library');
      const activityEndpoint='/progress/api/team/activity?week=2026-W49';
      const activityBefore=count(activityEndpoint);
      const papersBefore=count('/papers/api/home'),digestBefore=count('/progress/api/progress-digest');
      await page.goto(base+'/');
      const banner=page.locator('#home-week-activity'), range=page.locator('#home-week-range'), weeklyLink=page.locator('#home-week-link');
      await banner.getByText('1 / 2').waitFor();
      assert.equal(await range.innerText(),'2026/11/30 — 12/06');
      assert.match(await banner.innerText(),/本周日报 3 份 · 最近 12月4日/);
      assert.doesNotMatch(await banner.innerText(),/内部表单原文/);
      assert.equal(await weeklyLink.getAttribute('href'),'#progress/team?week=2026-W49&section=weekly');
      const dataCard=page.locator('#home-module-data');
      const team=page.locator('#home-module-progress'), papers=page.locator('#home-module-papers'), compute=page.locator('#home-module-compute');
      const teamHero=page.locator('#hero-team-content'), papersHero=page.locator('#hero-papers-content'),teamLink=page.locator('#hero-team-link');
      // A pending progress request cannot block the other three cards.
      await dataCard.getByText('最近整理的资料').waitFor();
      assert.match(await dataCard.innerText(),/资料卡整理/);
      assert.match(await dataCard.innerText(),/来源观察/);
      assert.equal(await dataCard.locator('a').first().getAttribute('href'),'#datasets/new');
      await papers.getByText('2 人推荐').waitFor();
      assert.match(await papersHero.textContent(),/新收录 12 篇.*本周获推荐 4 篇/);
      assert.equal(await papers.locator('img').count(),0);
      assert.equal(await papers.locator('a').getAttribute('href'),'#papers/reader?paper='+paperId);
      await compute.getByText('40%').first().waitFor({state:'attached'});
      assert.match(await compute.innerText(),/1 张/);
      assert.match(await compute.innerText(),/1 \x2f 8 GiB/);
      assert.equal(heldDigest instanceof Function,true);
      data.delayDigest=false;heldDigest();
      await team.getByText('本期团队完成一轮声学基线核验。').waitFor();
      assert.match(await teamHero.textContent(),/声学指标仍待 <b> 独立验证。/);
      assert.doesNotMatch(await teamHero.textContent(),/其余细节/);
      assert.equal(await teamHero.locator('b').count(),0);
      assert.equal(await teamLink.getAttribute('href'),'#progress/team?section=digest');
      assert.equal(count('/progress/api/progress-digest'),digestBefore+1,'hero and card share one digest request');
      assert.equal(count('/papers/api/home'),papersBefore+1,'hero and card share one paper request');
      assert.equal(await team.locator('a').getAttribute('href'),'#progress/team?section=digest');
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      assert.equal(count('/api/platform/library'),before,'home only requests the limited recent view');
      await dataCard.locator('a').first().click();
      await page.locator('#dataset-detail').getByRole('heading',{name:'最近整理的资料'}).waitFor();
      assert.equal(count('/api/platform/library'),before+1,'full catalog is lazy-loaded only on entering data management');
      await page.goBack();
      await papers.locator('a').click();
      assert.equal(new URL(page.url()).hash,'#papers/reader?paper='+paperId);
      await page.goBack();
      await team.locator('a').waitFor();
      assert.equal(count(activityEndpoint),activityBefore+1,'returning to the workspace reuses the weekly banner');
      data.digest={document:null,status:{state:'pending'}};
      data.published=[{resource_id:'r1',title:'已发布的样例',published_at:observed}];
      data.paperFails=true;
      data.activityFails=true;
      data.nodes=[serverNode('server-47',true,[0])];
      await refresh();
      await team.getByText('2026-W48 团队周报').waitFor();
      assert.equal(await team.locator('a').getAttribute('href'),'#progress/team?week=2026-W48&section=weekly');
      assert.equal(await teamLink.getAttribute('href'),'#progress/team?week=2026-W48&section=weekly');
      assert.match(await teamHero.textContent(),/最近一期周报汇总（2026-W48）收录了 4 份周报/);
      await dataCard.getByText('已发布的样例').waitFor();
      await banner.getByText('本周汇报暂时无法读取。').waitFor();
      assert.doesNotMatch(await banner.innerText(),/0/);
      assert.equal(await dataCard.locator('a').getAttribute('href'),'#ingestion');
      await papers.getByText(/暂时无法读取/).waitFor();
      assert.equal(await papersHero.textContent(),'暂时无法读取。');
      await compute.getByText(/暂无有效 GPU 快照/).waitFor();
      assert.equal(await compute.locator('progress').count(),0);
      data.paperFails=false;data.starred=false;data.activityFails=false;data.noRoster=true;
      data.paperWeek={id:'2026-W49',new_count:0,recommended_count:0};
      await refresh();
      await papers.getByText('最近收录').waitFor();
      assert.match(await papersHero.textContent(),/新收录 0 篇.*本周获推荐 0 篇/);
      await banner.getByText(/已有 1 人交周报/).waitFor();
      assert.doesNotMatch(await papers.innerText(),/人推荐/);
      if (width===1440) {
        data.paperWeek={id:'2026-W49',new_count:null,recommended_count:3};
        await refresh();
        await papersHero.getByText('新收录 数量待核实').waitFor({state:'attached'});
        assert.match(await papersHero.textContent(),/本周获推荐 3 篇/);
        data.emptyWeek=true;data.noRoster=false;
        data.noArchive=true;
        await page.clock.setFixedTime(new Date('2027-01-03T15:59:59Z'));
        await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
        await banner.getByText('0 / 2').waitFor();
        await papersHero.getByText('本周文献统计暂缺。').waitFor({state:'attached'});
        await teamHero.getByText(/暂无已生成/).waitFor({state:'attached'});
        assert.match(await banner.innerText(),/本周日报 0 份/);
        assert.equal(await range.innerText(),'2026/12/28 — 2027/01/03');
        assert.equal(await weeklyLink.getAttribute('href'),'#progress/team?week=2026-W53&section=weekly');
        data.emptyWeek=false;data.noArchive=false;
        data.paperWeek={id:'2027-W01',new_count:2,recommended_count:1};data.delayPapers=true;heldPapers=null;
        const beforeRollover=count('/papers/api/home');
        await page.clock.setFixedTime(new Date('2027-01-03T16:00:00Z'));
        await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
        await banner.getByText('1 / 2').waitFor();
        assert.equal(await papersHero.textContent(),'正在读取本周文献…');
        assert.equal(count('/papers/api/home'),beforeRollover+1,'old-week paper cache is invalidated immediately');
        data.delayPapers=false;heldPapers();
        await papersHero.getByText('新收录 2 篇').waitFor({state:'attached'});
        assert.match(await banner.innerText(),/本周日报 0 份/);
        assert.equal(await range.innerText(),'2027/01/04 — 01/10');
        assert.equal(await weeklyLink.getAttribute('href'),'#progress/team?week=2027-W01&section=weekly');
      }
      data.paper401='module_login_required';
      await refresh();
      await papers.getByText(/暂时无法读取/).waitFor();
      assert.equal(await papersHero.textContent(),'当前会话没有此模块的访问权限。');
      assert.match(await team.innerText(),/团队周报/);
      assert.equal(await page.locator('.session-recovery').count(),0,'an independent module session cannot expire the platform session');
      data.paper401='feishu_login_required';
      await refresh();
      await page.locator('.session-recovery').waitFor();
      assert.equal(await page.locator('.home-module-content a').count(),0,'expired gateway login clears all previous private card data');
      await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
      assert.equal(await weeklyLink.isVisible(),false);
      assert.equal(await range.innerText(),'');
      assert.equal(await banner.innerText(),'登录后查看本周汇报。');
      assert.equal(await teamHero.textContent(),'登录后查看。');
      assert.equal(await papersHero.textContent(),'登录后查看。');
      assert.deepEqual(errors,[]);
      await page.close();
      console.log('PASS '+width+'px: Shanghai reporting week, live report counts, four independent cards, deep links and module/gateway authentication');
    }
    assert.ok(requests.every(([method])=>method==='GET'));
    assert.ok(!requests.some(([,p])=>p.includes('community') || p.includes('/reading')));
  } finally {await browser.close();server.close();}
}
main().catch(error=>{console.error(error);server.close();process.exitCode=1;});
