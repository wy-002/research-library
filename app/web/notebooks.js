// The document list is based on files actually present, independent of personal progress.
const filesFor=id=>D.documents?.[id]||{}
const hasNotes=r=>Boolean(filesFor(r.id).note)
const hasSummary=r=>Boolean(filesFor(r.id).summary?.written)
const edited=r=>Object.values(filesFor(r.id)).map(x=>x.updated).sort().at(-1)||''
const readingLabels={summary:'全文分析',note:'图表笔记',analysis:'深度分析'}
function breakResearchLabels(root){
  if(!root)return
  for(const p of root.querySelectorAll('p')){
    const strongs=[...p.querySelectorAll('strong')]
    const topic=strongs.find(x=>x.textContent.trim()==='研究标签')
    const method=strongs.find(x=>x.textContent.trim()==='方法标签')
    if(topic&&method&&method.previousSibling?.nodeName!=='BR')method.before(document.createElement('br'))
  }
}
function docActions(r,withDetails=false){
  const docs=filesFor(r.id)
  const actions=Object.entries(readingLabels).filter(([key])=>docs[key]?.written)
    .map(([key,label])=>btn(label,"readOnlyDoc("+r.id+",'"+key+"')")).join('')
  const details=withDetails?btn('文献详情','detail('+r.id+')','detailShortcut'):''
  return actions||details?'<div class="docActions row">'+actions+details+'</div>':''
}

