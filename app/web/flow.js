// Shared import / acquisition views. All counts are read from the local service.
let importTab=0, doiDraft='', flowGeneration=0
const flowNum=n=>Number(n||0).toLocaleString('zh-CN')
const flowPaths={
  doi:'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
  folder:'M2 6V4h7l3 3h10v13H2V6ZM2 10h20',
  inbox:'M3 13l3-9h12l3 9v7H3zM3 13h5l2 3h4l2-3h5',
  check:'M4 12l5 5L20 6', scan:'M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5M3 12h18',
  pdf:'M5 3h9l5 5v13H5zM14 3v6h5M8 13h8M8 17h5',
  library:'M4 4v16M9 4v16M14 5l6 15',
  clock:'M12 7v5l4 2M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0',
  down:'M12 3v12M7 10l5 5 5-5M4 16v5h16v-5',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  chart:'M4 4v16h17M8 16v-5m5 5V5m5 11V9',
  copy:'M8 8h12v13H8zM15 5V3H3v12h2'
}
function flowIcon(key){
  return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${flowPaths[key]}"/></svg>`
}
function flowStatus(d){
  const stopped=d.paused||d.used>=d.limit||!d.auto
  const state=d.paused?'下载队列已暂停':d.used>=d.limit?'今日 PDF 请求已达上限':!d.auto?'新增 DOI 仅排队':'导入后自动获取开放全文'
  const text=d.paused?'恢复队列后继续处理。':d.used>=d.limit?'次日恢复请求，已排队任务保留。':!d.auto?'可在来源与策略中开启自动处理。':'新增或补齐 DOI 后自动尝试，已有 PDF 跳过。'
  return `<div class="flowState ${stopped?'warn':''}"><strong><i></i>${state}</strong><span>${text}</span></div>`
}
async function importState(){
  const gen=++flowGeneration
  try{
    const d=await api('download-status',{})
    if(gen!==flowGeneration||!$('autoImport'))return
    $('autoImport').classList.toggle('notice',d.paused||!d.auto||d.used>=d.limit)
    $('autoImport').innerHTML=flowStatus(d)+btn('下载队列 '+flowNum((d.states.queued||0)+(d.states.running||0))+' →','flowQueue()','link')
    for(const node of document.querySelectorAll('[data-import-batch]')){
      const b=d.batches.find(x=>x.batch==='导入 B'+node.dataset.importBatch)
      node.innerHTML=b?btn('已归档 '+b.done+' / '+b.n+' →','flowQueue('+Number(node.dataset.importBatch)+')','link'):'—'
    }
  }catch{if($('autoImport'))$('autoImport').textContent='未能读取下载状态，请刷新。'}
}
function flowQueue(id){
  dlFilter={offset:0,q:'',state:'',batch:id?'导入 B'+id:''}
  go(15)
}
function countDOIs(value){
  doiDraft=value
  $('doiCount').textContent=flowNum(value.trim()?value.trim().split(/\s+/).length:0)+' / 500'
}
async function submitDOIs(button){
  const text=$('doiList').value.trim()
  if(!text||text.split(/\s+/).length>500)return toast('请填写 1 至 500 个 DOI')
  button.disabled=true
  try{
    await queueRK('DOI',{text})
    if($('doiList')?.value.trim()===text){$('doiList').value='';countDOIs('')}
  }finally{button.disabled=false}
}
async function copyImportPath(path){
  try{await navigator.clipboard.writeText(path);toast('已复制相对路径 '+path)}
  catch{prompt('复制收件目录的相对路径',path)}
}
setInterval(()=>{if(V===12&&!document.hidden&&$('autoImport')&&!$('panel').open)importState()},20000)
function taskHome(w){
  queueMicrotask(()=>{if($('doiList')){countDOIs($('doiList').value);importState()}})
  const dirs=[['WoS 原始题录','wos导出'],['其他题录','inbox/metadata'],['原文 PDF','inbox/pdf']]
  return `<div class="flow">
    <div class="flowBanner" id="autoImport" aria-live="polite">正在读取自动下载设置…</div>
    <div class="flowSplit">
      <section class="flowCard flowEntry">
        <div class="flowHeading"><i>${flowIcon('doi')}</i><h2>按 DOI 收录</h2><small id="doiCount"></small></div>
        <textarea aria-label="每行一个 DOI" id="doiList" oninput="countDOIs(this.value)" placeholder="每行一个 DOI，也可以粘贴 DOI 链接&#10;例如 10.1371/journal.pone.0000308">${h(doiDraft)}</textarea>
        <div class="spread"><small>通过 Crossref 查询题录并查重</small><button class="primary" onclick="submitDOIs(this)">${flowIcon('down')} 查询并收录</button></div>
      </section>
      <section class="flowCard flowEntry">
        <div class="flowHeading"><i>${flowIcon('inbox')}</i><h2>文件收件箱</h2><small>自动检查</small></div>
        <div class="flowDirs">${dirs.map(([k,v])=>`<div>${flowIcon('folder')}${k}<button class="link" title="复制相对路径" onclick="copyImportPath('${v}')">${v} ${flowIcon('copy')}</button></div>`).join('')}</div>
        <div class="spread"><small>支持 TXT、CSV、TSV、Excel、RIS、BibTeX</small>${btn(flowIcon('scan')+' 立即扫描','scanRK()')}</div>
      </section>
    </div>
    <section class="flowCard flowActivity">
      <div class="flowTabs">${['导入历史','待确认','任务记录','引用更新','AI 任务'].map((v,i)=>btn(v+(i<2?' <em>'+flowNum(i?w.pending.length:w.batches.length)+'</em>':''),'importTab='+i+';drawActivity()',i===importTab?'current':'')).join('')}</div>
      <div id="activityBody">${activityBody(w)}</div>
    </section></div>`
}
function drawActivity(){
  document.querySelectorAll('.flowActivity .flowTabs button').forEach((b,i)=>b.classList.toggle('current',i===importTab))
  $('activityBody').innerHTML=activityBody(D.rks)
  importState()
}
function activityBody(w){
  if(importTab===1)return importPending(w)
  if(importTab===2)return paged('jobs',w.jobs,'',a=>lines(a.map(taskRow)),drawActivity)
  if(importTab===3)return block('引用更新',rowOf(btn('全部更新','updateOA([])'),btn('补查未返回 '+D.records.filter(x=>x.doi&&x.oa==null).length,'retryOA()'),btn('更新所选 '+chosen.size,'updateOA([...chosen],true)'),btn(w.schedule?'关闭自动更新':'开启自动更新','autoRK()'))+'<p>WoS 引用随导入更新。OpenAlex 每 6 小时检查，四星及以上每 3 天，其余每 7 天。未返回不记为零。此开关仅控制引用更新。</p>')
  if(importTab===4)return aiTasks(w)
  return `<div class="spread flowExport">${btn('刷新状态','load()')}<div class="row">导出全库 ${['csv','ris','json'].map(fmt=>`<a class="btn" href="/api/export?format=${fmt}">${fmt.toUpperCase()}</a>`).join('')}</div></div>`+
    (w.batches.length<=10?((key,a,s,draw)=>draw(a)):paged)('batches',w.batches,'',a=>a.length?`<div class="batchLine flowHead"><span>批次与来源</span><span>原始 / 新增 / 补空</span><span>待确认</span><span>全文进度</span><span>操作</span></div>`+a.map(b=>`<div class="batchLine">
      <div><strong>B${b.id}　${h(b.file)}</strong><small>${h(b.at)}</small>${b.query?'<p>'+h(b.query)+'</p>':''}</div>
      <div title="已有或其他 ${b.total-b.added-b.filled-b.pending}">${flowNum(b.total)}　/　<b>${flowNum(b.added)}</b>　/　${flowNum(b.filled)}</div>
      <span>${b.pending?btn(b.pending+' 待确认','importTab=1;drawActivity()','link'): '0'}</span>
      <span data-import-batch="${b.id}">—</span><div class="row">${btn('查看文献','batchView('+b.id+')','link')}${btn('记录检索式','queryRK('+b.id+')','link')}</div>
    </div>`).join(''):empty('暂无导入记录。提交 DOI 或将文件放入收件目录后，批次会显示在这里。'),drawActivity)
}


