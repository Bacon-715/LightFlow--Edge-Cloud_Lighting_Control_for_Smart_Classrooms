// Local HTML only, with the network explicitly disabled.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs/promises');
const {pathToFileURL} = require('node:url');

(async () => {
  const dir = path.resolve(process.argv[2] || 'runs/spatial/benchmark');
  const browser = await chromium.launch({channel:'msedge', headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1340,height:1030},offline:true});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(pathToFileURL(path.join(dir,'照明策略对照.html')).href);
    assert.equal(await page.locator('#comparison tbody tr').count(), 8);
    assert.equal(await page.locator('#plot .rail').count(), 6);
    const reading=()=>page.locator('#reading').innerText();
    async function exportTable(button,filename,count) {
      const [download]=await Promise.all([page.waitForEvent('download'),page.click(button)]);
      assert.equal(download.suggestedFilename(),filename);
      const rows=(await fs.readFile(await download.path(),'utf8')).trim().split(/\r?\n/);
      assert.equal(rows.length,count+1);
      await download.delete();
      return rows;
    }
    const summary=await exportTable('#compareCsv','LightFlow-all-comparison.csv',8);
    assert.match(summary[8],/^"all","v2","六区 · 自适应 V2"/);
    assert.match(await reading(),/需求 010000.*输出 010000/);
    await page.screenshot({path:path.join(dir,'desktop.png'),fullPage:true});
    await page.selectOption('#filter','occluded');
    await page.getByRole('button',{name:'六区 · 60 秒',exact:true}).click();
    assert.match(await reading(),/需求 010000.*输出 000000/);
    assert.equal(await page.locator('#cards b').nth(1).textContent(),'8');
    const table=await exportTable('#compareCsv','LightFlow-occluded-comparison.csv',8);
    assert.match(table[7],/^"occluded","delay"/);
    const trace=await exportTable('#traceCsv','LightFlow-occluded-delay.csv',480);
    assert.equal(trace[195],'"occluded","delay","97","0","1","0","0","0","0","0","0","0","0","0","0"');
    await page.selectOption('#scene','failure');
    await page.locator('#sample').fill('70');
    assert.match(await reading(),/35 秒.*需求 001000.*输出 000001/);
    await page.locator('#sample').fill('76');
    assert.match(await reading(),/38 秒.*需求 001000.*输出 001001/);
    await page.setViewportSize({width:390,height:844});
    for (const scene of ['empty','study','walk','group','failure','occluded','all']) {
      await page.selectOption('#filter',scene);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    }
    await page.screenshot({path:path.join(dir,'mobile.png'),fullPage:true});
    assert.deepEqual(errors,[]);
    console.log('PASS offline selector, both CSV exports, demand, hold and recovery at 35/38 s, desktop and mobile');
  } finally {
    await browser.close();
  }
})().catch(e=>{console.error(e);process.exitCode=1});
