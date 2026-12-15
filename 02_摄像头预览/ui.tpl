<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>USB 摄像头预览</title><link rel="icon" href="data:,">
<style>
*{box-sizing:border-box}body{margin:0;background:#101419;color:#f2f5f8;font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif}
main{width:min(1450px,94%);margin:auto;padding:26px 0}
header,section,.bar,footer{display:flex;align-items:center;justify-content:space-between;gap:18px}
header{margin-bottom:24px}h1,h2,p{margin:0}h1{font-size:24px;letter-spacing:1px}h2{font-size:16px;font-weight:600}
button{border:1px solid #52606d;border-radius:8px;background:#202832;color:inherit;font:inherit;padding:8px 18px;cursor:pointer}
button:hover{background:#3b454e}button:disabled{opacity:.5;cursor:default}
section{display:grid;grid-template-columns:minmax(0,1fr) 305px;align-items:start}
article,aside{background:#1a2129;border:1px solid #303944;border-radius:14px;overflow:hidden}
.bar,aside{padding:17px 20px}.bar{flex-wrap:wrap;gap:8px}.screen{background:#080b10;aspect-ratio:16/9;display:grid;place-items:center;position:relative;overflow:hidden}
img{width:100%;height:100%;object-fit:contain;position:absolute;inset:0}
#state{color:#ffc974;font-size:14px}#state:before{content:"";display:inline-block;height:8px;width:8px;background:currentColor;border-radius:50%;margin-right:8px}
#state.live{color:#67e3bd}.metrics{display:grid;grid-template-columns:repeat(4,1fr);padding:18px;gap:16px}
small,footer,#wait,time{color:#a4b2c3}small{display:block;font-size:13px;margin-bottom:4px}b{font:600 clamp(16px,1.6vw,25px)/1.5 Consolas,monospace}
#events{overflow:auto;max-height:60vh;overflow-wrap:anywhere}#events p{font-size:14px;padding:12px 0;border-top:1px solid #303944}
aside h2{margin-bottom:12px}time{display:block;font:13px/1.8 Consolas,monospace}footer{flex-wrap:wrap;gap:4px;font-size:13px;margin-top:14px}
@media(max-width:980px){section{grid-template-columns:1fr}.metrics{grid-template-columns:1fr 1fr}h1{font-size:18px}button{padding:6px 10px}}
</style></head><body><main>
<header><h1>USB 摄像头预览</h1><button id="stop">停止预览</button></header>
<section><article><div class="bar"><h2>TTQ HD720P Camera</h2><span id="state">正在连接</span></div>
<div class="screen"><span id="wait">等待摄像头画面</span><img hidden alt="摄像头实时画面" id="image"></div>
<div class="metrics"><div><small>画面尺寸</small><b id="size">—</b></div><div><small>接收帧率 (FPS)</small><b id="fps">—</b></div><div><small>最近画面</small><b id="last">—</b></div><div><small>重试次数</small><b id="retries">0</b></div></div></article>
<aside><h2>运行日志</h2><div id="events"></div></aside></section>
<footer><span>仅本机可见 · 不录音，不保存画面</span><span>文字日志保存在“USB摄像头预览 &#92; 日志 &#92; camera.log”</span></footer>
</main><script>
const el=id=>document.getElementById(id),pic=el('image'),post=action=>fetch(action,{method:'POST',cache:'no-store'});
let stopped=false,shown=false,previous='',lastEvent=Date.now();
function blank(msg){pic.hidden=true;el('wait').textContent=el('state').textContent=msg;el('state').className='';el('fps').textContent='—'}
function end(msg){stopped=true;clearInterval(timer);stream.close();blank(msg);pic.removeAttribute('src');el('stop').disabled=true}
pic.onload=()=>{if(stopped)return;el('size').textContent=pic.naturalWidth+' × '+pic.naturalHeight;pic.hidden=false;el('wait').textContent='';
if(!shown){shown=true;requestAnimationFrame(()=>post('displayed').catch(()=>{}))}};
const stream=new EventSource('view');
stream.onmessage=e=>{
lastEvent=Date.now();const d=JSON.parse(e.data);
if(!d.ok){blank(d.state)}else{
 el('state').className='live';el('state').textContent=d.state;
 if(d.jpeg)pic.src='data:image/jpeg;base64,'+d.jpeg;
 el('fps').textContent=d.fps.toFixed(1)}
el('last').textContent=d.last;el('retries').textContent=d.retries;
const key=JSON.stringify(d.events);if(key!==previous){previous=key;
el('events').replaceChildren(...d.events.map(([t,m])=>{let p=document.createElement('p'),ts=document.createElement('time');ts.textContent=t;p.append(ts,m);return p}))}};
stream.onerror=()=>{if(!stopped)blank('本机连接中断')};
const ping=()=>post('active').catch(()=>{if(!stopped)end('服务已停止，请重新启动预览')});
const timer=setInterval(()=>{if(Date.now()-lastEvent>4000)blank('等待画面恢复');ping()},5000);ping();
el('stop').onclick=async()=>{try{await post('stop');end('预览已停止')}catch{end('本机连接已关闭')}};
</script></body></html>
