// Read-only search-level tracking over existing import records. No model calls or new storage.
let trackQueryText='',trackMembershipMap=null,trackMembershipSig='',trackMembershipPromise=null
const trackSourceOf=b=>{
  const file=String(b.file||'')
  if(file.startsWith('wos导出/')||/^wos/i.test(file))return 'WoS'
  if(file==='Crossref')return 'Crossref'
  return '文件导入'
}
const trackField=(query,name)=>{
  const m=String(query||'').match(new RegExp(name+'：([^；]+)'))
  return m?m[1].trim():''
}
const trackFileName=b=>String(b.file||'').split('/').pop()
const trackSourceClass=s=>/^wos$/i.test(s)?'wos':/^crossref$/i.test(s)?'crossref':'other'
const trackSearchLabel=q=>/^distributed acoustic sensing$/i.test(q.trim())?'Distributed Acoustic Sensing（DAS）':q
const trackRecordSource=r=>{
  const s=String(r.source||'').toLowerCase()
  return s==='wos'?'WoS':s==='crossref'?'Crossref':r.source||'本地导入'
}
function trackBatchMeta(b){
  const raw=trackField(b.query,'检索式'),mode=raw.match(/^(.*?)（([^（）]*)）\s*$/)
  return {
    source:trackSourceOf(b),
    query:(mode?mode[1]:raw).trim(),
    mode:mode?mode[2].trim():'',
    database:trackField(b.query,'数据库')||'未记录数据库',
    date:trackField(b.query,'检索日期')||String(b.at||'').slice(0,10),
    filters:trackField(b.query,'筛选条件')||'未记录',
    reported:trackField(b.query,'查询结果')||'未记录',
    format:trackField(b.query,'导出格式')||''
  }
}
function trackingGroups(){
  const groups=new Map(),others=[]
  for(const batch of D.rks.batches){
    const meta=trackBatchMeta(batch)
    if(meta.source==='WoS'&&meta.query){
      const key=meta.database+'\u0000'+meta.query
      let group=groups.get(key)
      if(!group){
        group={key,query:meta.query,label:trackSearchLabel(meta.query),database:meta.database,modes:new Set(),filters:new Set(),dates:new Set(),reported:new Set(),batches:[]}
        groups.set(key,group)
      }
      group.batches.push(Object.assign({},batch,{_meta:meta}))
      if(meta.mode)group.modes.add(meta.mode)
      if(meta.filters)group.filters.add(meta.filters)
      if(meta.date)group.dates.add(meta.date)
      if(meta.reported)group.reported.add(meta.reported)
    }else others.push(Object.assign({},batch,{_meta:meta}))
  }
  const list=[...groups.values()]
  list.forEach((group,index)=>{
    group.index=index
    group.batches.sort((a,b)=>b.id-a.id)
    group.latest=group.batches[0]
  })
  list.sort((a,b)=>b.latest.id-a.latest.id).forEach((group,index)=>group.index=index)
  others.sort((a,b)=>b.id-a.id)
  return {groups:list,others}
}
function trackMembershipSignature(){
  return D.rks.batches.map(b=>b.id).sort((a,b)=>a-b).join(',')
}
function trackCurrentMap(){
  return trackMembershipSig===trackMembershipSignature()?trackMembershipMap:null
}
function trackLoadMemberships(){
  const sig=trackMembershipSignature(),ids=D.rks.batches.map(b=>b.id)
  if(trackMembershipSig===sig&&trackMembershipMap)return Promise.resolve(trackMembershipMap)
  if(trackMembershipPromise)return trackMembershipPromise
  trackMembershipPromise=Promise.all(ids.map(id=>wb('members',{id}).catch(()=>[]))).then(lists=>{
    const map={}
    ids.forEach((id,index)=>map[id]=lists[index]||[])
    if(trackMembershipSignature()===sig){
      trackMembershipMap=map
      trackMembershipSig=sig
    }
    return map
  }).finally(()=>{
    trackMembershipPromise=null
    if(V===16)render()
  })
  return trackMembershipPromise
}
function trackGroupIds(group,map=trackCurrentMap()){
  if(!map)return null
  const ids=new Set()
  for(const batch of group.batches)for(const id of map[batch.id]||[])ids.add(id)
  return [...ids]
}
function trackingFilter(){
  trackQueryText=$('trackSearch')?.value.trim()||''
  render()
}
function trackingResetFilter(){
  trackQueryText=''
  render()
}
function trackingCounts(b){
  return `<span>原始 <b>${flowNum(b.total)}</b></span><span>新增 <b>${flowNum(b.added)}</b></span><span>补空 <b>${flowNum(b.filled)}</b></span><span>待确认 <b>${flowNum(b.pending)}</b></span>`
}
function trackingSearchPrompt(index){
  const group=trackingGroups().groups[index]
  if(!group)return ''
  const ids=group.batches.map(b=>'B'+b.id).join('、')
  const dates=[...group.dates].sort(),dated=dates.length>1?dates[0]+' 至 '+dates.at(-1):(dates[0]||'未记录')
  const count=trackGroupIds(group)?.length
  return '$research-library 请把检索“'+group.query+'”（'+group.database+'，检索日期 '+dated+'）作为一个完整的追踪单元来更新，不要把各个导入文件批次拆成多次任务。当前该检索关联导入批次：'+ids+'，'+(count!=null?'覆盖 '+count+' 篇去重文献':'已有导入批次 ')+'。请先核对本地检索记录、这些批次和当前文献；如果我刚把新导出的 WoS 文件放入 wos导出，请先确认文件属于同一检索，再做查重、补空、引用和待确认项核对。汇总整个检索的新增、补空、待确认、引用变化和缺少全文情况；保留已有 PDF、笔记、个人阅读与人工判断，只补空、不覆盖、不自动下载。不要新建追踪表，也不要按单个 B 批次分别汇报或重复处理。'
}
function trackingPaper(r){
  const source=trackRecordSource(r)
  return `<div class="item trackingPaper">
    ${btn(h(r.title||r.doi||paperID(r.id)),'detail('+r.id+')','link name')}${scoreBadge(r)}
    <div class="muted">${paperID(r.id)} · ${h([r.year,r.journal,r.doc_type].filter(Boolean).join(' · ')||'基础题录待补充')}</div>
    <div class="trackPaperMeta">
      <span class="trackSource ${trackSourceClass(source)}">${h(source)}</span>
      ${r.wos_id?chip('WoS '+r.wos_id,true):''}
      ${r.pdf_path?chip('PDF'):chip('无 PDF',true)}
      ${chip('阅读 '+r.stage,true)}
      ${r.added_at?chip('入库 '+r.added_at.slice(0,10),true):''}
    </div>
    ${docActions(r)}
  </div>`
}
function trackShowMembers(title,subtitle,ids,key){
  const rows=ids.map(id=>R[id]).filter(Boolean)
  panel('<div class="trackModal"><div class="spread"><div><h2>'+h(title)+'</h2><p class="sub">'+h(subtitle)+'</p></div></div><div id="trackModalBody"></div></div>')
  $('panel').classList.add('wide')
  const draw=()=>{
    const root=$('trackModalBody')
    if(root)root.innerHTML=rows.length?paged('trackingModal',rows,key,part=>lines(part.map(trackingPaper)),draw):empty('这一组暂时没有可显示的文献。')
  }
  draw()
}
async function trackingOpenBatch(id){
  const batch=D.rks.batches.find(b=>b.id===id)
  if(!batch)return
  await trackLoadMemberships()
  const map=trackCurrentMap(),ids=(map&&map[id])||[]
  const row=D.rks.batches.find(b=>b.id===id),label='B'+id+(row?' · '+trackFileName(row):'')
  trackShowMembers(label,'原始 '+flowNum(batch.total)+' · 新增 '+flowNum(batch.added)+' · 补空 '+flowNum(batch.filled)+' · 待确认 '+flowNum(batch.pending),ids,'batch-'+id)
}
async function trackingOpenGroup(index){
  const group=trackingGroups().groups[index]
  if(!group)return
  await trackLoadMemberships()
  const ids=trackGroupIds(group)||[]
  trackShowMembers(group.label,'当前检索的关联文献 · '+flowNum(ids.length)+' 篇 · '+group.batches.length+' 个导入批次',ids,'group-'+group.key)
}
function trackBatchRow(b){
  const latest=b.id===b._latestId
  return `<div class="trackBatchRow" data-batch="${b.id}">
    <div class="trackBatchMain"><strong>B${b.id}</strong>${latest?'<span class="trackSource other">最近导入</span>':''}<span class="trackFile">${h(trackFileName(b))}</span><small>${h(b.at)}</small></div>
    <div class="trackBatchCounts">${trackingCounts(b)}</div>
    <div class="trackBatchActions">${btn('查看本批文献','trackingOpenBatch('+b.id+')')}</div>
  </div>`
}
function trackBatchListHtml(group){
  group.batches.forEach(b=>b._latestId=group.latest.id)
  const draw=()=>drawTrackingBatches(group.index)
  return paged('trackingBatches-'+group.index,group.batches,group.key+'|'+group.latest.id+'|'+group.batches.length,part=>part.map(trackBatchRow).join(''),draw)
}
function drawTrackingBatches(index){
  const root=$('trackingBatches-'+index),group=trackingGroups().groups[index]
  if(!root||!group)return
  root.innerHTML=trackBatchListHtml(group)
}
function trackingOthersHtml(others){
  return paged('trackingOthers',others,others.map(b=>b.id).join(','),part=>part.map(trackOtherRow).join(''),()=>drawTrackingOthers())
}
function drawTrackingOthers(){
  const root=$('trackingOthers')
  if(root)root.innerHTML=trackingOthersHtml(trackingGroups().others)
}
function trackingSearchCard(group){
  const latest=group.latest,ids=trackGroupIds(group)
  group.batches.forEach(b=>b._latestId=latest.id)
  const dates=[...group.dates].sort(),dated=dates.length>1?dates[0]+' 至 '+dates.at(-1):(dates[0]||'未记录')
  const filters=[...group.filters].join(' / ')||'未记录',modes=[...group.modes].join(' / ')||'未记录'
  return `<article class="trackSearchCard">
    <div class="trackSearchHead"><div><span class="trackSource wos">WoS 检索</span><h2>${h(group.label)}</h2><small>${h(group.database)} · ${flowNum(group.batches.length)} 个导入批次</small></div>
      <div class="trackSearchStat"><strong>${ids?flowNum(ids.length):'读取中'}<small> 篇去重文献</small></strong><span>最近导入 B${latest.id} · ${h(latest.at)}</span></div>
    </div>
    <div class="trackFacts">
      <div><span>数据库</span><b>${h(group.database)}</b></div>
      <div><span>检索式</span><b>${h(group.query)}</b></div>
      <div><span>检索方式</span><b>${h(modes)}</b></div>
      <div><span>检索日期</span><b>${h(dated)}</b></div>
      <div><span>筛选条件</span><b>${h(filters)}</b></div>
      <div><span>WoS 查询结果</span><b>${h(latest._meta.reported)}</b></div>
    </div>
    <div class="trackSearchActions">${btn('查看该检索全部文献','trackingOpenGroup('+group.index+')','primary')}${btn('复制检索更新指令',"copyInstruction(trackingSearchPrompt("+group.index+"))")}</div>
    <p class="trackSearchHint">追踪和 AI 更新的最小单元是这套检索。各批次文件只作来源明细，不再逐批生成更新指令。</p>
    <div class="trackCurrentBatch" data-batch="${latest.id}">
      <div class="spread"><div><span class="trackSource other">最近导入批次</span><strong>B${latest.id}</strong><span class="trackFile">${h(trackFileName(latest))}</span></div><div class="row"><small>${h(latest.at)}</small>${btn('查看本批文献','trackingOpenBatch('+latest.id+')')}</div></div>
      <div class="trackBatchCounts">${trackingCounts(latest)}<span>待核查合计 <b>${flowNum(group.batches.reduce((n,b)=>n+b.pending,0))}</b></span></div>
    </div>
    <details class="trackBatchGroup"><summary>全部导入批次与内容 · ${flowNum(group.batches.length)} 个文件批次</summary><div class="trackBatchList" id="trackingBatches-${group.index}">${trackBatchListHtml(group)}</div></details>
  </article>`
}
function trackOtherRow(b){
  return `<div class="trackBatchRow" data-batch="${b.id}"><div class="trackBatchMain"><strong>B${b.id}</strong><span class="trackFile">${h(trackFileName(b))}</span><small>${h(b.at)}</small></div><div class="trackBatchCounts">${trackingCounts(b)}</div><div class="trackBatchActions">${btn('查看本批文献','trackingOpenBatch('+b.id+')')}</div></div>`
}
function trackingHome(){
  const {groups,others}=trackingGroups()
  const map=trackCurrentMap()
  const allIds=new Set()
  if(map)for(const group of groups)for(const id of trackGroupIds(group,map)||[])allIds.add(id)
  const matched=groups.filter(g=>!trackQueryText||[g.query,g.database,g.label,...g.modes].join(' ').toLowerCase().includes(trackQueryText.toLowerCase()))
  const latestDate=[...new Set(groups.flatMap(g=>[...g.dates]))].sort().at(-1)||'—'
  const searchBatches=groups.reduce((n,g)=>n+g.batches.length,0)
  const stats=[
    ['检索主题',groups.length,'按检索式合并'],
    ['覆盖文献',map?flowNum(allIds.size):'读取中','各检索去重'],
    ['导入批次',searchBatches,'检索来源文件'],
    ['最近检索',latestDate,'按检索日期']
  ]
  queueMicrotask(()=>{if(D.rks.batches.length)trackLoadMemberships()})
  return `<div class="flow trackingHome">
    <section class="flowCard flowOverview">
      <div class="spread"><div><h2>检索追踪</h2><small>以检索式为一个追踪单元，查看来源记录、文献和导入批次；文件批次只是来源明细。</small></div>${btn('刷新数据','load()','link')}</div>
      <div class="flowStats">${stats.map(([name,n,note])=>`<div class="flowStat"><span>${name}</span><strong>${n}</strong><small>${note}</small></div>`).join('')}</div>
      <p class="trackNote">这里只读展示已有导入数据；AI 指令按整个检索复制到 Codex，页面不访问 WoS、不自动调用模型。</p>
    </section>
    <section class="flowCard">
      <div class="spread"><h2>检索主题 <small>${flowNum(groups.length)} 个</small></h2></div>
      <div class="trackFilters"><label class="trackSearch">${flowIcon('search')}<input id="trackSearch" type="search" aria-label="筛选检索主题" placeholder="检索式、数据库或检索名称" value="${h(trackQueryText)}" onkeydown="if(event.key==='Enter'){event.preventDefault();trackingFilter()}"></label>${trackQueryText?btn('重置','trackingResetFilter()','link'):''}</div>
      ${matched.length?matched.map(trackingSearchCard).join(''):empty('没有符合条件的检索主题')}
    </section>
    ${others.length?`<section class="flowCard"><div class="spread"><h2>其他导入 <small>${flowNum(others.length)} 个批次</small></h2></div><p class="trackNote">这些导入没有可识别的检索式，不归入上面的最小检索单元；仍可查看各自的文献。</p><div id="trackingOthers">${trackingOthersHtml(others)}</div></section>`:''}
  </div>`
}