function flowTask(r){
  const cmd=(label,op)=>btn(label,"dlRun('"+op+"',{id:"+r.rid+"})")
  const link=r.doi&&/^10\.\d{4,9}\//.test(r.doi)?`<a class="btn" target="_blank" rel="noopener noreferrer" href="https://doi.org/${encodeURIComponent(r.doi).replace('%2F','/')}">手动访问 ↗</a>`:''
  const primary=r.pdf_path?btn('核验 PDF','dlVerify('+r.rid+')'):!r.doi?btn('查看题录','dlDetail('+r.rid+')'):r.state==='running'?cmd('取消','cancel'):r.state==='institution'?link:r.state==='queued'?cmd('置顶','retry'):cmd('重新获取','retry')
  const more=btn('详情','dlDetail('+r.rid+')')+btn('记录','dlLog('+r.rid+')')+
    (r.pdf_path||!r.doi?'':(r.state==='institution'?'':link)+(r.state==='running'?'':(r.state==='institution'?cmd('重新获取','retry'):'')+cmd('暂缓 30 天','defer')+cmd('跳过','skip')))
  const version={unknown:'版本未知',publishedVersion:'正式版',acceptedVersion:'接受稿',preprint:'预印本'}
  const meta=[paperID(r.rid),r.batch,r.doi,version[r.version]||r.version].filter(Boolean).join('  ·  ')
  const note=[r.reason,r.due&&r.state!=='running'?(r.state==='institution'?(dlData.recheck?'开放来源复查 ':'已停用复查 · 原定 '):r.state==='waiting'?'暂缓至 ':'重试时间 ')+dlTime(r.due):''].filter(Boolean).join(' · ')
  const paper=R?.[r.rid]
  return `<article class="flowTask">
    <div class="flowPaper"><div class="flowTitle">${btn(h(r.title||r.doi||paperID(r.rid)),'dlDetail('+r.rid+')','link')}${paper?scoreBadge(paper):''}</div><small>${h(meta)}</small>${note?'<small>'+h(note)+'</small>':''}</div>
    <span class="flowBadge ${h(r.state)}">${h(dlNames[r.state]||r.state)}</span>
    <div class="flowActions">${primary}<details><summary aria-label="更多操作 ${paperID(r.rid)}">•••</summary><div>${more}</div></details></div></article>`
}
document.addEventListener('click',e=>{
  for(const a of document.querySelectorAll('.flowActions details[open]'))if(!a.querySelector('summary').contains(e.target))a.open=false
})
function flowPager(count,offset){
  const size=dlPageSize(),pages=Math.max(1,Math.ceil(count/size)),page=Math.min(pages,Math.max(1,Math.floor(offset/size)+1))
  const start=(page-1)*size+1,end=Math.min(count,page*size)
  const nums=new Set([1,pages,page-1,page,page+1])
  if(page<=3)for(let n=2;n<=4;n++)nums.add(n)
  if(page>=pages-2)for(let n=pages-3;n<=pages-1;n++)nums.add(n)
  const ordered=[...nums].filter(n=>n>=1&&n<=pages).sort((a,b)=>a-b)
  let labels=''
  ordered.forEach((n,i)=>{
    if(i&&n>ordered[i-1]+1)labels+='<span class="pagerGap">…</span>'
    labels+=`<button ${n===page?'aria-current="page" disabled':'aria-label="第 '+n+' 页"'} onclick="dlPage(${n})">${n}</button>`
  })
  const step=(label,dest)=>`<button ${dest===page?'disabled':`aria-label="${label}"`} onclick="dlPage(${dest})">${label}</button>`
  return `<nav class="pager flowPager" aria-label="下载任务分页">
    <span>第 ${page} / ${pages} 页 · 第 ${start}–${end} 条，共 ${count} 条</span>
    <label>每页 <select aria-label="每页显示条数" onchange="dlSetPageSize(this.value)">${DL_PAGE_SIZES.map(n=>`<option value="${n}" ${n===size?'selected':''}>${n}</option>`).join('')}</select> 条</label>
    ${step('首页',1)}${step('上一页',Math.max(1,page-1))}${labels}${step('下一页',Math.min(pages,page+1))}${step('末页',pages)}
    <label>前往 <input type="number" aria-label="跳转到下载任务页码" min="1" max="${pages}" value="${page}" onchange="dlPage(this.value)" onkeydown="if(event.key==='Enter')this.blur()"> / ${pages} 页</label>
  </nav>`
}
function downloadHome(d,f){
  const stat=(ic,name,n,note)=>`<div class="flowStat"><i>${flowIcon(ic)}</i><span>${name}</span><strong>${flowNum(n)}</strong><small>${note}</small></div>`
  const pct=d.total?(d.linked/d.total*100).toFixed(1):0
  const tabs=['','queued','running','done','review','institution','failed']
  const all=Object.values(d.states).reduce((n,i)=>n+i,0)
  const more=Object.keys(dlNames).filter(k=>!tabs.includes(k))
  const selected=d.batches.find(b=>b.batch===f.batch)
  return `<div class="flow">
    <section class="flowCard flowOverview">
      <div class="spread">${flowStatus(d)}<div class="row"><span class="flowBadge done">零付费</span>
        ${btn(d.paused?'继续队列':'暂停全部',"dlRun('settings',{pause:"+!d.paused+"})")}${btn('来源与策略','dlSettings()')}</div></div>
      <div class="flowStats">
        ${stat('library','全库文献',d.total,'缺 DOI 且无全文 '+flowNum(d.missing)+' 篇')}
        ${stat('check','已关联 PDF',d.linked,'全文覆盖率 '+pct+'%')}
        ${stat('clock','待首次获取',d.pending,'有 DOI，尚未登记任务')}
        ${stat('down','今日 PDF 请求',d.used,'剩余 '+flowNum(Math.max(0,d.limit-d.used))+' / '+flowNum(d.limit)+' 次')}
      </div>
<div class="flowBottom">${btn('按文件名获取','dlFilename()','primary')}${d.maxLimit?btn('重复文件检查','dlDuplicates()'):''}${d.initialized?chip('历史已登记 '+d.initialized):btn('预览历史补齐','dlHistory()')}<small>下载的 PDF 保存到 inbox/pdf，后台自动核验、关联并删除源文件</small></div>
    </section>
    <section class="flowCard flowQueue">
      <div class="spread"><h2>下载任务 <small>${flowNum(d.count)} 条</small></h2>${btn('刷新','dlRefresh()','link')}</div>
      <div class="flowTabs">${tabs.map(k=>btn((dlNames[k]||'全部')+' <em>'+flowNum(k?d.states[k]:all)+'</em>',"dlFind('"+k+"')",k===f.state?'current':'')).join('')}
        <select aria-label="更多状态" onchange="dlFind(this.value)"><option value="">更多状态</option>${more.map(k=>`<option value="${k}" ${k===f.state?'selected':''}>${dlNames[k]} ${flowNum(d.states[k])}</option>`).join('')}</select></div>
      <div class="flowSearch"><label>${flowIcon('search')}<input id="dlQ" aria-label="搜索下载任务" type="search" placeholder="题名、P 编号或 DOI" value="${h(f.q)}" onkeydown="if(event.key==='Enter')dlFind(dlFilter.state)"></label>
        <select id="dlBatch" aria-label="下载批次" onchange="dlFind(dlFilter.state)"><option value="">全部批次</option>
        ${d.batches.map(b=>`<option value="${h(b.batch)}" ${b.batch===f.batch?'selected':''}>${h(b.batch)} · ${b.done}/${b.n}</option>`).join('')}</select>
        ${btn('筛选','dlFind(dlFilter.state)')}${f.q||f.state||f.batch?btn('重置','flowQueue()','link'):''}</div>
      ${selected?`<div class="flowBatch"><span>已归档 ${selected.done} / ${selected.n}</span><progress value="${selected.done}" max="${selected.n}"></progress>${btn('暂停此批排队任务',"dlBatchOp('pause')")+btn('恢复此批',"dlBatchOp('resume')")+btn('重试此批失败项',"dlBatchOp('retry')")}</div>`:''}
      ${d.items.length?d.items.map(flowTask).join(''):`<div class="flowEmpty"><i>${flowIcon('inbox')}</i><strong>${all?'没有符合条件的任务':'暂无下载任务'}</strong><span>${all?'切换状态或调整筛选条件。':'新导入的文献有 DOI 且缺少 PDF 时，会在这里排队。'}</span>${all?btn('清除筛选','flowQueue()','link'):btn('前往导入 →','go(12)','link')}</div>`}
      ${d.count?flowPager(d.count,f.offset):''}
    </section></div>`
}
