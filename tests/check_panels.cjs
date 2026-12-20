// Optional, requires Node.js and Playwright. Run on an isolated test board only.
const {chromium} = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const out = path.resolve(__dirname,'../runs');
const base = 'http://192.168.4.1';
const results = {time:new Date().toISOString(), checks:[]};
const save = () => fs.writeFileSync(path.join(out,'panel-check.json'),JSON.stringify(results,null,2));
function passed(label){
    results.checks.push(label);
    console.log('PASS',label);
}

function setCounts(front,middle,back) {
    return new Promise((resolve,reject)=>{
        const s = require('node:net').connect(8888,'192.168.4.1',()=>s.end(['people',front,middle,back].join(' ')));
        let reply = '';
        s.setTimeout(2500,()=>s.destroy(new Error('TCP timeout')));
        s.on('data',b=>reply+=b);
        s.on('error',reject);
        s.on('end',()=>reply==='OK\n'?resolve():reject(Error('Missing ACK')));
    });
}

async function exercise(browser){
    const context = await browser.newContext({viewport:{width:1500,height:1020}});
    const board = context.request;
    async function json(route){
        const r = await board.get(base+route,{timeout:2300});
        assert(r.ok());
        return r.json();
    }
    let verified = false;
    try{
        assert(['1.1','1.3','1.4'].includes((await json('/status')).firmware));
        verified = true;
        for (const [name,url] of [['device',base+'/'],['pc','http://127.0.0.1:9000/']]){
            assert.equal((await json('/mode/auto')).mode,'auto');
            await setCounts(2,0,1);
            const page = await context.newPage();
            const errors = [];
            page.setDefaultTimeout(3200);
            page.on('pageerror',err=>errors.push(String(err)));
            page.on('dialog',async dlg=>{errors.push(dlg.message());await dlg.dismiss()});
            const modeRequests = [];
            page.on('request',request=>{if(request.url().includes('/mode/')) modeRequests.push(request.url())});
            await page.goto(url,{waitUntil:'domcontentloaded',timeout:4500});
            const wait = (pattern,manual) => page.waitForFunction(([p,m])=>
                Array.from(document.querySelectorAll('.lamp-card'),el=>+el.classList.contains('on')).join('')===p
                && document.querySelector('#manualModeBtn').classList.contains('active')===m
                && document.querySelector('#allOnBtn').disabled!==m,[pattern,manual]);
            const click = selector=>page.locator(selector).click();
            await wait('110011',false);
            if (name==='device') assert.equal(page.url(),base+'/display.html');
            const sensorText=await page.locator('#sensorPanel').innerText();
            assert.match(sensorText,/1, 2, 5, 6/);
            assert.match(sensorText,/模拟/);
            passed(name+' 三区与多区输出');
            await page.screenshot({path:path.join(out,name+'-auto.png'),fullPage:true,animations:'disabled'});
            await click('#manualModeBtn');
            await wait('110011',true);
            await click('#allOffBtn');
            await wait('000000',true);
            await click('.lamp-card:nth-child(3)');
            await wait('001000',true);
            assert.match(await page.locator('#sensorPanel').innerText(),/手动输出\s*灯 3/);
            assert.deepEqual((await json('/status')).gpioLevels,[0,0,1,0,0,0]);
            await click('#allOnBtn');
            await wait('111111',true);
            await click('#autoModeBtn');
            await wait('111111',false);
            assert.deepEqual(modeRequests,[base+'/mode/manual',base+'/mode/auto']);
            passed(name+' 手动单灯、全关、全开与模式切换');
            if (name==='pc') {
                await page.selectOption('#sceneSelect','upload');
                await page.setInputFiles('#fileInput',path.resolve(__dirname,'../data/test.jpg'));
                await page.waitForFunction(()=>document.getElementById('upDetail').textContent.includes('后区 7 人'));
                assert.match(await page.locator('#upResult').innerText(),/20 人/);
                assert.deepEqual((await json('/status')).peopleCount,[6,7,7]);
                await click('.upload-box button:has-text("关闭")');
                passed('pc 照片上传、检测、板端接收');
            }
            await page.route('**/status',route=>route.abort());
            await page.evaluate(()=>fetchStatus());
            await page.getByText('设备离线',{exact:true}).waitFor();
            assert.equal(await page.locator('.lamp-card').count(),0);
            await page.unroute('**/status');
            await page.evaluate(()=>fetchStatus());
            await wait('111111',false);
            passed(name+' 模拟状态请求中断和恢复');
            assert.deepEqual(errors,[]);
            await page.close();
        }
    } finally {
        if(verified) {
            assert.equal((await json('/mode/auto')).mode,'auto');
            await setCounts(0,0,0);
            results.final = await json('/status');
            assert.deepEqual(results.final.gpioLevels,[0,0,0,0,0,0]);
            assert.deepEqual(results.final.peopleCount,[0,0,0]);
            assert.equal(results.final.manualMode,false);
        }
    }
    results.passed=true;
}

async function run(){
    const browser = await chromium.launch({channel:'msedge',headless:true,args:['--no-proxy-server']});
    try{
        await exercise(browser);
    }catch(err){
        results.error = String(err);
        throw err;
    }finally{
        save();
        console.log('Board tests saved; closing browser');
        await browser.close();
    }
    results.browserClosed = true;
    save();
}

if(process.argv.includes('--run')){
    fs.mkdirSync(out,{recursive:true});
    run().catch(err=>{results.error=String(err);save();console.error(err);process.exitCode=1});
} else {
    console.log('Explicit --run required. Use only with an unloaded board and PC service.');
}
