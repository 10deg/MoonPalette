'use strict';
const $ = id => document.getElementById(id);
function fieldLabel(r) {
  if (!r.field.length) return r.settings.spatial ? '未通过筛选或无须应用' : '已关闭';
  const name = {5:'二次曲面',9:'三次曲面',10:'三次曲面与局部亮度',12:'三次曲面与亮度梯度'}[r.field.length];
  return name + ' · ' + Math.round(100 * (r.field_weight ?? 1)) + '%';
}
const icons = {
  folder:'M3 18V5q0-1 1-1h5l2 3h8q2 0 2 2v1M3 19l3-8h16l-3 9H4q-1 0-1-1Z',

  info:'M22 12a10 10 0 1 0-20 0 10 10 0 0 0 20 0M12 11v6M12 7h.01',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  down:'M6 9l6 6 6-6', file:'M4 3h16q1 0 1 1v16H3V4q0-1 1-1ZM3 17l6-6 4 4 3-3 5 5M17 8a1.5 1.5 0 1 0-3 0 1.5 1.5 0 0 0 3 0',
  split:'M3 5h18v14H3ZM12 2v20M8 9v6M16 9v6',
  arrows:'M9 8l-4 4 4 4m6-8 4 4-4 4', focus:'M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5M17 12a5 5 0 1 0-10 0 5 5 0 0 0 10 0',
  minus:'M5 12h14', plus:'M5 12h14M12 5v14', fit:'M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5',
  sliders:'M3 6h4m4 0h10M3 12h10m4 0h4M3 18h5m4 0h9M11 6a2 2 0 1 0-4 0 2 2 0 0 0 4 0M17 12a2 2 0 1 0-4 0 2 2 0 0 0 4 0M12 18a2 2 0 1 0-4 0 2 2 0 0 0 4 0',
  reset:'M3 5v6h6M3 11a9 9 0 1 1 2 7',
  layers:'M2 8l10-5 10 5-10 5ZM2 12l10 5 10-5M2 16l10 5 10-5',
  moon:'M20.8 14A9.5 9.5 0 0 1 10 3.2 9.3 9.3 0 1 0 20.8 14Z',
  close:'M6 6l12 12M18 6 6 18'
};
document.querySelectorAll('[data-icon]').forEach(el=>{
  el.innerHTML='<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+icons[el.dataset.icon]+'"/></svg>';
  if(el.parentNode.title)el.parentNode.setAttribute('aria-label',el.parentNode.title);
});
const sliders=['strength','sigma','saturation'], settings=['moon_only','auto_sigma','defringe','limb_mode','order','invert','palette','stretch','encoding','ref_encoding','auto_align','remove_sky','use_anchor','ref_crop','protect','spatial','gradient',...sliders];
const emptyPosition={when:'',ref_when:'',lat:31.23,lon:121.47,ref_lat:31.23,ref_lon:121.47};
let position={...emptyPosition};
let reportControls={}, pausedGrades={};
const cfg=()=>({...reportControls,...position,...Object.fromEntries(settings.map(k=>[k,$(k).type==='checkbox'?$(k).checked:sliders.includes(k)?+$(k).value:$(k).value]))});
const methods={post:'仅后期',lroc:'LROC 共同地貌',standard:'亮区统计标准化',landmarks:'共同地貌匹配',distribution:'整体分布匹配'};
let token='',report=null,source='2026-11-24 · 实拍示例.png',reference='',demo=true;
let view='split',split=.5,zoom=1,dx=0,dy=0,showMask=false,before,after,mask;
const stage=$('stage'),photo=$('photo'),divider=$('divider');
let discMap, discEdits = {};
const picker=new DiscPicker(stage,n=>{
  if(!pending&&report&&n!==report.settings.moon_index)refresh('preview',null,n);
},draw);
function draw(){
  if(!before)return;
  const w=stage.clientWidth,h=stage.clientHeight,dpr=window.devicePixelRatio||1;
  photo.width=w*dpr;photo.height=h*dpr;
  const ctx=photo.getContext('2d');
  ctx.scale(dpr,dpr);
  const scale=zoom*.94*Math.min(w/before.width,h/before.height);
  const iw=before.width*scale,ih=before.height*scale;
  dx=Math.max(-iw/2,Math.min(iw/2,dx));dy=Math.max(-ih/2,Math.min(ih/2,dy));
  const bounds=[(w-iw)/2+dx,(h-ih)/2+dy,iw,ih];
  if(view!=='after')ctx.drawImage(before,...bounds);
  if(view!=='before'){
    ctx.save();
    if(view==='split'){ctx.beginPath();ctx.rect(w*split,0,w,h);ctx.clip()}
    ctx.drawImage(after,...bounds);ctx.restore();
  }
  if(showMask)ctx.drawImage(mask,...bounds);
  picker.panels=[];
  picker.draw(ctx,bounds,0,0,w,h);
  $('ratio').textContent=Math.round(100*scale)+'%';
  divider.style.left=(100*split)+'%';
  divider.setAttribute('aria-valuenow',Math.round(100*split));
  $('comparison').hidden=view!=='split';
  for(const el of $('views').children)el.classList.toggle('active',view===el.dataset.view);
}
function fit(){zoom=1;dx=dy=0;draw()}
function scaleBy(factor,x=0,y=0){
  const z=Math.min(16,Math.max(.35,zoom*factor));
  dx=x+(dx-x)*z/zoom;dy=y+(dy-y)*z/zoom;zoom=z;draw();
}
$('fit').onclick=fit;$('minus').onclick=()=>scaleBy(.8);$('plus').onclick=()=>scaleBy(1.25);
$('ratio').onclick=()=>{if(before){dx=dy=0;scaleBy(1/(zoom*.94*Math.min(stage.clientWidth/before.width,stage.clientHeight/before.height)))}};
$('views').onclick=e=>{const b=e.target.closest('button');if(b){view=b.dataset.view;draw()}};
$('mask').onclick=()=>{showMask=!showMask;$('mask').setAttribute('aria-pressed',showMask);draw()};
stage.onwheel=e=>{
  e.preventDefault();
  const r=stage.getBoundingClientRect();
  scaleBy(Math.exp(-e.deltaY*.002),e.clientX-r.left-r.width/2,e.clientY-r.top-r.height/2);
};
divider.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){
  split=Math.max(.01,Math.min(.99,split+(e.key==='ArrowLeft'?-.02:.02)));draw()
}};
stage.onpointerdown=e=>{
  const compare=divider.contains(e.target);
  const r=stage.getBoundingClientRect(),x=e.clientX-dx,y=e.clientY-dy;
  stage.setPointerCapture(e.pointerId);
  stage.onpointermove=p=>{
    if(compare)split=Math.max(.01,Math.min(.99,(p.clientX-r.left)/r.width));
    else{dx=p.clientX-x;dy=p.clientY-y}
    draw();
  };
};
stage.onlostpointercapture=()=>stage.onpointermove=null;
new ResizeObserver(draw).observe(stage);
function histogram(channels){
  const graph=$('hist'),w=graph.width=graph.clientWidth*2,h=graph.height=graph.clientHeight*2;
  const c=graph.getContext('2d');
  c.strokeStyle='#292a34';
  for(let i=1;i<4;i++){
    c.beginPath();c.moveTo(i*w/4,0);c.lineTo(i*w/4,h);c.moveTo(0,i*h/4);c.lineTo(w,i*h/4);c.stroke();
  }
  c.globalCompositeOperation='lighter';
  const max=Math.max(...channels.flat());
  channels.forEach((bins,i)=>{
    const color=['#ee535b','#4dd087','#548afa'][i];
    c.beginPath();c.moveTo(0,h);
    bins.forEach((n,j)=>c.lineTo(w*j/127,h*(1-.93*n/max)));
    c.lineTo(w,h);c.strokeStyle=color+'bf';c.lineWidth=2;c.stroke();c.fillStyle=color+'52';c.fill();
  });
}
function updateValues(){
  $('limbHelp').hidden=$('limb_mode').closest('label').hidden=!$('defringe').checked;
  $('limbHelp').textContent=$('limb_mode').selectedOptions[0].dataset.help;
  for(const k of sliders)$(k).style.setProperty('--fill',100*$(k).value/$(k).max+'%');
  const factor=$('auto_sigma').checked ? report?.smoothing?.scale ?? 1 : 1;
  $('sigmaOut').value=Math.min(12,+$('sigma').value*factor).toFixed(1)+' px';
  $('strengthOut').value=Math.round(100*$('strength').value)+'%';
  $('saturationOut').value=(+$('saturation').value).toFixed(1)+' ×';
}
function restore(values){
  for(const [k,v] of Object.entries(values))if(!(k in position)&&!settings.includes(k))continue;else if(k in position)position[k]=v;else if(typeof v==='boolean')$(k).checked=v;else $(k).value=v;
  updateValues();
}
const defaults=cfg();
let noticeTimer;
function notify(text,timeout=5500){
  clearTimeout(noticeTimer);$('notice').textContent=text;$('notice').hidden=!text;
  if(timeout)noticeTimer=setTimeout(()=>$('notice').hidden=true,timeout);
}
async function image(src){const img=new Image();img.src=src;await img.decode();return img}
async function maskLayer(src){
  const img=await image(src);
  const m=document.createElement('canvas');m.width=img.width;m.height=img.height;
  const c=m.getContext('2d');c.drawImage(img,0,0);
  const pix=c.getImageData(0,0,m.width,m.height),p=pix.data;
  for(let i=0;i<p.length;i+=4){p[i+3]=p[i]?120:0;p[i]=23;p[i+1]=246;p[i+2]=143}
  c.putImageData(pix,0,0);return m;
}
async function request(path,values,file){
  const res=await fetch('/'+path,{method:'POST',headers:{'X-Token':token,'X-Settings':JSON.stringify(values)},body:file||null});
  if(!res.ok)throw Error((await res.json()).error||'处理失败');
  return res;
}
let pending=false,dirty=false,timer,locked=false;
function lock(state){
  locked=state;
  for(const el of document.querySelectorAll('aside button,aside input,aside select,#open,#loadReport,#demoBadge'))el.disabled=state;
  const post=report?.settings.mode==='post';
  const multiple=!!report?.detected_moons;
  $('moon_only').disabled=state||multiple;
  if(multiple)$('moon_only').checked=true;
  $('sigma').disabled=state||$('auto_sigma').checked;
  if(post)for(const key of ['strength','sigma','auto_sigma','stretch','quick','spatial','gradient','protect',
      'reference','refopen','auto_align','remove_sky','use_anchor','defringe','limb_mode','geo'])$(key).disabled=true;
  $('sourceStatus').hidden=!report?.monochrome;
  $('sourceStatus').textContent=post?'黑白素材 · 仅后期':'黑白素材 · 无法恢复原始颜色';
  picker.sync(report,discMap,state);
}
async function refresh(path='preview',file=null,target=null){
  if(locked)return;
  if(pending){
    if(path==='preview'){dirty=true;return}
    notify('正在更新预览，请稍后再试');return;
  }
  clearTimeout(timer);pending=true;dirty=false;
  const change=path!=='preview',opening=['open','demo'].includes(path);
  if(change)lock(true);
  $('export').disabled=true;
  const indicator=setTimeout(()=>{$('busy').textContent='正在校色…';$('busy').hidden=false},240);
  const values=opening?{...defaults}:cfg();
  if(!opening&&report){
    values.moon_index=target??report.settings.moon_index;
    values.mode=report.settings.mode;
    if(target!==null){
      discEdits[report.settings.moon_index]={look:discLook(values)};
      Object.assign(values,discEdits[target]?.look??discEdits.initial.look);
    }
    values.moon_edits=inactiveDiscs(discEdits,values.moon_index);
  }
  if(opening||path==='reference'){
    if(opening)Object.assign(values,defaults,{palette:$('palette').value,saturation:path==='demo'?6:1});
    else Object.assign(values,{ref_encoding:'auto',ref_when:'',ref_crop:'full',palette:'neutral',stretch:false,saturation:1});
  }
  if(path==='demo')Object.assign(values,{
    when:demoCapture.time+demoCapture.tz,lat:demoCapture.lat,lon:demoCapture.lon
  });
  if(path==='standard')Object.assign(values,{saturation:demo?6:1,ref_when:'',ref_crop:'full'});
  try{
    if(file&&(path==='open'||path==='reference')){
      const info=await inspectFile(file), key=path==='open'?'':'ref_';
      if(path==='open'){
        const choice=await processingChoice(file,info,false);
        if(!choice)throw Error('已取消导入');
        values.moon_index=choice.moon_index;
        if(choice.post)Object.assign(values,{mode:'post',saturation:1,stretch:false,defringe:false,palette:'neutral'});
      }
      const found=info.capture||captureTime(file.name);
      values[key+'when']=found?found.time+found.tz:'';
      for(const axis of ['lat','lon'])values[key+axis]=found?.[axis]??emptyPosition[key+axis];
    }
    const data=await (await request(path,path==='restore'?{}:values,file)).json();
    const images=await Promise.all([image(data.after),data.before?image(data.before):before,data.mask?maskLayer(data.mask):mask]);
    discMap=data.disc_map?await image(data.disc_map):null;
    [after,before,mask]=images;token=data.token;report=data.report;
    if(opening){reportControls={};pausedGrades={}}
    if(path==='restore'){
      const c=report.settings;
      const {grade,orientation,rotation,flip_x,flip_y,elevation}=c;
      reportControls={grade,orientation,rotation,flip_x,flip_y,elevation};
      Object.assign(values,c);
      const states=data.restored.editors[0];
      pausedGrades={};
      discEdits={initial:states[0]??{look:discLook({...defaults,grade:{}})}};
      for(const [id,state] of Object.entries(states)){
        if(!state.enabled){pausedGrades[id]=state.look.grade;state.look.grade={}}
        discEdits[id]=state;
      }
      if(!report.reference_profile)reference='';
    }else if(target!==null)reportControls.grade=report.settings.grade;
    picker.sync(report,discMap,true);
    if(change||target!==null)restore(values);
    updateValues();
    if(opening){
      discEdits={initial:{look:discLook(values)}};
      demo=path==='demo';source=demo?'2026-11-24 · 实拍示例.png':file.name;split=.5;view='split';
      $('name').textContent=source;$('name').title=source;$('demoBadge').hidden=!demo;
      $('meta').textContent=report.size.join(' × ')+'  ·  '+({uint16:'16 bit',uint8:'8 bit',float32:'32 bit'}[report.dtype]);
      if(showMask)$('mask').click();fit();
    }
    if(opening||path==='standard')reference='';
    if(path==='reference')reference=file.name;
    $('refname').textContent=reference;
    const showProfile=(id,info)=>{
      if(!info)return;
      $(id).options[0].textContent='自动 · '+({srgb:'sRGB',linear:'线性',icc:'ICC'}[info.detected]);
      $(id).title=info.icc;
    };
    showProfile('encoding',report.input_profile);showProfile('ref_encoding',report.reference_profile);
    $('geoText').textContent='观测信息设置';
    $('geo').title=report.geodetic?(report.pose.origin==='estimated'?'地貌估计视角':'星历配准')+' · '+report.pairs+' 点':'可选，提供拍摄信息可约束月面定位';
    $('spatial').parentNode.title=fieldLabel(report);

    $('refarea').hidden=!reference;
    $('anchorRow').hidden=!!reference;
    $('gradientRow').hidden=!!reference || !report.settings.use_anchor || !report.settings.spatial;
    $('reference').classList.toggle('active',!!reference);
    $('standard').classList.toggle('active',!reference);
    $('method').textContent=methods[report.method]+(report.pairs?' · '+report.pairs+(report.geodetic?' 个地理样本':' 对地貌点'):'');
    histogram(data.hist);draw();
    if(path==='restore')notify(data.restored.message,8000);
    else if(change||!dirty)notify(report.warnings.join(' · '),report.warnings.length?8000:0);
  }catch(err){
    if(report&&!dirty)restore(report.settings);
    notify(err.message,9000);
  }finally{
    clearTimeout(indicator);$('busy').hidden=true;pending=false;lock(false);
    draw();
    $('export').disabled=!report;
    if(dirty)refresh();
  }
}
for(const k of settings)$(k).oninput=()=>{
  updateValues();clearTimeout(timer);$('export').disabled=true;
  timer=setTimeout(()=>refresh(),140);
};
$('quick').onclick=()=>{
  const values=cfg();
  restore({...values,auto_align:true,remove_sky:true,use_anchor:true,protect:true,spatial:true,
    gradient:'auto',sigma:2.5,strength:1,stretch:true,saturation:6});
  if(showMask)$('mask').click();
  view='after';refresh();
};
$('reset').onclick=()=>{
  restore({...defaults,...position,ref_crop:$('ref_crop').value,encoding:$('encoding').value,ref_encoding:$('ref_encoding').value,saturation:demo&&!reference?6:1});
  refresh();
};
function choose(path){
  $('file').value='';
  $('file').onchange=()=>{if($('file').files[0])refresh(path,$('file').files[0])};
  $('file').click();
}
$('open').onclick=()=>choose('open');
$('loadReport').onclick=()=>{if(!report)return notify('请先导入原片');$('reportFile').value='';$('reportFile').click()};
$('reportFile').onchange=e=>{if(e.target.files[0])refresh('restore',e.target.files[0])};
$('standard').onclick=()=>{if(reference)refresh('standard')};
$('reference').onclick=$('refopen').onclick=()=>choose('reference');
$('demoBadge').onclick=()=>refresh('demo');
window.ondragover=e=>{e.preventDefault();$('drop').hidden=false};
window.ondragleave=e=>{if(!e.relatedTarget)$('drop').hidden=true};
window.ondrop=e=>{e.preventDefault();$('drop').hidden=true;const f=e.dataTransfer.files[0];if(f)refresh(/\.json$/i.test(f.name)?'restore':'open',f)};
$('discExport').onchange=()=>{
  $('menu').querySelector('[data-fmt=jpg]').disabled=$('discExport').value==='separate';
};
$('export').onclick=()=>{
  $('discExport').hidden=!(report?.settings.moon_index>0);
  $('discExport').value='merged';
  $('discExport').onchange();
  $('menu').hidden=!$('menu').hidden;
};
async function reportBlob(){
  const doc=await (await request('report',report.settings)).json();
  const active=Math.max(0,doc.settings.moon_index);
  const bank={0:discEdits.initial,...discEdits,[active]:{look:discLook(doc.settings)}};
  const editor={};
  for(const [key,state] of Object.entries(bank)){
    if(key==='initial'||!state)continue;
    if(!pausedGrades[key]&&(+key>0)===(active>0))continue;
    const look={...state.look};
    if(pausedGrades[key])look.grade=pausedGrades[key];
    editor[key]={look,enabled:!pausedGrades[key]};
  }
  return new Blob([JSON.stringify({...doc,source,reference,editor},null,2)],{type:'application/json'});
}
document.addEventListener('click',e=>{if(!$('export').contains(e.target)&&(!$('menu').contains(e.target)||e.target.closest('button[data-fmt]')))$('menu').hidden=true});
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('menu').hidden=true});
$('menu').onclick=async e=>{
  const b=e.target.closest('button');
  if(!b||!report||pending||$('export').disabled)return;
  const fmt=b.dataset.fmt;
  const depth=fmt==='original'?'':'&bits='+(fmt==='jpg'?'8':$('exportBits').value);
  const scope=fmt==='json'?'merged':$('discExport').value;
  lock(true);$('export').disabled=true;$('busy').hidden=false;$('busy').textContent='准备导出…';
  try{
    const blob=fmt==='json'?await reportBlob():
      await (await request('export?fmt='+fmt+'&scope='+scope+depth,report.settings)).blob();
    const link=document.createElement('a');
    const type=['original','cutout'].includes(fmt)?report.cutout_format:fmt;
    const ext=scope==='separate'?'zip':['json','jpg'].includes(type)?type:['png','mask'].includes(type)?'png':'tif';
    const suffix=scope==='current'?'_moon'+report.settings.moon_index:scope==='separate'?'_separate':'';
    link.href=URL.createObjectURL(blob);link.download=source.replace(/\.[^.]+$/,'')+'_palette'+suffix+(['json','png','tiff','jpg'].includes(fmt)?'':'_'+fmt)+'.'+ext;
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),60000);
  }catch(err){notify(err.message)}finally{lock(false);$('export').disabled=false;$('busy').hidden=true}
};
$('close').onclick=()=>$('modal').close();
$('report').onclick=()=>{
  if(!report)return;
  const r=report,box=$('diagnostics');box.replaceChildren();
  const vec=a=>a.map(v=>v.toFixed(3)).join(' , ');
  const row=(name,value)=>{
    const p=document.createElement('p'),b=document.createElement('strong');p.textContent=name;b.textContent=value;p.append(b);box.append(p);
  };
  row('校色方法',methods[r.method]);
  row('配色方案',$('palette').querySelector('option[value="'+r.settings.palette+'"]').textContent);
  row('月缘色边修复',r.settings.defringe?!r.limb_arc?'未确认受光外月缘，已跳过':r.settings.limb_mode==='optical'&&!r.optics?.active?'光学证据不足，已跳过':$('limb_mode').querySelector('[value="'+r.settings.limb_mode+'"]').textContent:'关闭');
  row('明度拉伸',r.settings.stretch?'曲线系数 '+r.tone_gain.toFixed(3):'关闭');
  const profileName=p=>p.icc+' · '+p.applied;
  row('输入配置',profileName(r.input_profile));
  if(r.reference_profile)row('参考配置',profileName(r.reference_profile));
  if(r.pose){
    row('源图视角',r.pose.origin==='ephemeris'?'离线星历':'地貌估计');
    if(r.reference_pose)row('参考视角',r.reference_pose.origin==='ephemeris'?'离线星历':'地貌估计');
    row('月面直下点经纬度',vec(r.pose.geometry.slice(0,2))+'°');
    row('定位内点 / 残差中位数',r.pose.inliers+' / '+r.pose.median_px.toFixed(2)+' px');
  }
  if(r.reference_pose)row('参考定位残差中位数',r.reference_pose.median_px.toFixed(2)+' px');
  if(reference||r.settings.use_anchor)row(r.geodetic?'共同月面坐标':'共同地貌点',r.pairs);
  row('空间色偏校正',fieldLabel(r));
  if(r.gradient_trial){
    const t=r.gradient_trial;
    row('暗部色度离散度 · 原模型 / 候选',t.dark_spread_before.toFixed(4)+' / '+t.dark_spread_after.toFixed(4));
    row('亮度梯度验证',r.field.length===12?'混合 '+Math.round(t.fraction*100)+'% · 候选保护 ×'+t.contrast_gain.toFixed(3):'保留原模型');
  }
  if(['lroc','landmarks'].includes(r.method))row('色度误差 · 校正前 / 交叉验证',r.uncorrected_error.toFixed(4)+' / '+r.candidate_cv_error.toFixed(4));
  row('采样占全图' ,(100*r.valid_fraction).toFixed(1)+'%');
  row('红通道位移 (x, y)',vec(r.shifts_px[0])+' px');
  row('蓝通道位移 (x, y)',vec(r.shifts_px[1])+' px');
  row('中心天光 RGB',vec(r.sky_plane[0]));
  row('额外饱和度增益',r.settings.saturation.toFixed(1)+' ×');
  row('预览尺寸',before.width+' × '+before.height);
  for(const note of r.warnings)row('提示',note);
  $('modal').showModal();
};
for(const key of ['','ref_']){
  const group=document.createElement('fieldset');group.id=key+'site';
  group.innerHTML='<legend>'+(key?'参考图':'源图')+'</legend>'+
  '<label>当地时间<input type="datetime-local" step="1" id="'+key+'when" min="2000-01-01T00:00" max="2050-12-31T23:59"></label>'+
  '<label>UTC 偏移<input id="'+key+'offset" pattern="(?:[+]|-)(?:[01][0-9]|2[0-3]):[0-5][0-9]" value="+08:00" required></label>'+
  '<label>纬度 ° N<input type="number" id="'+key+'lat" min="-90" max="90" step="any" required></label>'+
  '<label>经度 ° E<input type="number" id="'+key+'lon" min="-180" max="180" step="any" required></label>';
  $('geoFields').append(group);
}
$('geo').onclick=()=>{
  for(const key of ['','ref_']){
    const time=position[key+'when'];
    $(key+'when').value=time.slice(0,-6);
    $(key+'offset').value=time.slice(-6)||'+08:00';
    for(const axis of ['lat','lon'])$(key+axis).value=position[key+axis];
  }
  $('ref_site').hidden=$('ref_site').disabled=!reference;
  $('observation').showModal();
};
$('clearGeo').onclick=()=>{$('when').value='';$('ref_when').value=''};
$('cancelGeo').onclick=()=>$('observation').close();
$('obsForm').onsubmit=e=>{
  e.preventDefault();
  for(const key of ['','ref_']){
    const time=$(key+'when').value;
    position[key+'when']=time?time+$(key+'offset').value:'';
    for(const axis of ['lat','lon'])position[key+axis]=+$(key+axis).value;
  }
  if(position.when&&!reference)$('use_anchor').checked=true;
  $('observation').close();refresh();
};
updateValues();refresh('demo');
