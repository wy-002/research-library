const $=x=>document.getElementById(x),h=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const menu=['研究总览','文献与阅读','图表资料库','全文检索','统计分析','科研报告','专题综述','科研灵感','使用与设置','数据校验','我的笔记','科研内容复核']
const icons=['M3 3H10V10H3ZM14 3H21V10H14ZM3 14H10V21H3ZM14 14H21V21H14Z','M4 4H9Q12 4 12 7Q12 4 15 4H20V20H15Q12 20 12 22Q12 20 9 20H4ZM12 7V21','M3 4H21V20H3ZM4 17L10 10L14 14L16 12L21 17M16 8H17','M16 16L22 22M18 10A8 8 0 1 1 2 10A8 8 0 1 1 18 10','M3 3V21H22M7 16V12M12 16V6M17 16V9','M6 3H15L20 8V21H5V3ZM14 3V9H20M9 13H16M9 17H14','M3 4H16V17H3ZM7 8H12M7 12H10M9 21H21V9','M9 18Q9 15 7 13A7 7 0 1 1 17 13Q15 15 15 18ZM10 21H14','M12 3A9 9 0 1 1 12 21A9 9 0 1 1 12 3M12 10V16M12 7V7.3']
icons.push("M12 2L21 6V12Q21 19 12 22Q3 19 3 12V6ZM8 12L11 15L17 9")
icons.push("M5 3H18V21H5ZM2 7H7M2 12H7M2 17H7M10 8H15M10 12H15")
icons.push("M4 3H17V9M4 3V21H11M8 8H13M8 12H10M19 18L22 21M20 15A4 4 0 1 1 12 15A4 4 0 1 1 20 15")
menu.push('导入与任务','知识条目库','证据库')
icons.push(icons[5],icons[7],icons[11])
menu.push('全文获取')
icons.push('M12 3V16M6 10L12 16L18 10M4 16V21H20V16')
menu.push('文献追踪')
icons.push('M12 3A9 9 0 1 1 12 21A9 9 0 1 1 12 3M12 7V12L15 14M4 4L7 7')
menu.push('期刊')
icons.push('M4 3H20V21H4ZM8 7H16M8 11H16M8 15H12M17 3L21 7')
const icon=i=>'<svg width="19" height="19" viewBox="0 0 24 24" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" fill="none" stroke-width="1.65"><path d="'+icons[i]+'"/></svg>'
let D,R,V=0,filter='',search='',active=0,chosen=new Set(),range='全部',begin='',end='',toastId
const stages=['未记录','未读','浏览','粗读','精读中','已精读','暂缓','放弃']
const btn=(t,fn,c='')=>'<button class="'+c+'" onclick="'+fn+'">'+t+'</button>'
const select=(id,opts,v,fn='')=>'<select aria-label="'+id+'" id="'+id+'" onchange="'+fn+'">'+opts.map(x=>'<option '+(x===v?'selected':'')+'>'+h(x)+'</option>').join('')+'</select>'
const empty=(t='暂无匹配记录')=>'<div class="empty">'+t+'</div>'
const block=(title,s)=>'<div class="block"><h3>'+title+'</h3>'+s+'</div>'
const chip=(s,g=false)=>'<span class="chip '+(g?'gray':'')+'">'+h(s)+'</span>'
const frame=(title,s,extra='')=>'<div class="box"><div class="spread"><h2>'+title+'</h2>'+extra+'</div>'+s+'</div>'
const lines=arr=>'<div class="list">'+(arr.join('')||empty())+'</div>'
const pair=(a,b)=>'<div class="grid">'+a+b+'</div>'
const today=()=>D.now.slice(0,10),day=(s,n)=>{let t=new Date(s+'T12:00Z');t.setUTCDate(t.getUTCDate()+n);return t.toISOString().slice(0,10)}
function toast(t){let o=$('panel').open?$('message'):$('toast');if(!o)return;o.hidden=false;o.innerText=t;clearTimeout(toastId);toastId=setTimeout(()=>o.hidden=true,4400)}
async function api(action,a){let r=await fetch('/api/study/'+action,a?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(a)}:{});let d=await r.json();if(!r.ok)throw Error(d.error);return d}
window.onunhandledrejection=e=>{toast(e.reason.message);console.error(e.reason)}
function go(i,f=''){if(i!==V&&i>=13){rkType=rkSearch=''}if(i===9){severity=area=issueQuery='';checkId=0;}if(i!==1){rkBatch=0;rankFilter=''}filter=f;search='';V=i;history.replaceState({},'', '#'+V);render();scrollTo(0,0)}
const windowLayouts=['自动','居中','右侧','全屏']
function savedLayout(){
  const value=localStorage.getItem('readingLayout')
  return windowLayouts.includes(value)?value:'自动'
}
function placePanel(mode){
  if(!windowLayouts.includes(mode))return
  for(const dialog of [$('panel'),$('paperReader')]){
    if(!dialog)continue
    dialog.dataset.layout=mode
    const picker=dialog.querySelector('select[data-placement]')
    if(picker)picker.value=mode
  }
  localStorage.setItem('readingLayout',mode)
}
function panel(html){
  ++readToken
  const dialog=$('panel')
  dialog.classList.remove('wide','reader')
  dialog.dataset.layout=savedLayout()
  dialog.innerHTML='<div class="spread panel-tools"><small>研究工作台</small><div class="row">'+
    select('窗口位置',windowLayouts,dialog.dataset.layout,'placePanel(this.value)').replace('<select ','<select data-placement ')+
    btn('关闭 ×',"$('panel').close()")+'</div></div><div id="message" class="band" hidden></div>'+html
  dialog.classList.toggle('quick',!!dialog.querySelector('#stage'))
  if(!dialog.open)dialog.showModal()
  dialog.scrollTop=0
}
async function load(){D=await api('data');scoreCollection();R=Object.fromEntries(D.records.map(r=>[r.id,r]));if(!begin||!end)setRange('全部',false);render()}
async function act(name,a={},refresh=true){let result=await api(name,{id:active,...a});await load();if(refresh&&$('panel').open){
const tab=$('panel').querySelector('[data-tab][aria-pressed=true]')?.dataset.tab
detail(active)
if(tab)switchDetail(tab)
}toast('已保存');return result}
function openList(q){go(1,q)}
function paper(r,pick=false){
let m=[r.year,r.journal,r.doc_type].filter(Boolean).join(' · ')
return '<div class="item">'+(pick?'<input aria-label="选择文献" type="checkbox" '+(chosen.has(r.id)?'checked':'')+' onchange="choose('+r.id+',this.checked)"> ':'')+btn(h(r.title||r.doi),'detail('+r.id+')','link name')+scoreBadge(r)+'<div class="muted">#'+r.id+'　'+h(m)+'</div><div style="margin-top:6px">'+(r.stars?'★'.repeat(r.stars)+'　':'')+(r.status==='downloaded'?chip('PDF')+' ':'')+chip(r.stage,true)+' '+h(r.topics)+'</div>'+docActions(r)+'</div>'}
function setRange(v,draw=true){
 range=v;end=today()
 const dow=(new Date(end+'T12:00Z').getUTCDay()+6)%7
 begin=({'全部':D.events.at(-1)?.at.slice(0,10),'今天':end,'昨日':day(end,-1),'本周':day(end,-dow),'上周':day(end,-dow-7),'近7天':day(end,-6),'近30天':day(end,-29),'本月':end.slice(0,7)+'-01','上月':day(end.slice(0,7)+'-01',-1).slice(0,7)+'-01','本年':end.slice(0,4)+'-01-01','本季度':end.slice(0,4)+'-'+String(Math.floor((+end.slice(5,7)-1)/3)*3+1).padStart(2,'0')+'-01'})[v]||begin||end
 if(v==='昨日')end=begin;if(v==='上周')end=day(begin,6);if(v==='上月')end=day(today().slice(0,7)+'-01',-1)
 if(draw)render()
}
function dates(){return '<div class="row">'+select('期间',['全部','今天','昨日','近7天','本周','上周','近30天','本月','上月','本季度','本年','自定义'],range,'setRange(this.value)')+'<input aria-label="起始日" type="date" value="'+begin+'" onchange="if(!this.value)return;begin=this.value;range=\'自定义\';render()"> 至 <input aria-label="截止日" type="date" value="'+end+'" onchange="if(!this.value)return;end=this.value;range=\'自定义\';render()"></div>'}
const tally=(a,fn)=>{let o=new Map();for(let x of a){let k=fn(x)||'未标注';o.set(k,(o.get(k)||0)+1)}return [...o].sort((a,b)=>b[1]-a[1])}
function bars(a){return '<div class="list">'+(a.slice(0,8).map(([k,n])=>'<div class="barline"><span title="'+h(k)+'">'+h(k)+'</span><i><em style="width:'+n/Math.max(1,...a.map(x=>x[1]))*100+'%"></em></i><b>'+n+'</b></div>').join('')||empty())+'</div>'}
const read=e=>['开始阅读','完成精读','阅读'].includes(e.kind)||e.kind==='阅读状态'&&['浏览','粗读','精读中'].includes(e.detail)
let periodEvents=[]
function calendar(es){
let counts=new Map()
for(let e of es.filter(read)){let d=e.at.slice(0,10);if(!counts.has(d))counts.set(d,new Set());counts.get(d).add(e.rid)}
let start=begin>day(end,-364)?begin:day(end,-364)
let s='<div class="cal">'
for(let i=0;i<365&&day(start,i)<=end;i++){let dt=day(start,i),n=counts.get(dt)?.size||0;s+='<i title="'+dt+' · '+n+' 篇" style="background:'+(!n?'#e8eff1':n<2?'#98d9c7':n<4?'#3ea28a':'#006655')+'"></i>'}
return frame('本人阅读日历',s+'</div><small>'+start+' 至 '+end+' · 按列自上而下，每列 7 天，绿色越深表示阅读篇数越多。最多展示 365 天。</small>')+'<div class="sep"></div>'
}
function trend(es){
const span=Math.max(1,Math.round((Date.parse(end)-Date.parse(begin))/864e5)+1),step=Math.max(1,Math.ceil(span/12)),n=Math.ceil(span/step)
let series=['收录','下载','阅读'],colors=['#087c6a','#78a4c5','#ea9952'],groups=Array.from({length:n},()=>[0,0,new Set()])
for(let e of es){let g=groups[Math.floor((Date.parse(e.at.slice(0,10))-Date.parse(begin))/864e5/step)];if(!g)continue;if(read(e))g[2].add(e.rid);else if(e.kind==='收录')g[0]++;else if(e.kind==='下载')g[1]++}
let a=groups.map(g=>[g[0],g[1],g[2].size]),max=Math.ceil(Math.max(4,...a.flat())/4)*4
let s='<svg class="chart" viewBox="0 0 570 230" fill="#667f88" font-size="11">'
for(let i=0;i<=4;i++)s+='<path stroke="#e5ecee" d="M32 '+(15+i*45)+'h530"/><text y="'+(19+i*45)+'" x="0">'+(4-i)*max/4+'</text>'
a.forEach((vals,i)=>{let x=32+(i+.5)*530/n,w=Math.min(24,125/n),dt=day(begin,i*step)
s+='<text x="'+x+'" y="216" text-anchor="middle">'+dt.slice(5)+'</text>'
vals.forEach((v,j)=>{let ht=v/max*180;s+='<rect rx="2" fill="'+colors[j]+'" x="'+(x+(j-1.5)*w)+'" y="'+(195-ht)+'" width="'+(w-1)+'" height="'+ht+'"><title>'+dt+' 起 · '+series[j]+' '+v+'</title></rect>'})})
return frame('文献活动',s+'</svg><small>每组 '+step+' 天 · 下载按历史记录，阅读按组内文献去重</small>', '<small>'+series.map((x,i)=>'<i class="legend" style="background:'+colors[i]+'"></i>'+x).join('')+'</small>')}
function stats(a){return '<div class="stats">'+a.map(([label,v,desc,fn,ico])=>btn(icon(ico)+h(label)+'<b>'+v+'</b><small>'+h(desc)+'</small>',fn,'stat')).join('')+'</div>'}
function periodList(k){let ids=new Set(periodEvents.filter(e=>k==='阅读'?read(e):k==='用时'?e.seconds:e.kind===k).map(e=>e.rid));panel('<h2>'+h(k)+'</h2>'+lines([...ids].filter(i=>R[i]).map(i=>paper(R[i]))))}
function home(analytics=false){if(begin>end&&(!analytics||atlasTab===10||population==='区间活动文献'))return empty('开始日期不能晚于结束日期')
let a=analytics?scoped():D.records,pdf=a.filter(r=>r.status==='downloaded'),pending=pdf.filter(r=>!['已精读','放弃','暂缓'].includes(r.stage))
let valid=new Set(a.map(r=>r.id));let es=periodEvents=D.events.filter(e=>valid.has(e.rid)&&e.at.slice(0,10)>=begin&&e.at.slice(0,10)<=end),ids=new Set(es.map(x=>x.rid)),set=a.filter(r=>ids.has(r.id))
let nums=k=>es.filter(e=>e.kind===k).length,mins=timeSpent(es)
let activity=stats([['收录记录',nums('收录'),'区间内新增',"periodList('收录')",1],['历史下载',nums('下载'),'含后续移除的文件',"periodList('下载')",2],['本人阅读',new Set(es.filter(read).map(e=>e.rid)).size,'按篇去重 · 不含 AI',"periodList('阅读')",5],['阅读分钟',mins,'已暂停计时与补录',"periodList('用时')",4]])
if(analytics)return researchStats(a,es,set,activity,valid)
return stats([['馆藏文献',a.length,'全部收录 · 含待下载',"openList('')",1],['可用 PDF',pdf.length,'当前已下载',"openList('已下载')",5],['图表卡片',D.figures.length,'来自 '+a.filter(r=>r.note_folder).length+' 篇笔记','go(2)',2],['已精读',a.filter(r=>r.stage==='已精读').length,'仅统计本人确认',"openList('已精读')",4]])+pair(trend(es),frame('阅读队列',bars([['待下载',a.filter(r=>r.status==='todo').length],['待阅读核对',pending.length],['精读中',pdf.filter(r=>r.stage==='精读中').length],['已精读',pdf.filter(r=>r.stage==='已精读').length]])+'<div class="sub">历史笔记保留原标记，本人进度另行确认。</div>'+btn('查看下载超过 30 天的待读文献',"openList('积压30天')",'link')))+pair(frame('优先阅读',lines(pending.slice(0,5).map(r=>paper(r))),btn('查看全部 →',"openList('已下载')",'link')),frame('近期笔记',lines(a.filter(hasNotes).sort((a,b)=>edited(b).localeCompare(edited(a))).slice(0,5).map(r=>paper(r))),btn('全部笔记 →','go(10)','link')))
}
let subset=[],scope='',scopeType='',scopeStage=''
let topicDraft=''
function toggleSelection(id,button){
  const add=!chosen.has(id)
  choose(id,add)
  button.textContent=add?'移出综述':'加入综述'
  if(V===6||V===1)render()
  toast(add?'已加入当前综述选集':'已移出选集，已保存的综述不变')
}
async function toggleMetadata(id,button){
  const box=$('bibPanel')
  box.hidden=!box.hidden
  button.textContent=box.hidden?'完整题录':'收起题录'
  if(box.hidden||box.childElementCount)return
  box.textContent='正在读取题录…'
  try{
    const response=await fetch('/api/records/'+id)
    const {item}=await response.json()
    if(!response.ok||!item)throw Error();Object.assign(item,{wos:R[id].wos,oa:R[id].oa});if(!item.citations_at&&!item.citations)item.citations=null
    const labels={title:'题名',authors:'作者',journal:'期刊',journal_abbr:'简称',year:'年份',volume:'卷',issue:'期',pages:'页码',doi:'DOI',abstract:'摘要',keywords:'关键词',keywords_plus:'扩展关键词',publisher:'出版商',issn:'ISSN',pmid:'PMID',wos_id:'WoS',doc_type:'文献类型',language:'语言',research_areas:'研究方向',wos_categories:'WoS 分类',funding:'基金',references_count:'参考文献数',wos:'WoS 被引',oa:'OpenAlex 被引',citations:'历史被引（未分来源）',citations_at:'引文更新',if_value:'影响因子',jcr_quartile:'JCR',cas_zone:'中科院分区',ei:'EI',rank_note:'分区备注',tags:'标签',notes:'备注',source:'来源',pdf_path:'PDF 路径',added_at:'收录时间',downloaded_at:'下载时间',updated_at:'更新时间'}
    box.innerHTML='<dl style="overflow-wrap:anywhere;white-space:pre-wrap">'+Object.entries(labels).filter(([key])=>item[key]!=null&&item[key]!=='').map(([key,label])=>'<dt class="muted">'+label+'</dt><dd style="margin:0 0 12px">'+h(item[key])+'</dd>').join('')+'</dl>'
    const extra=document.createElement('details')
    extra.innerHTML='<summary>导入元信息与批次差异</summary><div>读取中…</div>'
    box.prepend(extra)
    extra.ontoggle=async()=>{
      if(!extra.open||extra.dataset.loaded)return
      const target=extra.lastElementChild
      try{
        const res=await fetch('/api/study/import-fields?id='+id)
        if(!res.ok)throw Error()
        const sources=await res.json(), fields=new Map()
        for(const {batch,line,fields:values} of sources)for(const [key,value] of Object.entries(values)){
          if(!fields.has(key))fields.set(key,new Map())
          const variants=fields.get(key)
          if(!variants.has(value))variants.set(value,[])
          variants.get(value).push('#'+batch+' / '+line)
        }
        target.innerHTML='<p class="sub">批次 / 行号 · 扩展统计逐字段采用最早非空值。不同原值请对照，题录已有值保持不变。</p>'+
          ([...fields].map(([name,variants])=>'<h4>'+h(name)+(variants.size>1?' · 存在差异':'')+'</h4>'+
            [...variants].map(([v,refs])=>'<p>'+h(v)+'<br><small>'+h(refs.join('，'))+'</small></p>').join('')).join('')||'暂无扩展字段')
        extra.dataset.loaded='1'
      }catch{target.textContent='批次读取失败，收起后重试。'}
    }
  }catch{box.textContent='题录读取失败，请收起后重试。'}
}
function choose(id,on){if(on)chosen.add(id);else chosen.delete(id);if($('picked'))$('picked').textContent=chosen.size}
function list(){
let match=r=>(!scoreFloor||r.screenScore>=scoreFloor)&&matchTerms([...Object.values(digestFor(filesFor(r.id))).flat(),paperID(r.id),r.wos_id,r.title,r.doi,r.journal,r.authors,r.project,r.keywords,r.year,r.doc_type,r.topics,r.pdf_path,r.id,r.cas_zone,r.task])&&journalRankFilterMatch(r)
if(V===2)return gallery()
subset=D.records.filter(r=>(!rkBatch||batchSet.has(r.id))&&match(r)&&(!filter||filter===r.stage||r.ai===filter||({'已有分析':Object.values(filesFor(r.id)).some(x=>x.written),'有深度分析':filesFor(r.id).analysis?.written,'已下载':r.status==='downloaded','待下载':r.status==='todo','有笔记':hasNotes(r),'有全文分析':hasSummary(r),'笔记有正文':filesFor(r.id).note?.written,'无笔记':!hasNotes(r),'积压30天':r.status==='downloaded'&&r.downloaded_at<day(today(),-30)&&['未读','未记录'].includes(r.stage),'已选':chosen.has(r.id),'高优先级':r.stars>=4})[filter]))
return frame('文献列表 · '+subset.length,sortedLibrary(),
'<div class="row">'+btn('选中筛选结果','subset.forEach(r=>chosen.add(r.id));render()')+btn('清空','chosen.clear();render()')+btn('获取所选全文','dlSelected()')+btn('综述选集 (<span id="picked">'+chosen.size+'</span>)','go(6)','primary')+'</div>')}
const pdfLink=(id,n)=>'<a class="btn" onclick="api(\'opened\',{id:'+id+'})" href="/api/pdf/'+id+(n?'#page='+n:'')+'" target="_blank">PDF '+(n?'p.'+n:'↗')+'</a>'
async function searchText(id=0){
let q=$('query').value
let d=await api('search?id='+id+'&q='+encodeURIComponent(q))
const show=()=>{$('hits').innerHTML=paged('hits',d.items,q,part=>lines(part.map(p=>'<div class="item">'+btn(h(R[p.rid].title),'detail('+p.rid+')','link')+'<pre>'+h(p.snippet)+'</pre>'+pdfLink(p.rid,p.num)+' '+btn('记录证据','detail('+p.rid+','+p.num+')')+'</div>')),show)};show()}
function historyList(){return frame('已保存文件',paged('outputs',D.outputs.filter(o=>(o.kind==='专题综述')===(V===6)),V,part=>lines(part.map(o=>'<div class="item">'+btn(h(o.title),'viewOutput('+o.id+')','link name')+'<div class="muted">'+h(o.at)+' · '+h(o.path)+'</div></div>'))))}
function outputs(){
if(V===5)return liveReport()
let selected=D.records.filter(r=>chosen.has(r.id))
return frame('专题证据工作台','<div class="sub">勾选文献后，在详情中录入页级证据。工作稿生成方法与结果对照表，深度综合可继续交给 Codex。</div><div class="row"><input class="fill" id="topic" value="'+h(topicDraft)+'" oninput="topicDraft=this.value" placeholder="输入科学问题或综述主题">'+btn('生成证据工作稿','generate(true)','primary')+'</div>'+lines(selected.map(r=>paper(r)+'<small>'+(D.evidence.filter(e=>e.rid===r.id).length+D.rks.proofs.filter(e=>e.rid===r.id&&!e.stale).length)+' 条证据　</small>'+btn('移出综述','toggleSelection('+r.id+',this)'))),btn('选择文献 · '+selected.length,'go(1)'))+'<div class="sep"></div>'+historyList()}
async function generate(rev){let d=await api(rev?'review':'report',rev?{ids:[...chosen],topic:$('topic').value}:{...reportWindow(),...(scope||scopeStage||scopeType?{ids:scoped().map(r=>r.id)}:{})});D.outputs.unshift({...d,kind:rev?'专题综述':'报告'});await viewOutput(d.id);await load()}
function markdown(d){return readingAudit(d)+'<details><summary>Markdown 源文</summary><pre>'+h(d.text)+'</pre></details>'}
async function viewOutput(id){let o=D.outputs.find(x=>x.id===id);panel((o.kind==='专题综述'?btn('科研内容复核',"auditTarget('review:"+id+"')"):btn('验证已保存报告','verifyArchive('+id+')'))+'<p class="sub">'+h(o.path)+'</p>'+markdown(await api('output?id='+id)))}
function scoped(){return D.records.filter(r=>(!scope||[r.title,r.doi,r.topics,r.project,r.keywords,...Object.values(r.facets||{}).flat(),r.journal,r.cas_zone].join(' ').toLowerCase().includes(scope.toLowerCase()))&&(!scopeStage||r.stage===scopeStage)&&(!scopeType||r.doc_type===scopeType))}
function extraFilters(){
return '<div class="row sub"><input class="fill" placeholder="关键词、机构、WoS 分类、出版商、期刊或题名，回车筛选" value="'+h(scope)+'" onchange="scope=this.value;render()">'+select('类型',['全部类型',...new Set(D.records.map(r=>r.doc_type).filter(Boolean))],scopeType,"scopeType=this.selectedIndex?this.value:null;render()")+select('进度',['全部阅读状态',...stages],scopeStage,"scopeStage=this.selectedIndex?this.value:null;render()")+'<span>'+scoped().length+' 篇</span></div>'
}
function render(){
stopAtlas();document.body.dataset.section=String(V)
$('flowJump').textContent=V===12?'查看全文获取 →':V===16?'＋ 导入文献':V===15?'＋ 导入文献':'＋ 导入与下载'
const urgent=(D.auditQueue||[]).reduce((n,a)=>n+(a.attention||0)+(a.error?1:0),0)
$('nav').innerHTML=[0,1,17,12,16,15,10,2,3,13,14,6,7,4,5,11,9,8].map(i=>({1:'<small>文献管理</small>',10:'<small>阅读与分析</small>',13:'<small>科研与知识</small>',4:'<small>统计与分析</small>',11:'<small>系统管理</small>'}[i]||'')+'<a class="'+(V===i?'active':'')+'" href="#'+i+'" onclick="rkScope=0;rkBatch=0;go('+i+');return false">'+icon(i)+menu[i]+(i===11&&urgent?' · '+urgent:'')+(i===9&&D.quality?.runs[0]?.issues.some(x=>x.level!=='提示')?' · '+D.quality.runs[0].issues.filter(x=>x.level!=='提示').length:'')+'</a>').join('')
$('count').textContent='· '+D.records.length+' 篇';$('title').textContent=menu[V];$('crumb').textContent='个人科研工作空间　/　'+today()
$('timer').innerHTML=D.running.length?'<div class="band spread">阅读计时 · #'+D.running[0].rid+'　<span id="elapsed"></span>'+btn('继续查看','detail('+D.running[0].rid+')')+'</div>':''
$('filters').innerHTML=V===10?docFilters():V===5?reportControls()+extraFilters():V===4?analysisFilters():V===0?dates():V===2?cardControls():V===1?'<div class="row">'+(rkBatch?btn('批次 B'+rkBatch+' ×','rkBatch=0;render()'):'')+searchControl()+journalRankFilterControl()+(V===1?select('筛选',['全部','已下载','待下载','有笔记','笔记有正文','有全文分析','已有分析','有深度分析','无笔记','积压30天','已选','高优先级','全文总结','仅摘要',...stages],filter,"filter=this.value==='全部'?'':this.value;render()"):'')+'</div>':''
bindSearch()
$('content').innerHTML=V===17?rankingsPage():V===16?trackingHome():V===15?dlView():V>=12?workspace():V===11?auditHome():V===10?notebook():V===9?verification():V===0?home():V===4?home(true):[1,2].includes(V)?list():V===3?frame('按 PDF 页检索','<p class="sub">检索已建立文本索引的 PDF，最多返回 150 页。扫描件需要另行核读。</p><div class="row"><input id="query" class="fill" placeholder="例如 microcomb 或 spatial resolution" onkeydown="if(event.key===\'Enter\')searchText()">'+btn('搜索原文','searchText()','primary')+'</div><div id="hits"></div>'):V===7?frame('个人思考与待验证问题',paged('ideas',D.ideas,'',part=>lines(part.map(e=>'<div class="item">'+chip(e.state)+' '+h(e.at)+'<pre>'+h(e.text)+'</pre>'+btn(h(R[e.rid]?.title||'文献已删除'),'detail('+e.rid+')','link')+'</div>'))),btn('从文献详情添加','go(1)')):[5,6].includes(V)?outputs():skillHelp()+frame('本地工作空间','<pre>PDF 原文　papers/\n图表笔记　notes/\n时间报告　reports/\n专题综述　reviews/\n\n插件目录　app/extension\n数据备份　双击「备份数据.bat」\n\n在 Codex 中使用 $research-library 指定 DOI、文件名或编号。\n本人阅读进度独立于全文分析。\n关闭页面不会停止计时，离开前请暂停。</pre><p>建议按需启动，可关闭看板。扫描、自动更新与浏览器状态查询依赖本地服务，服务运行不会自动调用 AI。双击「停止系统.bat」可退出，重新使用时运行「启动系统.bat」。</p><details><summary>高级维护</summary><a class="btn" href="ledger.html" target="_blank" rel="noopener">旧版手动关联与扫描设置</a></details>')
if(V===4&&$('atlasBody'))drawAtlas()
if(V===9&&$('issues'))filterChecks()
}
function detail(id,page=0){
 active=id
 catalogState={}
 currentIndex=[]
 let r=R[id],run=D.running[0]?.rid===id,ev=D.events.filter(e=>e.rid===id),evidence=D.evidence.filter(e=>e.rid===id)
 if(!r)return
 panel('<div id="paperView">'+detailHeader(r)+paperOverview(r)+researchPane(r)+skillsPane(r)+figureIndexPane(r)+'<div data-pane="read">'+
block('本人阅读 · 累计 '+Math.round(ev.reduce((s,e)=>s+e.seconds,0)/60)+' 分钟','<div class="row mb">'+select('stage',stages,r.stage)+select('stars',['未评价','★','★★','★★★','★★★★','★★★★★'],r.stars?'★'.repeat(r.stars):'未评价')+btn(run?'暂停计时':'开始计时',run?"act('pause')":"act('start')",'primary')+'</div><div class="row mb"><input id="topics" value="'+h(r.topics)+'" placeholder="研究标签，逗号分隔"><input id="project" value="'+h(r.project)+'" placeholder="所属课题"></div><div class="row mb"><input class="fill" id="task" value="'+h(r.task)+'" placeholder="下一步阅读计划">'+btn('保存进度',"act('profile',{stage:$('stage').value,stars:$('stars').selectedIndex,topics:$('topics').value,task:$('task').value,project:$('project').value})",'primary')+'</div><div class="row"><input type="date" id="date" value="'+today()+'"><input type="number" min="1" max="1440" style="width:110px" id="minutes" placeholder="分钟">'+btn('补录时长',"act('minutes',{minutes:$('minutes').value,date:$('date').value})")+'</div>')+
block('科研灵感','<textarea id="idea" placeholder="个人思考、问题或实验设想"></textarea>'+btn('添加想法',"act('idea',{text:$('idea').value})")+D.ideas.filter(e=>e.rid===id).map(e=>'<pre>'+h(e.text)+'</pre>'+select('idea'+e.id,['待验证','待讨论','已计划','已完成','搁置'],e.state,"act('idea_state',{idea:"+e.id+",state:this.value})")).join(''))+
'</div><div data-pane="more">'+extraTools(r)+block('原文证据 · '+evidence.length,'<div id="evidence">'+(r.status==='downloaded'?'<div class="row mb"><input id="page" type="number" min="1" placeholder="PDF 页码" value="'+(page||'')+'"><input class="fill" id="claim" placeholder="可追溯论点"></div><div class="row mb">'+['method','conditions','result','limits'].map((k,i)=>'<input class="fill" id="'+k+'" placeholder="'+['方法','实验条件','结果及单位','局限'][i]+'">').join('')+'</div><textarea id="source" placeholder="可选，输入原文短摘录，保存时自动比对该页"></textarea>'+btn('保存页级证据',"act('evidence',Object.fromEntries(['page','claim','method','conditions','result','limits','source'].map(k=>[k,$(k).value])))"):'暂无本地 PDF')+evidence.map(e=>'<p class="sub">'+pdfLink(id,e.page)+' '+h(e.claim)+'</p>').join('')+'</div>')+
block('文献时间线',ev.map(e=>'<p class="sub">'+h(e.at)+'　'+chip(e.kind)+'　'+h(e.actor)+' '+h(e.detail)+(e.seconds?' '+e.seconds+' 秒':'')+'</p>').join(''))+'</div></div>')
 switchDetail(page?'more':'main')
 loadPaperText(id)
 refreshChartSkill(id)
 const indexBox=$('paperIndex')
 if(r.note_folder)api('figure-catalog?id='+id).then(c=>{
   if(active!==id||!$('paperIndex'))return
   catalogState=c
   currentIndex=c.items||[]
   if(indexBox.isConnected){
     indexBox.innerHTML=indexView(id,currentIndex,true)||empty('暂无图表索引；请先在图表笔记中整理或校订索引。')
     if($('indexCount'))$('indexCount').textContent=currentIndex.length+' 项'
   }
   refreshChartSkill(id)
 }).catch(()=>{
   if(active!==id)return
   if($('paperIndex')?.isConnected)$('paperIndex').textContent='图表索引读取失败'
   if($('indexCount'))$('indexCount').textContent='读取失败'
 })
if(page)$('evidence').scrollIntoView()
}
$('sync').onclick=()=>act('sync',{},false)
setInterval(()=>{if($('elapsed'))$('elapsed').textContent=Math.max(0,Math.floor((Date.now()-new Date(D.running[0].started.replace(' ','T')))/1000))+' 秒'},1000)
V=menu[+location.hash.slice(1)]?+location.hash.slice(1):0
const route=location.hash.match(/^#(note|summary)-(\d+)(?::((?:fig|table)\d+[a-z]?))?$/)
if(route)V=10
const auditRoute=location.hash.match(/^#audit-(\d+)$/)
if(auditRoute){V=11;window.initialAudit=+auditRoute[1]}
load().then(()=>{if(/^#analysis-\d+$/.test(location.hash))return deepCard(Number(location.hash.slice(10)));if(route)return readDoc(+route[2],route[1],route[3]);if(/^#paper-\d+$/.test(location.hash))detail(Number(location.hash.slice(7)))})
window.addEventListener('hashchange',()=>{
 const m=location.hash.match(/^#(note|summary|paper|analysis)-(\d+)(?::((?:fig|table)\d+[a-z]?))?$/)
 if(!m||!D)return
 $('panel').close()
 if(m[1]==='paper')detail(+m[2])
 else if(m[1]==='analysis')deepCard(+m[2])
 else readDoc(+m[2],m[1],m[3])
})
window.addEventListener('focus',()=>{if(D&&!$('panel').open&&[0,4,5,10].includes(V)&&document.activeElement?.id!=='librarySearch')load()})

const dimensions=['国家与地区','作者关键词','机构','期刊','发表年','研究方向','文献类型','WoS 分类','扩展关键词','出版商','语言','开放获取类型','WoS 索引']
let matrixRow='作者关键词',matrixColumn='期刊',population='全部筛选馆藏',cellRecords=[]
function progressSummary(es){
  const ids=fn=>new Set(es.filter(fn).map(e=>e.rid)).size
  return [ids(e=>e.kind==='收录'),ids(e=>e.kind==='下载'),ids(read),ids(e=>e.kind==='完成精读'),
    timeSpent(es),ids(e=>e.kind==='全文总结'),
    ids(e=>e.kind==='深度分析'),ids(e=>['全文总结','深度分析'].includes(e.kind))]
}
function progressTable(rows){
  return '<div class="metric-scroll"><table class="metric-table"><thead><tr><th>日期</th><th>新增</th><th>下载</th><th>本人阅读</th><th>完成精读</th><th>分钟</th><th>全文总结</th><th>深度分析</th><th>分析去重</th></tr></thead><tbody>'+
    rows.map(([date,events])=>'<tr><th>'+h(date)+'</th>'+progressSummary(events).map(n=>'<td>'+n+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
function showCross(i){
  const docs=cellRecords[i]
  const show=()=>panel('<h2>交叉单元格 · '+docs.length+' 篇</h2>'+paged('crossDocs',docs,String(i),part=>lines(part.map(r=>paper(r))),show))
  show()
}
function analysisFilters(){
  const when=atlasTab===10||population==='区间活动文献'
  return '<section class="analysis-filter">'+(when?'<div class="row">活动日期 '+dates()+'</div>':'')+
    extraFilters()+btn('清空筛选','resetAnalysis()','link')+'</section>'
}
function resetAnalysis(){
  scope=scopeStage=scopeType=''
  population='全部筛选馆藏';atlasYear=0;atlasMode='逐年';geoZoom=1
  setRange('全部',false);render()
}
function researchStats(all,es,touched,activity,valid){
  const sample=atlasTab===10||population==='区间活动文献'?touched:all
  groupsForView=[]
  const head=atlasPanel(sample)
  if(atlasTab<7)return head
  if(atlasTab===7)return head+topicExplorer(sample)
  if(atlasTab===8)return head+crossMatrix(sample)
  if(atlasTab===9)return head+collectionExplorer(sample)
  const rankBars=(title,id)=>{
    const counts={confirmed:0,none:0,pending:0,missing:0},zones=new Map()
    for(const r of sample){
      const info=rankingInfo(r,id)
      counts[info.status]=(counts[info.status]||0)+1
      if(info.status==='confirmed')zones.set(info.zone,(zones.get(info.zone)||0)+1)
    }
    const distribution=[...zones].sort((a,b)=>a[0].localeCompare(b[0]))
    return frame(title,bars(distribution)+'<p class="sub">有效分区 '+counts.confirmed.toLocaleString('zh-CN')+
      ' 篇；无分区 '+counts.none+'；待核验 '+counts.pending+'；未录入 '+counts.missing+
      '；共 '+sample.length.toLocaleString('zh-CN')+' 篇。无分区仅指来源明确标记，未录入不推断；分区不参与被引评分。</p>')
  }
  if(atlasTab===11)return head+pair(...['作者关键词','机构'].map(k=>frame(k+' · 前 8',ranked(sample,k))))+
    pair(...['期刊','研究方向'].map(k=>frame(k+' · 前 8',ranked(sample,k))))+
    pair(rankBars('JCR 分区','jcr'),rankBars('中科院分区','cas'))+
    pair(rankBars('新锐分区','xr'),frame('文献类型',bars(tally(sample,r=>r.doc_type))))

  const days=new Map()
  for(const e of es){
    const d=e.at.slice(0,10)
    if(!days.has(d))days.set(d,[])
    days.get(d).push(e)
  }
  const daily=frame('每日进展 · 最近 14 个活动日',progressTable([['区间去重',es],...[...days].slice(0,14)])+
    '<p class="sub">阅读依据计时、补录及阅读状态。分析为全文总结与深度分析更新的并集，按同步日统计。打开 PDF 不计入阅读。</p>')
  return head+activity+daily+calendar(es)+pair(trend(es),frame('操作构成 · 次',bars(tally(es,e=>e.kind))))+knowledgeStats(valid)
}
function crossMatrix(sample){
  const rank=k=>byField(sample,k).filter(([name])=>name!=="未标注")
  const controls='<div class="row">'+
    select('行维度',dimensions,matrixRow,'matrixRow=this.value;if(matrixRow===matrixColumn)matrixColumn=dimensions.find(k=>k!==matrixRow);render()')+
    ' × '+select('列维度',dimensions.filter(k=>k!==matrixRow),matrixColumn,'matrixColumn=this.value;render()')+'</div>'
  const rows=rank(matrixRow).slice(0,10), cols=rank(matrixColumn).slice(0,6)
  let max=1, paired=0
  const grid=rows.map(()=>cols.map(()=>[]))
  const ri=new Map(rows.map(([k],i)=>[k,i])),ci=new Map(cols.map(([k],i)=>[k,i]))
  for(const r of sample){
    const a=r.facets[matrixRow]||[],b=r.facets[matrixColumn]||[]
    if(a.length&&b.length)paired++
    for(const x of a)if(ri.has(x))for(const y of b)if(ci.has(y))max=Math.max(max,grid[ri.get(x)][ci.get(y)].push(r))
  }
  cellRecords=[]
  const table='<div class="metric-scroll"><table class="metric-table"><thead><tr><th>'+h(matrixRow)+'</th>'+cols.map(([k])=>'<th>'+h(k)+'</th>').join('')+'</tr></thead><tbody>'+
    rows.map(([k],i)=>'<tr><th>'+h(k)+'</th>'+grid[i].map(docs=>{
      const n=docs.length,index=cellRecords.push(docs)-1
      return '<td style="background:rgba(16,138,131,'+(0.42*n/max)+')">'+(n?btn(n,'showCross('+index+')','link'):'0')+'</td>'
    }).join('')+'</tr>').join('')+'</tbody></table></div>'
  const matrix=frame('交叉统计 · '+sample.length+' 篇',controls+'<p class="sub">双字段齐全 '+paired+' 篇，缺失 '+(sample.length-paired)+' 篇。按各维度频次取前 10 行、前 6 列。点击数字查看文献。</p>'+
    (paired?table:empty('没有双字段齐全的文献'))+'<p class="sub">每篇在同一组合只计一次，多值全计数。机构取 WoS C3 或明确机构字段，别名未合并。全部筛选馆藏忽略活动日期，以上进展仍按日期统计。</p>')
  return matrix
}
