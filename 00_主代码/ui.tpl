<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:,">
<title>点阵屏实时识别</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0c1015;color:#eaf0f6;font:14px "Microsoft YaHei UI",sans-serif;--dim:#99a8bc;--line:#28303c;--mint:#6ce3bb}
main{max-width:1580px;margin:auto;padding:0 3vw 26px}header,.row,.head,.buttons,.tags{display:flex;align-items:center;gap:12px}
header{height:82px}h1,h2,p{margin:0}h1{font-size:21px;letter-spacing:1px}h2{font-size:15px;font-weight:600}
.logo{display:grid;grid-template-columns:repeat(5,5px);gap:3px;margin-right:2px}.logo i{background:var(--mint);width:5px;height:5px;border-radius:2px}
.logo i:nth-child(3n){opacity:.26}.push{margin-left:auto}button,select{font:inherit;background:#202936;border:1px solid #374455;color:inherit;border-radius:7px;padding:9px 14px;cursor:pointer}
button:hover{filter:brightness(1.22)}button:disabled{opacity:.5;cursor:default}#stop{color:#ffac9e;background:#241c20;border-color:#54363b}#sample,#sampleTake{color:#071811;background:var(--mint);border-color:transparent;font-weight:600}
main>section{display:grid;grid-template-columns:minmax(0,1fr) 318px;gap:18px;align-items:start}
article,aside>div,footer{background:#141a22;border:1px solid var(--line);border-radius:13px;overflow:hidden}
.head{padding:15px 18px;justify-content:space-between}.dim,small{color:var(--dim);font-size:12px}small,.mono,b,output{font-family:Consolas,"Microsoft YaHei UI",monospace;font-variant-numeric:tabular-nums}
#badge{color:#f4ca85;font-size:13px}#badge.live{color:var(--mint)}#badge:before{content:"";display:inline-block;width:7px;height:7px;background:currentColor;border-radius:100%;margin:0 7px 1px 0}
.view{background:#06080b;position:relative;aspect-ratio:16/9;display:grid;place-items:center}canvas{width:100%;height:100%;display:block;touch-action:none}#cover{position:absolute;inset:0;display:grid;place-items:center;align-content:center;gap:12px;color:#afbbcd;background:#090e14;text-align:center;padding:8%}
#cover[hidden]{display:none}.toast{position:absolute;left:16px;bottom:16px;max-width:82%;padding:8px 12px;border:1px solid #3b4c5e;border-radius:7px;background:rgba(8,13,19,.9);color:#d6efe6;font-size:13px;pointer-events:none}.toast[hidden]{display:none}.meter{display:grid;grid-template-columns:repeat(4,1fr);padding:16px 0}.meter>div{padding-left:1.4vw;border-right:1px solid var(--line)}.meter>div:last-child{border:0}.meter b{display:inline-block;font-size:24px;font-weight:500;margin:5px 5px 0 0}
aside{display:grid;gap:16px}aside>div{padding:18px}.row{justify-content:space-between}#result{font:500 22px "Microsoft YaHei UI";margin:16px 0 12px}
.tags{gap:6px;flex-wrap:wrap}.tag{padding:5px 8px;border-radius:5px;background:#212c37;font-size:12px}
label{display:block;color:#c0cbd9;font-size:13px;margin-top:16px}input{width:100%;accent-color:var(--mint);margin:14px 0 2px}output{color:var(--mint);font-size:16px}
#apply{color:#071811;background:var(--mint);font-weight:600;border:0;flex:1}select{padding:7px 9px}p{font-size:12px;color:var(--dim);line-height:1.75;margin-top:12px}
#feedback{font-size:12px;color:#f6c981;margin-top:8px}#feedback:empty{display:none}
#samplePanel .buttons button{flex:1}#samplePanel label{margin-top:0}.preview{display:flex;align-items:center;gap:12px;margin-top:12px}
#samplePreview{width:120px;height:120px;object-fit:contain;background:#090e14;border:1px solid #344458;border-radius:6px;image-rendering:pixelated}
#sampleScores{line-height:1.7}#samplePreview[hidden],#sampleReady[hidden],#samplePanel[hidden]{display:none}
#samplePanel .mode.active{background:#263646;border-color:var(--mint);color:var(--mint)}
#sampleVideo[hidden],#sampleStill[hidden]{display:none}
#videoStart{color:#071811;background:var(--mint);border-color:transparent;font-weight:600}
#videoState{color:#f6c981}
footer{margin-top:18px}#log{height:142px;overflow:auto;padding:0 18px 10px;scrollbar-color:#354352 transparent}
.entry{display:flex;gap:18px;align-items:baseline;border-top:1px solid #222b36;padding:8px 0;font-size:13px;color:#c4cfde;line-height:1.6;overflow-wrap:anywhere}
#session{overflow-wrap:anywhere;text-align:right}.buttons{margin-top:16px}.foot{border-top:1px solid var(--line);padding:12px 18px;font-size:12px;flex-wrap:wrap;color:var(--dim)}
@media(max-width:950px){main>section{grid-template-columns:1fr}aside{grid-template-columns:1fr 1fr}.meter>div{padding-left:3vw}}
@media(max-width:620px){header{height:70px;gap:8px}h1{font-size:16px}.logo{display:none}#badge{font-size:11px}button{padding:8px}.meter b{font-size:19px}.meter small{font-size:10px}aside{grid-template-columns:1fr}.head{flex-wrap:wrap;padding:12px}.entry{gap:8px;font-size:12px}#cover{font-size:12px}.head small{font-size:11px}}
</style>
<main>
<header><div class="logo" aria-hidden="true"></div><h1>点阵屏实时识别</h1><span class="push" id="badge">正在启动</span><button id="sample" disabled title="打开或关闭采集面板（快捷键 S）">采集</button><button id="stop">结束检测</button></header>
<section>
<article>
<div class="head"><h2 id="device">TTQ HD720P Camera</h2><small id="res">USB · 等待画面</small></div>
<div class="view"><canvas width="1280" height="720"></canvas><div id="cover"><strong id="msg">正在初始化</strong><span class="dim" id="hint">正在等待摄像头画面</span></div><div id="sampleMsg" class="toast" role="status" hidden></div></div>
<div class="meter">
<div><div class="dim">采集帧率</div><b id="fps">—</b><small>fps</small></div>
<div><div class="dim">检测帧率</div><b id="detect">—</b><small>fps</small></div>
<div><div class="dim">检测耗时</div><b id="ms">—</b><small>ms</small></div>
<div><div class="dim">重连次数</div><b id="retries">0</b><small>次</small></div>
</div>
</article>
<aside>
<div><div class="row"><h2>当前帧</h2><small id="fid">—</small></div>
<div id="result">等待检测</div><div class="tags" id="tags"></div>
<p id="summary">等待摄像头画面</p>
<p>自动找到同色双灯条并识别中间白色图案后画框并计数，支持 1、3、哨兵。点击右上角「采集」或按 S 键打开采集面板，可以切换「实时图片采集」和「视频采集」。</p>
</div>
<div id="samplePanel" hidden>
<div class="row"><h2>数据采集</h2><small id="sampleState">拖动矩形框住点阵屏</small></div>
<div class="buttons" id="sampleModes"><button id="sampleModeStill" class="mode active" type="button">实时图片采集</button><button id="sampleModeVideo" class="mode" type="button">视频采集</button></div>
<div id="sampleStill">
<p>在画面上按住拖动一个矩形框住点阵屏，再拖动四个角到两条灯带的端点；点「对齐确认」后选择实际图案，再点「采样」。</p>
<div class="preview"><img id="samplePreview" alt="对齐预览" hidden><div><small id="sampleScores">等待对齐</small></div></div>
<div class="buttons"><button id="sampleReset">重新框选</button><button id="sampleConfirm" disabled>对齐确认</button></div>
<div id="sampleReady" hidden>
<div class="row"><label for="sampleClass">实际图案</label><select id="sampleClass"><option value="0">1</option><option value="1">3</option><option value="2">哨兵</option></select></div>
<div class="buttons"><button id="sampleTake">采样</button></div>
</div>
</div>
<div id="sampleVideo" hidden>
<p>直接录制当前摄像头原始画面，不需要对齐；识别在后台继续运行，视频帧不受识别速度影响。适合点阵屏高速旋转或快速移动时采集数据。</p>
<div class="row"><label for="videoClass">图案标记</label><select id="videoClass"><option value="-1">未标注</option><option value="0">1</option><option value="1">3</option><option value="2">哨兵</option></select></div>
<div class="buttons"><button id="videoStart">开始录像</button><button id="videoStop" disabled>停止录像</button></div>
<p id="videoState">未开始视频采集</p>
<p>视频按当前采集帧率保存为 MP4，放在本目录「样本/视频」；高速场景可先用 --fps 30 启动（需摄像头支持）。</p>
</div>
<div class="buttons"><button id="sampleClear" disabled>清除校准</button></div>
<p id="calState">当前校准：内置模板</p>
</div>
<div><div class="row"><h2>检测设置</h2><small>OpenCV · CPU</small></div>
<label for="strength" class="row">灯条基础色差<output id="sv">68</output></label>
<input id="strength" type="range" min="20" max="100" value="68" step="1">
<label for="contrast" class="row">字符亮差阈值<output id="cv">24</output></label>
<input id="contrast" type="range" min="8" max="65" value="24" step="1">
<div class="buttons"><button id="reset">恢复默认</button><button id="apply">应用并保存</button></div>
<div id="feedback" role="status"></div><p>蓝色支持偏青光和过曝边缘。灯条较少可降低色差，白字较暗可降低亮差。相似度门槛 1 / 3 / 哨兵 0.68 / 0.68 / 0.58，差值至少 0.10；无法确认图案时不显示框。</p>
</div>
</aside>
</section>
<footer><div class="head"><h2>运行日志</h2><small id="session"></small></div>
<div id="log"></div><div class="row foot"><span id="totals">等待采集</span><span>仅本机访问 · 自动保存日志和逐帧 CSV · 支持实时图片采集和视频采集 · 不自动录像</span></div></footer>
</main>
<script>
const $=id=>document.getElementById(id),put=(k,v)=>$(k).textContent=v,canvas=document.querySelector("canvas"),ctx=canvas.getContext("2d")
document.querySelector(".logo").innerHTML="<i></i>".repeat(20)
let ended=false, prev=0, last=0, initialized=false, confirmed=false, logKey='', toastTimer=0
let samplingMode=false, sampleQuad=null, sampleLocked=false, sampleDrag=null, rawFrameReady=false, samplingBusy=false
let captureMode='still', videoActive=false, videoBusy=false, videoInfo=null
const rawFrame=document.createElement("canvas"),rawCtx=rawFrame.getContext("2d")
rawFrame.width=canvas.width;rawFrame.height=canvas.height
const sleep=t=>new Promise(r=>setTimeout(r,t)),clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v))
function setChildren(el,nodes){while(el.firstChild)el.removeChild(el.firstChild);for(const n of nodes||[])el.appendChild(n)}
async function request(path,body,timeout=4500){
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeout)
 try{
  const r=await fetch(path,{method:body===undefined?'GET':'POST',body,cache:'no-store',signal:controller.signal})
  if(!r.ok)throw Error(r.status)
  return r
 }finally{clearTimeout(timer)}
}
const post=(path,body='',timeout)=>request(path,body,timeout)
function cover(msg,hint){
 $("cover").hidden=false;put("msg",msg);put("hint",hint);put("badge",msg)
 $("badge").className='';put("result","—");setChildren($("tags"));put("fid","—"); put("ms","—");$("sample").disabled=!samplingMode
}
function toast(msg){
 const t=$('sampleMsg');t.textContent=msg;t.hidden=false
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>{t.hidden=true},3200)
}
function validQuad(q){
 if(!q||q.length!==4)return false
 let sign=0
 for(let i=0;i<4;i++){
  const a=q[i],b=q[(i+1)%4],c=q[(i+2)%4]
  const cross=(b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])
  if(Math.abs(cross)<16)return false
  const s=Math.sign(cross)
  if(sign&&s!==sign)return false
  sign=s
 }
 return true
}
function canvasPoint(e){
 const b=canvas.getBoundingClientRect()
 return [clamp((e.clientX-b.left)/b.width*canvas.width,0,canvas.width),
         clamp((e.clientY-b.top)/b.height*canvas.height,0,canvas.height)]
}
function paintSampleOverlay(){
 if(!samplingMode||captureMode!=='still'||!sampleQuad)return
 const scale=canvas.width/Math.max(1,canvas.getBoundingClientRect().width)
 const valid=validQuad(sampleQuad)
 const color=sampleLocked?'#6ce3bb':(valid?'#ffd17e':'#ff6f6f')
 ctx.save()
 ctx.lineWidth=3*scale;ctx.strokeStyle=color
 ctx.fillStyle=sampleLocked?'rgba(108,227,187,.10)':'rgba(255,209,126,.08)'
 ctx.beginPath();sampleQuad.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.closePath();ctx.fill();ctx.stroke()
 if(!sampleLocked)sampleQuad.forEach(([x,y],i)=>{
  ctx.beginPath();ctx.arc(x,y,11*scale,0,2*Math.PI);ctx.fillStyle=i===0?'#ffdb97':'#e4eef7';ctx.fill()
  ctx.font='bold '+13*scale+'px sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillStyle='#132039';ctx.fillText(String(i+1),x,y)
 })
 ctx.restore()
}
function repaintSample(){
 if(!rawFrameReady)return
 ctx.drawImage(rawFrame,0,0)
 paintSampleOverlay()
}
function sampleEdited(){
 sampleLocked=false
 $('sampleReady').hidden=true;$('sampleTake').disabled=true
 $('samplePreview').hidden=true;$('samplePreview').removeAttribute('src')
 $('sampleScores').textContent='等待对齐'
 const ok=validQuad(sampleQuad)
 $('sampleConfirm').disabled=!ok
 put('sampleState',sampleQuad?(ok?'调整四角后点「对齐确认」':'四角顺序不正确，请重新框选'):'拖动矩形框住点阵屏')
}
function resetSample(message='拖动矩形框住点阵屏'){
 sampleQuad=null;sampleLocked=false;sampleDrag=null
 $('sampleReady').hidden=true;$('sampleTake').disabled=true
 $('samplePreview').hidden=true;$('samplePreview').removeAttribute('src')
 $('sampleScores').textContent='等待对齐';$('sampleConfirm').disabled=true
 put('sampleState',message)
 repaintSample()
}
function refreshModeUI(){
 $('sampleModeStill').classList.toggle('active',captureMode==='still')
 $('sampleModeVideo').classList.toggle('active',captureMode==='video')
 $('sampleStill').hidden=captureMode!=='still'
 $('sampleVideo').hidden=captureMode!=='video'
 const busy=videoBusy||samplingBusy
 $('sampleModeStill').disabled=videoActive||busy
 $('sampleModeVideo').disabled=busy
 $('videoStart').disabled=videoBusy||videoActive
 $('videoStop').disabled=videoBusy||!videoActive
 canvas.style.cursor=samplingMode&&captureMode==='still'?'crosshair':'default'
}
function updateVideoInfo(){
 refreshModeUI()
 let text='未开始视频采集'
 if(videoBusy){text='正在处理视频采集…'}
 else if(videoActive){
  const v=videoInfo||{},parts=[]
  if(v.file)parts.push(v.file)
  parts.push((v.frames||0)+' 帧')
  if(v.dropped)parts.push('丢弃 '+v.dropped+' 帧')
  if(typeof v.elapsed==='number')parts.push(v.elapsed.toFixed(1)+' 秒')
  text='正在采集：'+parts.join(' · ')
  if(v.error)text+=' · 错误：'+v.error
 }else if(videoInfo&&videoInfo.file){
  const v=videoInfo
  text=v.saved===false?('视频未保存：'+(v.error||'没有采集到画面')):('已保存：'+v.file+'（'+(v.frames||0)+' 帧）'+(v.error?' · '+v.error:''))
 }
 $('videoState').textContent=text
 if(samplingMode&&captureMode==='video')put('sampleState',videoActive?'视频采集中':'视频采集：直接录制原始画面')
}
function applyVideoStatus(v){
 if(!v||typeof v!=='object')return
 videoInfo=v;videoActive=!!v.active
 if(videoActive&&captureMode!=='video'){
  captureMode='video'
  sampleQuad=null;sampleLocked=false;sampleDrag=null
  $('sampleReady').hidden=true;$('sampleTake').disabled=true
  $('samplePreview').hidden=true;$('samplePreview').removeAttribute('src')
  $('sampleScores').textContent='等待对齐';$('sampleConfirm').disabled=true
  if(samplingMode)repaintSample()
 }
 updateVideoInfo()
}
function switchCaptureMode(mode){
 if(videoBusy||samplingBusy)return
 if(mode==='still'&&videoActive){toast('请先停止视频采集');return}
 if(mode===captureMode){refreshModeUI();return}
 captureMode=mode
 if(mode==='still'){
  resetSample('拖动矩形框住点阵屏')
 }else{
  sampleQuad=null;sampleLocked=false;sampleDrag=null
  $('sampleReady').hidden=true;$('sampleTake').disabled=true
  $('samplePreview').hidden=true;$('samplePreview').removeAttribute('src')
  $('sampleScores').textContent='等待对齐';$('sampleConfirm').disabled=true
  if(samplingMode)repaintSample()
 }
 updateVideoInfo()
}
function applyCalibration(cal){
 const used=Object.keys(cal||{}).filter(k=>cal[k])
 put('calState','当前校准：'+(used.length?used.join('、'):'内置模板'))
 $('sampleClear').disabled=!used.length
}
async function loadCalibration(){
 try{const r=await request('calibration');const d=await r.json();if(d.calibrated)applyCalibration(d.calibrated)}catch{}
}
async function previewAlignment(){
 $('sampleScores').textContent='正在预览…'
 try{
  const r=await post('preview',JSON.stringify({quad:sampleQuad}),3500)
  const d=await r.json()
  if(!d.ok)throw Error(d.message||'预览失败')
  $('samplePreview').src='data:image/png;base64,'+d.png
  $('samplePreview').hidden=false
  $('sampleScores').textContent=['1','3','哨兵'].map((name,i)=>name+'  '+(d.scores[i]==null?0:d.scores[i]).toFixed(2)).join(' / ')
 }catch(err){
  $('samplePreview').hidden=true;$('samplePreview').removeAttribute('src')
  $('sampleScores').textContent=err.message||'预览失败，请重新对齐'
 }
}
function setSampleMode(on){
 if(samplingBusy||videoBusy)return
 if(!on&&videoActive){toast('请先停止视频采集，再关闭采集面板');return}
 const wasReady=rawFrameReady
 if(on&&videoActive)captureMode='video'
 samplingMode=on;sampleLocked=false;sampleDrag=null;sampleQuad=null;rawFrameReady=false
 $('samplePanel').hidden=!on
 put('sample',on?'退出采集':'采集')
 $('sampleReady').hidden=true;$('sampleTake').disabled=true
 $('samplePreview').hidden=true;$('samplePreview').removeAttribute('src')
 $('sampleScores').textContent='等待对齐';$('sampleConfirm').disabled=true
 put('sampleState',on?(captureMode==='video'?'视频采集：直接录制原始画面':'拖动矩形框住点阵屏'):'')
 if(on){loadCalibration();toast('采集面板已打开：'+(captureMode==='video'?'视频采集':'拖动矩形框住点阵屏'))}
 else{
  if(wasReady)ctx.drawImage(rawFrame,0,0)
  $('sample').disabled=Date.now()-last>2500
 }
 updateVideoInfo()
}
function draw(img,m){
 const resized=canvas.width!==img.width||canvas.height!==img.height
 if(resized){
  canvas.width=img.width;canvas.height=img.height
  rawFrame.width=canvas.width;rawFrame.height=canvas.height
  if(samplingMode&&captureMode==='still'&&(sampleQuad||sampleLocked)){
   sampleQuad=null;sampleLocked=false;sampleDrag=null
   $('sampleReady').hidden=true;$('sampleTake').disabled=true
   $('samplePreview').hidden=true;$('samplePreview').removeAttribute('src')
   $('sampleScores').textContent='等待对齐';$('sampleConfirm').disabled=true
   put('sampleState','画面尺寸变化，请重新框选')
  }
 }
 if(rawFrame.width!==canvas.width||rawFrame.height!==canvas.height){rawFrame.width=canvas.width;rawFrame.height=canvas.height}
 ctx.drawImage(img,0,0)
 if(samplingMode){rawCtx.drawImage(img,0,0);rawFrameReady=true}
 const colors={red:'#ff585c',blue:'#409dff'}, labels={red:'红',blue:'蓝'}
 ctx.lineWidth=4;ctx.font='bold 23px "Microsoft YaHei",sans-serif'
 const counts={red:0,blue:0}, names=[]
 for(const {color,digit,outline} of m.panels){
  counts[color]++
  const label=labels[color]+'色 '+digit
  names.push(label)
  if(samplingMode)continue
  ctx.strokeStyle=ctx.fillStyle=colors[color]
  ctx.beginPath();outline.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.closePath();ctx.stroke()
  const w=ctx.measureText(label).width+24
  const x=Math.max(0,Math.min(outline[0][0],canvas.width-w)),y=Math.max(0,outline[0][1]-38)
  ctx.fillRect(x,y,w,38);ctx.fillStyle='#07111e';ctx.fillText(label,x+12,y+28)
 }
 put('result',names.length?names.join(' · '):'未检出点阵屏')
 $('result').style.color=names.length===1?colors[m.panels[0].color]:''
 const tags=['red','blue'].map(c=>{
  const tag=document.createElement('span');tag.className='tag';tag.style.color=c==='red'?'#ff8989':'#7bbcff'
  tag.textContent=labels[c]+'屏 '+counts[c]+' · 灯条 '+m.bars[c];return tag
 })
 setChildren($('tags'),tags);put('fid','#'+m.id);put('ms',m.ms.toFixed(1))
 if(samplingMode)paintSampleOverlay()
 put('summary',(!names.length&&m.bars.rejected?'未通过图案检查 · ':'')+'色差 '+m.strength+'  ·  亮差 '+m.contrast)
 $('cover').hidden=true;put('badge','实时检测中');$('badge').className='live';$('sample').disabled=false
}
async function frames(){
 while(!ended){
  try{
   const r=await request('frame?'+prev)
   if(r.status===204){await sleep(70);continue}
   const m=JSON.parse(r.headers.get('X-Result')),img=await createImageBitmap(await r.blob())
   if(ended){img.close();break}
   draw(img,m);img.close();prev=m.id;last=Date.now()
   if(!confirmed){await post('displayed');confirmed=true}
  }catch{await sleep(500)}
 }
}
function setForm(s,c){$('strength').value=s;$('contrast').value=c;put("sv",s);put("cv",c)}
async function refresh(){
 while(!ended){
  try{
   const s=await (await request("state")).json()
   if(ended)return
   if(!initialized){setForm(s.strength,s.contrast);initialized=true}
   put('device',s.camera);put('res',s.resolution+'  ·  '+s.last)
   for(const k of ['fps','detect'])put(k,s[k].toFixed(1))
   put('retries',s.retries);put("session","日志 / "+s.run+"  .log  ·  .csv")
   put("totals","已检 "+s.checked+" 帧  ·  红屏 "+s.red+" 帧  ·  蓝屏 "+s.blue+" 帧  ·  跳过 "+s.skipped+" 帧")
   if(s.video)applyVideoStatus(s.video)
   if(Date.now()-last>2500){
    const message=s.model.includes("失败")?s.model:s.device!=="已连接"?s.device:s.model!=="就绪"?"检测引擎"+s.model:"等待检测画面"
    cover(message,(s.events[0]&&s.events[0][1]?s.events[0][1]:'请稍候'));put("summary","检测状态 · "+s.model)
   }
   const key=JSON.stringify(s.events)
   if(key!==logKey){
    logKey=key
    setChildren($('log'),s.events.map(([time,msg])=>{
     const div=document.createElement("div"),stamp=document.createElement("small")
     div.className='entry';stamp.textContent=time;div.append(stamp,document.createTextNode(msg));return div
    }))
   }
 }catch{if(!ended&&Date.now()-last>2500)cover('连接已断开','请重新双击「启动实时识别.cmd」')}
  await sleep(1000)
 }
}
for(const key of ['strength','contrast'])$(key).oninput=()=>{
 put(key==='strength'?'sv':'cv',$(key).value);put("feedback","尚未应用")
}
$('reset').onclick=()=>{setForm(68,24);put("feedback","点击应用并保存后生效")}
$('apply').onclick=async()=>{
 try{await post('settings',JSON.stringify({strength:+$('strength').value,contrast:+$('contrast').value}));put("feedback","已保存，从下一次检测开始生效")}
 catch{put("feedback","保存失败，请检查连接和设置文件")}
}
$('sample').onclick=()=>{if(ended||samplingBusy||videoBusy)return;setSampleMode(!samplingMode)}
$('sampleModeStill').onclick=()=>switchCaptureMode('still')
$('sampleModeVideo').onclick=()=>switchCaptureMode('video')
$('sampleReset').onclick=()=>{if(samplingBusy||captureMode!=='still')return;resetSample()}
$('sampleConfirm').onclick=()=>{
 if(samplingBusy||!samplingMode||captureMode!=='still'||sampleLocked||!validQuad(sampleQuad))return
 sampleLocked=true;sampleDrag=null
 $('sampleConfirm').disabled=true
 $('sampleReady').hidden=false;$('sampleTake').disabled=false
 put('sampleState','已对齐，选择实际图案后点「采样」')
 previewAlignment()
}
$('sampleTake').onclick=async()=>{
 if(samplingBusy||!samplingMode||captureMode!=='still'||!sampleLocked||!validQuad(sampleQuad))return
 samplingBusy=true;$('sampleTake').disabled=true;$('sampleTake').textContent='采样中…'
 refreshModeUI()
 put('sampleState','正在采集 6 帧…')
 try{
  const r=await post('sample',JSON.stringify({class:+$('sampleClass').value,quad:sampleQuad}),6500)
  const d=await r.json()
  if(!d.ok)throw Error(d.message||'采样失败')
  if(d.calibrated)applyCalibration(d.calibrated)
  toast(d.message||'采样完成')
  put('sampleState','采样完成，可继续采样或重新框选')
 }catch(err){const msg=err.message||'采样失败';toast(msg);put('sampleState',msg)}
 finally{samplingBusy=false;$('sampleTake').disabled=false;$('sampleTake').textContent='采样';refreshModeUI()}
}
$('videoStart').onclick=async()=>{
 if(ended||videoBusy||videoActive||captureMode!=='video')return
 videoBusy=true;updateVideoInfo()
 try{
  const r=await post('video/start',JSON.stringify({label:+$('videoClass').value}),5000)
  const d=await r.json()
  if(!d.ok)throw Error(d.message||'开始视频采集失败')
  if(d.video)applyVideoStatus(d.video)
  toast(d.message||'开始视频采集')
 }catch(err){toast(err.message||'开始视频采集失败')}
 finally{videoBusy=false;updateVideoInfo()}
}
$('videoStop').onclick=async()=>{
 if(ended||videoBusy||!videoActive)return
 videoBusy=true;updateVideoInfo()
 try{
  const r=await post('video/stop','',10000)
  const d=await r.json()
  if(!d.ok)throw Error(d.message||'停止视频采集失败')
  if(d.video)applyVideoStatus(d.video)
  else videoActive=false
  toast(d.message||'视频采集已结束')
 }catch(err){toast(err.message||'停止视频采集失败')}
 finally{videoBusy=false;updateVideoInfo()}
}
$('sampleClear').onclick=async()=>{
 if(samplingBusy)return
 if(!window.confirm('清除已保存的采集校准模板，恢复内置模板？'))return
 try{
  const r=await post('calibration/clear');const d=await r.json()
  if(!d.ok)throw Error(d.message||'清除校准失败')
  if(d.calibrated)applyCalibration(d.calibrated)
  toast(d.message||'已清除校准')
 }catch(err){toast(err.message||'清除校准失败，请检查连接')}
}
canvas.onpointerdown=e=>{
 if(!samplingMode||captureMode!=='still'||sampleLocked||samplingBusy||videoBusy||!rawFrameReady)return
 if(e.pointerType==='mouse'&&e.button!==0)return
 const p=canvasPoint(e)
 const rect=canvas.getBoundingClientRect(),hit=24*canvas.width/Math.max(1,rect.width)
 let mode='new',index=-1
 if(sampleQuad){
  index=sampleQuad.findIndex(q=>Math.hypot(q[0]-p[0],q[1]-p[1])<=hit)
  if(index>=0)mode='corner'
 }
 if(mode==='new')sampleQuad=null
 sampleDrag={mode,index,start:p,pointerId:e.pointerId}
 sampleLocked=false;sampleEdited()
 if(mode==='new')repaintSample()
 canvas.setPointerCapture(e.pointerId)
 e.preventDefault()
}
canvas.onpointermove=e=>{
 if(!samplingMode||captureMode!=='still'||!sampleDrag||samplingBusy||videoBusy)return
 const p=canvasPoint(e)
 if(sampleDrag.mode==='corner'){
  if(!sampleQuad)return
  sampleQuad[sampleDrag.index]=p
 }else{
  const a=sampleDrag.start
  const x1=Math.min(a[0],p[0]),x2=Math.max(a[0],p[0]),y1=Math.min(a[1],p[1]),y2=Math.max(a[1],p[1])
  sampleQuad=(x2-x1<4||y2-y1<4)?null:[[x1,y1],[x2,y1],[x2,y2],[x1,y2]]
 }
 sampleEdited();repaintSample()
}
function endSampleDrag(e){
 if(!sampleDrag)return
 sampleDrag=null
 try{canvas.releasePointerCapture(e.pointerId)}catch{}
 sampleEdited();repaintSample()
}
canvas.onpointerup=endSampleDrag
canvas.onpointercancel=endSampleDrag
window.addEventListener('keydown',e=>{
 if(e.code!=='KeyS'||e.ctrlKey||e.altKey||e.metaKey||e.repeat)return
  const tag=(e.target||{}).tagName
 if(tag==='INPUT'||tag==='SELECT'||tag==='TEXTAREA')return
 if(!$('sample').disabled)$('sample').click()
})
$('stop').onclick=async()=>{
 try{await post('stop');ended=true;cover('检测已结束','可以关闭此页面。再次使用请双击「启动实时识别.cmd」')
  put("summary","本次记录保存在程序的「日志」文件夹中");ctx.clearRect(0,0,canvas.width,canvas.height)
  document.querySelectorAll('button,input,select').forEach(b=>b.disabled=true)
 }catch{put('feedback','未收到停止确认。关闭所有检测页面后会自动退出。')}
}
async function heartbeat(){while(!ended){try{await post("active")}catch{}await sleep(5000)}}
refreshModeUI();heartbeat();refresh();frames();loadCalibration()
</script>
</html>
