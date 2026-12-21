// Optional Edge/Playwright regression. No physical board, camera or external services.
const {chromium}=require('playwright'),assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {pathToFileURL}=require('node:url');
const path=require('node:path'),fs=require('node:fs');
const root=path.resolve(__dirname,'..');
const out=path.resolve(process.argv[3]||'runs/spatial');
const video=process.argv.includes('--video');
const run='browser-'+Date.now();
const pass=s=>console.log('PASS',s);
async function main(){
 const child=spawn(process.argv[2]||'python',['-B','-u',...(video?[]:['-S']),'run_spatial.py','--dashboard','--duration','100','--out',path.join(out,'runs'),'--name',run,
     ...(video?['--device','cpu','--source','lesson','--tracker','bytetrack','--layout','config/rooms/sample-camera.json']:[])],
     {cwd:root,windowsHide:true,env:{...process.env,PYTHONUTF8:'1',YOLO_OFFLINE:'true'}});
 let browser;
 const ended=new Promise((resolve,reject)=>{child.on('error',reject);child.on('exit',resolve)});
 child.stderr.pipe(process.stderr);
 try{
  let output='';
  const url=await new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error('startup: '+output)),40000);
    child.stdout.on('data',buf=>{
      output+=buf.toString('utf8');const match=output.match(/http:\/\/127\.0\.0\.1:\d+\//);
      if(match){clearTimeout(timer);resolve(match[0])}
    });ended.then(()=>{clearTimeout(timer);reject(Error(output))})
  });
  browser=await chromium.launch({channel:'msedge',headless:true,args:['--no-proxy-server']});
  const p=await browser.newPage({viewport:{width:1420,height:1040}});
  const errors=[];p.on('pageerror',e=>errors.push(e.message));
  p.setDefaultTimeout(6000);
  await p.goto(url);
  const screen=async name=>p.screenshot({path:path.join(out,name+'.png'),fullPage:true});
  const until=async expr=>p.waitForFunction(expr,null,{timeout:8500});
  await until(()=>document.querySelectorAll('.zone').length===6&&document.querySelectorAll('polygon').length===6);
  const clickAt=async (x,y)=>p.evaluate(([x,y])=>{
     const node=document.querySelector('#floor');
     const pt=new DOMPoint(x0+x*scale,y0+y*scale).matrixTransform(node.getScreenCTM());
     node.dispatchEvent(new MouseEvent('click',{clientX:pt.x,clientY:pt.y,bubbles:true}))
  },[x,y]);
  if(video){
    await p.click('#camView');
    await until(()=>$('video').naturalWidth>0&&last.event.counts.some(n=>n>0));
    await screen('camera');
    assert(await p.locator('#manual').isHidden());
    await p.click('#floorView');
    await until(()=>last.event.counts.reduce((a,b)=>a+b,0)===20);
    await screen('six-video');pass('local camera overlay and six-zone video');
  }else{
    await clickAt(1,2.3);await until(()=>last.event.mask==='100000');
    await clickAt(7,4.2);await until(()=>last.event.mask==='100100');
    await clickAt(2.8,7.6);await until(()=>last.event.mask==='100110');
    await screen('studio');
    await p.click('#empty');await until(()=>last.event.states[0]==='pending');
    await p.click('#jump');await until(()=>last.event.mask==='000000');
    pass('three independent occupied zones, delayed off and time advance');
    await p.click('#manual');await p.click('#pin6');
    await until(()=>last.event.mask==='000001');
    await p.click('#fault');await until(()=>!last.event.valid&&last.event.mask==='000001');
    await p.click('#fault');await until(()=>last.event.valid);
    await p.click('#manual');await until(()=>!last.event.manual);
    pass('manual priority, dropout and resumption');
    await p.selectOption('#presets','hall');await until(()=>room.n===12);
    await clickAt(10,10.2);await until(()=>last.event.mask==='000000000001');
    assert(await p.locator('#capacity').isVisible());await screen('hall');
    await p.selectOption('#presets','shared');await until(()=>room.n===6&&room.points.length===12);
    await clickAt(1,1.5);await until(()=>$('lit').textContent==='2 / 12');
    pass('12 independent and 12 shared lamps');
    await p.click('#configure');await p.fill('#coords','1,2,1\n1,2,2');
    await p.click('#apply');await p.waitForSelector('#formError:visible');
    assert.equal(await p.locator('#n').innerText(),'6 区');
    await p.fill('#coords','1,1,2\n8,2,1\n5,8,3');
    await p.click('#apply');await until(()=>room.n===3&&room.explicit);
    await clickAt(1,1.1);await until(()=>last.event.mask==='010');
    pass('invalid layout rejected, nonsequential wiring');
    await p.setInputFiles('#file',path.join(out,'validation','shared-row.json'));
    await until(()=>room.n===2&&room.topology.zone_parts[0]===2);
    assert(await p.locator('#topology').isVisible());
    assert.match(await p.locator('#topology').innerText(),/分区 1（2 块）/);
    await p.click('#configure');await p.selectOption('#rule','connected');
    await p.click('#apply');await until(()=>room.config.mode==='connected'&&room.n===2);
    assert(await p.locator('#topology').isHidden());
    assert.deepEqual(await p.evaluate(()=>room.pins),[1,2,2,3]);
    await p.click('#manual');await p.click('#pin1');
    await until(()=>$('zone0').querySelector('em').textContent==='部分开启');
    pass('topology warning, adjacent-only regrouping, partial manual output');
    await p.selectOption('#presets','standard');await until(()=>room.n===6);
    await p.click('#configure');
    await p.fill('#width','9');await p.fill('#depth','12');await p.fill('#rows','8');
    await p.fill('#lamps','9');await p.fill('#circuits','9');await p.fill('#cols','3');
    await p.click('#calView');await p.click('#resetCorner');
    const rect=await p.locator('#quad').boundingBox();
    for(const [x,y] of [[.05,.91],[.94,.91],[.75,.09],[.25,.09]])await p.mouse.click(rect.x+x*rect.width,rect.y+y*rect.height);
    await p.click('#apply');await until(()=>room.n===9&&room.quad[2][0]<.8);
    const file=path.join(out,'ui-export.json');
    const save=p.waitForEvent('download');await p.click('#save');await (await save).saveAs(file);
    assert.equal(JSON.parse(fs.readFileSync(file,'utf8')).lamp_count,9);
    await p.selectOption('#presets','small');await until(()=>room.n===3);
    await p.setInputFiles('#file',file);await until(()=>room.n===9);
    pass('dimensions, calibration and JSON round trip');
    await p.selectOption('#presets','irregular');await until(()=>room.n===8);
    await clickAt(4.7,1.8);await until(()=>last.event.mask==='01000000');
    await screen('irregular');
    await p.setViewportSize({width:390,height:844});
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await screen('mobile');
    await p.click('#configure');
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    pass('mobile monitor and editor');
  }
  await p.click('#stop');
  assert.equal(await ended,0);
  if(!video){
    await p.setViewportSize({width:1350,height:990});
    await p.context().setOffline(true);
    await p.goto(pathToFileURL(path.join(out,'validation','分区与回路验证.html')).href);
    await until(()=>room.n===6);
    await clickAt(7,7.8);await until(()=>last.event.mask==='000001');
    await p.selectOption('#presets','hall');await until(()=>room.n===12);
    await clickAt(10,10.2);await until(()=>last.event.mask==='000000000001');
    assert.match(await p.locator('#mode').textContent(),/离线回放 · V1\.4\.1/);
    pass('offline viewer');
  }
  assert.deepEqual(errors,[]);
  console.log(run);
 }finally{
   if(child.exitCode===null){
     const dir=path.join(out,'runs',run);
     if(fs.existsSync(dir))fs.writeFileSync(path.join(dir,'STOP'),'');
   }
   if(browser)await browser.close();
 }
}
main().catch(e=>{console.error(e);process.exitCode=1});
