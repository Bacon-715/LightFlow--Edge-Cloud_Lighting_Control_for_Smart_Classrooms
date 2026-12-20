// Open the generated file directly. The comparison must work without a server.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url');
const path=require('node:path');
const root=path.resolve(process.argv[2]||'runs/comparison');
async function main(){
  const browser=await chromium.launch({channel:'msedge',headless:true,args:['--no-proxy-server']});
  try{
    const page=await browser.newPage({viewport:{width:1320,height:960},offline:true});
    const errors=[];
    page.on('pageerror',e=>errors.push(String(e)));
    await page.goto(pathToFileURL(path.join(root,'策略对照.html')).href);
    const cell=i=>page.locator('#stats b').nth(i).textContent();
    assert.equal(await page.inputValue('#strategy'),'delay-60');
    assert.equal(await cell(0),'0');
    assert.equal(await page.locator('#rows tr').count(),16);
    assert.equal(await page.locator('.rail').count(),4);
    const aligned=()=>page.locator('.rail').evaluateAll(nodes=>{
      const boxes=nodes.map(n=>n.getBoundingClientRect());
      return boxes.every((b,i)=>b.width>150 && b.x===boxes[0].x && (!i||b.top>boxes[i-1].bottom));
    });
    assert(await aligned());
    await page.screenshot({path:path.join(root,'desktop.png')});
    await page.click('#baseline');
    assert.equal(await cell(0),'12');
    assert.equal(await cell(1),'174');
    await page.click('#default');
    await page.selectOption('#group','stress');
    assert.equal(await cell(1),'90');
    await page.selectOption('#zone','2');
    await page.selectOption('#hz','8 Hz');
    assert.equal(await cell(0),'2');
    await page.selectOption('#group','reference');
    await page.selectOption('#zone','0');
    await page.click('[data-id="delay-5"]');
    assert.equal(await cell(1),'0');
    assert.equal(await cell(2),'5');
    await page.locator('#time').evaluate(el=>{el.value=14;el.dispatchEvent(new Event('input'))});
    assert.match(await page.textContent('#point'),/断流/);
    await page.setViewportSize({width:390,height:844});
    await page.evaluate(()=>window.scrollTo(0,0));
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert(await aligned());
    await page.screenshot({path:path.join(root,'mobile.png')});
    const count=await page.evaluate(()=>{
      let n=0;
      for(const groupName of ['selection','stress','reference']){
        $('group').value=groupName;group();
        for(const s of $('scene').options){
          $('scene').value=s.value;
          for(const rate of [2,4,8]){
            $('hz').value=rate+' Hz';
            for(const id of Object.keys(data.policies)){
              $('strategy').value=id;render(true);
              if(!$('point').textContent.includes('当前策略'))throw Error('missing trace');
              n++;
            }
          }
        }
      }
      return n
    });
    assert.equal(count,624);
    assert.deepEqual(errors,[]);
    console.log('PASS offline comparison, 624 traces, default, stress, reference, desktop and mobile');
  }finally{ await browser.close(); }
}
main().catch(e=>{console.error(e);process.exitCode=1});
