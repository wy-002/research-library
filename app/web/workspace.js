// Local RKS views. Paper references always use the numeric primary key.
const paperID=(n,k='P')=>k+String(n).padStart(6,'0')
const wb=(op,a={})=>api('rks-'+op,a)
const tag=(s,c='gray')=>'<span class="rk '+c+'">'+h(s)+'</span>'
const rowOf=(...a)=>'<div class="row mb">'+a.join('')+'</div>'
const fieldBox=(label,id,v='')=>'<label>'+h(label)+'<input id="'+id+'" value="'+h(v)+'"></label>'
const rcols={id:'编号',title:'题名',screenScore:'分数',journal:'期刊',year:'年份',wos:'WoS引用',oa:'OpenAlex',growth:'WoS变化',authors:'作者',legacy:'历史引用',if_value:'IF',jcr_quartile:'JCR 分区',cas_zone:'中科院分区',xr_zone:'新锐分区',added_at:'收录',downloaded_at:'下载',recent:'最近阅读',minutes:'阅读分钟',stage:'阅读',stars:'星级',ai:'总结',fig:'图表',deep:'深度分析',attention:'待核'}
const sorts=Object.keys(rcols)
let settings=JSON.parse(localStorage.rksView||'{"sort":"screenScore","desc":true,"view":"卡片","then":"id"}')
function setView(k,v){settings[k]=v;localStorage.rksView=JSON.stringify(settings);refreshResults()}
function byColumn(k){settings.desc=settings.sort===k?!settings.desc:isJournalRankField(k)?true:!['title','journal','authors','id'].includes(k);setView('sort',k)}
function savedView(save){
 if(save){localStorage.rksSaved=JSON.stringify({settings,search,filter,scoreFloor,rankFilter});toast('已保存当前筛选及排序');return}
 if(localStorage.rksSaved){let s=JSON.parse(localStorage.rksSaved);settings=s.settings;search=s.search;filter=['已建卡','核心文献'].includes(s.filter)?'':s.filter;scoreFloor=s.screenTerms?0:s.scoreFloor||0;rankFilter=s.rankFilter||'';scoreCollection();render()}
}
function sortedLibrary(){
 let counts={},time={},recent={},issues={}
 for(let x of D.figures)counts[x.rid]=(counts[x.rid]||0)+1
 for(let e of D.events)if(e.seconds){time[e.rid]=(time[e.rid]||0)+e.seconds;if(!recent[e.rid])recent[e.rid]=e.at}
 for(let e of D.auditQueue){const id=e.doc.split(':')[1];if(!e.doc.startsWith('review'))issues[id]=(issues[id]||0)+e.attention}
 for(let r of subset)Object.assign(r,{fig:counts[r.id]||0,minutes:Math.round((time[r.id]||0)/60),recent:recent[r.id],deep:filesFor(r.id).analysis?.written?'有':'',attention:issues[r.id]||0})
 const cmp=(a,b,k,dir)=>{if(isJournalRankField(k))return compareJournalRanking(a,b,k,dir);let x=a[k],y=b[k],mx=x==null||x==='',my=y==null||y==='';if(mx||my)return +mx- +my
 return (dir?-1:1)*String(x).localeCompare(String(y),'zh-CN',{numeric:true})}
 const tie=(a,b,k)=>isJournalRankField(k)?compareJournalRanking(a,b,k,true):cmp(a,b,k,false)
 subset.sort((a,b)=>cmp(a,b,settings.sort,settings.desc)||tie(a,b,settings.then)||a.id-b.id)
 const picker=k=>select('order'+k,Object.values(rcols),rcols[settings[k]],"setView('"+k+"',sorts[this.selectedIndex])")
 const tools=rowOf(select('显示方式',['卡片','表格','按期刊','按课题'],settings.view,"setView('view',this.value)"),'排序',picker('sort'),btn(journalSortDirection(settings.sort,settings.desc),"setView('desc',!settings.desc)"),'同值按',picker('then'),btn('保存视图','savedView(true)'),btn('恢复视图','savedView(false)'),btn('更新所选引用','updateOA([...chosen],true)'))
 return screenTools()+tools+paged('library',subset,JSON.stringify([search,filter,rkBatch,settings,scoreFloor]),items=>{
 if(settings.view==='卡片')return lines(items.map(r=>paper(r,true)))
 if(settings.view!=='表格'){
 let groups=new Map()
 for(let r of items){
  const label=r[settings.view==='按期刊'?'journal':'project']||'未分类'
  const k=settings.view==='按期刊'?r.journal_key||label:label
  if(!groups.has(k))groups.set(k,{label,items:[]})
  groups.get(k).items.push(paper(r,true))
 }
 return [...groups.values()].map(g=>'<details open><summary>'+h(g.label)+' · '+g.items.length+'</summary>'+lines(g.items)+'</details>').join('')}
 let cols=sorts.filter(k=>!settings.hidden?.includes(k))
 return '<details><summary>显示列 · 历史引用来源未区分，空值表示未取得</summary>'+rowOf(...sorts.slice(2).map(k=>'<label><input type="checkbox" '+(cols.includes(k)?'checked':'')+' onchange="setView(\'hidden\',this.checked?(settings.hidden||[]).filter(x=>x!==\''+k+'\'):[...(settings.hidden||[]),\''+k+'\'])">'+rcols[k]+'</label>'))+'</details><div class="rscroll"><table class="rtable"><thead><tr><th>选</th>'+cols.map(k=>'<th>'+btn(rcols[k]+(settings.sort===k?journalSortMark(k,settings.desc):''),"byColumn('"+k+"')")+'</th>').join('')+'</tr></thead><tbody>'+items.map(r=>'<tr><td><input type="checkbox" '+(chosen.has(r.id)?'checked':'')+' onchange="choose('+r.id+',this.checked)"></td>'+cols.map(k=>'<td>'+(k==='title'?btn(h(r.title),'detail('+r.id+')','link name'):k==='id'?paperID(r.id):journalRankCell(r,k))+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
 })
}
function promptBox(id,task){
 const t='$research-library 请处理 id:'+id+'《'+R[id].title+'》。'+task+' 区分原文、AI推断与个人内容，注明 PDF 文件页码和图表编号，缺少原文先说明。保护个人笔记、图片和阅读进度。同步、校验并完成变更部分的增量复核。'+verificationInstruction()
 return '<details class="writing"><summary>Codex 指令 · '+h(task.split('。')[0])+'</summary><pre>'+h(t)+'</pre>'+btn('复制指令','copyInstruction(this.previousElementSibling.textContent)')+'</details>'
}
async function deepCard(id){
 active=id
 const d={exists:!!filesFor(id).analysis},doc='analysis:'+id
 let written=filesFor(id).analysis?.written
 const content=written?markdown(await api('note?id='+id+'&file=analysis')):summaryOutline(R[id],true)
 panel(editNav(id,'analysis')+(d.exists?'':templates(id,'analysis'))+
   '<details class="writing" '+(written?'':'open')+'><summary>Codex 指令 · 深度分析</summary>'+depthControls(id)+'</details>'+content)
 $('panel').classList.add('reader')
 depthCommand(id)
 if(written){organizeDepth();addEditDirectory();readerMode(1)}
}


let rkScope=0,rkSearch='',rkType='',rkBatch=0
const kt={Q:'科学问题',C:'研究结论',M:'方法与模型',A:'假设与条件',G:'研究缺口',H:'研究假说',D:'概念',I:'科研思考',T:'主题'}
function browse(v,id=0){$('panel').close();rkScope=id;rkSearch=rkType='';go(v)}
function workResults(){if($('rresults'))$('rresults').innerHTML=rkItems()}
function workspace(){
 const w=D.rks
 if(V===12)return taskHome(w)
 return frame(V===13?'知识条目 · '+w.units.length:'原文证据 · '+w.proofs.length,
 rowOf(rkScope?btn(paperID(rkScope)+' ×','browse('+V+')'):'', '<input class="fill" id="rkSearch" type="search" placeholder="按编号、内容、原文或条件检索" value="'+h(rkSearch)+'" oninput="rkSearch=this.value;workResults()">',select('rkType',['全部',...(V===13?['候选','收录','搁置',...Object.values(kt)]:['需关注','人工确认','版本变化','AI','个人'])],rkType,"rkType=this.value;workResults()"),btn(V===13?'＋ 知识条目':'＋ 原文证据','newEntry()','primary'))+
 (V===13?rowOf(tag('候选 '+w.units.filter(u=>u.state==='候选').length,'orange'),tag('关系 '+w.edges.length,'teal'),btn('导出当前知识','exportRK()'),btn('跨文献比较','compareRK()'),btn('专题对比指令',"copyInstruction('$research-library 基于当前知识库检索 '+rkSearch+' ，按研究对象、方法、工况和年份比较原文证据。分别列出支持、冲突、适用限制和候选缺口，标注文献、证据编号及 PDF 页码。')")):rowOf(btn('导出当前证据','exportRK()'),tag('AI核读不代表人工确认','purple'),tag('原文变化后需重新核查','orange')))+
 '<div id="rresults">'+rkItems()+'</div>')
}
function related(u){
 let w=D.rks
 return w.edges.filter(e=>e.uid===u||e.target===u).map(e=>{
 let id=e.uid===u?e.target:e.uid
 let obj=w.units.find(x=>x.id===id)
 return {label:e.rid?paperID(e.rid):e.pid?paperID(e.pid,'E'):paperID(id,obj?.kind),fn:e.rid?'detail('+e.rid+')':'findRK('+(e.pid?14:13)+','+(e.pid||id)+')',e,rev:e.target===u}
 })
}
function findRK(v,i){browse(v);rkSearch=v===14?paperID(i,'E'):paperID(i,D.rks.units.find(x=>x.id===i).kind);render()}
function rkItems(){
 let w=D.rks,unit=V===13,mode=unit?'uid':'pid',out=[]
 window.currentRK=[];let lookup=new Map(w.proofs.map(e=>[e.id,e]))
 for(let x of unit?w.units:w.proofs){
  let id=x.id,k=paperID(id,unit?x.kind:'E'),links=unit?related(id):[],reviews=w.judgments.filter(t=>t[mode]===id),j=reviews.find(v=>!unit||v.version===x.version),stale=unit?links.some(t=>lookup.get(t.e.pid)?.stale):x.stale
  if(rkScope&&(unit?!links.some(t=>t.e.rid===rkScope||lookup.get(t.e.pid)?.rid===rkScope):x.rid!==rkScope))continue
  let status=stale?'版本变化':j?.verdict||x.audit?.verdict||'待确认'
  let alert=stale||!['原文支持','人工确认','支持'].includes(status)
  if(rkType&&rkType!=='全部'&&![x.state,kt[x.kind],x.origin,status,alert?'需关注':''].includes(rkType))continue
  if(!matchTerms([k,unit?links.map(t=>t.label).join(' '):paperID(x.rid),R[x.rid]?.title,x.body,x.conditions,x.claim,x.quote,x.marker,status],rkSearch))continue
  currentRK.push(x);out.push(()=>{
  const source=tag(x.origin,x.origin==='AI'?'purple':x.origin==='个人'?'teal':'blue')
  let markup=unit?rowOf(tag(k+' · '+kt[x.kind],'teal'),tag(x.state),source)+
  '<div class="claimText">'+rich(x.body)+'</div><p>'+h(x.conditions)+'</p>'+rowOf(...links.map(z=>btn(h((z.rev?'← ':'')+z.e.relation+' '+z.label+' '+z.e.reason),z.fn)),btn('添加关联','edgeForm('+id+')'),btn('修订','editUnit('+id+')')):
  rowOf(tag(k),source,btn(paperID(x.rid),'detail('+x.rid+')'),pdfLink(x.rid,x.page),tag(x.marker||'正文','blue'))+
  '<div class="claimText">'+rich(x.claim)+'</div><blockquote>'+h(x.quote||'图像依据，需目视核验')+'</blockquote>'+h(x.audit.reason)+rowOf(x.run?btn('复核批次 '+x.run,'openAuditRK('+x.run+')'):'',btn('提取知识','newEntry('+id+')'),...w.edges.filter(e=>e.pid===id).map(e=>btn('关联知识 '+e.uid,'findRK(13,'+e.uid+')')))
  return '<div class="item">'+markup+rowOf(tag(status,stale||status.includes('冲突')||status.includes('不符')||status==='冲突'?'red':alert?'orange':j?'green':'purple'),tag(j?j.level:'未经人工分层确认'),btn('记录核验','judgeForm('+id+')'))+(reviews.length?'<details><summary>核验历史 · '+reviews.length+'</summary>'+reviews.map(t=>'<p>'+h([t.at,t.level,t.verdict,t.reason].join(' · '))+'</p>').join('')+'</details>':'')+'</div>'})
 }
 return paged(unit?'units':'proofs',out,JSON.stringify([rkScope,rkType,rkSearch]),a=>lines(a.map(fn=>fn())),workResults)
}
function openAuditRK(run){window.initialAudit=run;go(11)}
function edgeInputs(key=''){return rowOf(fieldBox('关联编号','ek',key),select('er',['来源','支持','反驳','限定','依赖','检验','关联','属于','冲突'],key?'支持':'关联'),fieldBox('关系依据','why'))}
function edgeValue(){return {key:$('ek').value.trim(),relation:$('er').value,reason:$('why').value}}
async function submitRK(op,a){let res=await wb(op,a);$('panel').close();await load();toast('已保存 '+(typeof res==='string'?res:''))}
function edgeForm(id){panel(block('关联文献、证据或知识条目',edgeInputs()+btn('保存',"submitRK('link',{id:"+id+",...edgeValue()})",'primary')))}
function newEntry(pid=0){
 let u=V===13||pid,e=D.rks.proofs.find(x=>x.id===pid)
 panel(block(u?'新增候选知识':'新增原文证据',fieldBox(u?'来源文献编号（可选）':'文献编号','prid',e?.rid||rkScope||'')+
 (u?rowOf(select('uk',Object.values(kt),'研究结论'),select('uo',['个人','AI','原文','程序'],'个人'))+fieldBox('适用条件、参数与单位','conds')+edgeInputs(pid?paperID(pid,'E'):''):rowOf(fieldBox('PDF 文件页','ep'),fieldBox('图表 / 章节','em'))+'<textarea id="eq" placeholder="原文连续摘录。纯图像请填写图表编号"></textarea>')+
 '<textarea id="entry" placeholder="研究判断或核心内容"></textarea>'+btn('保存','saveEntry('+!!u+')','primary')))
}
async function saveEntry(u){
 let id=Number($('prid').value.trim().replace(/^P/i,'')),body=$('entry').value
 if(!Number.isInteger(id))throw Error('编号无效')
 await submitRK(u?'unit':'proof',u?{id,body,conditions:$('conds').value,origin:$('uo').value,kind:Object.keys(kt)[$('uk').selectedIndex],...edgeValue()}:{id,claim:body,page:$('ep').value,marker:$('em').value,quote:$('eq').value})
 if(u&&V!==13)browse(13)
}
function judgeForm(id){
 let unit=V===13
 panel(block('人工核验 · 保留历史',rowOf(select('jl',['身份与完整性','原文一致性','科学合理性','跨文献验证','独立复现'],'原文一致性'),select('jv',['待确认','人工确认','部分支持','证据不足','冲突'],'待确认'),unit?select('js',['保持状态','候选','收录','搁置'],'保持状态'):'')+'<textarea id="jr" placeholder="核验依据和局限"></textarea>'+btn('提交人工判断',"submitRK('judge',{mode:'"+(unit?'uid':'pid')+"',id:"+id+",level:$('jl').value,verdict:$('jv').value,state:$('js')?.value,reason:$('jr').value})",'primary')))
}


function importPending(w){return frame('待确认 · '+w.pending.length,paged('pending',w.pending,'',a=>lines(a.map(x=>'<details><summary>'+h('B'+x.batch+' 第 '+x.id+' 条 · '+x.state)+'</summary><pre>'+h(x.raw)+'</pre>'+btn('关联或排除','resolveRK('+x.batch+','+x.id+')')+'</details>')))+lines(w.inbox.filter(x=>!/^批次|^已导入/.test(x.result)).map(x=>h(x.file+' · '+x.result))))}
async function batchView(id){window.batchSet=new Set(await wb('members',{id}));rkBatch=id;go(1)}
async function resolveRK(batch,line){let v=prompt('填写关联文献数字编号，输入“排除”将保留原始记录并排除');if(v)await submitRK('resolve',{batch,line,id:v==='排除'?0:Number(v)||-1})}
async function queryRK(id){let q=prompt('填写数据库、检索日期、检索式与筛选条件',D.rks.batches.find(x=>x.id===id).query);if(q!==null)await submitRK('batch',{id,query:q})}
async function scanRK(){let changes=await wb('scan');await load();toast('处理 '+changes.length+' 个文件，详见任务记录')}
async function queueRK(kind,a){await wb('job',{kind,...a});toast('任务已提交，稍后刷新查看结果');setTimeout(()=>{if(V===12)load()},900)}
function updateOA(ids,selected=false){if(selected&&!ids.length)return toast('请先选择文献');if(confirm('向 OpenAlex 提交'+(ids.length||'全部')+'篇文献的 DOI 查询引用？'))queueRK('OpenAlex',{ids})}
async function autoRK(){if(!D.rks.schedule&&!confirm('允许后台将到期 DOI 发送至 OpenAlex？'))return;await wb('online',{enabled:!D.rks.schedule});await load()}


function fieldLog(id){
 panel(btn('返回详情','detail('+id+')')+block('字段历史',lines(D.rks.provenance.filter(x=>x.rid===id).map(x=>h([x.at,x.origin,x.field,x.before+' → '+x.value,x.basis].join(' · '))))))
}
function editUnit(id){
 const u=D.rks.units.find(x=>x.id===id)
 panel(block('修订后重新进入候选区，保留旧版本和原核验记录','<textarea id="bodyRK" rows="7">'+h(u.body)+'</textarea>'+fieldBox('条件','condRK',u.conditions)+btn('保存修订',"submitRK('revise',{id:"+id+",previous:D.rks.units.find(x=>x.id==="+id+").body,body:$('bodyRK').value,conditions:$('condRK').value})",'primary'))+block('历史版本',lines(D.rks.revisions.filter(x=>x.uid===id).map(x=>h(x.at+' '+JSON.parse(x.previous).body)))))
}
async function timeline(id){
 const data=await wb('timeline',{id})
 panel(btn('返回详情','detail('+id+')')+block('引用采集记录 · '+paperID(id),lines(data.map(x=>rowOf(tag(x.source,'blue'),h(x.at),'<b>'+x.value+' 次</b>')))))
}
function displayModes(){
 return rowOf(...['简洁阅读','标准阅读','复核模式'].map((t,i)=>btn(t,'readerMode('+i+')')))
}
function readerMode(i){
 $('panel').querySelectorAll('button[onclick^="readerMode("]').forEach((b,n)=>b.setAttribute('aria-pressed',String(n===i)))
 $('panel').querySelectorAll('.auditRow').forEach(row=>row.hidden=i===0)
 const items=$('panel').querySelectorAll('.claimAudit,.auditSummary')
 for(let el of items){el.hidden=i===0;if(el.tagName==='DETAILS')el.open=i===2;if(i===2)revealClaim(el)}
}

function retryOA(){let ids=D.records.filter(r=>r.doi&&r.oa==null).map(r=>r.id);if(ids.length)updateOA(ids);else toast('没有待补查的 DOI')}
function compareRK(){
 const pool=new Map(D.rks.proofs.map(x=>[x.id,x])),data=[]
 for(const u of currentRK){
  let rows=D.rks.edges.filter(x=>x.uid===u.id),refs=rows.filter(x=>x.pid),used=new Set()
  for(const edge of [...refs,...rows.filter(x=>x.rid)]){
   const e=pool.get(edge.pid),r=R[e?.rid||edge.rid]
   if(!r||(!e&&used.has(r.id)))continue
   used.add(r.id)
   data.push({year:r.year||0,html:'<tr><td>'+h(r.year)+'<br>'+btn(paperID(r.id),'detail('+r.id+')','link')+'</td><td>'+tag(paperID(u.id,u.kind))+' '+rich(u.body)+'</td><td>'+h(u.conditions||'未知')+'</td><td>'+h(edge.relation)+' '+(e?pdfLink(r.id,e.page)+h(e.marker||'')+tag(e.stale?'原文有变化':e.audit.verdict||'待核验',e.stale?'red':'purple'):tag('未关联依据'))+'</td></tr>'})
  }
 }
 panel('<h2>按年份比较 · '+data.length+' 条来源</h2><p class="sub">按当前筛选汇集各条目的全部来源。同一数据集、综述与被引研究需要核对独立性。</p><table class="compareRK"><thead><tr><th>来源</th><th>知识条目</th><th>条件与范围</th><th>关系及依据</th></tr></thead><tbody>'+data.sort((a,b)=>a.year-b.year).map(x=>x.html).join('')+'</tbody></table>')
 $('panel').classList.add('wide')
}
function exportRK(){
 const unit=V===13,items=currentRK.map(x=>({...x,code:paperID(x.id,unit?x.kind:'E'),edges:D.rks.edges.filter(t=>unit?t.uid===x.id||t.target===x.id:t.pid===x.id),checks:D.rks.judgments.filter(t=>t[unit?'uid':'pid']===x.id)}))
 const url=URL.createObjectURL(new Blob([JSON.stringify(items,null,2)],{type:'application/json'}))
 const a=document.createElement('a');a.href=url;a.download=(unit?'知识条目':'证据')+'-'+today()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)
}

function knowledgeStats(valid){
 const w=D.rks,inside=x=>x.at.slice(0,10)>=begin&&x.at.slice(0,10)<=end
 const proofs=w.proofs.filter(x=>valid.has(x.rid)),pids=new Set(proofs.map(x=>x.id)),uids=new Set(w.edges.filter(x=>valid.has(x.rid)||pids.has(x.pid)).map(x=>x.uid))
 const unit=w.units.filter(x=>uids.has(x.id)&&inside(x))
 return frame('知识积累 · 当前时段及所选文献',rowOf(tag('候选与收录 '+unit.length,'teal'),tag('问题与缺口 '+unit.filter(x=>['G','Q'].includes(x.kind)).length,'orange'),tag('原文依据 '+proofs.filter(inside).length,'blue'),tag('人工分层核验 '+w.judgments.filter(x=>inside(x)&&(uids.has(x.uid)||pids.has(x.pid))).length,'green')))
}

let prevStamp=''
setInterval(async()=>{
 if(!D||document.hidden||$('panel').open||![0,1,12].includes(V)||/INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName)||$('doiList')?.value)return
 try{
  const stamp=JSON.stringify(await wb('stamp'))
  if((prevStamp&&prevStamp!==stamp)||JSON.parse(stamp)[0]!==D.records.length||D.rks.jobs.some(x=>x.state==='执行中'))await load()
  prevStamp=stamp
 }catch{}
},30000)

function aiTasks(w){
 const papers=D.records.filter(r=>r.note_folder),queue=D.auditQueue.filter(x=>x.pending?.length||x.attention)
 const tasks=papers.map(r=>{
  let f=filesFor(r.id)
  return '<div class="item">'+btn(h(paperID(r.id)+' · '+r.title),'detail('+r.id+')','link')+rowOf(!r.pdf_path?tag('待补原文','orange'):'',btn(f.summary?.written?'查阅全文分析':'待全文整理',"readDoc("+r.id+",'summary')"),btn(f.note?.written?'继续图表整理':'选择图表',"readDoc("+r.id+",'note')"),btn(f.analysis?.written?'查阅深度分析':'按需深度分析','deepCard('+r.id+')'))+'</div>'
 })
 return frame('AI 任务中心 · '+papers.length+' 篇已建档文献','<details><summary>展开分析任务与复核队列 · '+queue.length+' 份文档待关注</summary><p class="sub">进入对应卡片复制 Codex 指令，完成后同步笔记。此处不自动调用模型。</p>'+rowOf(...queue.map(x=>btn(h(x.doc)+' · '+(x.pending?.length||0)+' 待核读',"auditTarget('"+x.doc+"')")))+lines(tasks)+'</details>')
}
