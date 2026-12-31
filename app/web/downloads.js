// Local queue only. Rendering this screen never visits a publisher.
const dlNames={held:'批次暂停',queued:'排队中',running:'获取中',done:'已归档',no_doi:'缺 DOI',review:'待核对',institution:'机构辅助',failed:'失败',waiting:'暂缓',skipped:'已跳过',cancelled:'已取消'}
const DL_PAGE_SIZES=[10,20,50,100],DL_DEFAULT_PAGE_SIZE=50
let dlFilter={offset:0,state:'',batch:'',q:''},dlSeq=0,dlData
function dlPageSize(){
  const size=Number(localStorage.getItem('pageSize.download'))
  return DL_PAGE_SIZES.includes(size)?size:DL_DEFAULT_PAGE_SIZE
}
function dlSetPageSize(value){
  const size=Number(value)
  if(!DL_PAGE_SIZES.includes(size))return
  localStorage.setItem('pageSize.download',String(size))
  dlFind(dlFilter.state,0)
}
const dlTime=t=>t?new Date(t*1000).toLocaleString():'—'
function dlView(){
  queueMicrotask(dlRefresh)
  return '<div id="dlRoot">'+empty('读取本地队列…')+'</div>'
}
async function dlRun(action,a){
  const x=await api('download-'+action,a)
  if(V===15)await dlRefresh()
  toast(x.changed!=null?'已更新 '+x.changed+' 项，已有全文、重复任务或缺 DOI 自动跳过':x.added!=null?'已登记 '+x.added+' 项':'已保存')
}
async function dlSelected(){
  if(!chosen.size)return toast('请先选择文献')
  await dlRun('queue',{ids:[...chosen]})
  go(15)
}
function dlFind(state='',offset=0){
  dlFilter={state,offset,batch:$('dlBatch').value,q:$('dlQ').value.trim()}
  dlRefresh()
}
function dlPage(page){
  const size=dlPageSize(),pages=Math.max(1,Math.ceil((dlData?.count||0)/size))
  const chosen=Math.max(1,Math.min(pages,Math.floor(+page)||1))
  dlFind(dlFilter.state,(chosen-1)*size)
}
async function dlHistory(){
  let x=await api('download-plan',{})
  if(confirm('仅初始化一次。将排入 '+x.pending+' 篇尚未处理的 DOI，缺 DOI 的记录仅做标记。后台会自动向公开索引及 PyPaperRetriever 查询并尝试下载。确认启动？'))
    await dlRun('history',{confirm:true})
}
async function dlLog(id){
  let x=await api('download-log',{id})
  const candidates=await api('download-candidates',{id})
  const versions={publishedVersion:'正式版',acceptedVersion:'作者接收稿',submittedVersion:'预印本'}
  const hints=candidates.map(c=>'<div class="item">'+h(versions[c.version]||'未知版本')+' · '+h(c.reason)+' · '+h(c.license||'许可未标注')+'<br><span style="overflow-wrap:anywhere">'+h(c.url)+'</span></div>').join('')
  panel(frame('P'+String(id).padStart(6,'0')+' · 最近尝试',(hints?'<h3>开放线索（不计入归档）</h3>'+hints+'<h3>核验与请求</h3>':'')+lines(x.map(r=>'<div class="item">'+h(dlTime(r.at))+'　'+h(r.source)+'　'+h(r.result)+'</div>'))))
}
function dlSettings(){
  const d=dlData
  const list=o=>Object.entries(o).map(([k,v])=>'<div class="item">'+h(k)+'　'+h(v)+'</div>').join('')
  panel(frame('来源与策略', '<p>仅使用无计费凭证的公开接口。机构订阅只提供手动入口。每日上限包含 PDF 请求和跳转，非成功篇数。</p>'+
  '<div class="row"><label>每日 PDF 请求 <input id="dlLimit" type="number" min="1" max="'+(d.maxLimit||100)+'" value="'+d.limit+'"></label>'+
  '<label><input type="checkbox" id="dlAuto" '+(d.auto?'checked':'')+'>自动处理新增 DOI</label>'+
  '<label><input type="checkbox" id="dlDue" '+(d.recheck?'checked':'')+'>到期复查开放来源</label>'+
  btn('保存','dlSave()','primary')+'</div>'+
  '<p>每日按本机日期重置，未完成任务保留。建议先用 100 次观察，再按来源限制调整。</p>'+
  '<p>开放线索来自匿名 OpenAlex 与 PyPaperRetriever 的 Crossref 发现；不收集联系邮箱，机构订阅只提供手动入口。</p>'+
  '<p>所有公开查询均不使用账号、API Key 或个人联系邮箱。</p>'+
  d.blocks.map((b,i)=>'<p>'+h(b.host)+' · '+h(b.reason)+' '+(b.until_at?'至 '+dlTime(b.until_at):btn('核实后恢复','dlUnblock('+i+')'))+'</p>').join('')+
  block('来源记录',lines(d.stats.map(x=>'<div class="item">'+h(x.source)+' · 尝试 '+x.n+' · 归档 '+x.ok+'</div>')))+
  '<details><summary>允许的 PDF 主机</summary>'+h(d.hosts.join(' · '))+'</details>'+
  '<details><summary>DOI 前缀与平台</summary>'+list(d.rules.publishers)+'</details>'+
  '<details><summary>期刊路由提示 · 不代表下载授权</summary>'+list(d.rules.journals)+'</details>'))
}
async function dlSave(){
  const opts={limit:Number($('dlLimit').value),auto:$('dlAuto').checked,recheck:$('dlDue').checked}
  await dlRun('settings',opts)
  $('panel').close()
}
async function dlUnblock(i){
  if(!confirm('仅在已确认该来源允许匿名免费访问后恢复。'))return
  await dlRun('settings',{unblock:dlData.blocks[i].host})
  dlSettings()
}
async function dlLoadPage(f,size,seq){
  let d=await api('download-status',f)
  if(seq!==dlSeq)return null
  if(size>50&&f.offset+50<d.count){
    const more=await api('download-status',{...f,offset:f.offset+50})
    if(seq!==dlSeq)return null
    d.items=d.items.concat(more.items||[])
  }
  d.items=(d.items||[]).slice(0,size)
  return d
}
async function dlRefresh(){
  let seq=++dlSeq,f={...dlFilter},size=dlPageSize(),d=await dlLoadPage(f,size,seq)
  if(!d)return
  if(d.count&&f.offset>=d.count){
    f.offset=Math.max(0,Math.floor((d.count-1)/size)*size)
    d=await dlLoadPage(f,size,seq)
    if(!d)return
  }
  dlFilter.offset=f.offset
  if(!$('dlRoot'))return
  dlData=d
  $('dlRoot').innerHTML=downloadHome(d,f)
}
async function dlDetail(id){await load();detail(id)}
function dlCanAutoRefresh(){
  if(!$('dlRoot')||document.hidden||$('panel').open||$('dlQ')?.value!==dlFilter.q||$('dlBatch')?.value!==dlFilter.batch||$('dlRoot').querySelector('details[open]'))return false
  const a=document.activeElement
  return !(a&&$('dlRoot').contains(a)&&/^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName))
}
setInterval(()=>{if(dlCanAutoRefresh())dlRefresh()},3000)
document.addEventListener('visibilitychange',()=>{if(dlCanAutoRefresh())dlRefresh()})