function directoryFor(article){
  const headings=[...article.querySelectorAll('h2,h3,h4')].filter(el=>!el.closest('.claimAudit'))
  if(!headings.length)return null
  const menu=document.createElement('select')
  menu.setAttribute('aria-label','目录')
  menu.className='paperDirectory'
  menu.add(new Option('目录 · '+headings.length+' 项',''))
  headings.forEach((el,i)=>{
    const title=el.textContent.trim()
    menu.add(new Option((el.tagName==='H2'?'':'　')+title,i))
  })
  menu.onchange=()=>{
    if(menu.value==='')return
    const el=headings[Number(menu.value)]
    revealClaim(el)
    el.scrollIntoView({block:'start'})
    menu.value=''
  }
  return menu
}
function readerTools(viewer,id,file,doc){
  const bar=viewer.querySelector('.readBar'),article=viewer.querySelector('article')
  const tools=document.createElement('div')
  tools.className='readOptions'
  const menu=directoryFor(article)
  if(menu)tools.append(menu)
  const mode=document.createElement('select')
  mode.setAttribute('aria-label','阅读模式')
  for(const text of ['简洁阅读','标准阅读','复核模式'])mode.add(new Option(text))
  tools.append(mode)
  const hint=document.createElement('small')
  tools.append(hint)
  const records=[...article.querySelectorAll('.claimAudit')]
  mode.onchange=()=>{
    const n=mode.selectedIndex
    for(const el of records){
      el.hidden=n===0
      el.open=n===2
    }
    article.querySelectorAll('.auditRow').forEach(row=>row.hidden=n===0)
    hint.textContent=n===0?'':records.length?'复核记录 '+records.length+' 条，待核读 '+doc.audit.items.filter(x=>!x.records.length).length+' 条':'暂无复核记录'
  }
  mode.onchange()
  if(R[id].pdf_path)tools.insertAdjacentHTML('beforeend',pdfLink(id))
  for(const [label,action] of [['本地编辑',file],['打开文件夹','folder']]){
    const b=document.createElement('button')
    b.textContent=label
    b.onclick=async()=>{try{await openLocal(id,action)}catch(e){hint.textContent=e.message}}
    tools.append(b)
  }
  bar.append(tools)
  viewer.style.setProperty('--barHeight',bar.offsetHeight+'px')
  const obs=new ResizeObserver(()=>viewer.style.setProperty('--barHeight',bar.offsetHeight+'px'))
  obs.observe(bar)
  viewer.addEventListener('close',()=>obs.disconnect(),{once:true})
}
function editNav(id,key){
  const r=R[id],doc=filesFor(id)[key]
  return '<div class="row docTabs">'+btn('文献详情',"detail("+id+");switchDetail('work')")+
    '<b>'+readingLabels[key]+'</b>'+
    (r.pdf_path?pdfLink(id):'')+
    (doc?btn('本地编辑',"openLocal("+id+",'"+key+"')"):'')+
    (r.note_folder?btn('打开文件夹',"openLocal("+id+",'folder')"):'')+
    (doc?.written?btn('科研内容复核',"auditTarget('"+key+":"+id+"')"):'')+'</div>'
}
function addEditDirectory(){
  const article=$('panel').querySelector('article')
  if(!article)return
  const menu=directoryFor(article)
  if(menu)$('panel').querySelector('.docTabs').append(menu)
}
// Keep the underlying detail form and list intact while reading a single document.
async function readOnlyDoc(id,file){
  if($('paperReader')||!R[id]||!readingLabels[file])return
  const parent=$('panel'),fromDetail=parent.open,viewer=document.createElement('dialog')
  viewer.id='paperReader'
  viewer.className='reader'
  viewer.dataset.layout=savedLayout()
  viewer.setAttribute('aria-label',readingLabels[file])
  viewer.innerHTML='<div class="readBar"><button type="button" autofocus>← 返回</button><strong>'+readingLabels[file]+'</strong><div class="readControls"><select data-placement aria-label="展示位置" title="展示位置">'+windowLayouts.map(mode=>'<option>'+mode+'</option>').join('')+'</select><button type="button">关闭 ×</button></div></div>'+
    '<article aria-busy="true">加载中…</article>'
  const picker=viewer.querySelector('select')
  picker.value=viewer.dataset.layout
  picker.onchange=()=>placePanel(picker.value)
  const [back,close]=viewer.querySelectorAll('button')
  function exit(all){
    parent.classList.remove('behindReader')
    viewer.close()
    viewer.remove()
    if(all && fromDetail)parent.close()
  }
  back.onclick=()=>exit(false)
  close.onclick=()=>exit(true)
  viewer.oncancel=e=>{e.preventDefault();exit(false)}
  document.body.append(viewer)
  viewer.showModal()
  if(fromDetail)parent.classList.add('behindReader')
  const article=viewer.querySelector('article')
  try{
    if(!filesFor(id)[file]?.written){
      const outline=file==='note'?block('图表笔记框架','<ol><li>原图与出处</li><li>图表解读</li><li>关键结论与适用条件</li><li>研究借鉴</li><li>个人思考（可选）</li></ol>'):summaryOutline(R[id],file==='analysis')
      article.innerHTML='<h1>'+h(R[id].title)+'</h1>'+outline+(canBuild(R[id])?'<p class="sub">仅预览，尚无正文。返回「研究分析」可补齐框架，查看后可用阅读栏的“本地编辑”。</p>':pdfNotice(R[id]))
      return
    }
    const doc=await api('note?id='+id+'&file='+file)
    if(!viewer.isConnected)return
    article.innerHTML=doc.audit?readingAudit(doc,true):doc.html
    for(const item of article.querySelectorAll('p,blockquote')){
      if(item.matches('blockquote') && /^台账对应[：:]/.test(item.textContent.trim()))item.remove()
      else if(item.querySelector('a[href^="/#note-"],a[href^="/#summary-"]') && [...item.childNodes].every(n=>n.nodeName==='A'||/^[\s·|]*$/.test(n.textContent)))item.remove()
    }
    if(!article.querySelector('h1')){
      const heading=document.createElement('h1')
      heading.textContent=R[id].title
      article.prepend(heading)
    }
    breakResearchLabels(article)
    readerTools(viewer,id,file,doc)
  }catch(err){article.textContent='读取失败，请返回重试。'+err.message}
  finally{article.setAttribute('aria-busy','false')}
}
async function openLocal(id,file){
  await api('open',{id,file})
}
function docFilters(){
  return '<div class="row"><input id="librarySearch" type="search" class="fill" aria-label="搜笔记" placeholder="搜笔记正文、全文分析、题名、图表、DOI 或文件夹" value="'+h(search)+'">'+
  select('笔记范围',['全部文件','有笔记','笔记有正文','空框架','有全文分析','已核对全文','待生成总结'],filter,"filter=this.value;refreshResults()")+
  btn('刷新文件','load()')+'</div>'
}
function notebook(){
  const all=D.records.filter(r=>Object.keys(filesFor(r.id)).length).sort((a,b)=>edited(b).localeCompare(edited(a)))
  const items=all.filter(r=>{
    const d=filesFor(r.id)
    const accept={'有笔记':hasNotes(r),'笔记有正文':d.note?.written,'有全文分析':hasSummary(r),'已核对全文':r.ai==='全文总结'&&hasSummary(r),'空框架':d.note&&!d.note.written,'待生成总结':!hasSummary(r)}
    return (!filter||filter==='全部文件'||accept[filter])&&matchTerms([r.title,r.doi,r.authors,r.topics,r.note_folder,r.id,paperID(r.id),d.note?.text,d.summary?.text,d.analysis?.text])
  })
  const counts=all.filter(r=>filesFor(r.id).note?.written).length+' 篇笔记有正文　'+all.filter(hasSummary).length+' 篇有全文分析'
  return frame('我的笔记 · '+items.length,'<p class="sub">按最近修改时间排列。单篇 全文分析保存在 summary.md，跨论文分析见 '+btn('专题综述','go(6)','link')+'。</p>'+
    paged('notebooks',items,JSON.stringify([search,filter]),page=>(page.map(r=>{
      const d=filesFor(r.id)
      const n=D.figures.filter(f=>f.rid===r.id).length
      return '<div class="item"><div class="row mb">'+chip('#'+r.id,true)+scoreBadge(r)+chip(n+' 项图表')+chip(d.summary?.written?(r.ai==='待整理'?'总结待核对':r.ai):'尚无总结正文',true)+'<small>修改于 '+h(edited(r))+'</small></div>'+
        btn(h(r.title),'detail('+r.id+')','link name')+'<div class="muted">'+h(r.note_folder)+'　'+h(r.doi)+'</div>'+docActions(r,true)+'</div>'
    }).join('')||empty('没有符合条件的文件。可以在“文献与阅读”中打开论文详情，建立笔记。'))),chip(counts,true))
}
function newNotebook(r){
  const field=r.note_folder?'':'<label class="row mb">笔记目录　notes/<input id="noteSlug" aria-label="目录短名" maxlength="56" value="'+h(r.suggestedSlug)+'" placeholder="留空自动生成"></label><p class="sub">可修改短名，使用小写英文、数字、短横线。重名自动加序号。</p>'
  return field+templates(r.id)
}
async function createFiles(id,file,button){
  if(!canBuild(R[id]))return toast('请先关联可读的本地 PDF')
  const slug=$('noteSlug')?.value.trim()
  if(slug&&!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(slug)){
    $('noteSlug').focus()
    return toast('短名仅支持小写英文字母、数字和单个连接符')
  }
  const parts=button?[...button.closest('.setup').querySelectorAll('input:checked')].map(el=>el.value):[file]
  if(!parts.length)return toast('请先选择研究文档')
  if(button)button.disabled=true
  try{
    const made=await api('create',{id,slug,parts})
    await load()
    if(made.indexWarning)toast(made.indexWarning)
    if(file==='analysis')return deepCard(id)
    if(file!=='auto')return readDoc(id,file)
    if(parts.includes('note')&&made.indexedFigures)return readDoc(id,'note')
    if(parts.includes('summary'))return readDoc(id,'summary')
    if(parts.includes('note'))return readDoc(id,'note')
    if(parts.includes('analysis'))return deepCard(id)
    return detail(id)
  }catch(error){toast(error.message)}finally{if(button)button.disabled=false}
}
function summaryRequest(id){
  return '$research-library 仅做全文分析 id:'+id+'《'+R[id].title+'》'+(R[id].doi?' DOI '+R[id].doi:'')+'。核对本地 PDF，按全文分析模板写入 summary.md，在一句话总结后按模板写研究标签和方法标签，逐节完成一句话总结、科学问题、创新点与前人差异、方法与关键条件、数据与单位、可比基线、结论、不足及适用边界和待核实项。综述还需交代筛选、发展脉络、争议与证据缺口。区分作者主张与 AI 判断，标注关键数据所在 PDF 页码及图表编号，核验独立图表索引（不在总结内重复建表），同步并校验，随后完成增量科研复核并提交结果。保留已有人工内容、个人笔记与阅读进度。缺原文时先报告，不编造。'+verificationInstruction()
}
async function copyInstruction(text){
  if(!text)return
  try{await navigator.clipboard.writeText(text);toast('已复制，请粘贴到 Codex')}
  catch{window.prompt('复制到 Codex',text)}
}
let currentIndex=[],catalogState={}
function selectedFigures(){
  return currentIndex.filter((x,n)=>$('pickFigure'+n)?.checked)
}
function figureRequest(id){
  const mode=$('figureMode').value,indexed=currentIndex.length>0
  if(catalogState.stale)return ''
  let scope='',redo=false,add=true
  const labels=list=>list.map(x=>x.label).join('、')
  if(mode==='指定图表'&&indexed){
    const selected=selectedFigures()
    if(!selected.length)return ''
    const first=selected.filter(x=>!x.done),again=selected.filter(x=>x.done)
    redo=again.length>0
    add=first.length>0
    scope=(add?'首次整理：'+labels(first)+'。':'')+(redo?'重新整理：'+labels(again)+'。':'')+'仅处理上述编号，按原文顺序执行。'
  }else if(mode==='指定图表'){
    const range=$('figureSelection').value.trim()
    if(!range)return ''
    scope='仅处理指定图表：'+range+'。'
  }else if(mode==='剩余未整理图表'){
    const left=currentIndex.filter(x=>!x.done)
    if(!left.length)return ''
    scope='仅处理剩余未整理图表：'+labels(left)+'。'
  }else{
    scope='范围为'+mode+'。'+(mode==='核心图表'?'优先选择支撑方法和结论的图表，说明选取理由。':'')
  }
  return '$research-library 请精读 id:'+id+'。'+scope+
    (indexed?'按本篇图表索引核对本地 PDF。':'先核对本地 PDF 的图表编号、页码和顺序。')+
    '缺原文或编号冲突先报告。'+
    (add?'新项按模板插入 note.md，若已整理则跳过。图优先出版商高清原图，失败再截图。表保留单位和脚注。':'')+
    (redo?'重新整理项请回读原文并对照旧卡片，用 revise-card 备份后原位更新解读，勿重复插入或替换图片、表格和个人批注。保留未选项，列出改动和待确认差异。':'')+
    '注明页码、图表号、条件、数据、结论和借鉴点。保留个人内容、手动图片和阅读进度，仅同步对应索引进度，校验并提交增量复核。'+verificationInstruction()
}
function filterFigures(){
  const f=$('figureFilter').value
  currentIndex.forEach((x,n)=>{
    $('pickFigure'+n).parentElement.hidden=!(f==='全部'||x.label.startsWith(f)||(f==='未整理'&&!x.done)||(f==='已整理'&&x.done))
  })
  $('pickNew').disabled=!currentIndex.some((x,n)=>!x.done&&!$('pickFigure'+n).parentElement.hidden)
}
function pickVisible(id,clear){
  currentIndex.forEach((x,n)=>{
    const input=$('pickFigure'+n)
    if(clear)input.checked=false
    else if(!x.done&&!input.parentElement.hidden)input.checked=true
  })
  updateFigurePrompt(id)
}
function updateFigurePrompt(id){
  const specified=$('figureMode').value==='指定图表'
  $('figureSelection').hidden=!specified
  if(currentIndex.length){
    const chosen=selectedFigures(),redo=chosen.filter(x=>x.done)
    currentIndex.forEach((x,n)=>{
      const input=$('pickFigure'+n)
      input.parentElement.querySelector('.pickStatus').textContent=x.done?(input.checked?'重新整理':'已整理'):(input.checked?'首次整理':'未整理')
    })
    $('pickCount').textContent='已选 '+chosen.length+' 项 · 首次 '+(chosen.length-redo.length)+' · 重新 '+redo.length
    $('redoList').textContent=redo.length?'将重新整理 '+redo.map(x=>x.label).join('、')+'。原位更新前备份，保留个人批注和原图。':''
    $('redoList').hidden=!redo.length
    $('copyFigures').textContent=specified&&redo.length?(chosen.length===redo.length?'复制重新整理指令':'复制混合整理指令'):'复制图表笔记指令'
    filterFigures()
  }
  const text=figureRequest(id)
  $('figureText').textContent=text||(catalogState.stale?'原文已变化，请先更新索引。':specified?'请先选择或填写图表编号。':currentIndex.length?'索引中的图表均已整理。':'暂无索引，无法计算剩余项，请先提取索引。')
  $('copyFigures').disabled=!text
  if(specified||$('figureMode').value==='剩余未整理图表')$('figureText').parentElement.open=true
}
async function copyFiguresFor(id){
  if(!currentIndex.length){
    const text=figureRequest(id)
    if(text)await copyInstruction(text)
    return
  }
  const panel=$('figureMode')
  const fresh=await api('figure-catalog?id='+id)
  if(!panel.isConnected)return
  if(fresh.token!==catalogState.token){
    $('copyFigures').disabled=true
    $('indexWarning').textContent='索引已变化，请重新检查笔记后再选择。'
    return
  }
  const text=figureRequest(id)
  if(text)await copyInstruction(text)
}
function figureSelector(id){
  if(!currentIndex.length)return '<div class="sub">暂无图表索引。指定编号需先核对 PDF，建立索引后会改为勾选。</div>'+
    '<input hidden class="fill" id="figureSelection" aria-label="图表编号" placeholder="图 1、图 3–5、表 2" oninput="updateFigurePrompt('+id+')">'
  return '<div hidden id="figureSelection"><div class="row">'+select('figureFilter',['全部','图','表','未整理','已整理'],'全部','filterFigures()')+
    '<button id="pickNew" onclick="pickVisible('+id+',false)">勾选当前未整理项</button>'+btn('清空选择','pickVisible('+id+',true)')+
    '<strong id="pickCount"></strong></div><small>已整理项可逐项勾选以重新整理。批量勾选只添加当前可见的未整理项，切换筛选保留选择。</small><div id="redoList" role="status" hidden></div>'+
    '<div class="pickList">'+currentIndex.map((x,n)=>'<label class="'+(x.done?'donePick':'newPick')+'"><input type="checkbox" id="pickFigure'+n+'" onchange="updateFigurePrompt('+id+')"><b>'+h(x.label)+'</b><span>'+h(x.title)+'</span><small>'+h(x.page?'PDF 第 '+x.page+' 页':'页码待核对')+'</small><small class="pickStatus">'+(x.done?'已整理':'未整理')+'</small></label>').join('')+'</div></div>'
}
function writingTools(id,ai,d){
  const open=!d?.written
  const title=ai&&open?'<h3>'+(d?'这是待填写的总结模板':'这篇论文还没有全文分析')+'</h3>':''
  const task=ai?btn('复制全文总结指令','copyInstruction(summaryRequest('+id+'))','primary')+
    '<details '+(open?'open':'')+'><summary>查看全文总结指令</summary><pre>'+h(summaryRequest(id))+'</pre></details>':
    '<div class="row"><strong>图表范围</strong>'+select('figureMode',['核心图表','指定图表','全部图表','剩余未整理图表'],currentIndex.length?'指定图表':'核心图表','updateFigurePrompt('+id+')')+
    '<button class="primary" id="copyFigures" onclick="copyFiguresFor('+id+')">复制图表笔记指令</button></div><div id="indexWarning" role="alert"></div>'+
    figureSelector(id)+'<details '+(open?'open':'')+'><summary>查看图表笔记指令</summary><pre id="figureText"></pre></details>'
  const tools=title+'<p>复制指令到 Codex，写入后重新检查。看板不会自动调用模型。</p>'+task+btn(ai?'重新检查总结':'重新检查笔记',"refreshWriting("+id+",'"+(ai?'summary':'note')+"',this)")
  return open?'<div class="band writing">'+tools+'</div>':'<details class="writing"><summary>Codex 指令 · '+(ai?'全文总结':'图表笔记'+(currentIndex.length?'（索引 '+currentIndex.length+' 项）':''))+'</summary>'+tools+'</details>'
}
async function refreshWriting(id,file,button){
  button.disabled=true
  try{
    await load()
    if(button.isConnected&&$('panel').open)await readDoc(id,file)
  }finally{button.disabled=false}
}
function skillHelp(){
  const tasks=[
    '仅查找 10.1186/s43074-025-00160-z，列出匹配的文献编号及本地原文状态。',
    '请对 id:1 一次完成全文分析、核心图表和深度分析，自动补齐框架，逐份同步校验并提交增量复核。'+verificationInstruction(),
    '仅做全文分析 id:1，按模板写入 summary.md，核验独立图表索引（不在总结内重复建表），同步校验并完成增量复核。'+verificationInstruction(),
    '请精读 id:1 的图 1、图 3 和表 2，按原文顺序插入，保留个人笔记，同步校验并完成增量复核。'+verificationInstruction(),
    '请围绕 id:1 的一个高价值缺口写入 analysis.md，区分证据、竞争解释和可推翻的预测，同步并复核。'+verificationInstruction(),
    '请检查 id:1 的笔记和总结，只核读新增、修改的论述，提交复核结果，不代替人工确认。',
    '请基于 id:1 和 id:3，围绕 DAS 数据处理撰写专题综述，对照实验条件，附页级证据并复核。'+verificationInstruction()
  ]
  return frame('Codex 技能速查','<p class="sub">以下为示例，粘贴到 Codex 后按需替换编号、主题或 DOI。打开具体文献的笔记或总结可自动带入题录。</p>'+
    tasks.map((t,i)=>'<details class="skillExample"><summary>'+['查找与查重','三项分析','全文分析','图表笔记','深度分析','增量复核','专题综述'][i]+'</summary><pre>'+h('$research-library '+t)+'</pre>'+btn('复制示例','copyInstruction(this.previousElementSibling.textContent)')+'</details>').join('')+
    '<p>本地文档见 README.md、docs/USER_GUIDE.md 和 docs/DEVELOPMENT.md。</p>')
}
let readToken=0
async function readDoc(id,file,anchor=''){
  if(file==='analysis')return deepCard(id)
  const token=++readToken,wasOpen=$('panel').open
  if(!R[id]){toast('未找到这篇文献');return}
  active=id
  const r=R[id],d=filesFor(id)[file],ai=file==='summary'
  const tabs=editNav(id,file)
  const catalog=ai?{items:[]}:await api("figure-catalog?id="+id)
  const result=d&&(!ai||d.written)?await api('note?id='+id+'&file='+file):null
  if(token!==readToken||(wasOpen&&!$('panel').open))return
  catalogState=catalog;currentIndex=catalog.items
  const guidance=(!ai&&d?catalogBar(id):'')+writingTools(id,ai,d)
  const body=ai&&d&&!d.written?summaryOutline(r):d?markdown(result):'<h2>'+h(r.title)+'</h2>'+templates(id,file)
  panel(tabs+'<div class="sub">'+h(r.note_folder||'')+(d?' / '+h(d.name)+'　'+h(d.updated):'')+'</div>'+guidance+(d&&!ai&&!d.written?'<div class="band">目前只有笔记框架，还没有整理正文。</div>':'')+body)
  $('panel').classList.add('reader')
  breakResearchLabels($('panel').querySelector('article'))
  if(!ai&&$('figureMode')){$('figureMode').setAttribute('aria-label','图表整理范围');$('figureFilter')?.setAttribute('aria-label','索引筛选');updateFigurePrompt(id)}
  if(d?.written){organizeDepth(file); connectFigures(id,file); readerMode(1)}
  const headings=[...$('panel').querySelectorAll('article h2,article h3')]
  const jump=heading=>{if(heading){revealClaim(heading);heading.scrollIntoView({block:'start'})}}
  addEditDirectory()
  if(anchor.startsWith('chapter-'))return jump(headings.filter(x=>x.tagName==='H2')[Number(anchor.slice(8))])
  if(anchor){
    const label=anchor.replace('fig','图').replace('table','表')
    jump(headings.find(x=>x.textContent.replace(/\s/g,'').split(/[：:]/)[0]===label))
  }
}


