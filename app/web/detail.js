// A read-only projection of the three documents. Never infer content from a template.
function digestFor(docs){
  const summary=docs.summary?.written?docs.summary.text||'':''
  const depth=docs.analysis?.written?docs.analysis.text||'':''
  function section(text,heading){
    const chunks=text.split(/^##\s+/m)
    const body=chunks.slice(1).find(s=>s.split('\n')[0].trim()===heading)
    return body?.split('\n').slice(1).map(s=>s.trim()).find(s=>s && !/^(#|\||!|\[|<!--|(?:\*\*)?(研究标签|研究方法|方法标签)[：:])/.test(s))||''
  }
  function labels(name){
    const line=summary.split('\n').map(s=>s.replace(/\*\*/g,'').trim()).find(s=>s.startsWith(name+'：')||s.startsWith(name+':'))
    if(!line)return []
    return [...new Set(line.slice(name.length+1).split(/[，,、；;]/).map(x=>x.trim()).filter(x=>x && x.length<=45))].slice(0,8)
  }
  return {brief:section(summary,'一句话总结'),topics:labels('研究标签'),methods:labels('方法标签'),judgment:section(depth,'科学问题本质')}
}
function switchDetail(key){
  document.querySelectorAll('#paperView [data-pane]').forEach(el=>el.hidden=el.dataset.pane!==key)
  document.querySelectorAll('#paperView [data-tab]').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.tab===key)))
}
function detailHeader(r){
  const id=r.id,authors=(r.authors||'').split(';').map(s=>s.trim()).filter(Boolean)
  const byline=authors.length>4?authors.slice(0,3).join(' · ')+' 等 '+authors.length+' 人':authors.join(' · ')
  return '<div class="paperHead"><div class="paperEyebrow">'+h([paperID(id),r.year,r.doc_type].filter(Boolean).join('  /  '))+'</div>'+
    '<div class="scoreBadge" title="评分（百分制）"><strong>'+scoreText(r)+'</strong></div>'+
    '<h2>'+h(r.title||r.doi)+'</h2><p>'+h(byline)+'</p><div class="pub">'+h(r.journal)+'　'+citationBadges(r)+'</div></div>'+
    '<div class="row paperActions">'+(r.pdf_path?pdfLink(id):r.doi?btn('获取全文','dlSingle('+id+')','primary'):'')+
    (r.doi?'<a class="btn" rel="noopener" target="_blank" href="https://doi.org/'+h(r.doi)+'">DOI ↗</a>':'')+
    btn('完整题录','toggleMetadata('+id+',this)')+btn(chosen.has(id)?'移出综述':'加入综述','toggleSelection('+id+',this)')+
    '</div><div id="bibPanel" hidden></div><div class="viewTabs">'+
    [['main','概览'],['work','研究分析'],['skills','技能指令'],['index','图表索引'],['read','本人阅读'],['more','证据与管理']].map(([key,text])=>
      '<button data-tab="'+key+'" onclick="switchDetail(\''+key+'\')">'+text+'</button>').join('')+'</div>'
}
function paperOverview(r){
  const id=r.id,docs=filesFor(id),s=digestFor(docs)
  const buttons=docActions(r)
  const labels=(title,values,color)=>values.length?'<div class="paperLabels"><b>'+title+'</b>'+values.map(v=>tag(v,color)).join('')+'</div>':''
  const research=s.brief||s.judgment?'<section class="keyFinding overviewResearch">'+
    (s.brief?'<div class="overviewBrief"><b>一句话总结</b><p>'+rich(s.brief)+'</p></div>':'')+
    (s.judgment?'<details class="overviewDepth"><summary>深度分析 · 核心判断</summary><p>'+rich(s.judgment)+'</p></details>':'')+'</section>':''
  return '<div data-pane="main">'+
    (!canBuild(r)?pdfNotice(r):'')+buttons+
    labels('研究标签',s.topics,'teal')+labels('研究方法',s.methods,'blue')+
    research+
    '<div id="paperAbstract"></div>'+
    (r.keywords?'<div class="authorKeys"><b>作者关键词</b>　'+h(r.keywords)+'</div>':'')+
    scoreExplanation(r)+rankingDetails(r)+'</div>'
}
async function loadPaperText(id){
  const box=$('paperAbstract')
  try{
    const res=await fetch('/api/records/'+id)
    if(!res.ok)throw Error()
    const {item}=await res.json()
    if(!box.isConnected||active!==id)return
    const text=item.abstract?.trim()
    if(text){
      const collapsed=!!digestFor(filesFor(id)).brief
      box.innerHTML='<details '+(collapsed?'':'open')+'><summary>原文摘要</summary><p class="abstractText">'+h(text)+'</p></details>'
    }
  }catch{if(box.isConnected)box.innerHTML=btn('重新读取摘要','loadPaperText('+id+')')}
}
function researchPane(r){
  const id=r.id,docs=filesFor(id)
  const descriptions={
    summary:'研究问题、创新与差异、方法条件、关键数据和不足。',
    note:'核心图表的读法、结论、条件、借鉴点和来源页码。',
    analysis:'证据充分性、隐含假设、失效边界和可验证的研究问题。'
  }
  const modules=Object.entries(readingLabels).map(([key,title])=>{
    const d=docs[key],has=!!d?.written
    return '<article class="researchModule"><div class="researchModuleHead"><div><h3>'+title+'</h3><p>'+descriptions[key]+'</p></div>'+
      tag(has?'已有正文':d?'框架待填写':'未建立',has?'teal':d?'orange':'gray')+'</div><div class="row">'+
      btn(has?'查看正文':'预览',"readOnlyDoc("+id+",'"+key+"')",'moduleView').replace('<button','<button aria-label="'+title+(has?' · 查看':' · 预览')+'"')+
      '</div></article>'
  }).join('')
  const allBuilt=['summary','analysis','note'].every(k=>docs[k])
  const setup=!canBuild(r)?pdfNotice(r):allBuilt?'':'<section class="frameworkPanel"><div class="spread"><div><h3>补齐分析框架</h3><small>还未建立的文档已默认选中，可按需取消；已有正文不会被覆盖。</small></div></div>'+newNotebook(r)+'</section>'
  return '<div data-pane="work">'+setup+'<div class="moduleTools">'+modules+'</div>'+
    '<p class="researchHint">如需单项 AI 指令，请使用“技能指令”；图表索引在独立页签中查看。编辑正文可在查看后使用阅读栏的“本地编辑”。</p></div>'
}
function skillStatus(r,key){
  const d=filesFor(r.id)[key]
  return tag(d?.written?'已有正文':d?'框架待填写':'未建立',d?.written?'teal':d?'orange':'gray')
}
function chartSkillCard(id){
  const d=filesFor(id).note
  return '<article class="skillCard"><div class="skillCardHead"><div><h3>图表笔记</h3><p>按原文顺序整理核心图表的读法、结论、条件、借鉴点和来源。</p></div>'+skillStatus(R[id],'note')+'</div>'+
    '<div class="row skillScope"><strong>整理范围</strong>'+
    select('figureMode',['核心图表','全部图表','剩余未整理图表','指定图表'],'核心图表','updateFigurePrompt('+id+')')+
    '<button id="copyFigures" class="primary" onclick="copyFiguresFor('+id+')">复制图表笔记指令</button>'+
    (d?btn('查看当前图表笔记',"readOnlyDoc("+id+",'note')"):'')+'</div>'+
    '<div class="sub">核心图表由 AI 说明选取理由；指定或重新整理前先核对旧卡片。个人图片和批注会保留。</div>'+
    '<div id="indexWarning" role="alert"></div>'+figureSelector(id)+
    '<details class="skillPreview"><summary>预览图表笔记指令</summary><pre id="figureText"></pre></details></article>'
}
function skillsPane(r){
  const id=r.id,docs=filesFor(id),summary=summaryRequest(id),depth=depthModes[0]
  return '<div data-pane="skills"><div class="skillIntro"><div><h2>AI 技能指令</h2><p>按当前文献生成单项指令，复制到 Codex 后按 research-library 技能执行。页面不会自行调用模型。</p></div>'+tag('按需单项执行','teal')+'</div>'+
    '<article class="skillCard"><div class="skillCardHead"><div><h3>全文分析</h3><p>按研究论文或综述模板整理问题、创新、方法、关键数据、结论与边界。</p></div>'+skillStatus(r,'summary')+'</div>'+
    '<div class="row"><button class="primary" onclick="copyInstruction(summaryRequest('+id+'))">复制全文分析指令</button>'+
    (docs.summary?btn('查看当前总结',"readOnlyDoc("+id+",'summary')"):'')+'</div>'+
    '<details class="skillPreview"><summary>预览全文分析指令</summary><pre>'+h(summary)+'</pre></details></article>'+
    '<div id="skillChart">'+chartSkillCard(id)+'</div>'+
    '<article class="skillCard"><div class="skillCardHead"><div><h3>深度分析</h3><p>围绕证据充分性、隐含假设、竞争解释和可证伪验证方案展开。</p></div>'+skillStatus(r,'analysis')+'</div>'+
    '<div class="row skillScope"><strong>运行方式</strong>'+select('skillDepthMode',depthModes.map(x=>x[0]),depthModes[0][0],'depthSkillUpdate('+id+')')+
    '<button class="primary" onclick="copyInstruction($(\'skillDepthText\').textContent)">复制深度分析指令</button>'+
    (docs.analysis?btn('查看当前深度分析',"readOnlyDoc("+id+",'analysis')"):'')+'</div><p id="skillDepthHint" class="sub">'+h(depth[1])+'</p>'+
    '<details class="skillPreview"><summary>预览深度分析指令</summary><pre id="skillDepthText">'+h(depthRequest(id,0))+'</pre></details></article>'+
    '<details class="skillCombined"><summary>三项一起做（可选）</summary>'+jointAction(id)+'</details></div>'
}
function figureIndexPane(r){
  if(!r.note_folder)return '<div data-pane="index"><div class="trackEmpty"><strong>暂无图表索引</strong><span>这篇文献还没有笔记目录。可先在“研究分析”中建立框架，再提取或整理图表索引。</span></div></div>'
  return '<div data-pane="index"><div class="spread"><div><h2>图表索引 <small id="indexCount">读取中…</small></h2><p class="sub">按原文顺序列出图、表、页码和整理状态，方便集中查看；具体内容仍须回原文核读。</p></div>'+btn('更新索引',"act('index')")+'</div><div id="paperIndex"><div class="sub">正在读取图表索引…</div></div></div>'
}
function refreshChartSkill(id){
  const box=$('skillChart')
  if(!box||active!==id)return
  box.innerHTML=chartSkillCard(id)
  const mode=$('figureMode')
  if(mode){
    mode.setAttribute('aria-label','图表整理范围')
    const filter=$('figureFilter')
    if(filter)filter.setAttribute('aria-label','索引筛选')
    updateFigurePrompt(id)
  }
}
function extraTools(r){
  const id=r.id,old=D.rks.cards[id]||{}
  return rowOf(btn('更新引用','updateOA(['+id+'])'),btn('引用历史','timeline('+id+')'),btn('关联知识','browse(13,'+id+')'),btn('原文证据','browse(14,'+id+')'),
    r.pdf_path?btn('核验 PDF','dlVerify('+id+')')+btn('更新索引',"act('index')"):'',
    r.note_folder?btn('打开文件夹',"openLocal("+id+",'folder')"):'')+
    '<p class="sub">收录 '+h(r.added_at)+'　首次下载 '+h(r.downloaded_at||'未记录')+'</p>'+
    (Object.keys(old).length?'<details><summary>历史字段 · 不参与评分</summary>'+Object.entries(old).map(([k,v])=>'<p>'+h(k)+'　'+h(v)+'</p>').join('')+btn('字段历史','fieldLog('+id+')')+'</details>':'')
}