async function dlSingle(id){
  $('panel').close()
  await dlRun('queue',{id})
  dlFilter={offset:0,state:'',batch:'',q:'P'+String(id).padStart(6,'0')}
  go(15)
}
function dlBatchOp(op){
  const name=dlFilter.batch
  const limit=dlData?.retryBatch||5
  if(name&&confirm((op==='retry'?'每次最多重排 '+limit+' 篇失败项；':'')+'操作范围为整个批次「'+name+'」，不限于本页或搜索结果。继续？'))
    (async()=>{
      const x=await api('download-batch',{name,op})
      toast(op==='retry'?'已重排 '+x.changed+' 篇失败项，可再次点击继续':'已更新 '+x.changed+' 项')
      if(V===15)await dlRefresh()
    })()
}
async function dlVerify(id){
  const x=await api('download-verify',{id})
  const title=x.state==='verified'?'核验通过':'待核对'
  panel(frame('P'+String(id).padStart(6,'0')+' · '+title,'<p>'+h(x.reason)+'</p>'+(x.sha?'<small>SHA-256</small><p style="overflow-wrap:anywhere">'+h(x.sha)+'</p>':'')+'<p class="sub">本次检查不修改文件或阅读记录。</p>'))
}
async function dlFilename(){
  const filename=prompt('输入本地题录对应的 PDF 文件名，如 P000152_2024.pdf。只在本地匹配，不上传文件名。')
  if(!filename)return
  const x=await api('download-resolve',{filename:filename.trim()})
  if(!x.doi)return toast('匹配记录缺少 DOI，请先补充')
  if(confirm('P'+String(x.id).padStart(6,'0')+' · '+x.title+'\n'+x.doi+'\n确认获取此篇开放全文？'))await dlSingle(x.id)
}

async function dlDuplicates(){
  panel('<div id="duplicateResult">正在只读检查 PDF、总结、图表笔记和深度分析…</div>')
  const root=$('duplicateResult')
  const x=await api('download-duplicates',{})
  if(!root.isConnected)return
  root.innerHTML=frame('重复文件检查 · '+x.issues.length+' 组待核对',
    '<p>已检查 '+x.pdfs+' 份 PDF、'+x.folders+' 个笔记目录、'+x.documents+' 份研究文档。保留收件原件 '+x.retained+' 组，未确定 DOI 的 PDF '+x.unidentified+' 份。</p>'+
    '<p class="sub">按文件指纹、DOI 和标准文件名检查。不会删除、合并或替换文件。</p>'+
    (x.issues.length?lines(x.issues.map(i=>'<div class="item">'+chip(i.kind)+' '+h(i.reason)+'<pre>'+h(i.paths.join('\n'))+'</pre></div>')):empty('未发现重复或冲突')))
}
