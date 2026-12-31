let auditDoc='',auditRun=null,auditFilter='全部',auditQuery='',auditRequest=0
const auditTitle={analysis:'深度分析',note:'图表笔记',summary:'全文分析',review:'专题综述'}
function auditTarget(doc,filter='全部'){
  $('panel').close()
  auditDoc=doc;auditRun=null;auditFilter=filter;auditQuery=''
  go(11)
}
function auditOptions(){
  const docs=new Map()
  for(const r of D.records)for(const k of ['note','summary','analysis']){
    const f=filesFor(r.id)[k]
    if(f?.written)docs.set(k+':'+r.id,auditTitle[k]+' · #'+r.id+' '+r.title)
  }
  for(const r of D.outputs)if(r.kind==='专题综述')docs.set('review:'+r.id,'专题综述 · '+r.title)
  for(const run of D.audits)if(!docs.has(run.doc))docs.set(run.doc,'历史文件 · '+run.path)
  return docs
}
function auditHome(){
  const docs=auditOptions()
  if(window.initialAudit){
    const hit=D.audits.find(x=>x.id===window.initialAudit)
    if(hit){auditDoc=hit.doc;auditRun=hit}
    window.initialAudit=0
  }
  if(!docs.has(auditDoc))auditDoc=D.audits[0]?.doc||[...docs.keys()][0]
  const past=D.audits.filter(a=>a.doc===auditDoc)
  const title='<div class="row mb"><select class="fill" id="auditDoc" aria-label="复核文档" onchange="auditTarget(this.value)">'+[...docs].map(([k,v])=>'<option value="'+h(k)+'" '+(k===auditDoc?'selected':'')+'>'+h(v)+'</option>').join('')+'</select>'+btn('新建复核批次','startAudit(this)','primary')+'</div>'
  const picker=past.length?'<div class="row mb"><select aria-label="复核批次" onchange="fetchAudit(Number(this.value))">'+past.map(a=>'<option value="'+a.id+'" '+(auditRun?.id===a.id?'selected':'')+'>#'+a.id+' · '+h(a.at)+' · AI '+a.ai+'/'+a.total+' · 人工 '+a.human+'</option>').join('')+'</select>'+btn('复制 Codex 复核指令','auditPrompt()')+btn('导出 JSON','downloadAudit()')+'</div>':''
  if(past.length)queueMicrotask(()=>fetchAudit(auditRun?.doc===auditDoc?auditRun.id:past[0].id))
  return priorityQueue()+'<div class="box mb">'+title+picker+'<p class="dim">同步时自动增量检查。新建批次会从头复核，旧记录保留。候选页未经核实，人工确认单独保存。</p></div><div id="auditBody">'+empty(past.length?'正在核对文件版本…':'请选择已有正文的文档并新建批次。空模板不参与复核。')+'</div>'
}
async function startAudit(b){
  b.disabled=true
  try{auditRun=await api('audit-scan',{doc:auditDoc});auditFilter='全部';auditQuery='';await load()}finally{b.disabled=false}
}
async function fetchAudit(id){
  const token=++auditRequest; auditRun=null; $('auditBody').innerHTML=empty('正在核对文件版本…');const r=await api('audit-read',{run:id})
  if(V!==11||r.doc!==auditDoc||token!==auditRequest)return
  auditRun=r
  history.replaceState({},'', '#audit-'+r.id)
  const done=r.items.filter(i=>i.records.some(x=>x.actor==='AI')).length
  const human=r.items.filter(i=>i.records.some(x=>x.actor==='人工')).length
  $('auditBody').innerHTML=(r.stale?'<div class="band stale">文档或原文已变化。本批只读，旧页码仅供参考。请在上方切换至最新批次。</div>':'')+
    '<div class="spread mb"><h2>'+r.items.length+' 条原文摘录与论述</h2>'+btn('需关注 · '+r.items.filter(needsAttention).length,'onlyProblems()')+'<small>AI 已核读 '+done+' 条 · 人工已处理 '+human+' 条</small>'+verifierSummary(r)+'</div>'+
    peerBar(r)+'<div class="row mb">'+select('复核筛选',['全部','需关注','二审分歧','已二审','待二审','待 AI 核读','待人工确认','已人工处理','原文支持','部分支持','与原文不符','证据不足','原文表述不一致','分析推断'],auditFilter,'auditFilter=this.value;auditList()')+
    '<input class="fill" id="auditQuery" placeholder="检索参数、图表号、原文摘录、复核意见" value="'+h(auditQuery)+'" oninput="auditQuery=this.value;auditList()">'+btn('刷新结果','fetchAudit('+id+')')+'</div><div class="box" id="auditList"></div>'
  auditList()
}
function auditList(){
  const items=auditRun.items.filter(i=>{
    const ai=i.records.find(x=>x.actor==='AI'),manual=i.records.some(x=>x.actor==='人工')
    const ok={'二审分歧':!!pendingDispute(i),'已二审':!!i.peer,'待二审':!!(ai&&!manual&&!i.peer),'全部':true,'需关注':needsAttention(i),'待 AI 核读':!i.records.length,'待人工确认':needsAttention(i)||(ai&&!manual),'已人工处理':manual}
    return (ok[auditFilter]??(ai?.verdict===auditFilter))&&matchTerms([i.text,i.section,i.line,JSON.stringify([i.records,i.peer])],auditQuery)
  })
  if(auditFilter==='需关注')items.sort((a,b)=>priorityRank(a)-priorityRank(b))
  $('auditList').innerHTML='<small>显示 '+items.length+' 条 · '+(auditFilter==='需关注'?'优先显示原文冲突和证据不足':'按文件行号排列')+'</small>'+ paged('audit',items,JSON.stringify([auditRun.id,auditFilter,auditQuery]),page=>(page.map(i=>{
    const ai=i.records.find(x=>x.actor==='AI'),last=i.records.at(-1)
    return '<div class="item"><div class="spread"><div>'+peerBadge(i)+chip('第 '+i.line+' 行',true)+' '+chip(ai?.verdict||'待 AI 核读',!ai)+(last?.actor==='人工'?' '+chip('人工 · '+last.verdict):'')+' <small>'+h(i.section)+'</small></div>'+btn('核对与修改','inspectAudit('+i.line+')')+'</div><p class="auditQuote">'+rich(i.text)+'</p>'+(i.fromRun?' <small>沿用 #'+i.fromRun+' 第 '+i.fromLine+' 行</small>':'')+checkFlags(i)+(ai?'<p>'+h(ai.reason)+'</p>'+auditRefs(ai.refs,false)+(ai.suggestion?'<p class="advice">建议 · '+h(ai.suggestion)+'</p>':''):'<small>'+i.candidates.length+' 个候选页，尚无语义判断</small>')+'</div>'
  }).join('')||empty()),auditList)
}
function auditRefs(refs,full,run=auditRun){
  const groups=new Map()
  for(const r of refs||[]){
    if(!groups.has(r.rid))groups.set(r.rid,[])
    groups.get(r.rid).push(r)
  }
  return [...groups].map(([id,rows])=>'<section class="sourceGroup">'+
    (full?'<div class="sourceTitle">'+h(paperID(id))+' · '+h(R[id]?.title)+'<small>'+h(run.sources[id]?.doi)+'</small></div>':'')+
    rows.map(r=>'<div class="auditRef"><a target="_blank" rel="noopener" href="/api/pdf/'+Number(id)+'#page='+Number(r.page)+'">'+(full?'':h(paperID(id))+' · ')+'PDF 第 '+Number(r.page)+' 页 ↗</a> '+h(r.marker||'正文')+(full&& (r.quote||r.snippet)?'<blockquote>'+h(r.quote||r.snippet)+'</blockquote>':'')+'</div>').join('')+'</section>').join('')
}
function pendingDispute(i){
 return i.peer?.disputed && i.records.at(-1)?.actor!=='人工'
}
function verifierSummary(r){
 const reviewed=r.items.filter(i=>i.records.some(v=>v.actor==='AI'&&v.reviewer==='source_verifier'))
 const reused=reviewed.filter(i=>i.fromRun).length
 return reviewed.length?'<small title="核验角色与上下文由提交者声明">核验代理 · 本批 '+(reviewed.length-reused)+' 条'+(reused?' · 沿用 '+reused+' 条':'')+'</small>':''
}
function peerBadge(i){
 return i.peer?tag(pendingDispute(i)?'二审分歧':i.peer.disputed?'分歧已处理':'二审同判',pendingDispute(i)?'red':'blue'):''
}
function peerView(i,run){
 const v=i.peer
 if(!v)return ''
 return '<section class="secondOpinion">'+peerBadge(i)+' <b>AI 二审 · '+h(v.verdict)+'</b><small>'+h(v.reviewer)+' · '+h(v.context)+'（提交者声明） · '+h(v.at)+'</small><p>'+h(v.reason)+'</p>'+auditRefs(v.refs,true,run)+(v.suggestion?'<p>'+h(v.suggestion)+'</p>':'')+'</section>'
}
function peerPrompt(run,scope){
 const request=JSON.stringify({doc:run.doc,run:run.id,scope})
 copyInstruction('$research-library 请独立核验批次 '+run.id+'。请在未接触初审意见的新上下文执行。按 skills/research-library/独立核验.md 操作。先以 peer-brief 读取来源并独立检查 PDF，再以 peer-packet 读取待核论断。参数 '+request+'。禁止读取初审理由、旧报告、候选页或改写笔记。仅经 peer-submit 追加独立判断。如已看过初审，不能声明独立。报告实际覆盖、证据缺口和待人工裁决项。')
}
function peerBar(r){
 const count=r.items.filter(i=>i.peer).length
 const available=r.items.filter(i=>!i.peer && i.records.at(-1)?.actor==='AI').length
 const conflicts=r.items.filter(pendingDispute).length
 const current=!r.stale && r.id===D.audits.find(x=>x.doc===r.doc)?.id
 return '<div class="peerBar"><div class="spread"><b>独立二审 · 可选</b>'+tag('本批已二审 '+count+' / '+r.items.length,'blue')+
 (conflicts?btn('分歧待裁决 '+conflicts,"auditFilter='二审分歧';$('复核筛选').value=auditFilter;auditQuery='';$('auditQuery').value='';auditList()",'warnAudit'):'')+
 (current&&available?btn('复制重点核验指令',"peerPrompt(auditRun,'key')",'primary')+btn('复制全量核验指令',"peerPrompt(auditRun,'all')"):'')+
 '</div><small>'+(current?'请粘贴到新会话。仅核验已初审、没有人工意见和二审记录的行。独立性来自核验者声明。':'历史批次仅供回查。')+'</small></div>'
}
function inspectAudit(line,fromReader=false){
  const r=auditRun,i=r.items.find(x=>x.line===line)
  const entry=peerView(i,r)+i.records.map(x=>'<div class="block">'+chip(x.actor+' · '+x.verdict)+' <small>'+h(x.at)+(x.reviewer==='source_verifier'?' · 核验代理 · '+h(x.context)+'（提交者声明）':'')+'</small><p>'+h(x.reason)+'</p>'+auditRefs(x.refs,true,r)+(x.suggestion?'<p class="advice">'+h(x.suggestion)+'</p>':'')+(x.replacement?'<pre>'+h(x.replacement)+'</pre>':'')+'</div>').join('')
  const input='<div class="block"><h3>人工复核</h3><div class="row mb">'+select('人工判断',['确认','要求修改','暂不确定'],'确认')+
    '<select aria-label="补充来源" id="manualRid"><option value="">沿用已有依据</option>'+Object.keys(r.sources).map(x=>'<option value="'+Number(x)+'">文献 #'+Number(x)+'</option>').join('')+'</select><input id="manualPage" type="number" min="1" placeholder="补充页码" style="width:115px"><input id="manualFig" placeholder="图表号或正文位置"></div><textarea id="manualReason" placeholder="人工确认依据或修改理由（必填）"></textarea>'+btn('保存人工意见','submitAudit('+line+',false)','primary')+
    '<details><summary>修改文档第 '+line+' 行</summary><p class="sub">编辑完整一行。写入前备份原文件，写入后当前批次转为只读。不会自动套用 AI 建议。</p><textarea id="manualEdit" rows="7">'+h(i.text)+'</textarea>'+btn('预览修改','previewAmend('+line+')')+'<div id="diffBox"></div></details></div>'
  panel((fromReader?btn('返回阅读','backToReading('+line+')'):'')+'<h2>'+h(i.section||'正文')+' · 第 '+line+' 行</h2><small>'+h(r.path)+'</small><pre>'+h(i.header)+'\n'+rich(i.text)+'</pre>'+entry+'<details '+(!entry?'open':'')+'><summary>自动定位的候选页（未核实）</summary>'+auditRefs(i.candidates,true,r)+'</details>'+(r.stale?'<div class="band stale">文件版本已变，不能确认旧记录。</div>':input))
  $('panel').classList.add('wide')
}
function previewAmend(line){
  const i=auditRun.items.find(x=>x.line===line)
  $('diffBox').innerHTML='<p>修改前</p><pre>'+h(i.text)+'</pre><p>修改后</p><pre id="pendingLine">'+h($('manualEdit').value)+'</pre>'+btn('确认备份并写入','submitAudit('+line+',true)','primary')
}
async function submitAudit(line,edit){
  const r=auditRun,i=r.items.find(x=>x.line===line),reason=$('manualReason').value.trim()
  const item={line,reason,peerId:i.peer?.id||0,expected:i.text,parent:i.records.at(-1)?.id||0}
  if(!reason)return toast('请填写人工确认依据或修改理由')
  if(edit){
    if($('pendingLine').textContent!==$('manualEdit').value)return toast('内容有变化，请重新预览')
    await api('audit-amend',{...item,run:r.id,confirm:'replace-line',replacement:$('manualEdit').value})
  }else{
    item.verdict=$('人工判断').value
    if($('manualRid').value)item.refs=[{rid:Number($('manualRid').value),page:Number($('manualPage').value),marker:$('manualFig').value.trim()}]
    await api('audit-decide',{run:r.id,items:[item]})
  }
  const reading=$('panel').querySelector('[onclick^="backToReading"]')
  $('panel').close();await load()
  if(reading)await backToReading(line)
  toast(edit?'已备份并写入，已增量检查':'人工意见已保存')
}
async function auditPrompt(run=auditRun){
  if(!run||run.stale)return toast('请先创建或选择当前版本的批次')
  if(D.audits.find(x=>x.doc===run.doc)?.id>run.id)return toast('历史批次仅供回查，请选择最新批次')
  if(!run.items.some(i=>!i.records.length))return toast('当前批次已无待核读行')
  const s='$research-library 仅执行原文首审，按 skills/research-library/原文首审.md 核对批次 #'+run.id+'，任务 '+JSON.stringify({doc:run.doc,run:run.id})+'。结合 PDF 上下文与图表，复核尚未处理的参数、数据和结论，用 audit-submit 记录判断、页码、图表编号和修改建议。不要修改原文件。'
  try{await navigator.clipboard.writeText(s);toast('请粘贴到未参与写作的 Codex 新会话')}catch{window.prompt('复制到 Codex',s)}
}
function downloadAudit(){
  if(!auditRun?.items)return
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(auditRun,null,2)],{type:'application/json'}))
  a.download='科研复核-'+auditRun.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)
}


