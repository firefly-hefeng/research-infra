/* Browser regressions against an isolated local server. No production mutations. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.RESEARCH_PREVIEW_URL || 'http://127.0.0.1:18771';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

(async () => {
  const browser = await chromium.launch({headless:true, ...(process.env.RESEARCH_CHROME_PATH ? {executablePath:process.env.RESEARCH_CHROME_PATH} : {})});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1050}});
    const errors=[]; page.on('pageerror', error=>errors.push(error.message));
    await page.goto(origin+'/#datasets/model-f54564863fdd7670');
    await page.getByRole('heading',{name:'输入',exact:true}).waitFor();
    assert.match(await page.locator('#dataset-detail').innerText(), /bfloat16/);
    assert.equal(await page.getByRole('heading',{name:'数据划分',exact:true}).count(),0);
    await page.screenshot({path:'/tmp/sounex-model-card-preview.png',fullPage:true,animations:'disabled'});
    await page.goto(origin+'/#datasets/shared-bench-bdfc77eebd1ea3a5e63f0e7b');
    await page.getByRole('heading',{name:'运行与评分规则',exact:true}).waitFor();
    assert.match(await page.locator('#dataset-detail').innerText(), /cn-ad-v1.6.3-eval-1/);
    await page.screenshot({path:'/tmp/sounex-benchmark-card-preview.png',fullPage:true,animations:'disabled'});
    await page.goto(origin+'/?storage=1#servers');
    await page.locator('.storage-disk').first().waitFor();
    await page.locator('#storage-entries tr').first().waitFor();
    assert(await page.locator('.storage-battery rect').first().evaluate(node=>node.getBoundingClientRect().height>10),'Battery fill must render under the production CSP');
    assert.match(await page.locator('#storage-entries tr').first().innerText(), /z-large-file.bin/);
    await page.selectOption('#storage-sort','file_size');
    await page.waitForFunction(()=>document.querySelector('.storage-browser').getAttribute('aria-busy')==='false');
    assert.match(await page.locator('#storage-entries tr').first().innerText(), /z-large-file.bin/);
    await page.screenshot({path:'/tmp/sounex-storage-preview.png',fullPage:true,animations:'disabled'});

    // A slow earlier navigation must not overwrite the later selected directory.
    let failures=false;
    await page.route('**/api/platform/storage?*',async route=>{
      const url=new URL(route.request().url());
      if(failures) return route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:{message:'测试：快照暂不可读'}})});
      if(url.searchParams.get('relative')==='checkpoints') await wait(500);
      try {await route.continue();} catch(error) {if(!/closed|handled|cancel/i.test(error.message)) throw error;}
    });
    await page.locator('#storage-entries [data-relative="checkpoints"]').click();
    await page.locator('[data-root]').first().click();
    await page.waitForFunction(()=>!document.querySelector('#storage-detail').hidden);
    await wait(650);
    assert.match(await page.locator('#storage-entries tr').first().innerText(), /z-large-file.bin/);
    assert.equal(await page.locator('#storage-breadcrumbs [data-relative="checkpoints"]').count(),0);
    failures=true;
    await page.click('#storage-refresh');
    await page.getByText('测试：快照暂不可读 当前保留上次结果。',{exact:true}).waitFor();
    assert.match(await page.locator('#storage-entries tr').first().innerText(), /z-large-file.bin/);

    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path:'/tmp/sounex-storage-mobile-preview.png',fullPage:true,animations:'disabled'});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Mobile viewport must not overflow');
    assert.deepEqual(errors,[]);
    console.log('PASS: typed model/benchmark cards, real size sort, stale-response cancellation, failed-read retention, desktop/mobile rendering, no browser exceptions.');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
