/* Only run against an isolated preview with the explicitly synthetic card. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.RESEARCH_PREVIEW_URL;
const output = process.env.RESEARCH_PREVIEW_OUTPUT;
const tokenFile = process.env.RESEARCH_REVIEW_TEST_TOKEN_FILE;
(async () => {
  assert(origin && output && tokenFile, 'Need isolated preview URL/output/test token file');
  assert(['localhost','127.0.0.1'].includes(new URL(origin).hostname), 'Never publish test cards to production');
  const browser = await chromium.launch({headless:true, executablePath:process.env.RESEARCH_CHROME_PATH});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    const errors = []; page.on('pageerror', e=>errors.push(e.message));
    assert.equal((await page.request.get(origin+'/api/admin/resource-cards')).status(),403);
    await page.goto(origin+'/#resource-review');
    await page.locator('#review-token').fill(fs.readFileSync(tokenFile,'utf8').trim());
    await page.getByRole('button',{name:'进入审核',exact:true}).click();
    await page.locator('.review-toolbar').waitFor();
    assert.match(await page.locator('.review-toolbar').innerText(), /待审 \d+ 项/);
    const row = page.locator('.review-row').filter({hasText:'自动化验收示例（非真实资源）'}).filter({hasText:'待审核'});
    await row.getByRole('button',{name:'核对草稿'}).click();
    await page.locator('.review-comparison').waitFor();
    assert.match(await page.locator('.review-comparison').innerText(),/待发布草稿 · 大模型生成/);
    assert.equal(await page.evaluate(()=>window.__reviewInjected), undefined);
    await page.locator('.review-evidence summary').first().click();
    assert.equal(await page.evaluate(()=>window.__reviewInjected), undefined);
    await page.screenshot({path:path.join(output,'review-desktop.png'),fullPage:true});
    for (const width of [390,320]) {
      await page.setViewportSize({width,height:844});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1), 'Review must fit '+width+'px');
    }
    await page.screenshot({path:path.join(output,'review-mobile.png'),fullPage:true});
    await page.setViewportSize({width:1440,height:1000});
    await page.getByRole('button',{name:'确认发布',exact:true}).click();
    assert.match(await page.locator('#review-notice').innerText(), /先确认/);
    await page.locator('#review-confirm').check();
    await page.getByRole('button',{name:'确认发布',exact:true}).click();
    await page.locator('#review-notice').filter({hasText:'已发布。'}).waitFor();
    const approved = await (await page.request.get(origin+'/api/platform/library/card-review-test')).json();
    assert.equal(approved.card.content_sources.description.verification,'confirmed');
    assert.equal(approved.card.content_sources.description.origin,'llm');
    const real = await (await page.request.get(origin+'/api/platform/library/model-f54564863fdd7670')).json();
    assert(!real.card.publication, 'Real model remains unapproved');
    const readme = await page.request.get(origin+'/api/platform/library/card-review-test/README.md');
    assert.match(await readme.text(), /大模型生成 · 人工已核验/);
    const rows = await (await page.request.get(origin+'/api/admin/resource-cards')).json();
    const realRow = rows.items.find(v=>v.card_id==='model-f54564863fdd7670' && v.status==='pending');
    assert(realRow);
    await page.locator('.review-row').filter({hasText:'Qwen3-8B'}).filter({hasText:'待审核'}).getByRole('button',{name:'核对草稿'}).click();
    await page.locator('.review-comparison').waitFor();
    await page.screenshot({path:path.join(output,'deepseek-review.png'),fullPage:true});
    await page.getByRole('button',{name:'退出审核',exact:true}).click();
    await page.locator('#review-token').waitFor();
    assert.equal((await page.request.get(origin+'/api/admin/resource-cards')).status(),403);
    await page.goto(origin+'/#data-platform');
    await page.locator('.hub-list-card').first().waitFor();
    assert(await page.locator('#resource-review').isHidden());
    await page.goto(origin+'/#datasets/card-review-test');
    await page.locator('#dataset-detail h1').filter({hasText:'自动化验收'}).waitFor();
    assert.match(await page.locator('#dataset-detail').innerText(),/大模型生成 · 人工已核验/);
    assert.equal(await page.evaluate(()=>window.__reviewInjected),undefined);
    assert.deepEqual(errors,[]);
    const result={passed:true,scenarios:['admin login and denial','field diff and raw evidence','script text escaped',
      'desktop/390px/320px layouts','explicit confirmation','synthetic publication JSON/README/UI',
      'real DeepSeek draft stays pending','logout and navigation'],browser_errors:errors};
    fs.writeFileSync(path.join(output,'browser-verification.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify(result));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
