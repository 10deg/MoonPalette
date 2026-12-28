'use strict';
const $=id=>document.getElementById(id);
let files=[],result=null,version=1,token='',busy=false;
let preferredBits='16';
$('exportBits').onchange=()=>{preferredBits=$('exportBits').value};
$('format').onchange=controls;
function controls(){
  for(const e of document.querySelectorAll('button,input,select'))e.disabled=busy;
  const jpeg=$('format').value==='jpg';
  $('exportBits').disabled=busy||jpeg;
  $('exportBits').value=jpeg?'8':preferredBits;
  $('run').disabled=busy||files.length<2;
}
function message(text){$('status').textContent=text}
function describeAlgorithm(){
  const selected=$('algorithm');
  const descriptions={
    surface:'适合先生成基础图再手动调色。未填写拍摄时间时，使用地貌估计视角。',
    mixture:'适合统一不同日期的颜色。局部相近的颜色可能更难区分。',
    contrast:'适合后续大幅拉伸饱和度。优先保护相近月海和短色差向量。',
    modes:'实验选项。按局部色度分布估计两类响应，证据不足时减弱或停用双峰增量。'
  };
  const timed=parseFloat(selected.selectedOptions[0].textContent.match(/0\.(\d+)/)?.[1]||'0')>=14;
  const incomplete=files.some(({row})=>!row.querySelector('input[type="datetime-local"]').value);
  const time=timed?(incomplete?' 有照片缺少时间，运行时将回退至 0.12 或更早版本。':!files.length?' 需为每张照片填写当地拍摄时间。':''):'';
  $('purpose').textContent=(descriptions[selected.value]||'历史或实验模型，可用于对照测试。')+time;
}
describeAlgorithm();
function invalidate(){
  describeAlgorithm();
  result=null;token='';$('results').hidden=true;$('photos').replaceChildren();
  message(files.length===1?'再添加一张观测图即可开始校准':'');
  controls();
}
$('add').onclick=()=>$('files').click();
$('files').onchange=()=>task('正在读取观测信息',async()=>{
  for(const file of $('files').files){
    const row=$('entry').content.firstElementChild.cloneNode(true);
    row.querySelector('b').textContent=file.name;row.querySelector('b').title=file.name;
    const time=await fileCapture(file);
    if(time){
      const [when,zone,lat,lon]=row.querySelectorAll('input');
      when.value=time.time;zone.value=time.tz;when.title=time.timeSource;
      if(time.lat!=null){lat.value=time.lat;lon.value=time.lon}
    }
    const item={file,row};
    row.querySelector('button').onclick=()=>{files=files.filter(x=>x!==item);row.remove();invalidate()};
    row.oninput=invalidate;
    files.push(item);$('rows').append(row);
  }
  $('files').value='';invalidate();
});
async function request(path,data){
  const headers={'X-Token':token,'X-Settings':JSON.stringify({saturation:+$('gain').value,stretch:$('stretch').checked,palette:$('palette').value})};
  if(data)headers['X-Observations']=JSON.stringify(data);
  const resp=await fetch('/joint/'+path,{method:'POST',headers,body:data?new Blob(files.map(x=>x.file)):null});
  if(!resp.ok)throw Error((await resp.json()).error||'处理失败');
  return resp;
}
async function task(text,fn){
  if(busy)return;
  busy=true;controls();message(text);
  try{await fn()}catch(error){message(error.message)}
  finally{busy=false;controls()}
}
function save(blob,name){
  const a=document.createElement('a');a.download=name;a.href=URL.createObjectURL(blob);a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
function draw(){
  const main=result.report.joint;
  const terrain=main.modes || main.response || main.branches || main.hybrid || main.dualgraph || main.neighbors || main.vector || main.components || main.coverage || main.material || main.regional || main.prior || main.contrast || main.mixture || main.termwise || main.interaction;
  const spatial=main.rangefield || main.surface;
  const chosen=terrain?.accepted ? terrain : spatial?.accepted ? spatial : main.robust?.accepted ? main.robust : main.directional?.accepted ? main.directional : main.balanced?.accepted ? main.balanced : main.local?.accepted ? main.local : main.refinement?.accepted ? main.refinement : null;
  const r=chosen?{...main,...chosen}:main;
  const labels={modes:'0.29 局部双峰色度与跨日期响应',response:'0.28 局部色度分布与跨日期响应',branches:'0.27 地貌与共享材质分项校正',hybrid:'0.26 材质混合与双重约束',dualgraph:'0.25 地理与近色双重约束',neighbors:'0.24 独立空间校正与邻点约束',vector:'0.23 空间与材质向量联合校正',components:'0.22 分向色度可信度',coverage:'0.21 材质覆盖与预测可信度',material:'0.20 材质响应与蓝绿排序',regional:'0.19 分区光谱校正与短向量保护',prior:'0.18 Clementine 光谱先验',contrast:'0.17 空间与近色联合约束',mixture:'0.16 地貌混合与不确定性',termwise:'0.15 逐项自适应',interaction:'0.14 地貌与光照交互',rangefield:'0.13 局部相关长度',surface:'0.12 月面局部色偏',robust:'0.11 稳健代表色',directional:'0.10 色差方向与边缘校正',balanced:'0.9 分亮度近色保护',local:'0.8 暗区近色保护',adaptive:'0.7 两阶段联合',protected:'0.6 区分度保护',legacy:'0.5 旧版联合'};
  $('title').textContent=!main.accepted?'联合验证未通过，保留单图结果':main.algorithm===main.applied?labels[main.applied]+' · 校准结果':'候选未通过，采用 '+labels[main.applied];
  $('metrics').replaceChildren();
  for(const [key,val] of [['共同地理位置',r.common],['单图色差中位数',r.before.median.toFixed(5)],['联合候选中位数',r.after.median.toFixed(5)],['改善图块占比',(100*r.winning_fraction).toFixed(1)+'%']]){
    const panel=document.createElement('div'),small=document.createElement('small'),b=document.createElement('b');
    small.textContent=key;b.textContent=val;panel.append(small,b);$('metrics').append(panel)
  }
  $('separation').textContent=r.dark_pairs
    ? '候选模型在 '+r.dark_pairs+' 对暗区上的颜色距离保留率，按导入顺序列出各晚中位数（括号内为第 5 百分位）　'+r.retention_median.map((v,i)=>(100*v).toFixed(1)+'%（'+(100*r.retention_p05[i]).toFixed(1)+'%）').join(' · ')+(r.algorithm==='legacy'?'。旧版只报告这项指标。':'')
    : '可比较的暗区对不足，本次仅检验整体色度离散度等指标。';
  const near=main.local?.near;
  if(near){
    const percent=v=>v.map(x=>(100*x).toFixed(1)+'%').join(' / ');
    $('separation').textContent+=near.count
      ? '　近色暗区共 '+near.count+' 对。以 0.6 为基准，统一整体色度离散度后，距离保留率第 10 百分位按日期依次为 0.7 候选 '+percent(near.adaptive.normalized_p10)+'，0.8 候选 '+percent(near.local.normalized_p10)+'。'
      : '　近色暗区样本不足，未启用 0.8 保护。';
  }
  if(main.balanced){
    const {bands,dark}=main.balanced;
    const loss=v=>(100*Math.sqrt(v.loss)).toFixed(2)+'%';
    $('separation').textContent+=bands.count&&dark.count
      ? '　统一整体离散度后，近色对间距保留率低于 90% 部分的均方根（0.8 → 0.9 候选）为暗区 '+loss(dark.local)+' → '+loss(dark.balanced)+'，分亮度组 '+bands.count+' 对 '+loss(bands.local)+' → '+loss(bands.balanced)+'。'
      : '　可比较样本不足，未启用分亮度保护。';
  }
  const check=terrain?.accepted ? terrain.direction : spatial?.direction || main.robust?.direction || main.directional?.direction;
  const comparison=terrain?.accepted?(main.modes?'0.29':main.response?'0.28':main.branches?'0.27':main.hybrid?'0.26':main.dualgraph?'0.25':main.neighbors?'0.24':main.vector?'0.23':main.components?'0.22':main.coverage?'0.21':main.material?'0.20':main.regional?'0.19':main.prior?'0.18':main.contrast?'0.17':main.mixture?'0.16':main.termwise?'0.15':'0.14'):main.rangefield?.direction?'0.13':main.surface?.direction?'0.12':main.robust?.direction?'0.11':'0.10';
  if(check?.bands){
    const score=v=>v.before.toFixed(4)+' → '+v.after.toFixed(4);
    $('separation').textContent+='　'+comparison+' 候选在内部留出近色对上的方向误差（单位向量间距均方根，越小越好）为暗区 '+score(check.dark)+'，分亮度组 '+score(check.bands)+'。'+(spatial?.accepted?'已启用月面局部校正。':main.robust?.accepted?'已启用稳健代表色校正。':main.directional.accepted?'已启用边缘校正。':'已保留上一步结果。');
  }
  if(spatial?.accepted){
    const t=spatial;
    if(t.length_deg){
      const [low,mid,high]=t.length_deg.map(v=>v.toFixed(2)+'°');
      $('separation').textContent+='　训练区相关长度中位数 '+mid+'，第 10 至 90 百分位为 '+low+' 至 '+high+'。';
    }
    $('separation').textContent+='　局部色偏校正强度 '+(100*t.gain).toFixed(0)+'%，可靠纹理位置 '+t.reliable+' 个。'+(t.solar_geometry?'已按太阳入射角和观测角差异加权。':'部分观测缺少时间，仅按实拍纹理加权。');
  }
  if(terrain){
    const t=terrain;
    $('separation').textContent+=t.accepted
      ? (main.modes?'　双峰候选窗口 '+t.mode_windows+' 个。暗区 / 亮区偏移系数 '+t.response_gain[0].map(v=>(100*v).toFixed(1)+'%').join(' / ')+'，双峰增量系数 '+t.response_gain[1].map(v=>(100*v).toFixed(1)+'%').join(' / ')+'。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.response?'　暗区响应系数 '+(100*t.response_gain[0]).toFixed(2)+'% · 亮区 '+(100*t.response_gain[1]).toFixed(2)+'%。同权混合平均比例 '+(100*t.mixture_mean).toFixed(2)+'%。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.branches?'　训练区平均校正比例　分地貌 '+(100*t.branch_mean[0]).toFixed(2)+'% · 共享材质 '+(100*t.branch_mean[1]).toFixed(2)+'%。约束 '+t.mixture_geo_pairs+' 对地理邻点和 '+t.mixture_color_pairs+' 对近色点。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.hybrid?'　训练区内 '+t.mixture_active+' 个位置启用材质混合，平均混合比例 '+(100*t.mixture_mean).toFixed(1)+'%。约束 '+t.mixture_geo_pairs+' 对地理邻点和 '+t.mixture_color_pairs+' 对近色点。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.dualgraph?'　约束 '+t.neighbor_pairs+' 对地理邻点和 '+t.chromatic_pairs+' 对近色点。训练点空间校正量保留 '+(100*t.spatial_retention).toFixed(1)+'%。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.neighbors?'　独立空间证据支持 '+t.independent_sites+' 个训练点，平均空间权重 '+(100*t.independent_weight).toFixed(2)+'%。约束 '+t.neighbor_pairs+' 对地理邻点，平均增量保留系数 '+(100*t.neighbor_gain).toFixed(1)+'%。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.vector?'　训练点中有材质增量的位置，空间残差与材质校正同向占比 '+(100*t.agreement_fraction).toFixed(1)+'%，全部训练点平均联合权重 '+(100*t.spatial_gate).toFixed(2)+'%。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.components?'　相对 0.19 的平均增量权重，R/G '+(100*t.rg_weight).toFixed(2)+'%，B/G '+(100*t.bg_weight).toFixed(2)+'%。两方向预测收益异号占比 '+(100*t.opposed_fraction).toFixed(1)+'%。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.coverage?'　材质库有 '+t.training_library+' 个训练点，覆盖权重均值 '+t.coverage_mean.toFixed(3)+'，预测可信度均值 '+t.confidence_mean.toFixed(3)+'。相对 0.19 的增量平均权重 '+(100*t.weight_mean).toFixed(2)+'%。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.material?'　地理邻点中有 '+t.crossings+' 对蓝绿排序反转，其中 '+t.rank_pairs+' 对获得光谱和模板共同支持，排序权重 '+t.rank_weight.toFixed(3)+'。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.regional?'　光谱证据支持 '+t.active_regions+' / '+t.regions+' 个区域中心，重点保护 '+t.short_at_risk+' 对短向量。共同校正量均方根 '+t.shared_rms.toFixed(6)+'，内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.prior?'　独立光谱先验通过 '+t.supported_blocks+' 个空间分组的检验，共同校正'+(t.shared_gain>0?'已启用，增益 '+t.shared_gain.toFixed(3):'未启用')+'。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.contrast?'　联合约束使用 '+t.spatial_pairs+' 对地理邻点和 '+t.near_pairs+' 对近色点。邻点残差相关度 '+t.correlation.toFixed(3)+'，内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':main.mixture?'　地貌混合校正使用 '+t.blocks+' 组空间图块，训练点的校正权重中位数为 '+(100*t.weight_quantiles[1]).toFixed(1)+'%。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。':'　已启用地貌、反照率和光照交互校正。内部留出平均色差 '+t.mean_before.toFixed(6)+' → '+t.mean_after.toFixed(6)+'。')
      : t.solar_geometry?'　交互校正未通过全部检查，保留上一步结果。':'　部分观测缺少时间，跳过地貌与光照交互校正。';
  }
  $('weights').hidden=!main.termwise?.accepted;
  $('terms').replaceChildren();
  if(main.termwise?.accepted){
    const names=['局部灰度差','区域亮部','区域暗部','起伏','高程','反照率 × 起伏','反照率 × 高程','起伏 × 光照','高程 × 光照','反照率 × 光照','反照率 × 起伏 × 光照','反照率 × 高程 × 光照'];
    terrain.term_weights.forEach((w,i)=>{
      const row=document.createElement('div'),bar=document.createElement('progress'),number=document.createElement('span');
      bar.max=1;bar.value=w;bar.setAttribute('aria-label',names[i]);
      number.textContent=(w*100).toFixed(1)+'%';
      row.append(names[i],bar,number);$('terms').append(row);
    });
  }
  [...$('versions').children].forEach((e,i)=>e.classList.toggle('active',i===version));
  $('photos').replaceChildren();
  files.forEach(({file},i)=>{
    const obj=result.report.observations[i],r=obj.output;
    obj.source=file.name;
    const figure=document.createElement('figure'),name=document.createElement('figcaption'),info=document.createElement('small'),image=document.createElement('img'),button=document.createElement('button');
    name.textContent=file.name;name.title=file.name;
    info.textContent=[r.pose.origin==='ephemeris'?'星历配准':'地貌估计',r.size.join(' × '),r.input_profile.applied,...r.warnings].join(' · ');
    image.src=result.previews[i][version];image.alt=file.name;
    button.textContent=(result.report.joint.accepted?'导出联合':'导出单图')+'成片';
    button.onclick=()=>task('正在渲染全尺寸图像…',async()=>{
      const fmt=$('format').value, ext=['png','jpg'].includes(fmt)?fmt:'tif';
      const resp=await request('export?index='+i+'&fmt='+fmt+'&bits='+$('exportBits').value);
      save(await resp.blob(),(i+1)+'_'+file.name.replace(/\.[^.]+$/,'')+'_joint_'+$('palette').value+(fmt==='linear'?'_linear':'')+'.'+ext);message('已导出 '+file.name)
    });
    figure.append(name,info,image,button);$('photos').append(figure)
  });
  $('results').hidden=false;
}
async function refresh(rows){
  result=await (await request(rows?'fit?algorithm='+$('algorithm').value:'preview',rows)).json();token=result.token;
  draw();
  const main=result.report.joint;
  if(main.accepted && main.applied!==main.algorithm){
    message('已回退到通过验证的模型，导出将使用当前生效结果。');
    return;
  }
  message(main.accepted?'已完成，切换单图与联合预览可比较各日期效果':'未通过分区或色度保护检查，导出使用单图模型。')
}
$('run').onclick=()=>{
  if(files.reduce((sum,x)=>sum+x.file.size,0)>640*1024*1024)return message('图像合计超过 640 MiB，请使用 joint 命令行');
  for(const e of $('rows').querySelectorAll('input'))if(!e.reportValidity())return;
  const rows=files.map(({row,file})=>{
    const [when,tz,lat,lon]=[...row.querySelectorAll('input')].map(x=>x.value);
    return {size:file.size,when:when?when+tz:'',lat:+lat,lon:+lon}
  });
  task('正在配准共同月面并作分区验证…',()=>refresh(rows))
};
$('algorithm').onchange=invalidate;
$('palette').onchange=$('stretch').onchange=$('gain').onchange=()=>{
  if(result)task('正在更新预览…',async()=>{
    const old=result.report.observations[0].output.settings;
    try{await refresh()}catch(e){$('gain').value=old.saturation;$('palette').value=old.palette;$('stretch').checked=old.stretch;throw e}
  })
};
[...$('versions').children].forEach((e,i)=>e.onclick=()=>{version=i;draw()});
$('csv').onclick=()=>task('正在导出…',async()=>{save(await (await request('csv')).blob(),'consensus.csv');message('已导出共同色度数据')});
$('json').onclick=()=>save(new Blob([JSON.stringify(result.report,null,2)],{type:'application/json'}),'joint.json');