function catalogBar(id){
  const c=catalogState,n=currentIndex.filter(x=>!x.done).length
  const kinds=['图','表'].map(k=>k+' '+currentIndex.filter(x=>x.label.startsWith(k)).length).join(' · ')
  return '<div class="catalog"><div class="spread"><strong>本地图表索引　'+kinds+' · 剩余 '+n+'</strong><div class="row">'+
    btn('校验与更新',"catalogAction("+id+",'check',this)")+
    (c.at&&!c.stale?btn('校订索引','editCatalog()'):'')+'</div></div>'+
    '<small>'+(c.at?'提取于 '+h(c.at)+' · ':'')+'自动提取可能遗漏，请核对 PDF。整理进度取自笔记卡片。</small>'+
    c.warnings.map(w=>'<p class="advice">'+h(w)+'</p>').join('')+
    '<div id="catalogChanges"></div><div id="catalogEdit" hidden>'+
    '<p>校订只影响本地索引，不会改写总结和笔记。排除误识别项后可恢复。</p>'+
    '<div class="row"><select id="editPick" aria-label="选择校订项" onchange="fillCatalogEdit()"><option value="">补录缺失项</option>'+
    [...new Set([...currentIndex.map(x=>x.label),...c.manual])].map(k=>'<option value="'+h(k)+'">'+h(k)+(c.manual.includes(k)?' · 已校订':'')+'</option>').join('')+
    '</select><input id="editLabel" placeholder="图3 或 表2" aria-label="图表编号校订"><input id="editPage" placeholder="页码 3 或 5–6" aria-label="图表页码"><span id="catalogLink"></span></div>'+
    '<input class="fill" maxlength="300" placeholder="请输入图题或表题" aria-label="图表标题" id="editTitle">'+
    '<div class="row">'+btn('保存校订',"catalogAction("+id+",'edit',this)",'primary')+
    btn('排除误识别项',"catalogAction("+id+",'exclude',this)")+
    btn('撤销该项校订',"catalogAction("+id+",'reset',this)")+'</div></div><div id="catalogMessage" role="status"></div></div>'
}
function editCatalog(){
  $('catalogEdit').hidden=!$('catalogEdit').hidden
  if(!$('catalogEdit').hidden)fillCatalogEdit()
}
function fillCatalogEdit(){
  const key=$('editPick').value
  const x=currentIndex.find(x=>x.label===key)
  $('editLabel').value=key
  $('editLabel').readOnly=!!key
  $('editPage').value=x?.page||''
  $('editTitle').value=x?.title||''
  $('catalogLink').innerHTML=x?catalogPDF(active,x.page):''
}
function catalogPDF(id,page){
  const n=parseInt(page,10)
  return n>0?'<a target="_blank" rel="noopener" href="/api/pdf/'+Number(id)+'#page='+n+'">PDF 第 '+h(page)+' 页 ↗</a>':''
}
async function catalogAction(id,operation,button){
  const msg=$('catalogMessage')
  button.disabled=true
  msg.textContent='正在核对本地 PDF…'
  try{
    const args={id,operation,token:catalogState.token}
    if(!['check','update'].includes(operation)){
      Object.assign(args,{label:$('editLabel').value.trim(),page:$('editPage').value.trim(),title:$('editTitle').value.trim()})
      if(!args.label)throw Error('请先选择或填写图表编号。')
      if(operation==='edit'&&!$('editPick').value&&currentIndex.some(x=>x.label===args.label))throw Error('已有此编号，请在列表中选中后再校订。')
      if(operation!=='edit'&&!$('editPick').value)throw Error('请先在列表中选择要处理的项。')
    }
    const result=await api('figure-update',args)
    if(!msg.isConnected)return
    if(operation==='check'){
      const rows=result.items.map(x=>'<div class="row"><b>'+h(x.label)+'</b>'+catalogPDF(id,x.page)+'<span class="fill">'+h(x.title)+'</span><small>'+h(x.source)+'</small></div>').join('')
      $('catalogChanges').innerHTML='<p>重新核对后共 '+result.items.length+' 项。'+h(result.changes.join('、')||'自动提取项无变化')+'</p>'+
        result.warnings.map(w=>'<p class="advice">'+h(w)+'</p>').join('')+
        '<details><summary>预览结果与原文页码</summary><div class="catalogPreview">'+rows+'</div></details>'+
        btn('应用索引更新',"catalogAction("+id+",'update',this)",'primary')
      msg.textContent='尚未写入。已有总结和个人笔记保持原样。'
    }else{
      await readDoc(id,'note')
      toast('索引已更新，请重新选择图表')
    }
  }catch(e){msg.textContent=e.message}
  finally{button.disabled=false}
}

