let severity='',area='',issueQuery=''
function selectedRun(){
  return D.quality.runs.find(x=>x.id===checkId)||D.quality.runs[0]
}
async function verifyNow(button,deep=false){
  button.disabled=true;button.textContent='检查中…'
  try{
    await api('validate',{deep})
    checkId=0;severity=area=issueQuery=''
    await load()
  }finally{button.disabled=false;button.textContent=deep?'深度校验':'立即校验'}
}
function exportRun(){
  const r=selectedRun()
  const payload={...r,decisions:D.quality.decisions.filter(d=>d.run_id===r.id)}
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}))
  a.download='校验记录-'+r.id+'.json'
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)
}
function verification(){
  const r=selectedRun()
  let s='<div class="spread mb"><div><h2>文件与内容检查</h2><p class="muted">常规检查文件、关联和引用。深度校验会逐页比对 PDF 与检索文本。</p></div><div class="row">'+btn('立即校验','verifyNow(this)','primary')+btn('深度校验','verifyNow(this,true)')+btn('科研内容复核','go(11)')+'</div></div>'
  if(!r)return s+empty('尚无校验记录')
  let count=k=>r.issues.filter(x=>x.level===k).length
  s+='<div class="box"><div class="spread"><h2>'+count('错误')+' 项错误　'+count('待核对')+' 项待核对　'+count('提示')+' 项提示</h2><div class="row"><select aria-label="校验历史" onchange="checkId=Number(this.value);severity=area=issueQuery=\'\';render()">'+D.quality.runs.map(x=>'<option value="'+x.id+'" '+(x.id===r.id?'selected':'')+'>#'+x.id+' · '+h(x.at)+' · '+h(x.mode||'旧版')+' · '+h(x.source)+'</option>').join('')+'</select>'+btn('导出记录','exportRun()')+'</div></div>'
  s+='<div class="row sub">'+Object.entries(r.counts).map(([k,v])=>chip(({'证据':'手动证据','AI 总结':'总结文件（含模板）'}[k]||k)+' '+v)).join('')+'</div>'
  if(r.previous)s+='<div class="band">与同类检查 #'+r.previous+' 相比　新增 '+r.issues.filter(x=>x.change==='新增').length+'　持续 '+r.issues.filter(x=>x.change==='持续').length+'　未再检出 '+r.cleared.length+(r.cleared.length?'<details><summary>查看未再检出的项目</summary>'+r.cleared.map(x=>'<p>'+h(x.area)+' '+h(x.rid?'#'+x.rid:'')+' '+h(x.text)+'</p>').join('')+'</details>':'')+'</div>'
  s+='<p class="dim mb">程序不改写原文、笔记或个人进度。请人工核实数据含义、结论与实验可比性。填写意见不会消除问题，修复后请重新校验。</p>'
  if(!r.issues.length)return s+empty('本次检查未发现异常。')+'</div>'
  s+='<div class="row mb">'+select('严重程度',['全部级别','错误','待核对','提示'],severity,'severity=this.selectedIndex?this.value:null;filterChecks()')+select('模块',['全部模块',...new Set(r.issues.map(x=>x.area))],area,'area=this.selectedIndex?this.value:null;filterChecks()')+'<input class="fill" placeholder="搜索文献号、题名或问题" value="'+h(issueQuery)+'" oninput="issueQuery=this.value;filterChecks()"></div>'
  return s+'<div id="issues">'+r.issues.map((x,i)=>issueView(r,x,i)).join('')+'</div><div hidden id="noIssues">没有匹配项目</div></div>'
}
function filterChecks(){
  const r=selectedRun()
  const matched=[]
  r.issues.forEach((x,i)=>{
    let match=(!severity||severity===x.level)&&(!area||area===x.area)&&matchTerms([x.rid,x.text,R[x.rid]?.title,x.file,x.area],issueQuery)
    if(match)matched.push(i)
  })
  const container=$('issues')
  if(!container)return
  const nodes=r.issues.map((x,i)=>$('issue'+i))
  const show=()=>{
    container.innerHTML=paged('checks',matched,JSON.stringify([r.id,severity,area,issueQuery]),part=>part.map(i=>'<div id="place'+i+'"></div>').join(''),show)
    for(const i of matched)$('place'+i)?.replaceWith(nodes[i])
  }
  if(!container._issues)container._issues=nodes
  else nodes.splice(0,nodes.length,...container._issues)
  show()
  $('noIssues').hidden=matched.length>0
}
function issueView(r,x,i){
  const paper=R[x.rid],file=['summary.md','summery.md'].includes(x.file)?'summary':'note'
  const opinions=D.quality.decisions.filter(d=>d.run_id===r.id&&d.number===i)
  const location=[x.file,x.line?'第 '+x.line+' 行':''].filter(Boolean).join(' · ')
  let tools=paper?btn('文献详情','detail('+x.rid+')'):''
  if(paper&&filesFor(x.rid)[file])tools+=btn(file==='summary'?'查看总结':'查看笔记',"readDoc("+x.rid+",'"+file+"')")
  if(paper?.status==='downloaded')tools+=pdfLink(x.rid)
  const color=x.level==='错误'?'#af362b':x.level==='待核对'?'#986007':'#236182'
  return '<div class="issue" id="issue'+i+'"><div class="row">'+chip(x.area)+'<b style="color:'+color+'">'+h(x.level)+'</b>'+h(x.text)+' <small>'+h(x.change)+' '+h(location)+'</small></div>'+
    (paper?'<p class="sub">#'+paper.id+' · '+h(paper.title)+'</p><div class="row mb">'+tools+'</div>':'')+
    opinions.map(d=>'<p class="sub">'+h(d.at)+' · '+h(d.detail)+'</p>').join('')+
    '<div class="row">'+select('review'+i,['已记录','待处理','已确认','已修复待复查'],'已记录')+'<input id="decision'+i+'" class="fill" placeholder="记录复核依据或处理意见">'+btn('保存复核意见','saveDecision('+r.id+','+i+')')+'</div></div>'
}
async function saveDecision(run,number){
  await api('decision',{run,number,text:$('decision'+number).value,status:$('review'+number).value})
  checkId=run;await load();filterChecks();toast('复核意见已记录')
}
