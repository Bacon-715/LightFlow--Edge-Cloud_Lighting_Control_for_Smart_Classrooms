const $=id=>document.getElementById(id), value=id=>$(id).value, num=id=>Number(value(id));
const portable=JSON.parse($('portable').textContent);
const policies={delay:'固定延时',immediate:'即时开关','adaptive-v2':'自适应 V2',adaptive:'旧自适应',vote:'投票延时'};
const tags={occupied:'有人',pending:'等待关灯',empty:'无人',manual:'手动',invalid:'数据异常'};
const fmt=n=>Number(n.toFixed(2)).toLocaleString('zh-CN');
const show=(id,on)=>$(id).hidden=!on, message=(id,msg)=>{$(id).textContent=msg;show(id,!!msg)};
let meta,room,last,stopped=false,loading=false,view='floor',editing=false,preset='standard';
let draft=[],photo=null,scale,x0,y0;
const editable=()=>!portable&&!meta.stream;
const lbl=i=>'Z'+String(i).padStart(2,'0');
function zoneName(i){
 const grid=room.n===6&&room.config.columns===2&&room.points.length===6;
 return grid?['左前','右前','左中','右中','左后','右后'][i-1]+' · ':''
}
function bindConfig(c){
 for(const [k,v] of Object.entries({width:c.width_m,depth:c.depth_m,rows:c.seat_rows,rowgroup:c.rows_per_zone??2,
    lamps:c.lamps?.length??c.lamp_count,target:c.target_m2??12,cols:c.columns??'',circuits:c.channels??'',
    rule:c.mode||'auto',maximum:c.max_zones??'',anchor:c.anchor||'center',policy:meta.policy,delay:meta.delays[0],
    delays:new Set(meta.delays).size>1?meta.delays.join(', '):''}))$(k).value=v;
 $('custom').checked=!!c.lamps;
 $('coords').value=(c.lamps||[]).map(l=>l.join(', ')).join('\n');
 toggleRows(false);
 draft=(c.quad||[[0,1],[1,1],[1,0],[0,0]]).map(p=>p.slice());drawPhoto();
}
function toggleRows(seed){
 const on=$('custom').checked;
 if(on&&seed&&!value('coords').trim())$('coords').value=room.points.map(([x,y],i)=>[+x.toFixed(5),+y.toFixed(5),room.pins[i]].join(', ')).join('\n');
 $('lamps').disabled=$('cols').disabled=on;
 if(seed)$('circuits').value='';
 show('positions',on)
}
function parseNumbers(line){
 const parts=line.trim().split(/[,\s，]+/);
 if(!line.trim()||parts.some(v=>!v||!Number.isFinite(Number(v))))throw Error('请检查输入的数字');
 return parts.map(Number)
}
function config(){
 if(draft.length!==4)throw Error('请在相机标定页选满四个角点');
 const data={name:'自定义教室',width_m:num('width'),depth_m:num('depth'),seat_rows:num('rows'),
    rows_per_zone:num('rowgroup'),target_m2:num('target'),mode:value('rule'),anchor:value('anchor'),quad:draft};
 if(value('maximum'))data.max_zones=num('maximum');
 if(value('circuits'))data.channels=num('circuits');
 if($('custom').checked)data.lamps=value('coords').trim().split(/\n/).map(parseNumbers);
 else {data.lamp_count=num('lamps');if(value('cols'))data.columns=num('cols')}
 return data
}
function tab(on){
 editing=on;
 show('form',on);show('monitorBlock',!on);
 $('monitor').classList.toggle('active',!on);$('configure').classList.toggle('active',on)
}
function pane(name){
 view=name;
 for(const x of ['floor','cal','cam'])$(x+'View').classList.toggle('active',name===x);
 show('drawing',name!=='cal');show('calib',name==='cal');show('floor',name==='floor');show('video',name==='cam');
 show('key',name==='floor');show('simActions',editable()&&name==='floor');
 $('mapTitle').textContent={floor:'教室俯视图',cal:'四点透视标定',cam:'当前检测画面'}[name];
 if(name==='cal'){tab(true);drawPhoto()}
 $('guide').textContent=portable?'离线回放实际模拟器记录。点击任一灯位附近的区域，查看单人进入后的即时响应。自定义布局请启动本机工作台。':
 name==='cal'?'角点保存为图像宽高的比例，无需上传图片。选择完毕后，点击右侧生成分区。':
 meta.stream?'分区和灯位来自本轮配置。画面仅在本机显示，显示的灯态来自控制器回读。':
 '点击图中任意位置放入一人。清空人员后可快进 60 秒，观察各区关灯。要更换灯位或尺寸，请打开布局设置。';
 if(name==='floor'&&last)draw(last.event)
}
function loadMeta(m){
 meta=m;room=m.room;last=null;
 $('mode').textContent=portable?'离线回放 · V1.4.1':m.stream?(m.target==='board'?'实板回读':'视频 · 本机模拟器'):'布局设计 · 本机模拟器';
 $('subtitle').textContent=room.config.name||'自定义教室';
 $('size').textContent=fmt(room.width*room.depth);
 $('dimensions').textContent=fmt(room.width)+' × '+fmt(room.depth)+' m　·　'+room.config.seat_rows+' 排座位';
 $('n').textContent=room.n+' 区';$('hardware').textContent=room.points.length+' 盏灯　·　'+room.channels+' 个回路';
 $('id').textContent='布局 '+room.fingerprint.slice(0,10);
 const limits=room.limits;
 $('reason').textContent=(room.config.mode==='independent'?'按回路独立划分。':'面积建议 '+limits.area+' 区，座位与 '+limits.columns+' 列灯位建议上限 '+limits.seating+' 区。')+'结合 '+limits.circuits+' 个回路'+(limits.maximum<64?'和 '+limits.maximum+' 区上限':'')+'，生成 '+room.n+' 个区。'+(room.explicit?' 已按指定回路分组。':' 回路为规划建议，尚未核对接线。');
 if(room.config.mode==='connected')$('reason').textContent+=' 本次仅合并有公共边的区域。';
 const split=parts=>parts.flatMap((n,k)=>n>1?[(k+1)+'（'+n+' 块）']:[]).join('、');
 const zones=split(room.topology.zone_parts),circuits=split(room.topology.circuit_parts);
 message('topology',(zones?'分区 '+zones+' 包含不相连的灯位。':'')+
    (circuits?'回路 '+circuits+' 跨越分离区域，同一回路的灯会一起开关。请确认接线。':
     zones?'可在布局设置中改用“只合并相邻区域”。':''));
 message('capacity',room.channels>6?'本方案需要 '+room.channels+' 路输出，超过现有单板 6 路容量。可在模拟器中完整运行，接入实物前需扩展回路或按实际接线重新分组。':'');
 $('presets').replaceChildren(new Option('切换示例教室',''),...Object.entries(m.presets).map(([k,c])=>new Option(c.name,k)));
 const key=Object.keys(m.presets).find(k=>m.presets[k].name===room.config.name);
 $('presets').value=key||'';
 show('presets',!m.stream);show('load',editable());show('stop',!portable);show('manual',editable());
 show('calView',editable());show('camView',m.stream);show('configure',editable());show('tabs',!portable);
 $('floor').classList.toggle('click',!m.stream);
 $('channels').replaceChildren(...room.mapping.map((z,i)=>{
   const b=document.createElement('button');b.className='pin';b.id='pin'+(i+1);
   b.onclick=()=>act('switch',{channel:i+1});b.title=lbl(z)+' 关联回路';return b
 }));
 $('zones').replaceChildren(...room.sizes.map((size,i)=>{
    const d=document.createElement('div');d.className='zone';d.id='zone'+i;
    const lamps=room.zones.flatMap((z,k)=>z===i+1?[k+1]:[]);
    const pins=room.mapping.flatMap((z,k)=>z===i+1?[k+1]:[]);
    d.innerHTML='<span class="code">'+lbl(i+1)+'</span><div><b>'+zoneName(i+1)+'回路 '+pins.join('、')+'</b><small>'+fmt(size)+' m² · 灯 '+lamps.join('、')+'</small></div><div><b class="tag"></b><small class="rem"></small></div><em></em>';
    return d
 }));
 bindConfig(room.config);tab(false);pane('floor');
}
function live(data){
 if(!data||data.token!==meta.token||stopped)return;
 last=data;const e=data.event;
 if(!e)return;
 const valid=e.valid,mask=e.mask,lit=room.pins.filter(n=>mask[n-1]==='1').length;
 const enabled=[...mask].filter(x=>x==='1').length;
 $('occupants').textContent=valid?e.counts.reduce((s,n)=>s+n,0):'—';
 $('used').textContent=valid?e.counts.filter(n=>n>0).length+' 个区域有人　·　区外 '+e.outside+' 人':'无有效占用数据';
 $('lit').textContent=e.readback===false?'—':lit+' / '+room.points.length;
 $('active').textContent=e.readback===false?'设备回读不可用':'开启 '+enabled+' 路　·　'+(e.manual?'手动':'自动')+'控制';
 $('status').textContent=portable?'已验证的记录':e.ack?'已回执 · '+data.rows+' 帧':'未确认';
 $('feed').textContent=policies[meta.policy]+(meta.policy==='immediate'?'':new Set(meta.delays).size===1?' '+meta.delays[0]+' 秒':' · 逐区延时')+
     (portable?'　·　单点测试':'　·　'+e.t.toFixed(1)+' 秒');
 $('manual').textContent=e.manual?'恢复自动':'手动接管';
 $('fault').textContent=data.fault?'恢复感知':'模拟断流';
 $('explain').textContent=portable?'点击分区，查看对应的回路输出。':!editable()?'当前为只读监控。':e.manual?'点击回路号独立开关，恢复自动后按新帧判断。':'手动接管后可以逐路开关。灯亮时仍可能正在等待确认无人。';
 if(!loading&&!editing)message('err',e.error||'');
 room.sizes.forEach((_,i)=>{
    const d=$('zone'+i),n=e.counts[i],s=e.states[i];
    const lit=room.mapping.some((z,j)=>z===i+1&&mask[j]==='1');
    d.className='zone'+(s==='pending'?' wait':n?' live':'');
    d.querySelector('.tag').textContent=valid?n+' 人':'未知';
    d.querySelector('.rem').textContent=s==='pending'?(e.remaining[i]==null?'投票中':'余 '+Math.ceil(e.remaining[i])+' 秒'):tags[s];
    const all=room.mapping.every((z,j)=>z!==i+1||mask[j]==='1');
    d.querySelector('em').textContent=e.readback===false?'待核对':all?'已开启':lit?'部分开启':'已关闭';
 });
 room.mapping.forEach((z,i)=>{
    const b=$('pin'+(i+1)),lit=mask[i]==='1';b.disabled=!e.manual||!editable()||e.readback===false;
    b.classList.toggle('lit',lit&&e.readback!==false);b.setAttribute('aria-pressed',e.readback===false?'mixed':String(lit));
    b.textContent='回路 '+(i+1)+' · '+(e.readback===false?'?':lit?'开':'关')
 });
 if(view==='floor')draw(e);
 if(view==='cam'&&data.has_frame)$('video').src='/frame.jpg?i='+data.rows;
 if(!data.has_frame&&meta.stream)$('video').removeAttribute('src')
}
function draw(e){
 const W=670,H=524;
 scale=Math.min(575/room.width,409/room.depth);
 const w=scale*room.width,h=scale*room.depth;
 x0=(W-w)/2;y0=56+(409-h)/2;
 const xy=p=>[x0+p[0]*scale,y0+p[1]*scale];
 const box=(x,y,b,d,fill,r=0)=>'<rect x="'+x+'" y="'+y+'" width="'+b+'" height="'+d+'" rx="'+r+'" fill="'+fill+'"/>';
 const txt=(x,y,t,size,color,bold=550)=>'<text text-anchor="middle" x="'+x+'" y="'+y+'" fill="'+color+'" font-size="'+size+'" font-weight="'+bold+'">'+t+'</text>';
 const radius=Math.min(15,Math.max(4,Math.min(w,h)/Math.sqrt(room.points.length)*.13));
 const seen=new Set();
 let svg=box(254,y0-42,162,30,'#234953',7)+txt(335,y0-21,'讲 台　·　前方',16,'#eefafa');
 room.cells.forEach((cell,i)=>{
   const z=room.zones[i]-1;
   const fill=e.counts[z]?'#bdebdc':e.states[z]==='pending'?'#ffedc8':z%2?'#e1edf0':'#eaf3f4';
   svg+='<polygon data-zone="'+(z+1)+'" points="'+cell.map(p=>xy(p).join(',')).join(' ')+'" fill="'+fill+'" stroke="#fff" stroke-width="2"/>'
 });
 const rows=room.config.seat_rows;
 if(rows<=24)for(let i=1;i<rows;i++){
   const y=y0+h*i/rows;svg+='<path d="M'+x0+' '+y+'h'+w+'" stroke="#72898d" stroke-dasharray="3 6" opacity=".36"/>'
 }
 svg+='<rect x="'+x0+'" y="'+y0+'" width="'+w+'" height="'+h+'" fill="none" stroke="#7c9aa0" stroke-width="1.8"/>';
 room.points.forEach((p,i)=>{
    const [x,y]=xy(p),z=room.zones[i],unknown=e.readback===false,on=!unknown&&e.mask[room.pins[i]-1]==='1';
    const text=seen.has(z)?'':lbl(z);seen.add(z);
    svg+='<g data-lamp="'+(i+1)+'"><title>灯 '+(i+1)+' · '+lbl(z)+' · 回路 '+room.pins[i]+'</title>';
    if(on)svg+='<circle cx="'+x+'" cy="'+y+'" r="'+(radius+7)+'" fill="#ffd36b" opacity=".38"/>';
    svg+=box(x-radius*1.35,y-radius*.70,radius*2.7,radius*1.4,on?'#f8b727':'#557582',5);
    svg+=txt(x,y+radius*.33,unknown?'?':i+1,Math.min(radius,14),on?'#633900':'white',650);
    if(text)svg+=txt(x,y+radius+16,text,room.n>24?12:16,'#254653',650);
    svg+='</g>';
 });
 for(const [x,y] of e.points){
    const [a,b]=xy([x,y]);svg+='<circle cx="'+a+'" cy="'+b+'" r="8.5" stroke="#fff" stroke-width="2" fill="#1968b2"/>';
 }
 svg+=txt(335,y0+h+30,fmt(room.width)+' m　·　后方',16,'#365861');
 svg+='<g transform="translate('+(x0-16)+' '+(y0+h/2)+') rotate(-90)">'+txt(0,0,fmt(room.depth)+' m',15,'#365861')+'</g>';
 $('floor').setAttribute('viewBox','0 0 '+W+' '+H);$('floor').innerHTML=svg;
}
$('floor').onclick=ev=>{
 if(meta.stream||stopped||!last)return;
 const node=$('floor'),pt=new DOMPoint(ev.clientX,ev.clientY).matrixTransform(node.getScreenCTM().inverse());
 const x=(pt.x-x0)/scale,y=(pt.y-y0)/scale;
 if(x<0||x>room.width||y<0||y>room.depth)return;
 if(portable){
    const k=room.points.map(([a,b],i)=>[(x-a)**2+(y-b)**2,i]).sort((a,b)=>a[0]-b[0])[0][1];
    live({token:0,event:portable[preset].events[k]})
 }else act('point',{x,y})
};
async function get(path){
 const response=await fetch(path,{cache:'no-store',signal:AbortSignal.timeout(6000)});
 if(!response.ok)throw Error('服务暂不可用');
 return response.json()
}
async function act(cmd,args={}){
 if(stopped||loading||portable)return;
 loading=true;message('err','');message('formError','');
 try{
    const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:meta.token,cmd,...args})});
    const result=await r.json();
    if(!r.ok)throw Error(result.error||'操作未确认');
    if(result.stopped){finish('实验已停止');return}
    if(result.meta)loadMeta(result.meta);
    live(result.live)
 }catch(e){message(editing?'formError':'err',e.message)}
 finally{loading=false}
}
function finish(msg){
 stopped=true;$('status').textContent=msg;
 document.querySelectorAll('button,select,input').forEach(b=>b.disabled=true);
 $('video').removeAttribute('src');message('err',msg+'，页面保留最后一次记录。')
}
async function poll(){
 if(stopped||portable)return;
 try{
   if(!loading){
     const result=await get('/live');
     if(!loading&&result.token!==meta.token)loadMeta(await get('/meta'));
     if(!loading)live(result)
   }
 }catch{finish('本机服务已结束');return}
 setTimeout(poll,250)
}
// Draw the applied floor plan at the selected four corners. No image leaves this browser.
function drawOverlay(ctx,w,h){
 const [[x,y],[r,t],[s,b],[l,v]]=draft;
 const a=r-s,c=l-s,d=t-b,e=v-b,den=a*e-c*d;
 if(Math.abs(den)<1e-7)return;
 const g=((x-r+s-l)*e-c*(y-t+b-v))/den,k=(a*(y-t+b-v)-d*(x-r+s-l))/den;
 if(Math.min(1+g,1+k,1+g+k)<1e-6)return;
 function image([X,Y]){
   const u=X/room.width,z=Y/room.depth,f=1+g*u+k*z;
   return [w*(x+(r-x+g*r)*u+(l-x+k*l)*z)/f,h*(y+(t-y+g*t)*u+(v-y+k*v)*z)/f]
 }
 ctx.save();ctx.strokeStyle='#91eed0';ctx.lineWidth=2.5;
 for(const cell of room.cells){
   ctx.beginPath();
   cell.forEach((p,i)=>i?ctx.lineTo(...image(p)):ctx.moveTo(...image(p)));
   ctx.closePath();ctx.stroke()
 }
 ctx.font='bold 18px sans-serif';ctx.textAlign='center';
 room.points.forEach((p,i)=>{
   const [a,b]=image(p);ctx.fillStyle='#103842';ctx.fillRect(a-20,b-13,40,26);
   ctx.fillStyle='#ffdb80';ctx.fillText(lbl(room.zones[i]),a,b+6)
 });
 ctx.restore()
}
function drawPhoto(){
 const canvas=$('quad'),ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height;
 ctx.fillStyle='#16353f';ctx.fillRect(0,0,w,h);
 if(photo)ctx.drawImage(photo,0,0,w,h);
 ctx.lineWidth=4;ctx.strokeStyle='#fbca53';ctx.fillStyle='rgba(25,150,130,.15)';
 ctx.beginPath();
 draft.forEach(([x,y],i)=>i?ctx.lineTo(w*x,h*y):ctx.moveTo(w*x,h*y));
 if(draft.length===4){ctx.closePath();ctx.fill()}
 ctx.stroke();if(draft.length===4)drawOverlay(ctx,w,h);
 ctx.font='bold 28px sans-serif';
 draft.forEach(([x,y],i)=>{
    ctx.beginPath();ctx.fillStyle='#f6cb5e';ctx.arc(w*x,h*y,11,0,2*Math.PI);ctx.fill();
    ctx.fillStyle='#14323a';const a=Math.max(0,Math.min(w-100,w*x+12)),b=Math.max(0,Math.min(h-43,h*y+5));
    ctx.fillRect(a,b,98,42);ctx.fillStyle='#fff';ctx.fillText((i+1)+' '+['左前','右前','右后','左后'][i],a+4,b+31)
 });
 $('corner').textContent=draft.length===4?'预览当前灯位与分区。修改布局后请先生成分区再核对。':'下一点 · '+['左前','右前','右后','左后'][draft.length]
}
$('calImage').onchange=()=>{
 const file=$('calImage').files[0];if(!file)return;
 const src=URL.createObjectURL(file),pic=new Image();
 pic.onload=()=>{photo=pic;URL.revokeObjectURL(src);draft=[];$('quad').height=Math.round(940*pic.height/pic.width);$('quad').style.aspectRatio=pic.width+'/'+pic.height;drawPhoto()};
 pic.onerror=()=>{URL.revokeObjectURL(src);message('err','请使用可以读取的本地图片')};pic.src=src
};
$('quad').onclick=e=>{
 if(draft.length===4)return;
 const rect=$('quad').getBoundingClientRect();
 draft.push([(e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height]);drawPhoto()
};
$('undoCorner').onclick=()=>{draft.pop();drawPhoto()};
$('resetCorner').onclick=()=>{draft=[];drawPhoto()};
$('form').onsubmit=e=>{
 e.preventDefault();
 try{act('plan',{config:config(),policy:value('policy'),delay:num('delay'),delays:value('delays').trim()?parseNumbers(value('delays')):null})}
 catch(ex){message('formError',ex.message)}
};
$('monitor').onclick=()=>{tab(false);pane('floor')};$('configure').onclick=()=>tab(true);
$('floorView').onclick=()=>pane('floor');$('camView').onclick=()=>pane('cam');$('calView').onclick=()=>pane('cal');
$('lamps').oninput=()=>{$('circuits').value='';$('cols').value=''};
$('custom').onchange=()=>toggleRows(true);
for(const k of ['manual','empty','undo','fault','stop'])$(k).onclick=()=>act(k);
$('jump').onclick=()=>act('step',{seconds:60});
$('save').onclick=()=>{
 const url=URL.createObjectURL(new Blob([JSON.stringify(room.config,null,2)],{type:'application/json'}));
 const a=document.createElement('a');a.href=url;a.download='lightflow-'+room.fingerprint.slice(0,8)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
};
$('load').onclick=()=>$('file').click();
$('file').onchange=async()=>{
 try{const data=JSON.parse(await $('file').files[0].text());await act('plan',{config:data,policy:meta.policy,delay:meta.delays[0]})}
 catch{message('err','布局文件需要有效的 JSON 格式')}
 $('file').value=''
};
function portableRoom(key){
 preset=key;const p=portable[key];
 loadMeta({token:0,room:p.room,stream:false,presets:Object.fromEntries(Object.entries(portable).map(([k,x])=>[k,x.room.config])),policy:'immediate',delays:[60]});
 live({token:0,event:p.events[0]})
}
$('presets').onchange=()=>{
 const k=value('presets');if(!k)return;
 if(portable)portableRoom(k);else act('plan',{config:meta.presets[k],policy:meta.policy,delay:meta.delays[0]})
};
async function start(){
 if(portable){portableRoom('standard');return}
 loadMeta(await get('/meta'));poll()
}
start().catch(e=>message('err',e.message));
