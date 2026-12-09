/* The progress highlight and workspace cards against controlled, read-only API responses. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const checkAssistant = require('./sounex_assistant_ui.cjs');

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
    case '/papers/api/literature-digest':
      return json({
        schema_version: 2,
        edition_at: observed,
        directions: {psych:'精神心理与情感计算', audio_llm:'音频大模型、记忆与可信推理', representation:'通用语音表征与副语言生成'},
        frontier: {
          edition_id: '20261205-071500-daily',
          scope: 'daily',
          mode: 'deepseek',
          features: [
            {id:'radar-fixture', title:'本期声学研究', short:'声学跨域验证', note:'验证不同抑郁量表下的声学标志物泛化性。', source:'测试期刊', date:'2026-12-03', direction_id:'psych', direction_name:'精神心理与情感计算', url:'https://example.org/study', doi:'10.2196/105737', art:1},
            {id:'slp-auto', title:'模型听到的声学线索与临床一致吗？', short:'临床听觉核对', note:'对比音频大模型声学描述与临床语音评分。', source:'arXiv', date:'2026-12-02', direction_id:'audio_llm', direction_name:'音频大模型、记忆与可信推理', url:'https://arxiv.org/abs/2611.27810', art:2},
            {id:'asr-auto', title:'开放权重语音转写模型支持术语检索', short:'术语检索转写', note:'可用于访谈录音中的人名与医学术语核对。', source:'FunAudioLLM', date:'2026-12-04', direction_id:'representation', direction_name:'通用语音表征与副语言生成', content_kind:'model_release', maturity_stage:'production_release', url:'https://huggingface.co/FunAudioLLM/Search-ASR', art:3}
          ],
          news: [
            {id:'brief-1', title:'Open ASR 榜单新增多语种转写评测', source:'Hugging Face Audio', date:'2026-12-01', content_kind:'leaderboard_update', url:'https://huggingface.co/spaces/hf-audio/open_asr_leaderboard', brief:true}
          ],
          items: [
            {id:'radar-fixture', title:'本期声学研究', source:'测试期刊', date:'2026-12-03', url:'https://example.org/study', doi:'10.2196/105737'},
            {id:'old', title:'超过 30 天', date:'2026-10-01', url:'https://example.org/old'},
            {id:'mirror', title:'另一来源的同项工作', doi:'10.2196/105737', date:'2026-11-16', url:'https://doi.org/10.2196/105737'}
          ]
        },
        recent:[{id:'radar-fixture',title:'本期声学研究',venue:'测试期刊',published_date:'2026-12-03',landing_url:'https://example.org/study'},
          {id:'old',title:'超过 30 天',published_date:'2026-10-01',landing_url:'https://example.org/old'},
          {id:'mirror',title:'另一来源的同项工作',doi:'10.2196/105737',published_date:'2026-11-16',landing_url:'https://doi.org/10.2196/105737'}],
        team_picks:[]
      });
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
  if (/^papers\/(?:frontier\.(?:js|css)|frontier-[1-8]\.webp|vendor\/swiper\/swiper-bundle\.min\.(?:js|css))$/.test(filename)) {
    const asset=path.resolve(staticRoot,'../../paper-library-next/web',filename.slice(7));
    res.writeHead(200,{'Content-Type':({js:'text/javascript',css:'text/css',webp:'image/webp'})[filename.split('.').pop()]});
    return res.end(fs.readFileSync(asset));
  }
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
      await checkAssistant(page);
      assert.equal(await page.getByRole('link',{name:'看前沿',exact:true}).getAttribute('href'),'#papers/frontier');
      assert.equal(await page.locator('#workbench-carousel').count(),0);
      const frontier=page.locator('#home-frontier');
      await frontier.getByText('本期声学研究',{exact:true}).waitFor();
      assert.equal(await frontier.locator('.rf-slide').count(),3);
      assert.doesNotMatch(await frontier.innerText(),/超过 30 天|另一来源的同项工作/);
      const dataCard=page.locator('#home-module-data');
      const team=page.locator('#home-module-progress'), compute=page.locator('#home-module-compute');
      const launchers=page.locator('#platform-launchers');
      assert.deepEqual(await launchers.locator('h2').allTextContents().then(names=>names.map(name=>name.trim())),['数据管理','团队进度','服务器资源']);
      const positions=await launchers.locator('article').evaluateAll(cards=>cards.map(card=>Math.round(card.getBoundingClientRect().top)));
      assert.equal(new Set(positions).size,width>=1001?1:3);
      const teamHero=page.locator('#hero-team-content'),teamLink=page.locator('#hero-team-link');
      // A pending progress request cannot block the other cards or the paper activity feed.
      await dataCard.getByText('最近整理的资料').waitFor();
      assert.match(await dataCard.innerText(),/资料卡整理/);
      assert.match(await dataCard.innerText(),/来源观察/);
      assert.equal(await dataCard.locator('a').first().getAttribute('href'),'#datasets/new');
      await teamHero.getByText('题名 <img src=x> 有原件',{exact:true}).waitFor();
      assert.equal(await teamHero.locator('img').count(),0);
      assert.equal(await teamLink.getAttribute('href'),'#papers/reader?paper='+paperId);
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
      await page.locator('#hero-previous').click();
      assert.match(await teamHero.textContent(),/本期团队完成一轮声学基线核验/);
      assert.equal(count('/progress/api/progress-digest'),digestBefore+1,'hero and card share one digest request');
      assert.equal(count('/papers/api/home'),papersBefore+1,'the banner reads the paper feed once');
      assert.equal(await team.locator('a').getAttribute('href'),'#progress/team?section=digest');
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      assert.equal(count('/api/platform/library'),before,'home only requests the limited recent view');
      await dataCard.locator('a').first().click();
      await page.locator('#dataset-detail').getByRole('heading',{name:'最近整理的资料'}).waitFor();
      assert.equal(count('/api/platform/library'),before+1,'full catalog is lazy-loaded only on entering data management');
      await page.goBack();
      for (let i=0;i<3 && (await teamLink.getAttribute('href'))!=='#papers/reader?paper='+paperId;i++)
        await page.locator('#hero-previous').click();
      await teamLink.click();
      assert.equal(new URL(page.url()).hash,'#papers/reader?paper='+paperId);
      await page.goBack();
      await team.locator('a').waitFor();
      assert.equal(count(activityEndpoint),activityBefore,'team activity is only loaded on the progress page');
      data.digest={document:null,status:{state:'pending'}};
      data.published=[{resource_id:'r1',title:'已发布的样例',published_at:observed}];
      data.paperFails=true;
      data.activityFails=true;
      data.nodes=[serverNode('server-47',true,[0])];
      await refresh();
      await team.getByText('2026-W48 团队周报').waitFor();
      assert.equal(await team.locator('a').getAttribute('href'),'#progress/team?week=2026-W48&section=weekly');
      await teamHero.getByText('已发布的样例').waitFor();
      assert.equal(await teamLink.getAttribute('href'),'#ingestion');
      await dataCard.getByText('已发布的样例').waitFor();
      assert.equal(await dataCard.locator('a').getAttribute('href'),'#ingestion');
      await compute.getByText(/暂无有效 GPU 快照/).waitFor();
      assert.equal(await compute.locator('progress').count(),0);
      data.paperFails=false;data.starred=false;data.activityFails=false;data.noRoster=true;
      data.published=[];
      data.paperWeek={id:'2026-W49',new_count:0,recommended_count:0};
      await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname==='/papers/api/home' && r.status()===200),refresh()]);
      // Unstarred papers (stars < 2) must NOT pollute Team Updates in the hero banner.
      assert.doesNotMatch(await teamHero.textContent(),/题名 <img src=x> 有原件/);
      data.paper401='module_login_required';
      await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname==='/papers/api/home' && r.status()===401),refresh()]);
      assert.match(await team.innerText(),/团队周报/);
      assert.equal(await page.locator('.session-recovery').count(),0,'an independent module session cannot expire the platform session');
      data.paper401='feishu_login_required';
      await refresh();
      await page.locator('.session-recovery').waitFor();
      assert.equal(await page.locator('#sounex-log').textContent(),'','expired gateway login clears the conversation');
      assert.equal(await page.locator('.home-module-content a').count(),0,'expired gateway login clears all previous private card data');
      await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
      assert.equal(await teamHero.textContent(),'登录后查看。');
      assert.deepEqual(errors,[]);
      await page.close();
      console.log('PASS '+width+'px: three launchers, layout, progress and paper highlights, frontier navigation and authentication');
    }
    assert.ok(requests.every(([method])=>method==='GET'));
    assert.ok(!requests.some(([,p])=>p.includes('community') || p.includes('/reading')));
  } finally {await browser.close();server.close();}
}
main().catch(error=>{console.error(error);server.close();process.exitCode=1;});
