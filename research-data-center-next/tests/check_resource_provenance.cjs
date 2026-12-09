/* Run against an isolated preview with explicitly prepared, labelled drafts. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.RESEARCH_PREVIEW_URL;
const output = process.env.RESEARCH_PREVIEW_OUTPUT;

(async () => {
  assert(origin && output, 'Set isolated preview URL and output directory');
  const browser = await chromium.launch({headless:true,
    ...(process.env.RESEARCH_CHROME_PATH ? {executablePath:process.env.RESEARCH_CHROME_PATH} : {})});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    const errors=[];
    page.on('pageerror', e=>errors.push(e.message));
    const api = await page.request.get(origin+'/api/platform/library');
    assert.equal(api.status(),200);
    const library=await api.json();
    for (const [title,kind] of [['MOSI','dataset'],['Qwen3-8B','model'],['ADBench','bench']]) {
      const item=library.items.find(v=>v.title===title);
      assert(item && item.card.generation.contains_llm);
      assert.equal(item.card.content_sources.description.origin,'llm');
      assert.equal(item.card.content_sources.description.verification,'pending');
      const readme=await page.request.get(origin+'/api/platform/library/'+item.id+'/README.md');
      assert.equal(readme.status(),200);
      assert.match(await readme.text(),/大模型生成 · 待核验/);
      await page.goto(origin+'/#datasets/'+item.id);
      await page.locator('#dataset-detail h1').filter({hasText:title}).waitFor();
      assert(await page.locator('#dataset-detail .hub-content-source').count()>=2);
      assert.match(await page.locator('#dataset-detail').innerText(),/大模型生成 · 待核验/);
      await page.screenshot({path:path.join(output,kind+'-card-desktop.png'),fullPage:true});
      await page.locator('.hub-audit > summary').click();
      await page.locator('.hub-field-source > summary').first().click();
      assert.match(await page.locator('.hub-audit').innerText(),/Codex/);
      for (const width of [390,320]) {
        await page.setViewportSize({width,height:844});
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1), title+' must fit '+width+'px');
      }
      await page.screenshot({path:path.join(output,kind+'-card-mobile.png'),fullPage:true});
      await page.setViewportSize({width:1440,height:1000});
    }
    const legacy=library.items.find(v=>v.title==='Coswara');
    assert(legacy && !legacy.card.generation.contains_llm);
    assert.equal(legacy.card.content_sources.summary.origin,'unknown');
    await page.goto(origin+'/#data-platform');
    await page.locator('.hub-list-card').first().waitFor();
    assert.deepEqual(errors,[]);
    const result={passed:true,scenarios:['dataset/model/bench pending labels','JSON and README provenance',
      'source details','390px and 320px layouts','legacy origin remains unknown'],browser_errors:errors};
    fs.writeFileSync(path.join(output,'browser-verification.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify(result));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