// Navigation only. A matching caption never changes a verification decision.
function connectFigures(id,file){
  const {summary,note}=filesFor(id)
  if(!summary?.written||!note?.written)return
  const labels=new Set(Array.from(note.text.matchAll(/^###\s*([图表])\s*(\d+[a-z]?)\s*[：:]/gm),m=>m[1]+m[2]))
  const chapters=summary.text.split(/^##\s+/m).slice(1).map(raw=>({
    title:raw.split('\n')[0].trim(),
    refs:new Set(Array.from(raw.matchAll(/([图表])\s*(\d+[a-z]?)(?![\da-z])/g),m=>m[1]+m[2]).filter(x=>labels.has(x)))
  }))
  for(const section of $('panel').querySelectorAll('article .researchSection')){
    const name=section.querySelector('summary h2,summary h3')?.textContent.trim()
    if(!name)continue
    const refs=document.createElement('div')
    refs.className='row sectionRefs'
    function add(title,target,anchor){
      const link=document.createElement('button')
      link.textContent=title
      link.onclick=()=>readDoc(id,target,anchor)
      refs.append(link)
    }
    if(file==='summary'){
      const chapter=chapters.find(x=>x.title===name)
      for(const label of chapter?.refs||[])add('查看'+label,'note',label)
    }else{
      const label=name.split(/[：:]/)[0].replace(/\s/g,'')
      chapters.forEach((c,i)=>{if(c.refs.has(label))add('提及本图表 · '+c.title,'summary','chapter-'+i)})
    }
    if(refs.childElementCount)section.querySelector('.sectionBody').append(refs)
  }
}
