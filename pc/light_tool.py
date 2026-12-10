#!/usr/bin/env python3
"""
智慧灯控 PC 工具
用法: python light_tool.py
打开浏览器 http://127.0.0.1:9000

功能: 教室布局面板 + 拖拽上传图片 → YOLO识别 → TCP发送ESP32
"""

import base64
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from detect import detect_image_bytes
from send_detect import send_counts

TOOL_PORT = 9000
DEVICE_ORIGIN = "http://192.168.4.1"
LLM_API_URL = "https://api.deepseek.com/v1/chat/completions"
ALLOWED_COMMANDS = {
    f"/control?lamp={lamp}&cmd={action}"
    for lamp in range(1, 7)
    for action in ("on", "off")
} | {"/setAll?cmd=on", "/setAll?cmd=off"}


def call_llm(user_text):
    """Ask DeepSeek to interpret a text command and validate its reply."""
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未设置 DEEPSEEK_API_KEY。")

    system_prompt = (
        "把明确的教室灯光开关要求解析为 JSON。前、中、后区分别对应灯 1/2、3/4、5/6。"
        "左列为灯 1/3/5，右列为灯 2/4/6。只允许 /control?lamp=N&cmd=on 或 off（N 为 1 到 6），"
        "以及 /setAll?cmd=on 或 off。格式示例："
        '{"reply":"关闭前区","commands":[{"url":"/control?lamp=1&cmd=off"},'
        '{"url":"/control?lamp=2&cmd=off"}]}。'
        "若请求无关、含糊或无法处理，先用 reply 说明原因，并返回空的 commands 数组。"
    )
    body = json.dumps({
        "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text}
        ],
        "response_format": {"type": "json_object"},
        "thinking": {"type": "disabled"},
        "temperature": 0.1,
        "max_tokens": 512,
    }).encode("utf-8")
    req = urllib.request.Request(LLM_API_URL, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    })
    with urllib.request.urlopen(req, timeout=15) as response:
        data = json.load(response)

    result = json.loads(data["choices"][0]["message"]["content"])
    if not isinstance(result, dict):
        raise ValueError("大模型返回的结果不是 JSON 对象。")
    reply = result.get("reply")
    commands = result.get("commands")
    if not isinstance(reply, str) or not isinstance(commands, list) or len(commands) > 6:
        raise ValueError("大模型结果缺少有效的回复或命令。")
    for command in commands:
        url = command.get("url") if isinstance(command, dict) else None
        if not isinstance(url, str) or url not in ALLOWED_COMMANDS:
            raise ValueError("大模型返回了不支持的灯控指令。")
    return {"reply": reply, "commands": commands}


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>面向智慧教室的边云协同智能照明控制系统</title>
<style>
* { box-sizing:border-box; }
body {
    font-family:'Segoe UI','Roboto',system-ui,sans-serif;
    background:#0a0f1e; margin:0; padding:20px; color:#eef;
}
.dashboard {
    max-width:1600px; margin:0 auto;
    background:linear-gradient(145deg,#0f172a 0%,#0a0f1a 100%);
    border-radius:32px; padding:24px;
    box-shadow:0 20px 40px rgba(0,0,0,0.5),inset 0 1px 0 rgba(255,255,255,0.05);
}
h1 { font-size:1.8rem; margin:0 0 8px 0; display:flex; align-items:center; gap:12px; flex-wrap:wrap; justify-content:space-between; }
h1 small { font-size:0.8rem; font-weight:normal; background:#1e2a3e; padding:6px 14px; border-radius:40px; color:#8ab3ff; }
.row { display:flex; flex-wrap:nowrap; gap:30px; margin-top:24px; width:100%; }
.col { flex:1; min-width:320px; display:flex; flex-direction:column; }
.card {
    background:rgba(18,25,45,0.75); backdrop-filter:blur(4px);
    border-radius:28px; padding:20px; border:1px solid rgba(72,187,255,0.2);
    flex:1; display:flex; flex-direction:column;
}
.card-title { font-size:1.3rem; font-weight:600; margin-bottom:18px; border-left:4px solid #3b82f6; padding-left:16px; display:flex; align-items:center; gap:8px; flex-shrink:0; }
.classroom-container { background:#1a2538; border-radius:24px; padding:12px; text-align:center; flex-shrink:0; }
canvas { background:#1e2a3a; border-radius:20px; width:100%; height:auto; box-shadow:0 0 0 1px #2d3e5a; }
.lamps-grid { display:grid; grid-template-columns:repeat(2,1fr); grid-template-rows:repeat(3,1fr); gap:20px; flex:1; }
.lamp-card {
    background:#0f172a; border-radius:20px; padding:12px; text-align:center;
    transition:0.2s; border:1px solid #2d3e5a; cursor:pointer;
}
.lamp-card.on { background:radial-gradient(circle at 30% 20%,#f7eb7b,#ab8f34,#c08d16); box-shadow:0 0 20px #aba03f,0 0 40px #ffc107; border-color:#fff9c4; filter:brightness(1.15); }
.lamp-card.off { background:#1e293b; color:#94a3b8; }
.lamp-card:not(.disabled):hover { transform:scale(1.03); border-color:#3b82f6; }
.lamp-card.disabled { cursor:not-allowed; opacity:0.7; }
.lamp-icon { font-size:2.2rem; }
.lamp-label { font-weight:bold; margin:8px 0 4px; }
.sensor-grid { display:flex; flex-direction:column; gap:40px; }
.sensor-item {
    background:#0a0f1a; border-radius:20px; padding:12px 16px;
    display:flex; justify-content:space-between; align-items:center; border-left:3px solid #3b82f6;
}
.sensor-label { font-weight:500; display:flex; align-items:center; gap:10px; }
.sensor-value { font-family:monospace; font-size:1.3rem; font-weight:bold; background:#00000040; padding:4px 12px; border-radius:40px; color:#7dd3fc; }
.mode-bar { display:flex; gap:12px; flex-wrap:wrap; justify-content:space-between; align-items:center; margin-bottom:20px; }
.btn-group { display:flex; gap:12px; }
.btn {
    background:#1e2a3e; border:none; padding:8px 20px; border-radius:40px;
    font-weight:600; color:white; cursor:pointer; transition:0.2s;
}
.btn.active { background:#3b82f6; box-shadow:0 0 8px #3b82f6; }
.btn:hover { background:#2d4a8c; }
select { background:#1e2a3e; border:1px solid #3b82f6; padding:8px 16px; border-radius:40px; color:white; font-weight:500; }
.energy-badge { background:#0f2f1f; border-radius:20px; padding:12px; text-align:center; margin-top:16px; }

/* upload overlay */
.upload-overlay { display:none; position:fixed; top:0; left:0; width:100%; height:100%; background:rgba(0,0,0,0.7); z-index:1000; justify-content:center; align-items:center; }
.upload-overlay.show { display:flex; }
.upload-box {
    background:#111a2e; border:2px dashed #3b82f6; border-radius:24px;
    padding:50px 40px; text-align:center; max-width:420px; width:90%;
}
.upload-box .icon { font-size:4rem; margin-bottom:12px; display:block; }
.upload-box p { color:#8899bb; margin:8px 0; }
.upload-box input { display:none; }
.upload-box .btn { margin-top:12px; }
#uploadResult { margin-top:16px; display:none; }
#uploadResult.show { display:block; }
#uploadResult .counts { font-size:1.5rem; font-weight:bold; color:#ffd966; }
</style>
</head>
<body>
<div class="dashboard">
<h1>面向智慧教室的边云协同智能照明控制系统<small id="connLabel">🔌 等待 ESP32...</small></h1>

<div class="mode-bar">
    <div class="btn-group">
        <button id="autoModeBtn" class="btn active" onclick="setMode('auto')">🤖 自动模式</button>
        <button id="manualModeBtn" class="btn" onclick="setMode('manual')">🖐️ 手动模式</button>
    </div>
    <div>
        <select id="sceneSelect" onchange="handleScene(this.value)">
            <option value="">-- 应用场景 --</option>
            <option value="upload">📤 上传图片检测</option>
            <option value="camera">📷 摄像头预览</option>
            <option value="random">🎲 随机变化</option>
        </select>
    </div>
</div>

<!-- AI 自然语言控灯 -->
<div style="display:flex;gap:12px;align-items:center;margin-bottom:20px;padding:12px 20px;background:rgba(59,130,246,0.08);border-radius:16px;border:1px solid rgba(59,130,246,0.2);">
    <span style="color:#60a5fa;font-weight:600;white-space:nowrap;">🤖 AI 控灯</span>
    <input id="aiInput" type="text" placeholder="输入自然语言指令,如：关闭前区灯、考试模式、全开..."
           style="flex:1;background:#1e2a3e;border:1px solid #3b82f6;padding:8px 16px;border-radius:40px;color:white;font-size:0.9rem;outline:none;"
           onkeydown="if(event.key==='Enter')askAI()">
    <button class="btn" onclick="askAI()" style="background:#3b82f6;">发送</button>
    <span id="aiReply" style="color:#94a3b8;font-size:0.8rem;margin-left:8px;"></span>
</div>

<div id="cameraModal" style="display:none;position:fixed;top:0;left:0;width:100%;height:100%;background:rgba(0,0,0,0.85);z-index:999;justify-content:center;align-items:center;flex-direction:column;">
    <video id="cameraVideo" autoplay playsinline style="max-width:90%;max-height:80%;border-radius:16px;"></video>
    <button class="btn" onclick="closeCamera()" style="margin-top:20px;">关闭摄像头</button>
</div>

<div class="row">
    <div class="col">
        <div class="card">
            <div class="card-title"><span>📡 感知层 · 实时输入数据</span></div>
            <div class="sensor-grid" id="sensorPanel"></div>
        </div>
    </div>
    <div class="col">
        <div class="card">
            <div class="card-title"><span>🏫 教室布局</span></div>
            <div class="classroom-container">
                <canvas id="classCanvas" width="500" height="420"></canvas>
            </div>
            <div class="energy-badge" id="energyStats">灯态比例加载中…</div>
        </div>
    </div>
    <div class="col">
        <div class="card">
            <div class="card-title"><span>💡 执行层 · 灯具状态</span></div>
            <div class="lamps-grid" id="lampsGrid"></div>
        </div>
    </div>
</div>
</div>

<!-- Upload overlay -->
<div class="upload-overlay" id="uploadOverlay">
<div class="upload-box">
    <span class="icon">🖼️</span>
    <p>拖拽图片到这里 或 点击下方按钮</p>
    <input type="file" id="fileInput" accept="image/*" onchange="handleUpload(this.files[0])">
    <button class="btn" onclick="document.getElementById('fileInput').click()">选择图片</button>
    <button class="btn" style="background:#3b82f6;margin-left:8px;" onclick="closeUpload()">关闭</button>
    <div id="uploadResult">
        <div class="counts" id="upResult"></div>
        <div id="upDetail" style="color:#8ab3ff;"></div>
    </div>
</div>
</div>

<script>
const ESP = 'http://192.168.4.1';
let lampStates = {1:false,2:false,3:false,4:false,5:false,6:false};
let occupiedArea = 0, lightLevel = 1, isManualMode = false;
let peopleCount = [0,0,0];
const areaToLamps = {1:[1,2],2:[3,4],3:[5,6]};
const areaNames = {1:"前区",2:"中区",3:"后区"};

const canvas = document.getElementById('classCanvas');
const ctx = canvas.getContext('2d');
const W = canvas.width = 500;
const H = canvas.height = 420;

const zoneDefs = [
    {name:'前区',y:50,h:113,areaId:1},
    {name:'中区',y:170,h:113,areaId:2},
    {name:'后区',y:290,h:113,areaId:3}
];

function roundRect(x,y,w,h,r){ctx.beginPath();ctx.moveTo(x+r,y);ctx.lineTo(x+w-r,y);ctx.arcTo(x+w,y,x+w,y+r,r);ctx.lineTo(x+w,y+h-r);ctx.arcTo(x+w,y+h,x+w-r,y+h,r);ctx.lineTo(x+r,y+h);ctx.arcTo(x,y+h,x,y+h-r,r);ctx.lineTo(x,y+r);ctx.arcTo(x,y,x+r,y,r);ctx.closePath();}

function drawClassroom(){
    ctx.clearRect(0,0,W,H);
    ctx.fillStyle='#1e2a3a'; ctx.fillRect(0,0,W,H);

    const px=140,py=6,pw=220,ph=28;
    ctx.fillStyle='#4a5b6e'; roundRect(px,py,pw,ph,8); ctx.fill();
    ctx.fillStyle='#cbd5e1'; ctx.font='12px "Segoe UI",system-ui,sans-serif'; ctx.textAlign='center';
    ctx.fillText('讲  台',W/2,py+19);

    ctx.strokeStyle='rgba(255,255,255,0.12)'; ctx.lineWidth=1; ctx.setLineDash([3,4]);
    ctx.beginPath(); ctx.moveTo(W/2,py+ph+2); ctx.lineTo(W/2,zoneDefs[0].y-2); ctx.stroke(); ctx.setLineDash([]);

    zoneDefs.forEach(z=>{
        const zx=32,zw=W-64,zy=z.y,zh=z.h,people=peopleCount[z.areaId-1]||0,active=occupiedArea===z.areaId;
        ctx.fillStyle=active?'rgba(59,130,246,0.12)':'#2d3e5a'; roundRect(zx,zy,zw,zh,10); ctx.fill();
        ctx.strokeStyle=active?'rgba(59,130,246,0.35)':'#4a5b6e'; ctx.lineWidth=active?1.5:1; roundRect(zx,zy,zw,zh,10); ctx.stroke();

        ctx.fillStyle='#e2e8f0'; ctx.font='600 14px "Segoe UI",system-ui,sans-serif'; ctx.textAlign='left'; ctx.fillText(z.name,zx+16,zy+24);
        ctx.fillStyle=active?'#fff':'#94a3b8'; ctx.font='700 28px "JetBrains Mono","Fira Code",monospace'; ctx.textAlign='right';
        ctx.fillText(people,zx+zw-30,zy+30);
        ctx.font='500 14px "Segoe UI",system-ui,sans-serif'; ctx.fillStyle=active?'#cbd5e1':'#64748b'; ctx.fillText('人',zx+zw-16,zy+30);

        if(people>0){
            const dotR=5,gapX=24,gapY=16,maxPerRow=Math.floor((zw-32)/gapX),totalRows=Math.ceil(people/maxPerRow);
            const dotTop=zy+42,dotH=zh-52,rowStartY=dotTop+(dotH-(totalRows-1)*gapY)/2;
            for(let r=0;r<totalRows;r++){
                const cols=(r===totalRows-1&&people%maxPerRow!==0)?(people%maxPerRow):maxPerRow;
                const rowW=(cols-1)*gapX,startX=zx+(zw-rowW)/2;
                for(let c=0;c<cols;c++){ctx.beginPath();ctx.arc(startX+c*gapX,rowStartY+r*gapY,dotR,0,Math.PI*2);ctx.fillStyle=people>0?'#f97316':'#64748b';ctx.fill();}
            }
        }
        ctx.textAlign='start';
    });
}

function updateLampsUI(){
    let html='';
    for(let i=1;i<=6;i++){
        let on=lampStates[i],dis=isManualMode?'':'disabled';
        html+=`<div class="lamp-card ${on?'on':'off'} ${dis}" onclick="handleLampClick(${i})"><div class="lamp-icon">💡</div><div class="lamp-label">灯 ${i}</div><div style="font-size:0.8rem;">${on?'点亮中':'关闭'}</div></div>`;
    }
    document.getElementById('lampsGrid').innerHTML=html;
}

async function handleLampClick(n){
    if(!isManualMode){alert('请先切换到手动模式');return;}
    let cmd=lampStates[n]?'off':'on';
    for(let retry=0;retry<3;retry++){
        try{
            let r=await(await fetch(`${ESP}/control?lamp=${n}&cmd=${cmd}`)).json();
            if(r.success){await fetchStatus();return;}
            else{alert('控制失败：'+r.error);return;}
        }catch(e){
            if(retry===2)alert('控制失败，请确认已连接 SmartLight WiFi');
            else await new Promise(r=>setTimeout(r,300));
        }
    }
}

function updateSensorPanel(){
    let panel=document.getElementById('sensorPanel');
    let lightMap={0:'🌙 暗',1:'☁️ 中',2:'☀️ 强'};
    let html=`<div class="sensor-item"><div class="sensor-label">🌞 环境光照等级</div><div class="sensor-value">${lightMap[lightLevel]||'未知'}</div></div>`;
    for(let i=1;i<=3;i++){
        let p=peopleCount[i-1]||0;
        html+=`<div class="sensor-item"><div class="sensor-label">📍 ${areaNames[i]}</div><div class="sensor-value">${p>0?`👥 ${p} 人`:'🪑 无人'}</div></div>`;
    }
    html+=`<div class="sensor-item"><div class="sensor-label">📊 当前决策依据</div><div class="sensor-value">${occupiedArea===0?'全灭':`${areaNames[occupiedArea]} · 灯${areaToLamps[occupiedArea]?.join(',')}`}</div></div>`;
    panel.innerHTML=html;
}

async function fetchStatus(){
    try{
        let data=await(await fetch(ESP+'/status')).json();
        for(let i=1;i<=6;i++)lampStates[i]=data[i]===true||data[i]==='true';
        occupiedArea=data.occupiedArea||0;
        lightLevel=(data.lightLevel!==undefined)?data.lightLevel:1;
        if(data.peopleCount&&data.peopleCount.length>=3)peopleCount=data.peopleCount;
        isManualMode=data.manualMode===true||data.manualMode==='true';
        document.getElementById('autoModeBtn').classList.toggle('active',!isManualMode);
        document.getElementById('manualModeBtn').classList.toggle('active',isManualMode);
        updateLampsUI();drawClassroom();updateSensorPanel();
        document.getElementById('connLabel').innerHTML='🟢 ESP32 已连接';
    }catch(e){
        document.getElementById('connLabel').innerHTML='🔌 等待 ESP32...';
    }
}

async function fetchStats(){
    try{
        let data=await(await fetch(ESP+'/stats')).json();
        document.getElementById('energyStats').textContent=`当前熄灯比例 ${data.savedPercent.toFixed(1)}%`;
    }catch(e){}
}

async function setMode(mode){
    await fetch(ESP+'/mode/'+mode);
    document.getElementById('autoModeBtn').classList.toggle('active',mode==='auto');
    document.getElementById('manualModeBtn').classList.toggle('active',mode==='manual');
    await fetchStatus();
}

function handleScene(val){
    document.getElementById('sceneSelect').value='';
    if(val==='upload')openUpload();
    else if(val==='camera')openCamera();
    else if(val==='random')alert('演示场景切换: 随机变化。实际场景由YOLO检测控制。');
}

function openUpload(){
    document.getElementById('uploadOverlay').classList.add('show');
    document.getElementById('uploadResult').classList.remove('show');
}
function closeUpload(){document.getElementById('uploadOverlay').classList.remove('show');}
document.getElementById('uploadOverlay').addEventListener('click',function(e){if(e.target===this)closeUpload();});
let overlay=document.getElementById('uploadOverlay');
overlay.addEventListener('dragover',e=>{e.preventDefault();});
overlay.addEventListener('drop',e=>{e.preventDefault();if(e.dataTransfer.files.length)handleUpload(e.dataTransfer.files[0]);});

async function handleUpload(file){
    if(!file)return;
    let rDiv=document.getElementById('uploadResult');
    rDiv.classList.add('show');
    document.getElementById('upResult').textContent='⏳ 检测中...';
    document.getElementById('upDetail').textContent='';

    let reader=new FileReader();
    reader.onload=async function(){
        try{
            document.getElementById('upResult').textContent='本地检测中…';
            let resp=await fetch('/detect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({image:reader.result})});
            let data=await resp.json();
            if(data.error){document.getElementById('upResult').textContent='❌ '+data.error;}
            else{
                let total=(data.front||0)+(data.mid||0)+(data.back||0);
                document.getElementById('upResult').textContent=`👥 共 ${total} 人`;
                document.getElementById('upDetail').textContent=`前区 ${data.front||0} 人 | 中区 ${data.mid||0} 人 | 后区 ${data.back||0} 人`;
                document.getElementById('uploadOverlay').classList.remove('show');
                await fetchStatus();
            }
        }catch(e){document.getElementById('upResult').textContent='❌ 失败: '+e.message;}
    };
    reader.readAsDataURL(file);
}

document.getElementById('autoModeBtn').addEventListener('click',()=>setMode('auto'));
document.getElementById('manualModeBtn').addEventListener('click',()=>setMode('manual'));
setInterval(fetchStatus,1000);
setInterval(fetchStats,5000);
fetchStatus();fetchStats();
async function askAI(){
    const inp=document.getElementById('aiInput'),reply=document.getElementById('aiReply');
    if(!inp||!reply)return;
    const prompt=inp.value.trim();if(!prompt){reply.textContent='请输入指令';return;}
    reply.textContent='⏳ 思考中...';inp.disabled=true;
    reply.style.color='#fbbf24';
    try{
        const response=await fetch('/ai',{
            method:'POST',
            headers:{'Content-Type':'application/json'},
            body:JSON.stringify({prompt})
        });
        const result=await response.json();
        if(!response.ok)throw new Error(result.error||'语义解析失败');
        if(result.commands.length){
            const mode=await(await fetch(ESP+'/mode/manual')).json();
            if(mode.mode!=='manual')throw new Error('切换手动模式失败');
            for(const command of result.commands){
                const status=await(await fetch(ESP+command.url)).json();
                if(!status.success)throw new Error(status.error||'设备未执行指令');
            }
        }
        reply.textContent=result.reply;
        reply.style.color='#34d399';
        inp.value='';
    }catch(e){reply.textContent='❌ '+e.message;}
    finally{inp.disabled=false;await fetchStatus();}
}
let cameraStream=null;
async function openCamera(){document.getElementById('cameraModal').style.display='flex';try{cameraStream=await navigator.mediaDevices.getUserMedia({video:true});document.getElementById('cameraVideo').srcObject=cameraStream;}catch(e){alert('摄像头访问失败: '+e.message);}}
function closeCamera(){document.getElementById('cameraModal').style.display='none';if(cameraStream){cameraStream.getTracks().forEach(t=>t.stop());cameraStream=null;}}
</script>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        body = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if self.path != "/ai" or self.headers.get("Origin") != DEVICE_ORIGIN:
            self.send_error(403)
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", DEVICE_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self):
        if self.path not in ("/ai", "/detect"):
            self._json({"error": "接口不存在。"}, 404)
            return
        if self.headers.get("Origin") not in (
            None, DEVICE_ORIGIN, f"http://127.0.0.1:{TOOL_PORT}"
        ):
            self._json({"error": "请求来自未允许的页面。"}, 403)
            return
        if self.headers.get_content_type() != "application/json":
            self._json({"error": "请求格式应为 application/json。"}, 415)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 8 * 1024 if self.path == "/ai" else 12 * 1024 * 1024
            if not 0 < length <= limit:
                self._json({"error": "请求为空或体积超出限制。"}, 413)
                return
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            self._json({"error": "请求应为有效的 JSON 对象。"}, 400)
            return

        if self.path == "/ai":
            self._handle_ai(data)
        else:
            self._handle_detection(data)

    def _handle_ai(self, data):
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 300:
            self._json({"error": "请输入 1 至 300 个字符的控灯指令。"}, 400)
            return
        try:
            self._json(call_llm(prompt.strip()))
        except RuntimeError as error:
            self._json({"error": str(error)}, 503)
        except urllib.error.HTTPError as error:
            self._json({"error": f"DeepSeek 请求失败（HTTP {error.code}）。"}, 502)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            self._json({"error": "DeepSeek 请求失败或返回了无效指令。"}, 502)

    def _handle_detection(self, data):
        encoded = data.get("image")
        if not isinstance(encoded, str):
            self._json({"error": "请选择图片。"}, 400)
            return
        try:
            image_bytes = base64.b64decode(encoded.split(",", 1)[-1], validate=True)
            counts = detect_image_bytes(image_bytes)
        except ValueError:
            self._json({"error": "无法读取图片，请使用有效的 JPEG 或 PNG 文件。"}, 400)
            return
        except (OSError, RuntimeError) as error:
            self._json({"error": f"检测失败：{error}"}, 503)
            return
        try:
            send_counts(counts)
        except OSError:
            self._json({"error": "已完成检测，未能发送到 ESP32。请检查 SmartLight 连接。"}, 502)
            return

        front, mid, back = counts
        self._json({"front": front, "mid": mid, "back": back})

    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if self.path == "/ai" and self.headers.get("Origin") == DEVICE_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", DEVICE_ORIGIN)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)


def main():
    with HTTPServer(("127.0.0.1", TOOL_PORT), Handler) as server:
        print(f"智慧灯控 PC 面板已启动：http://127.0.0.1:{TOOL_PORT}")
        print("操作实体灯时，请让电脑连接 ESP32 的 SmartLight 热点。")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