function priorityRank(i){
  const latest=i.records.at(-1)
  if(pendingDispute(i))return 0
  if(!needsAttention(i))return 5
  if(['要求修改','与原文不符','原文表述不一致'].includes(latest?.verdict))return 0
  if(!latest||['暂不确定','证据不足','部分支持'].includes(latest.verdict))return 1
  return latest.verdict==='分析推断'?2:3
}
function needsAttention(i){
  const last=i.records.at(-1)
  if(last?.actor==='人工')return ['要求修改','暂不确定'].includes(last.verdict)
  return Boolean(pendingDispute(i)||i.peer?.suggestion||(last?!['原文支持','分析推断'].includes(last.verdict)||last.suggestion:i.checks?.length))
}
function checkFlags(i){
  return !i.records.length&&i.checks?.length?'<p class="advice">'+i.checks.map(h).join(' · ')+'。请核对原文，可能涉及单位换算或图片。</p>':''
}
function onlyProblems(){
  auditQuery='';$('auditQuery').value=''
  auditFilter='需关注';$('复核筛选').value=auditFilter;auditList()
}
function priorityQueue(){
  const links=(D.auditQueue||[]).filter(a=>a.attention||a.pending?.length||a.error).map(a=>
    a.error?'<p>'+h(a.doc+' · '+a.error)+'</p>':btn(h(auditTitle[a.doc.split(':')[0]]+' #'+a.doc.split(':')[1]+' · 需关注 '+a.attention+' · 待核读 '+a.pending.length),"auditTarget('"+a.doc+"','"+(a.attention?'需关注':'待 AI 核读')+"')"))
  return links.length?'<div class="band row"><strong>本次待处理</strong>'+links.join('')+'</div>':''
}
let readingRun=null
function readingAudit(d,inline=false){
  const r=d.audit
  if(!r)return '<article>'+d.html+'</article>'
  if(!inline)readingRun=r
  const article=document.createElement('article')
  article.innerHTML=d.html
  const blocks=[...article.querySelectorAll('[data-start]')]
  const inferred=i=>!needsAttention(i)&&i.records.at(-1)?.verdict==='分析推断'&&!i.records.at(-1)?.suggestion
  const issues=r.items.filter(needsAttention)
  const inferences=r.items.filter(inferred).length
  const pending=r.items.filter(i=>!i.records.length).length
  const reuse=r.items.filter(i=>i.fromRun).length
  const bar='<div class="auditSummary"><div class="row"><strong>科研复核 · '+r.items.length+' 条</strong>'+
    (issues.length?btn('定位需关注 · '+issues.length,'nextIssue()','warnAudit'):'<small>暂无重点提醒</small>')+
    verifierSummary(r)+(r.items.some(i=>i.peer)?tag('独立二审 '+r.items.filter(i=>i.peer).length,'blue'):'')+(inferences?tag('AI 推断 '+inferences,'purple'):'')+'<small>待核读 '+pending+' · 人工确认 '+r.items.filter(i=>i.records.at(-1)?.verdict==='确认').length+(reuse?' · 沿用 '+reuse:'')+'</small>'+
    (pending?btn('复制增量核读指令','auditPrompt(readingRun)'):'')+btn('刷新复核','backToReading(0)')+'</div>'+(pending?'<small>自动检查已完成。候选页只用于定位，仍需核读原文。</small>':'')+'</div>'
  for(const i of r.items){
    const target=blocks.find(b=>+b.dataset.start<=i.line&&+b.dataset.end>=i.line)
    const last=i.records.at(-1)
    const el=document.createElement('details')
    el.dataset.rank=priorityRank(i)
    el.id='claim-'+i.line
    el.className='claimAudit '+(last?.actor==='人工'?'manual':last?'machine':'unset')+(needsAttention(i)?' priority':'')
    const label=last?(last.actor==='人工'?'人工 · ':'AI · ')+last.verdict+(last.actor==='AI'&&last.verdict==='原文支持'&&last.suggestion?' · 有建议':''):'待核读'
    el.innerHTML='<summary>'+(needsAttention(i)?'需关注 · ':'')+h(label)+' · 第 '+i.line+' 行'+(i.fromRun?' · 沿用 #'+i.fromRun:'')+'</summary>'+
      '<div class="claimBody">'+(!target||target.dataset.start!==target.dataset.end?'<p>'+rich(i.text)+'</p>':'')+checkFlags(i)+
      i.records.map(x=>'<strong>'+h(x.actor+' · '+x.verdict)+'</strong><p>'+h(x.reason)+'</p>'+auditRefs(x.refs,true,r)+(x.suggestion?'<p class="advice">'+h(x.suggestion)+'</p>':'')).join('')+
      peerView(i,r)+(!last?'<small>候选页 · 未核实</small>'+auditRefs(i.candidates,true,r):'')+
      btn('核对与修改','openReadingClaim('+i.line+')')+(needsAttention(i)&&issues.length>1?btn('下一处需关注','nextIssue()'):'')+'</div>'
    if(inferred(i)){el.classList.add('inference');el.querySelector('summary').textContent='AI 推断 · 第 '+i.line+' 行'}
    if(i.peer)el.querySelector('summary').insertAdjacentHTML('beforeend',' '+peerBadge(i))
    if(target?.tagName==='TR'){
      const extra=document.createElement('tr')
      extra.className='auditRow'
      const cell=document.createElement('td')
      cell.colSpan=target.cells.length
      cell.append(el)
      extra.append(cell)
      target.after(extra)
    }
    else if(target)target.after(el)
    else article.append(el)
  }
  if(inline){
    article.querySelectorAll('.claimAudit button').forEach(b=>b.remove())
    return article.innerHTML
  }
  return displayModes()+bar+article.outerHTML
}
function nextIssue(){
  const all=[...$('panel').querySelectorAll('.claimAudit.priority:not(.inference)')]
  all.sort((a,b)=>Number(a.dataset.rank)-Number(b.dataset.rank))
  const next=all[(all.findIndex(x=>x.open)+1)%all.length]
  if(!next)return
  all.forEach(x=>x.open=x===next)
  next.hidden=false
  revealClaim(next)
  next.scrollIntoView({block:'center'})
  next.querySelector('summary').focus({preventScroll:true})
}
function openReadingClaim(line){
  auditRun=readingRun
  inspectAudit(line,true)
}
async function backToReading(line){
  const [kind,id]=readingRun.doc.split(':')
  if(kind==='review')await viewOutput(+id)
  else if(kind==='analysis')await deepCard(+id)
  else await readDoc(+id,kind)
  const el=$('claim-'+line)
  if(el){el.hidden=false;revealClaim(el);el.open=true;el.scrollIntoView({block:'center'})}
}
