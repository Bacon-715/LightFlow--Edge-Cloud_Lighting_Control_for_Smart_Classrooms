// Optional browser test. The report must be usable from file://, offline.
const {chromium}=require('playwright');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const path=require('node:path');
const dir=path.resolve(process.argv[2]||'runs/v1.3.1');
async function main(){
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--no-proxy-server']});
 try{
  const p=await browser.newPage({offline:true,viewport:{width:1360,height:1000}});
  p.setDefaultTimeout(4500);
  const errors=[];
  p.on('pageerror',err=>errors.push(String(err)));
  await p.goto(pathToFileURL(path.join(dir,'跟踪与延时对照.html')).href);
  assert.deepEqual(errors,[]);
  const screen=async name=>p.screenshot({path:path.join(dir,name+'.png')});
  const aligned=async()=>p.evaluate(()=>{
    const boxes=[...document.querySelectorAll('.rail')].map(n=>n.getBoundingClientRect());
    return boxes.length===4&&boxes.every((r,i)=>r.width>150&&r.x===boxes[0].x&&(!i||r.top>=boxes[i-1].bottom));
  });
  assert(await aligned());
  assert.equal(await p.locator('#cards b').nth(1).innerText(),'0');
  await screen('replay');
  await p.selectOption('#method','none');
  assert.equal(await p.locator('#cards b').nth(1).innerText(),'15');
  await p.selectOption('#case','完全遮挡');
  await p.selectOption('#method','bytetrack');
  assert.equal(await p.locator('#cards b').nth(1).innerText(),'15');
  await p.selectOption('#policy','v2-60');
  assert.equal(await p.locator('#cards b').nth(1).innerText(),'0');
  await p.click('[data-tab=delay]');
  assert.equal(await p.locator('#compare b').first().innerText(),'40');
  await screen('delay');
  await p.selectOption('#set','stress');
  assert.equal(await p.locator('#compare b').nth(1).innerText(),'70');
  await p.click('[data-tab=tracks]');
  assert.match(await p.locator('#count').innerText(),/5,316/);
  await p.click('#speeds button:last-child');
  assert.match(await p.locator('#count').innerText(),/857/);
  await screen('tracking');
  await p.setViewportSize({width:390,height:850});
  for(const id of ['tracks','delay','play']){
    await p.click('[data-tab='+id+']');
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  await p.click('#reset');
  await p.evaluate(()=>window.scrollTo(0,0));
  assert(await aligned());
  await screen('mobile');
  const got=await p.evaluate(()=>{
    const rows=[];
    for(const name in D.timeline)for(const id in D.timeline[name]){
      const [method,mode,policy]=id.split('/');
      $('case').value=name;$('method').value=method;$('mode').value=mode;$('policy').value=policy;
      render(true);
      if(!document.querySelector('#detail').innerText.includes('当前灯态'))throw Error(id);
      rows.push([name,method,mode,policy,...metrics(D.timeline[name][id])]);
    }
    return rows
  });
  const file=require('node:fs').readFileSync(path.join(dir,'joint','joint-per-case.csv'),'utf8').replace(/^\ufeff/,'').trim().split(/\r?\n/);
  const fields=file.shift().split(',');
  const columns=['case','method','mode','policy','false_off_events','false_off_zone_s','empty_on_zone_s','entry_dark_zone_s'];
  const expected=file.map(line=>columns.map((k,i)=>{const v=line.split(',')[fields.indexOf(k)];return i<4?v:Number(v)}));
  assert.equal(got.length,490);
  assert.deepEqual(got,expected);
  assert.deepEqual(errors,[]);
  console.log('PASS all 490 timeline metrics match CSV, 3 views, desktop and mobile');
 }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1});
