// All period switches use the in-memory history. Only an explicit save calls report.
let reportKind='日报', anchor='', customFrom='', focusKind='本人阅读', treeAxis='发表年'
let groupsForView=[]
const modes=['日报','周报','月报','年报','自定义']
const two=n=>String(n).padStart(2,'0')
function reportWindow(){
  const date=anchor||today(), month=date.slice(0,7)+'-01', year=date.slice(0,4)+'-01-01'
  const monday=day(date,-((new Date(date+'T12:00Z').getUTCDay()+6)%7))
  const start=[date,monday,month,year,customFrom||date][modes.indexOf(reportKind)]
  let end=date
  if(reportKind==='周报')end=day(start,6)
  if(reportKind==='月报')end=day(day(start,32).slice(0,7)+'-01',-1)
  if(reportKind==='年报')end=start.slice(0,4)+'-12-31'
  return {kind:reportKind,start,end:end>today()?today():end}
}
function shiftPeriod(n){
  const {start}=reportWindow()
  const dt=new Date(start+'T12:00Z')
  if(reportKind==='年报')dt.setUTCFullYear(dt.getUTCFullYear()+n)
  else if(reportKind==='月报')dt.setUTCMonth(dt.getUTCMonth()+n)
  else dt.setUTCDate(dt.getUTCDate()+n*(reportKind==='周报'?7:1))
  anchor=dt.toISOString().slice(0,10)
  if(anchor>today())anchor=today()
  render()
}
function reportControls(){
  const {start,end}=reportWindow(), custom=reportKind==='自定义'
  const picker=(name,value,key)=>'<input type="date" aria-label="'+name+'" min="1900-01-01" max="'+today()+'" value="'+value+'" onchange="if(this.value&&this.validity.valid){'+key+'=this.value;render()}">'
  return '<div class="row period-switch">'+modes.map((m,i)=>btn(m,'reportKind=modes['+i+'];render()',reportKind===m?'primary':'')).join('')+
    (custom?picker('报告起日',start,'customFrom')+' 至 ':btn('上一期','shiftPeriod(-1)'))+
    picker('报告日期',anchor||today(),'anchor')+(!custom&&end<today()?btn('下一期','shiftPeriod(1)'):'')+
    btn('今天',"anchor=customFrom='';reportKind=modes[0];render()")+btn('最近阅读日','lastReadDay()')+btn('刷新数据','load()')+'</div>'
}
function lastReadDay(){
  const ids=new Set(scoped().map(r=>r.id)), e=D.events.find(x=>ids.has(x.rid)&&read(x))
  if(!e)return toast('筛选范围内还没有阅读记录')
  anchor=e.at.slice(0,10);reportKind='日报';focusKind='本人阅读';render()
}
const category={
  '本人阅读':e=>read(e),'完成精读':e=>e.kind==='完成精读',
  '分析去重':e=>['全文总结','深度分析'].includes(e.kind),'全文总结':e=>e.kind==='全文总结',
  '深度分析':e=>e.kind==='深度分析','新增':e=>e.kind==='收录','下载':e=>e.kind==='下载',
  '图表整理':e=>e.kind==='图表整理','打开原文':e=>e.kind==='打开原文',
  '证据与思考':e=>['证据','个人思考'].includes(e.kind),'全部活动':()=>true
}
const distinctCount=events=>new Set(events.map(x=>x.rid)).size
const timeSpent=events=>Math.round(events.reduce((s,x)=>s+(x.kind==='阅读'?x.seconds:0),0)/6)/10
function openGroup(i){
  const {title,docs}=groupsForView[i]
  const show=()=>panel('<h2>'+h(title)+' · '+docs.length+' 篇</h2>'+paged('facetDocs',docs,title,part=>lines(part.map(r=>paper(r))),show))
  show()
}
function groupLink(title,docs,label){
  const i=groupsForView.push({title,docs})-1
  return btn(h(label),'openGroup('+i+')','link')
}
function byField(docs,field){
  const groups=new Map()
  for(const r of docs){
    const values=r.facets[field]||[]
    for(const v of values.length?values:['未标注']){
      if(!groups.has(v))groups.set(v,[])
      groups.get(v).push(r)
    }
  }
  return [...groups].sort((a,b)=>b[1].length-a[1].length||a[0].localeCompare(b[0]))
}
function ranked(docs,field){
  const groups=byField(docs,field), max=groups[0]?.[1].length||1
  return groups.slice(0,8).map(([v,list])=>'<div class="facetline">'+groupLink(field+' · '+v,list,v)+'<span><i style="width:'+100*list.length/max+'%"></i></span><b>'+list.length+'</b></div>').join('')||empty('暂无对应文献')
}
function publicationPlot(docs){
  const entries=byField(docs,'发表年').sort(([a],[b])=>a.localeCompare(b))
  const max=Math.max(1,...entries.map(x=>x[1].length))
  return '<div class="yearplot">'+entries.map(([v,list])=>{
    const i=groupsForView.push({title:v+' 年发表',docs:list,filters:[['发表年',v]]})-1
    return '<button onclick="openGroup('+i+')" title="'+h(v)+' · '+list.length+' 篇"><b>'+list.length+'</b><i style="height:'+104*list.length/max+'px"></i>'+h(v)+'</button>'
  }).join('')+'</div><small>横轴为论文发表年份，仅展示有记录的年份。点击柱形查看文献。</small>'
}
let treeChild='期刊', treeOrder='篇数优先'
function expandCollection(node,i){
  if(!node.open||node.lastElementChild.childElementCount)return
  const {title,docs,filters}=groupsForView[i]
  node.lastElementChild.innerHTML=byField(docs,treeChild).map(([w,items])=>{
    const j=groupsForView.push({title:title+' / '+w,docs:items,filters:[...filters,[treeChild,w]]})-1
    return '<div class="twig"><button class="link" onclick="openGroup('+j+')"><span title="'+h(w)+'">'+h(w)+'</span><b>'+items.length+' 篇</b></button></div>'
  }).join('')
}
function collectionExplorer(docs){
  groupsForView=[]
  if(treeChild===treeAxis)treeChild=treeAxis==='期刊'?'发表年':'期刊'
  const groups=byField(docs,treeAxis)
  if(treeOrder==='名称排序')groups.sort(([a],[b])=>a.localeCompare(b,'zh',{numeric:true}))
  const valid=docs.filter(r=>r.facets[treeAxis]?.length).length
  const controls='<div class="row">一级 '+select('树形分组',dimensions,treeAxis,'treeAxis=this.value;render()')+
    ' → 二级 '+select('二级分组',dimensions.filter(x=>x!==treeAxis),treeChild,'treeChild=this.value;render()')+
    select('分组排序',['篇数优先','名称排序'],treeOrder,'treeOrder=this.value;render()')+'</div>'
  const tree=paged('treeGroups',groups,[treeAxis,treeChild,treeOrder,population,begin,end,scope,scopeType,scopeStage].join('|'),part=>part.map(([v,list])=>{
    const i=groupsForView.push({title:v,docs:list,filters:[[treeAxis,v]]})-1
    const pct=100*list.length/docs.length
    return '<details class="branch" ontoggle="expandCollection(this,'+i+')"><summary><span>'+h(v)+'</span><i><em style="width:'+pct+'%"></em></i><b>'+list.length+' 篇</b><small>'+pct.toFixed(1)+'%</small></summary>'+
      '<section>'+btn('查看本组文献','openGroup('+i+')','link')+'<small>按'+treeChild+'细分</small></section><div></div></details>'
  }).join('')||empty())
  return frame('发表年份分布 · '+docs.length+' 篇',publicationPlot(docs))+
    frame('分层浏览',controls+'<p class="sub">'+treeAxis+'有记录 '+valid+' 篇　未标注 '+(docs.length-valid)+' 篇　占比以当前筛选的全部文献为分母，多值分组可重叠。'+(treeAxis==='开放获取类型'||treeChild==='开放获取类型'?'未标注不代表非开放获取。':'')+'</p>'+
      '<div class="treebox collection-tree">'+tree+'</div>')
}
function periodChart(events,start,end){
  const monthly=reportKind==='年报'||Date.parse(end)-Date.parse(start)>92*86400000
  const slots=new Map()
  for(let d=start;d<=end;d=monthly?day(d.slice(0,7)+'-01',32).slice(0,7)+'-01':day(d,1)){
    slots.set(monthly?d.slice(0,7):d,[])
  }
  for(const e of events)slots.get(e.at.slice(0,monthly?7:10))?.push(e)
  const series=[...slots].map(([k,es])=>[k,distinctCount(es.filter(read)),distinctCount(es.filter(category.分析去重)),timeSpent(es)])
  const max=Math.max(1,...series.map(x=>Math.max(x[1],x[2])))
  return frame('阅读与分析 · '+(monthly?'逐月':'逐日')+'篇数','<p class="sub"><strong style="color:#097e70">■ 本人阅读</strong>　<strong style="color:#426ba5">■ 分析去重</strong>　每组独立去重，点击查看当期报告</p><div class="yearplot">'+
    series.map(([k,a,b,m])=>'<button title="'+k+' · 阅读 '+a+' 篇 · 分析 '+b+' 篇 · '+m+' 分钟" onclick="zoomPeriod(this.dataset.date)" data-date="'+k+'"><b>'+a+' / '+b+'</b><span><i style="height:'+100*a/max+'px"></i><i style="height:'+100*b/max+'px"></i></span>'+k.slice(monthly?2:5)+'</button>').join('')+'</div>')
}
function zoomPeriod(d){
  reportKind=d.length===7?'月报':'日报';anchor=d.length===7?d+'-01':d;render()
}
function liveReport(){
  groupsForView=[]
  const {start,end}=reportWindow()
  if(start>end)return empty('起始日不能晚于截止日')
  const all=scoped(), ids=new Set(all.map(r=>r.id))
  const previous=day(start,-1), prior=day(start,-(1+(Date.parse(end)-Date.parse(start))/86400000))
  const interval=(a,b)=>D.events.filter(e=>ids.has(e.rid)&&e.at.slice(0,10)>=a&&e.at.slice(0,10)<=b)
  const events=interval(start,end), before=interval(prior,previous)
  const header='<div class="report-head">'+frame(reportKind+' · '+start+(start===end?'':' 至 '+end),
    '<p class="sub">对照前一等长区间 '+prior+' 至 '+previous+'。切换周期只更新页面，保存后可在底部查看历史版本。</p>',
    '<div class="row">'+btn('验证报告','verifyScreen()')+btn('保存 Markdown 报告','generate(false)','primary')+'</div>')+'</div>'
  const tiles=['本人阅读','完成精读','阅读分钟','分析去重','新增','下载','全文总结','深度分析']
  const metrics='<div class="report-metrics">'+tiles.map(k=>{
    const count=es=>k==='阅读分钟'?timeSpent(es):distinctCount(es.filter(category[k]))
    const n=count(events),delta=+(n-count(before)).toFixed(1)
    const key=k==='阅读分钟'?'本人阅读':k
    return '<button data-group="'+key+'" onclick="focusKind=this.dataset.group;render()">'+k+'<b>'+n+'</b><small>较前期 '+(delta>0?'+':'')+delta+'</small></button>'
  }).join('')+'</div>'
  const grouped=new Map()
  for(const e of events){
    if(!grouped.has(e.rid))grouped.set(e.rid,[])
    grouped.get(e.rid).push(e)
  }
  const docs=[...grouped].filter(([,es])=>es.some(category[focusKind])).map(([id])=>R[id])
  const tabs='<div class="row">'+Object.keys(category).map((key,i)=>btn(key+' '+distinctCount(events.filter(category[key])),'focusKind=Object.keys(category)['+i+'];render()',focusKind===key?'primary':'')).join('')+'</div>'
  const details=paged('reportPapers',docs,[focusKind,start,end,scope,scopeStage,scopeType].join('|'),part=>part.map(r=>{
    const es=grouped.get(r.id)
    const days=new Set(es.filter(read).map(e=>e.at.slice(0,10)))
    return '<section class="report-paper">'+btn(h(r.title||r.doi),'detail('+r.id+')','link name')+
      '<p>'+h([paperID(r.id),r.year||'年份缺失',r.journal||'期刊缺失',r.authors].filter(Boolean).join(' · '))+'</p>'+
      '<p class="sub">'+h(r.keywords||'未标注关键词')+'</p><div class="row">'+chip('阅读 '+days.size+' 天 · '+timeSpent(es)+' 分钟')+
      tally(es,e=>e.kind).map(([k,n])=>chip(h(k)+' × '+n)).join('')+'</div>'+
      '<details><summary>活动明细 · '+es.length+' 条</summary>'+es.map(e=>'<p>'+h([e.at,e.kind,e.seconds?e.seconds+' 秒':'',e.detail].filter(Boolean).join(' · '))+'</p>').join('')+'</details></section>'
  }).join('')||empty('本期没有此类记录。可切换上方分类或点击“最近阅读日”。'))
  const daily=new Map()
  for(const e of events){
    const date=e.at.slice(0,10)
    if(!daily.has(date))daily.set(date,[])
    daily.get(date).push(e)
  }
  const breakdown=docs.length?pair(frame('发表年份 · '+docs.length+' 篇',publicationPlot(docs)),frame('来源期刊 · 前 8',ranked(docs,'期刊')))+
    pair(frame('作者关键词 · 前 8',ranked(docs,'作者关键词')),frame('机构 · 前 8',ranked(docs,'机构'))):''
  return [header,metrics,reportRibbon(start,end,events),start===end?'':periodChart(events,start,end),
    frame('文献明细 · '+focusKind+' '+docs.length+' 篇',tabs+'<p class="sub">本人阅读按计时、补录和阅读状态去重，打开原文单列。分钟在暂停后计入。分析为全文总结与深度分析的并集。下方分布跟随所选分类。</p>'+details),
    breakdown,frame('活动日汇总 · '+daily.size+' 天','<div class="treebox">'+progressTable([['整期去重',events],...daily])+'</div>'),
    historyList()].filter(Boolean).join('<div class="sep"></div>')
}
