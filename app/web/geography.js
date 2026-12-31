// SVG geometry is bundled, so the map does not depend on online tiles or Plotly.
let geoMode='世界地图',geoZoom=1,geoState,geoShowLabels=true
const regionName=new Intl.DisplayNames(['zh-CN'],{type:'region'})
const geoLabels={XK:'科索沃',CN:'中国',TW:'中国台湾',GB:'英国',US:'美国'}
const smallIslands={FO:[-6.8,62],MT:[14.4,35.9],SG:[103.82,1.35],TO:[-175.2,-21.1]}
const landNames=new Map(worldShapes.filter(x=>x[0]!=='-99').map(x=>[x[2],x[0]]))
const geoCode=name=>Object.hasOwn(tileCodes,name)?tileCodes[name]:landNames.get(name)
const geoTitle=code=>geoLabels[code]||regionName.of(code)
function mapTools(){
  return '<div class="row geo-tools">'+select('地图样式',['世界地图','方格图'],geoMode,'pauseYears();geoMode=this.value;geoZoom=1;paintAtlas()')+
    btn('−','zoomGeo(-1)')+btn('放大 +','zoomGeo(1)')+btn('复位','zoomGeo(0)')+
    (geoMode==='世界地图'?btn(geoShowLabels?'隐藏标注':'显示标注',`geoShowLabels=!geoShowLabels;this.textContent=geoShowLabels?'隐藏标注':'显示标注';paintAtlas()`):'')+btn('地址明细','validateGeography()')+'</div>'
}
function zoomGeo(dir){
  const wrap=$('geoViewport'),old=geoZoom
  geoZoom=dir?Math.max(1,Math.min(4,geoZoom+dir*.5)):1
  const x=(wrap.scrollLeft+wrap.clientWidth/2)/old,y=(wrap.scrollTop+wrap.clientHeight/2)/old
  wrap.firstElementChild.style.width=100*geoZoom+'%'
  wrap.firstElementChild.style.height=100*geoZoom+'%'
  wrap.scrollLeft=x*geoZoom-wrap.clientWidth/2;wrap.scrollTop=y*geoZoom-wrap.clientHeight/2
}
function geoData(docs){
  const groups=new Map(),missing=[],unresolved=[],mixed=[],invalid=[],missingVersion=[],multi=[],duplicates=[]
  for(const r of docs){
    const parts=r.regionEvidence
    const labels=r.facets?.国家与地区
    if(!Array.isArray(labels)||!Array.isArray(parts))missingVersion.push(r)
    const keys=new Set(labels?.length?labels:(parts||[]).map(x=>x[1]).filter(Boolean))
    if(parts?.length&&!keys.size)unresolved.push(r)
    else if(!keys.size)missing.push(r)
    if(keys.size&&parts?.some(x=>!x[1]))mixed.push(r)
    if(keys.size>1)multi.push(r)
    if(keys.size<labels?.length)duplicates.push(r)
    for(const k of keys){
      const code=geoCode(k)
      if(!code){invalid.push(r);continue}
      if(!groups.has(code))groups.set(code,{code,label:geoTitle(code),key:k,rows:new Map()})
      groups.get(code).rows.set(r.id,r)
    }
  }
  const entries=[...groups.values()].map(x=>({...x,docs:[...x.rows.values()]})).sort((a,b)=>b.docs.length-a.docs.length)
  const union=new Set(entries.flatMap(e=>e.docs.map(r=>r.id)))
  return {docs,entries,union,missing,unresolved,mixed,invalid,missingVersion,multi,duplicates}
}
function geoColor(n,max){
  if(!n)return '#d7e2e6'
  const t=mapTone(n,max)
  return 'rgb('+[0,1,2].map(i=>Math.round([155,221,202][i]*(1-t)+[5,61,96][i]*t)).join(',')+')'
}
function geoOpen(i){
  const item=geoState.entries[i]
  if(item)atlasPapers(item.docs,item.label+' · '+item.key)
}
function geoShape(code,shape,group,max){
  const i=group.findIndex(x=>x.code===code),n=group[i]?.docs.length||0
  const attrs=i<0?'':' class="populated" onpointerenter="geoInspect('+i+')" data-region="'+code+'" data-count="'+n+'" onclick="geoOpen('+i+')"'
  return '<g'+attrs+' fill="'+geoColor(n,max)+'"><title>'+h(i<0?(code==='-99'?'未单列':geoTitle(code))+' · 无记录':group[i].label+' · '+n+' 篇')+'</title>'+shape+'</g>'
}
const geoPins={
  CN:[779,157,790,178],US:[216,144,207,146],CA:[211,93,204,83],GB:[488,99,420,78],
  DE:[523,108,558,78],FR:[502,121,420,117],ES:[484,141,408,156],IT:[530,135,554,158],
  JP:[875,152,929,132],AU:[863,335,870,340],BR:[351,295,345,306],IN:[710,194,700,213],
  RU:[754,79,724,69],NO:[522,58,507,34],ZA:[561,349,563,376],KR:[846,151,915,180],
  CH:[516,120,557,121],NL:[509,104,392,42],TR:[589,143,635,132],SA:[618,190,609,209]
}
function geoBadges(group){
  const used=[]
  return group.map((item,i)=>{
    const pin=geoPins[item.code]
    if(!pin||used.length>=8)return ''
    const [x,y,a,b]=pin
    if(used.some(([cx,cy])=>Math.abs(cx-a)<108&&Math.abs(cy-b)<33))return ''
    used.push([a,b])
    return '<g class="geo-pin" transform="translate('+a+' '+b+')" onclick="geoOpen('+i+')"><path d="M0 0L'+(x-a)+' '+(y-b)+'"/><rect x="-51" y="-14" width="102" height="28" rx="7"/><text text-anchor="middle" y="5">'+h(item.label)+' '+item.docs.length+'</text></g>'
  }).join('')
}
function geoInspect(i){
  const item=geoState.entries[i],box=$('geoInspect')
  if(!box||!item)return
  box.textContent=item.label+' · '+item.docs.length+' 篇 · 占当前样本 '+(100*item.docs.length/geoState.docs.length).toFixed(1)+'%'
}
function drawGeography(docs){
  const state=geoState=geoData(docs),group=state.entries
  const max=geoData(atlasDocs).entries[0]?.docs.length||1
  const wrap=$('geoViewport'),left=wrap?.scrollLeft||0,top=wrap?.scrollTop||0
  let shapes=''
  if(geoMode==='世界地图'){
    shapes=worldShapes.map(([code,,,d])=>geoShape(code,'<path fill-rule="evenodd" d="'+d+'"/>',group,max)).join('')
    for(const [code,[lon,lat]] of Object.entries(smallIslands)){
      shapes+=geoShape(code,'<circle cx="'+(lon+180)*2.75+'" cy="'+(87-lat)*3+'" r="4"/>',group,max)
    }
  }else{
    for(const [k,[x,y]] of Object.entries(chartSpec.tiles)){
      const code=tileCodes[k],n=group.find(e=>e.code===code)?.docs.length||0
      shapes+=geoShape(code,'<rect x="'+(x*47+4)+'" y="'+(y*47+4)+'" width="44" height="44" rx="5"/><text x="'+(x*47+26)+'" y="'+(y*47+31)+'" text-anchor="middle" stroke="none" fill="'+(mapTone(n,max)>.47?'white':'#204857')+'">'+code+'</text>',group,max)
    }
  }
  if(geoMode==="世界地图"&&geoShowLabels)shapes+=geoBadges(group)
  const marks=[...new Set([1,Math.max(1,Math.round(Math.sqrt(max))),max])]
  const legend='<div class="geo-scale">篇数 '+marks.map(n=>'<i style="background:'+geoColor(n,max)+'"></i>'+n).join('')+'<i style="background:#d7e2e6"></i>无记录</div>'
  const summary=(atlasYear?(atlasMode==='累计'?'截至 ':'')+atlasYear+' 年':'全部年份')+' · '+group.length+' 个地区 · 可定位 '+state.union.size+' / '+docs.length+' 篇'
  $('atlasBody').innerHTML='<div class="spread geo-summary"><b>'+summary+'</b>'+legend+'</div>'+
    (state.missingVersion.length?'<p class="geo-alert">当前服务未提供新版地址核验字段，请重启本地文献服务。</p>':'')+
    (!group.length?'<p class="geo-alert">当前样本没有可定位的记录。请检查筛选或地址字段。</p>'+btn('查看全部馆藏','resetAnalysis()')+'<p></p>':'')+
    '<div id="geoInspect" aria-live="polite"></div><div class="atlas-grid"><div id="geoViewport"><svg aria-label="'+geoMode+'" preserveAspectRatio="xMidYMid meet" viewBox="-12 -12 1014 555" style="width:'+geoZoom*100+'%">'+shapes+'</svg></div>'+
    '<div class="atlas-key geo-key">'+group.map((x,i)=>'<button onpointerenter="geoInspect('+i+')" onfocus="geoInspect('+i+')" onclick="geoOpen('+i+')"><small>'+x.code+'</small><span>'+h(x.label)+'</span><b>'+x.docs.length+'</b></button>').join('')+'</div></div>'
  const svg=$('geoViewport').firstElementChild
  const bounds=svg.getBBox()
  svg.setAttribute('viewBox',[bounds.x-12,bounds.y-12,bounds.width+24,bounds.height+24].join(' '))
  svg.style.height=geoZoom*100+'%'
  geoInspect(0)
  $('geoViewport').scrollLeft=left;$('geoViewport').scrollTop=top
  $('atlasFoot').textContent='WoS C1 或 Addresses 作者机构所在地，每篇在每地计一次。跨地区论文可重复出现。固定对数色阶。'+(geoMode==='世界地图'?'Natural Earth 1:110m 简化边界，小型岛屿用点标示。仅供文献分布示意。':'方格仅示意相对位置，未设方格的地区可从列表打开。')
}
function geoChecks(s){
  const mismatched=[],badCounts=[],offPeriod=[],seen=new Set()
  for(const r of s.docs){
    const raw=new Set((r.regionEvidence||[]).map(p=>p[1]).filter(Boolean))
    const saved=new Set(r.facets.国家与地区||[])
    if(raw.size!==saved.size||[...raw].some(k=>!saved.has(k))||seen.has(r.id))mismatched.push(r)
    seen.add(r.id)
    if(atlasYear&&(!r.year||(atlasMode==='累计'?Number(r.year)>atlasYear:Number(r.year)!==atlasYear)))offPeriod.push(r)
  }
  for(const item of s.entries){
    const node=$('geoViewport').querySelector('[data-region="'+item.code+'"]')
    const expected=s.docs.filter(r=>r.regionEvidence?.some(p=>geoCode(p[1])===item.code))
    if(!node||!node.getClientRects().length||Number(node.dataset.count)!==item.docs.length||expected.length!==item.docs.length||expected.some(r=>!item.rows.has(r.id)))badCounts.push(...item.docs)
  }
  return {'缺少地址':s.missing,'地址全部未识别':s.unresolved,'部分地址未识别':s.mixed,'缺少新版字段':s.missingVersion,
    '地区没有编码':s.invalid,'同篇重复地区':s.duplicates,'地址与题录不一致':mismatched,'图形与论文数不符':badCounts,'超出年份范围':offPeriod}
}
function validateGeography(){
  pauseYears()
  const s=geoState,checks=geoChecks(s)
  const issues=new Set(Object.values(checks).flat())
  const groups=[['需关注', [...issues]],...Object.entries(checks),['多地区合作',s.multi],['全部样本',s.docs]]
  const show=(i=0)=>{
    const rows=[...new Set(groups[i][1])]
    panel('<h2>地图数据验证 · '+s.docs.length+' 篇</h2><p>可定位 '+s.union.size+' 篇，需关注 '+issues.size+' 篇。逐篇比对地址末段解析结果、地区编码、图上计数和年份。未独立核实机构真实所在地。</p>'+
      '<div class="row">'+groups.map(([k,list],j)=>btn(k+' '+new Set(list).size,'geoReview('+j+')',i===j?'primary':'')).join('')+'</div>'+
      paged('mapAudit',rows,groups[i][0]+atlasYear+atlasMode,part=>lines(part.map(r=>'<div class="item">'+btn(h(paperID(r.id)+' · '+r.title),'detail('+r.id+')','link name')+'<p>'+h((r.regionEvidence||[]).map(([suffix,name])=>suffix+' → '+(name||'未识别')).join(' ｜ ')||'无地址末段')+'</p></div>')),()=>show(i)))
  }
  window.geoReview=show;show()
}
