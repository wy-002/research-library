// One pager per result set. Keep selection and export scoped to the full filtered set.
const pageState = new Map()
function paged(key,rows,signature,draw,refresh=render) {
  const size=Number(localStorage.getItem('pageSize.'+key))||20
  const prior=pageState.get(key),pages=Math.max(1,Math.ceil(rows.length/size))
  const page=Math.min(pages,prior?.signature===signature?prior.page:1)
  pageState.set(key,{signature,page,refresh})
  const start=(page-1)*size
  const content=draw(rows.slice(start,start+size))
  if(!rows.length)return content
  const change="movePage('"+key+"',"
  const step=(label,dest)=>'<button '+(dest===page?'disabled':'')+' onclick="'+change+dest+')">'+label+'</button>'
  const nav='<div class="pager" data-list="'+key+'"><span>'+(start+1)+'–'+Math.min(rows.length,start+size)+' / '+rows.length+'</span><label>每页 <select aria-label="每页数量" onchange="'+change+'1,this.value)">'+[10,20,50,100].map(n=>'<option '+(n===size?'selected':'')+'>'+n+'</option>').join('')+'</select></label>'+
    step('首页',1)+step('上一页',Math.max(1,page-1))+'<label>第 <input type="number" aria-label="跳转页码" min="1" max="'+pages+'" value="'+page+'" onchange="'+change+'this.value)" onkeydown="if(event.key===\'Enter\')this.blur()"> / '+pages+' 页</label>'+step('下一页',Math.min(page+1,pages))+step('末页',pages)+'</div>'
  return nav+content+(pages>1?nav:'')
}
function movePage(key,n,size){
  const state=pageState.get(key)
  if(size)localStorage.setItem('pageSize.'+key,size)
  state.page=Math.max(1,Math.floor(+n)||1)
  state.refresh()
  document.querySelector('[data-list="'+key+'"]')?.scrollIntoView({block:'start'})
}
function rich(s){
  return h(String(s??'').replace(/<a\s+id=["'](?:fig|table)\d+[a-z]?["']\s*><\/a>/gi,'').replace(/(?:\\\*){2}([^\n*]+?)(?:\\\*){2}/g,'**$1**').replace(/\*{3,}/g,'**')).replace(/\*\*([^*\n]+)\*\*/g,'<b>$1</b>')
}
function taskRow(j){
  let d
  try{d=JSON.parse(j.details)}catch{d=j.details}
  const rows=Array.isArray(d)?d:(d?.errors||[])
  const i='job'+j.id
  const count=Array.isArray(d)?d.length+' 个文件':(d?.received!=null?'收到 '+d.received+' 条 · ':'')+(rows.length?rows.length+' 项待查':'')
  const list=()=>paged(i,rows,'',part=>'<table class="jobTable"><thead><tr><th>文件或编号</th><th>处理结果</th></tr></thead><tbody>'+part.map(v=>{
    const [name,result]=Array.isArray(v)?v:['—',v]
    return '<tr><td>'+h(name)+'</td><td>'+h(typeof result==='object'?JSON.stringify(result):result)+'</td></tr>'
  }).join('')+'</tbody></table>',()=>{$(i).innerHTML=list()})
  const result=rows.length?list():Array.isArray(d)?'未发现新增文件':typeof d==='string'?h(d):''
  const stats=d && typeof d==='object'&&!Array.isArray(d)?Object.entries(d).filter(([k])=>!['errors','received'].includes(k)).map(([k,v])=>'<p>'+h(({added:'新增',filled:'补全',total:'总数',pending:'待确认',batch:'批次',error:'错误',updated:'更新'})[k]||k)+'　'+h(typeof v==='object'?JSON.stringify(v):v)+'</p>').join(''):''
  return '<details class="item job"><summary>'+tag(j.state,j.state==='完成'?'teal':'orange')+' '+h(j.kind)+'　'+h(count)+'　<small>'+h(j.at)+'</small></summary>'+stats+'<div id="'+i+'">'+result+'</div><details><summary>原始返回</summary><pre>'+h(j.details)+'</pre></details></details>'
}
function canBuild(r){
  return Boolean(r.pdf_path) && r.pdfReady!==false
}
function pdfNotice(r){
  return '<div class="pdfNotice" role="status">'+(r.pdf_path?'本地 PDF 缺失或异常，请重新关联可读文件。':'尚未关联本地 PDF。')+' 可预览模板，关联原文后才能建立或补齐框架。</div>'
}
function templates(id,only=null){
  const r=R[id],docs=filesFor(id)
  const options=[['summary','全文分析'],['note','图表笔记'],['analysis','深度分析']]
  if(only)return !canBuild(r)?pdfNotice(r):btn("建立"+readingLabels[only]+"框架","createFiles("+id+",'"+only+"')","primary")
  const missing=options.filter(([k])=>!docs[k])
  if(!canBuild(r))return pdfNotice(r)
  if(!missing.length)return ''
  return '<div class="setup">'+rowOf(...options.map(([k,name])=>docs[k]?tag(name+'已建'):'<label><input type="checkbox" name="framework" value="'+k+'" checked> '+name+'</label>'))+
   '<small>尚未建立的文档默认全选，可按需取消；仅建立勾选项，保留已有内容。</small>'+btn(r.note_folder?'补齐所选框架':'建立所选框架',"createFiles("+id+",'auto',this)",'primary')+'</div>'
}
function indexView(id,items,standalone=false){
 if(!items.length)return ''
 const rows=items.map(x=>'<div class="spread"><span class="indexLabel">'+tag(x.label,x.done?'teal':'gray')+' '+chip(x.done?'已整理':'未整理',true)+'</span><span>'+h(x.title||x.caption||'')+'</span><span>'+h(x.page?'PDF 第 '+(x.page)+' 页':'页码待核对')+'</span>'+btn(x.done?'读笔记':'去整理',"readDoc("+id+",'note','"+x.label.replace('表','table').replace('图','fig')+"')")+'</div>').join('')
 if(standalone)return '<div class="figureIndexList">'+rows+'</div>'
 return '<details class="indexView"><summary>全文图表索引 · '+items.length+' 项</summary>'+rows+'</details>'
}
function organizeDepth(mode='analysis'){
  const article=$('panel').querySelector('article')
  if(!article)return
  const notes=mode==='note',level=notes?'H3':'H2'
  article.classList.add('paperReading',mode)
  const headings=[...article.querySelectorAll(':scope > '+level)]
  if(!headings.length)return
  const tools=document.createElement('div')
  tools.className='row mb sectionTools'
  tools.innerHTML=tag(headings.length+(notes?' 项图表':' 个章节'),'blue')+btn('展开所有章节','expandDepth(true)')+btn('只看首节','expandDepth(false)')
  headings[0].before(tools)
  headings.forEach((heading,i)=>{
    const group=document.createElement('details')
    group.className='researchSection'
    group.open=mode!=='analysis'||i===0
    const title=document.createElement('summary')
    heading.before(group)
    group.append(title)
    const num=document.createElement('span')
    num.className='chapterNum'
    num.textContent=String(i+1).padStart(2,'0')
    title.append(num,heading)
    const body=document.createElement('div')
    body.className='sectionBody'
    group.append(body)
    while(group.nextElementSibling && ![level,'H2'].includes(group.nextElementSibling.tagName))body.append(group.nextElementSibling)
    const conflicts=group.querySelectorAll('.claimAudit[data-rank="0"],.claimAudit[data-rank="1"]').length
    if(conflicts)title.insertAdjacentHTML('beforeend',tag('优先核对 '+conflicts,'orange'))
  })
  article.querySelectorAll('table').forEach(table=>{
    const wrap=document.createElement('div')
    wrap.className='readingTable'
    table.before(wrap)
    wrap.append(table)
  })
}
function expandDepth(all){
  $('panel').querySelectorAll('.researchSection').forEach((el,i)=>el.open=all||i===0)
}
function revealClaim(el){
  const section=el.closest('.researchSection')
  if(section)section.open=true
}

function summaryOutline(r,depth=false){
 const kind=depth?'analysis':/review/i.test(r.doc_type)?'summary-review':'summary-article'
 const names=D.outlines?.[kind]||[]
 return block(depth?'深度分析框架':'全文分析框架 · '+(kind==='summary-review'?'综述':'研究论文'),'<div class="outlineGrid">'+names.map((s,i)=>'<div><span class="chapterNum">'+String(i+1).padStart(2,'0')+'</span>'+h(s)+'</div>').join('')+'</div>')
}

function verificationInstruction(){
 return '我授权本次采用双代理分工。主代理写作、同步和程序校验，不自行提交首审。有待核行时将各 doc 和 run 一次交给全新上下文的 source_verifier，按 skills/research-library/原文首审.md 对照 PDF、查找反例并用 audit-submit 登记证据。无法隔离时保留待核并给出新会话指令。'
}
function paperPrompt(id){
 const r=R[id]
 return '$research-library 请处理 '+paperID(id)+'（id:'+id+'）《'+r.title+'》'+(r.doi?' DOI '+r.doi:'')+'。'
}
function coreCommand(id){
 return paperPrompt(id)+'一次完成三项核心分析。先查重、核对本地 PDF 的题名和 DOI；缺原文或身份不符先报告，不编造。复用已有目录，缺框架时调用 create 补齐 index.md、summary.md、note.md、analysis.md。核对独立图表索引。按研究论文或综述模板写全文分析，在一句话总结后按模板写研究标签和方法标签，明确创新、基线、关键数据、单位与不足。按原文顺序精读支撑关键结论与边界的核心图表，注明取图方式。按六个维度完成深度分析，包含竞争解释、证据缺口和可推翻的最小验证方案。逐项标注 PDF 页码及图表编号，区分作者陈述与 AI 判断。保留有效内容、个人笔记、图片、阅读进度及人工复核。同步并校验，分别完成 summary:'+id+'、note:'+id+'、analysis:'+id+' 增量核读与提交，列出待人工确认事项。报告本次实际分工、复用数和未核范围。'+verificationInstruction()
}
function reviewedCommand(id){
 return coreCommand(id)+'我授权本次三项初审完成后，调用独立的 evidence_reviewer 子代理做重点二审。仅在可隔离上下文时执行，不继承写作历史。每份文档只交接 doc、run、scope=key，遵循 skills/research-library/独立核验.md，原样登记返回结果。若不支持隔离或子代理不可用，保留未二审状态并提供新会话指令。分歧只提示，不替我裁决。'
}
function jointAction(id){
 return '<section class="jointAction"><div class="spread"><div><b>三项核心分析</b><p>全文分析 · 核心图表 · 深度分析</p><small>默认双代理 · 分析代理撰写，核验代理对照原文并登记证据。二审可选。</small></div>'+btn('复制三项分析指令','copyInstruction(coreCommand('+id+'))','primary')+btn('复制含独立二审的指令','copyInstruction(reviewedCommand('+id+'))')+'</div><details><summary>查看指令 · 粘贴到 Codex 后执行，自动补齐缺失框架</summary><pre>'+h(coreCommand(id))+'</pre></details><details><summary>含独立二审 · 需额外模型用量，隔离不可用时转新会话</summary><pre>'+h(reviewedCommand(id))+'</pre></details></section>'
}
const depthModes=[
 ['完整六项分析','依照 templates/analysis.md 逐节分析科学问题本质、证据充分性、隐含假设、失效边界、验证缺口、候选问题与最小验证。先给核心判断，勿重复全文概述。'],
 ['验证缺口与假设','只更新证据充分性、隐含假设与前提、验证与研究缺口。逐一对照主张、关键前提和缺失对照，按影响排序。'],
 ['跨文献冲突与边界','只更新证据充分性与适用范围。按问题检索本地关联文献，注明 P 编号、独立性、工况、相反结论及可比性。材料不足时列出待查项。'],
 ['最小复现与证伪','只更新候选科学问题与最小验证方案。设计能区分两种竞争解释的对照、指标、可推翻的预测及不确定判据。']
]
function depthRequest(id,index=0){
 const [name,task]=depthModes[index]||depthModes[0]
 return paperPrompt(id)+'仅做深度分析（'+name+'）。核对本地 PDF，缺原文先报告。缺 analysis.md 时先建立深度分析模板。'+task+' 写入 analysis.md，保留其他章节及个人内容。区分原文、推断与待做实验，标注页码和图表。同步校验并提交 analysis:'+id+' 的增量复核，保留阅读进度。'+verificationInstruction()
}
function depthCommand(id){
 const text=depthRequest(id,$('depthMode').selectedIndex)
 $('depthText').textContent=text
 $('depthHint').textContent=depthModes[$('depthMode').selectedIndex][1]
}
function depthSkillUpdate(id){
 const index=$('skillDepthMode').selectedIndex
 $('skillDepthHint').textContent=depthModes[index][1]
 $('skillDepthText').textContent=depthRequest(id,index)
}
function depthControls(id){
 return '<section class="jointAction">'+rowOf('<label for="depthMode">运行方式</label>',select('depthMode',depthModes.map(x=>x[0]),depthModes[0][0],'depthCommand('+id+')'),btn('复制深度分析指令',"copyInstruction($('depthText').textContent)",'primary'))+'<p id="depthHint"></p><details><summary>查看 Codex 指令</summary><pre id="depthText"></pre></details></section>'
}
