// Run the embedded ESP page in Edge, with status and stats intercepted locally.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--no-proxy-server']});
 try{
  const page=await browser.newPage();
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const data={protocol:4,firmware:'1.4',lightLevel:300,manualMode:false,link:'online',
              peopleCount:[1,0,0,0,0,3],channelZone:[1,2,3,4,5,6],1:true,6:true};
  await page.route('**/*',route=>{
   const url=new URL(route.request().url());
   if(url.host!=='board.test')return route.abort();
   if(url.pathname==='/')return route.fulfill({path:path.join(__dirname,'../firmware/main/display.html'),contentType:'text/html; charset=utf-8'});
   if(url.pathname==='/status')return route.fulfill({json:data});
   return route.fulfill({json:{savedPercent:66.7}});
  });
  await page.goto('http://board.test/');
  const panel=page.locator('#sensorPanel');
  const wait=msg=>page.waitForFunction(msg=>document.querySelector('#sensorPanel').innerText.includes(msg),msg,{timeout:5000});
  await wait('Z6 · 回路 6');
  assert.match(await panel.innerText(),/3 人/);
  data.peopleCount=[2,0,1];data.channelZone=[3,2,1,1,2,3];data.manualMode=true;
  await wait('Z3 · 回路 1 / 6');
  assert(!/Z6/.test(await panel.innerText()));
  assert(await page.locator('#manualModeBtn').evaluate(b=>b.classList.contains('active')));
  data.protocol=3;data.manualMode=false;
  await page.waitForFunction(()=>!document.querySelector('#sensorPanel').innerText.includes('Z3'),null,{timeout:5000});
  assert.match(await panel.innerText(),/2 人/);
  assert.deepEqual(errors,[]);
  console.log('PASS embedded panel: 6 independent, 3 grouped, manual takeover and LF3');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
