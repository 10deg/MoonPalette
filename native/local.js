'use strict';
const $ = id => document.getElementById(id);
const canvas = $('view'), ctx = canvas.getContext('2d');
let file = null, right, left, cacheKey, revision = 0, timer, zoom = 1, dx = 0, dy = 0, drag;
let allowBlood = false, allowMono = false;
const checked = id => $(id).checked, num = id => Number($(id).value);
const labels = {blood:'检测到可能处于血月阶段的素材。继续校色可能会改变月食本色。是否继续？',
  mono:'这是黑白素材，无法恢复月面原始颜色。是否切换到仅后期？',
  landmarks:'未可靠识别出月面。可切换到仅后期查看原片。',format:'请选择有效的 TIFF、PNG 或 JPEG 照片。',
  render:'无法处理这张照片，请检查格式和分辨率。'};
function common(){
  return {original:$('sample').value==='1024',encoding:num('encoding'),invert:num('invert'),
    only:checked('only'), post:checked('post'), allow_blood:allowBlood, allow_mono:allowMono};
}
function settings(){
  const active=!checked('post') && num('invert')<2;
  return {...common(),format:'preview',histogram:true,
    moon_target:active&&checked('balance')&&checked('stretch')?num('target'):0,
    relief:active?num('relief'):0,guard:active&&checked('guard'),cgi:$('reference').value==='cgi',stretch:checked('stretch'),stretch_percent:num('invert')>=2?100:num('amount'),
    defringe:checked('defringe'),saturation:num('sat'),palette:num('palette'),shoulder:num('shoulder')};
}
async function request(options){
  const res=await fetch('/render',{method:'POST',headers:{'X-Render':JSON.stringify(options)},body:file});
  if(!res.ok) throw Error((await res.json()).error);
  return {blob:await res.blob(),meta:JSON.parse(res.headers.get('X-Result'))};
}
async function image(options){
  const {blob,meta}=await request(options);
  // The existing studio CSP allows local image data but excludes blob: URLs.
  const img=new Image();
  img.src=await new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result);
    reader.onerror=()=>reject(reader.error);
    reader.readAsDataURL(blob);
  });
  await img.decode();
  return {img,meta};
}
function draw(){
  const w=canvas.clientWidth,h=canvas.clientHeight,dpr=window.devicePixelRatio||1;
  canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);ctx.scale(dpr,dpr);
  if(!right)return;
  const s=Math.min(w/right.width,h/right.height)*zoom,sw=s*right.width,sh=s*right.height;
  dx=Math.max(-Math.max(0,sw-w)/2,Math.min(dx,Math.max(0,sw-w)/2));
  dy=Math.max(-Math.max(0,sh-h)/2,Math.min(dy,Math.max(0,sh-h)/2));
  const box=[(w-sw)/2+dx,(h-sh)/2+dy,sw,sh],split=num('split')*.01*w;
  ctx.imageSmoothingQuality='high';ctx.drawImage(right,...box);
  if(left){
    ctx.save();ctx.beginPath();ctx.rect(0,0,split,h);ctx.clip();ctx.drawImage(left,...box);ctx.restore();
    ctx.fillStyle='rgba(198,221,255,.86)';ctx.fillRect(split-.65,0,1.3,h);
    ctx.beginPath();ctx.arc(split,h/2,14,0,Math.PI*2);ctx.fill();
    ctx.fillStyle='#111b29';ctx.textAlign='center';ctx.font='bold 15px system-ui';ctx.fillText('‹ ›',split,h/2+5);
  }
  $('fit').textContent=zoom===1?'适合窗口':Math.round(zoom*100)+'%';
}
function magnify(factor,x=canvas.clientWidth/2,y=canvas.clientHeight/2){
  const next=Math.max(1,Math.min(10,zoom*factor)), k=next/zoom;
  dx=dx*k+(1-k)*(x-canvas.clientWidth/2);dy=dy*k+(1-k)*(y-canvas.clientHeight/2);
  zoom=next;draw();
}
$('plus').onclick=()=>magnify(1.5);$('minus').onclick=()=>magnify(1/1.5);
$('fit').onclick=()=>magnify(0);$('split').oninput=draw;
new ResizeObserver(draw).observe($('stage'));
canvas.onwheel=e=>{e.preventDefault();magnify(Math.exp(-e.deltaY*.002),e.offsetX,e.offsetY);};
canvas.onpointerdown=e=>{
  canvas.setPointerCapture(e.pointerId);
  drag={pan:!left||(zoom>1&&Math.abs(e.offsetX-canvas.clientWidth*num('split')/100)>23),
    x:e.offsetX-dx,y:e.offsetY-dy};canvas.onpointermove(e);
};
canvas.onpointermove=e=>{
  if(!drag)return;
  if(drag.pan){dx=e.offsetX-drag.x;dy=e.offsetY-drag.y;}
  else $('split').value=e.offsetX/canvas.clientWidth*100;
  draw();
};
canvas.onlostpointercapture=()=>drag=null;
function postMode(){
  const post=checked('post');
  $('sat').value=post?1:6;$('palette').value=post?'0':'8';
  $('stretch').checked=!post && (num('amount')>0 || num('invert')>=2);$('only').checked=!post;
  for(const id of ['stretch','reference','defringe'])$(id).disabled=post;
}
function plot(hist){
  const graph=$('hist'), g=graph.getContext('2d');
  g.clearRect(0,0,graph.width,graph.height);
  if(!hist){
    $('histStats').textContent='未检测到可统计的月面';
    return;
  }
  const {before,after}=hist,w=graph.width,h=graph.height;
  const max=Math.max(...before.bins,...after.bins,1);
  g.lineWidth=1.5;
  for(const n of [64,128,192]){
    const x=n*w/255;
    g.strokeStyle='#38404d';g.beginPath();g.moveTo(x,0);g.lineTo(x,h);g.stroke();
  }
  for(const [data,tint,fill] of [[before,'#bac1ca','#c0c5cc22'],[after,'#92c5ff','#75afff33']]){
    g.strokeStyle=tint;g.fillStyle=fill;g.lineWidth=2.5;g.beginPath();g.moveTo(0,h);
    data.bins.forEach((v,i)=>g.lineTo(i*w/255,h-(h-9)*v/max));
    g.lineTo(w,h);g.fill();g.stroke();
    const mid=data.p50*w/255;
    g.beginPath();g.setLineDash([5,5]);g.moveTo(mid,0);g.lineTo(mid,h);g.stroke();g.setLineDash([]);
  }
  $('histStats').textContent='中值 '+before.p50+' → '+after.p50+'　　90% 分位 '+before.p90+' → '+after.p90;
}
async function update(id){
  const which=$('compare').value,opts=settings();
  const baseline=which==='previous'?{...common(),format:'preview',relief:100,guard:true}:
    {...common(),format:which==='default'?'preview':which};
  const key=JSON.stringify(baseline);
  $('status').textContent='正在处理…';$('errors').textContent='';
  try{
    const result=await image(opts);
    if(id!==revision)return;
    let prev=left;
    if(which==='off')prev=null;
    else if(!prev||cacheKey!==key){
      try {prev=(await image(baseline)).img;}
      catch(e){
        if(id!==revision)return;
        prev=null;$('errors').textContent='左侧版本无法处理此图。右侧结果仍可导出。';
      }
    }
    if(id!==revision)return;
    left=prev;right=result.img;cacheKey=key;
    const m=result.meta;
    plot(m.histogram);
    $('photoName').textContent=(file?file.name:'demo.png')+' · '+m.width+' × '+m.height;
    $('metrics').textContent='自动拉伸增益 '+m.gain.toFixed(2)+'×　月盘 '+m.moons+' 个'+
      (opts.post?'':'　配准内点 '+m.inliers);
    $('left').textContent=$('compare').selectedOptions[0].textContent;
    $('left').hidden=!left;$('split').disabled=!left;
    $('right').textContent=opts.post?'仅后期':opts.invert>=2?'负片':
      (opts.moon_target?'平衡 · 参考 '+opts.moon_target:'手动')+' · 层次 '+opts.relief+(opts.guard?' · 护色':'');
    $('status').textContent='';$('export').disabled=false;draw();
  }catch(e){
    if(id!==revision)return;
    const code=e.message;
    if(code==='mono'&&!allowMono){
      if(confirm(labels.mono)){$('post').checked=true;postMode();}else allowMono=true;
      return schedule();
    }
    if(code==='blood'&&!allowBlood&&confirm(labels.blood)){allowBlood=true;return schedule();}
    $('status').textContent=code==='blood'?'已取消血月处理':labels[code]||code;
  }
}
function schedule(wait=0){
  $('highlightPanel').hidden=$('amountPanel').hidden=checked('post') || num('invert')>=2;
  const eligible=!$('amountPanel').hidden && checked('stretch');
  $('balance').disabled=!eligible;$('target').disabled=!eligible||!checked('balance');
  $('targetValue').value=$('target').disabled?'关闭':num('target');
  $('balanceHint').textContent=eligible?'仅统计不透明月面。根据中间调和亮部调整曲线，保留暗部纹理。':'自动平衡仅适用于开启拉伸的正片校色。';
  document.querySelectorAll('[data-target]').forEach(b=>{
    b.disabled=!eligible;b.setAttribute('aria-pressed',eligible&&checked('balance')&&num('target')===Number(b.dataset.target));
  });
  $('reliefValue').value=num('relief');
  const preset=num('relief')===0?(checked('guard')?'color':'off'):num('relief')===100&&checked('guard')?'both':'';
  document.querySelectorAll('[data-look]').forEach(b=>b.setAttribute('aria-pressed',
    b.dataset.look===preset && num('shoulder')===0 && checked('stretch') && num('amount')===100));
  const amount=checked('stretch')?num('amount'):0;
  $('amountValue').value=amount+'%';
  document.querySelectorAll('[data-amount]').forEach(b=>b.setAttribute('aria-pressed',Number(b.dataset.amount)===amount));
  document.querySelectorAll('[data-level]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.level===$('shoulder').value));
  $('strength').value=num('shoulder');$('satValue').value=num('sat').toFixed(1);
  $('export').disabled=true;clearTimeout(timer);
  const id=++revision;timer=setTimeout(()=>update(id),wait);
}
function changeSource(f){
  file=f;allowBlood=allowMono=false;left=right=cacheKey=null;zoom=1;dx=dy=0;
  plot(null);$('metrics').textContent=$('photoName').textContent='';$('left').hidden=true;
  if(file)$('sample').value='own';
  if(checked('post')){$('post').checked=false;postMode();}
  draw();schedule();
}
$('open').onclick=()=>$('file').click();
$('file').onchange=e=>{if(e.target.files.length)changeSource(e.target.files[0]);e.target.value='';};
$('sample').onchange=()=>changeSource(null);
window.ondragover=e=>e.preventDefault();
window.ondrop=e=>{e.preventDefault();if(e.dataTransfer.files.length)changeSource(e.dataTransfer.files[0]);};
for(const id of ['shoulder','sat','relief','target'])$(id).oninput=()=>schedule(180);
for(const id of ['compare','only','palette','defringe','invert','encoding','guard','balance'])$(id).onchange=()=>schedule();
document.querySelectorAll('[data-target]').forEach(b=>b.onclick=()=>{
  $('balance').checked=true;$('target').value=b.dataset.target;schedule();
});
let previousAmount=100;
document.querySelectorAll('[data-look]').forEach(b=>b.onclick=()=>{
  $('relief').value=b.dataset.look==='both'?100:0;
  $('guard').checked=b.dataset.look!=='off';
  $('shoulder').value=0;changeAmount(100);
});
function changeAmount(n,wait=0){
  $('amount').value=n;$('stretch').checked=n>0;
  if(n>0)previousAmount=n;
  schedule(wait);
}
$('amount').oninput=()=>changeAmount(num('amount'),180);
$('stretch').onchange=()=>changeAmount(checked('stretch')?previousAmount:0);
document.querySelectorAll('[data-amount]').forEach(b=>b.onclick=()=>changeAmount(Number(b.dataset.amount)));
$('reference').onchange=()=>{$('palette').value=$('reference').value==='cgi'?'0':'8';schedule();};
$('post').onchange=()=>{postMode();schedule();};
document.querySelectorAll('[data-level]').forEach(b=>b.onclick=()=>{
  $('shoulder').value=b.dataset.level;schedule();
});
$('reset').onclick=()=>{
  $('target').value=126;$('balance').checked=true;
  $('relief').value=100;$('guard').checked=true;
  $('amount').value=previousAmount=100;$('shoulder').value=0;$('defringe').checked=true;$('invert').value=0;
  $('reference').value='wac';$('encoding').value=0;postMode();schedule();
};
$('format').onchange=()=>{
  const fmt=$('format').value;
  if(fmt==='jpg')$('bits').value=8;
  $('bits').disabled=fmt==='jpg'||fmt==='report';
};
$('export').onclick=async()=>{
  const id=revision,format=$('format').value,stem=file?file.name.replace(/\.[^.]+$/,''):'demo';
  $('export').disabled=true;$('status').textContent='正在导出…';
  try{
    const {blob}=await request({...settings(),format,bits:num('bits')});
    const a=document.createElement('a');a.href=URL.createObjectURL(blob);
    const ext={'image/jpeg':'jpg','image/tiff':'tif','image/png':'png','application/json':'json'}[blob.type];
    a.download=stem+'_MoonPalette_'+format+'.'+ext;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }catch(e){$('errors').textContent=labels[e.message]||e.message;}
  finally{if(id===revision){$('status').textContent='';$('export').disabled=false;}}
};
schedule();
