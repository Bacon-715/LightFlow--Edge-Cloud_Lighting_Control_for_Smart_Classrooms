// Optional UI regression, no physical devices or real camera.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname,'..');
const out = path.resolve(process.argv[3] || path.join(root,'runs','video'));
const name = 'dashboard_'+Date.now();
const dir = path.join(out,name);
const checks = [];
const tracked=process.argv.includes('--tracking');
const pass = msg=>{ checks.push(msg);console.log('PASS',msg) };
async function work(){
    const child = spawn(process.argv[2] || 'python',['-B','-u','run_video.py','--loop','--duration','60',
        '--device','cpu','--delay','2',...(tracked?['--tracker','bytetrack','--policy','adaptive-v2']:[]),'--dashboard','--out',out,'--name',name],{cwd:root,windowsHide:true,
        env:{...process.env,PYTHONUTF8:'1',YOLO_OFFLINE:'true'}});
    const ended = new Promise((resolve,reject)=>{child.on('exit',resolve);child.on('error',reject)});
    child.stderr.pipe(process.stderr);
    let browser;
    try {
        let log='';
        const url = await new Promise((resolve,reject)=>{
            const timer=setTimeout(()=>reject(Error('Dashboard startup timeout')),40000);
            child.stdout.on('data',chunk=>{
                log +=chunk.toString('utf8');
                const match=log.match(/实时监控 (http:\/\/127\.0\.0\.1:\d+\/)/);
                if(match){clearTimeout(timer);resolve(match[1])}
            });
            ended.then(()=>{clearTimeout(timer);reject(Error(log))});
        });
        browser=await chromium.launch({channel:'msedge',headless:true,args:['--no-proxy-server']});
        const p=await browser.newPage({viewport:{width:1440,height:1030}});
        const errors=[];
        p.on('pageerror',err=>errors.push(String(err)));
        p.setDefaultTimeout(6000);
        await p.goto(url);
        await p.waitForFunction(()=>document.querySelector('#image').naturalWidth>0 &&
             document.querySelector('#total').textContent==='10' && document.querySelectorAll('.lamp.on').length===4,
             null,{timeout:17000});
        pass('样图回放与模拟灯态同步');
        if(tracked){
            assert.match(await p.locator('#source').innerText(),/ByteTrack/);
            assert.match(await p.locator('#policy').innerText(),/自适应延时 V2/);
            const row=(await p.evaluate(async()=>await(await fetch('/live')).json())).row;
            assert.ok(row.association);
            assert(!('tracking' in row) && !('boxes' in row) && !('candidates' in row.association));
            pass('跟踪摘要与自适应策略显示，原始候选框未返回前端');
        }
        await p.screenshot({path:path.join(dir,'dashboard.png'),fullPage:true});
        await p.click('#play');
        await p.waitForFunction(()=>document.querySelector('#state').textContent==='已暂停');
        await p.waitForTimeout(350);
        const state=async()=>p.evaluate(async()=>await(await fetch('/live')).json());
        const last=(await state()).row.frame_id;
        await p.waitForTimeout(550);
        assert.equal((await state()).row.frame_id,last);
        pass('暂停期间检测序号保持');
        await p.click('#manual');
        await p.click('#allOff');
        await p.waitForFunction(()=>!document.querySelector('.lamp.on'));
        await p.click('#lamp3');
        await p.waitForSelector('#lamp3.on');
        assert.deepEqual((await state()).board.gpioLevels,[0,0,1,0,0,0]);
        await p.click('#allOn');
        await p.waitForFunction(()=>document.querySelectorAll('.lamp.on').length===6);
        pass('手动单灯与全开全关');
        await p.setViewportSize({width:390,height:844});
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
        await p.screenshot({path:path.join(dir,'mobile.png'),fullPage:true});
        pass('手机宽度无横向溢出');
        await p.click('#play');
        await p.waitForFunction(n=>document.querySelector('#events').textContent.includes((n+1)+' 条')||
          document.querySelector('#events').textContent.includes((n+2)+' 条'),last);
        assert.equal((await state()).board.manualMode,true);
        await p.click('#auto');
        await p.waitForFunction(()=>document.querySelector('#auto').classList.contains('active'));
        await p.waitForTimeout(600);
        const sample=await state();
        assert.equal(sample.board.manualMode,false);
        assert.deepEqual(sample.board.gpioLevels,JSON.parse(sample.row.decision).mask.split('').map(Number));
        pass('继续与恢复自动控制');
        await p.setViewportSize({width:1440,height:1030});
        await p.waitForFunction(()=>document.querySelector('#total').textContent==='0' &&
          document.querySelectorAll('.zone.pending').length===3 && document.querySelectorAll('.lamp.on').length===6,
          null,{timeout:16000});
        assert((await p.locator('#decision0').innerText()).includes('保留'));
        await p.screenshot({path:path.join(dir,'hold.png'),fullPage:true});
        await p.waitForFunction(()=>document.querySelectorAll('.lamp.on').length===0 &&
           document.querySelector('#decision0').textContent==='已关灯');
        pass('连续报零先保留六灯，等待确认后关灯');
        assert.deepEqual(errors,[]);
        await p.click('#end');
        assert.equal(await ended,0);
        const summary=JSON.parse(fs.readFileSync(path.join(dir,'summary.json'),'utf8'));
        assert.equal(summary.reason,'stopped');
        pass('页面停止与实验归档');
        console.log(dir);
    }finally{
        if(child.exitCode===null && fs.existsSync(dir)) fs.writeFileSync(path.join(dir,'STOP'),'');
        if(browser) await browser.close();
        if(fs.existsSync(dir)) fs.writeFileSync(path.join(dir,'ui-check.json'),JSON.stringify({checks},null,2));
    }
}
work().catch(error=>{console.error(error);process.exitCode=1});
