// Re-read SQLite independently of the rendered page. Do not write audit verdicts.
const reliabilityKeys=['收录','下载','本人阅读篇数','完成精读篇数','有效计时与补录（分钟）','全文总结','深度分析','分析覆盖篇数']
const idList=docs=>docs.map(r=>r.id).sort((a,b)=>a-b).join(',')
const sameIds=(a,b)=>idList(a)===idList(b)
let evidenceGroups=[],sourceEvents=[],sourceNotes={}
function reliabilityTable(rows){
  return '<div class="metric-scroll"><table class="metric-table"><thead><tr><th>检查项目</th><th>显示值</th><th>复算值</th><th>状态</th></tr></thead><tbody>'+
    rows.map(([k,v,w])=>'<tr><th>'+h(k)+'</th><td>'+h(v)+'</td><td>'+h(w)+'</td><td class="'+(v===w?'audit-ok':'audit-bad')+'">'+(v===w?'一致':'有差异')+'</td></tr>').join('')+'</tbody></table></div>'
}
function inspectEvidence(i){
  const [label,docs]=evidenceGroups[i]
  const show=()=>panel(btn('返回验证结果','showVerification()')+'<h2>'+h(label)+' · '+docs.length+' 篇</h2>'+
    paged('reliabilityDocs',docs,label,part=>lines(part.map(r=>'<div class="item">'+btn(h(paperID(r.id)+' · '+r.title),'detail('+r.id+')','link name')+
      '<p>'+h([r.year,r.journal,r.doi].filter(Boolean).join(' · '))+'</p>'+
      (sourceNotes[r.id]||[]).map(note=>'<p class="audit-bad">'+h(note)+'</p>').join('')+
      sourceEvents.filter(e=>e.rid===r.id).map(e=>'<small>'+h([e.at,e.kind,e.seconds?e.seconds+' 秒':'',e.detail].filter(Boolean).join(' · '))+'</small><br>').join('')+'</div>')),show))
  show()
}
function inspectGroupedLists(data,compare){
  const byId=new Map(data.map(r=>[r.id,r]))
  const filtered=groupsForView.filter(x=>x.filters)
  if(filtered.length)compare('分层篇目不一致',filtered.filter(({docs,filters})=>
    !sameIds(docs,data.filter(r=>filters.every(([k,v])=>r.facets[k].length?r.facets[k].includes(v):v==='未标注')))).length,0)
  compare('分组归属错误',groupsForView.filter(({docs:list,title})=>list.some(r=>{
    const record=byId.get(r.id)
    return !record||!Object.values(record.facets).some(values=>values.length?values.some(v=>title.includes(v)):title.includes('未标注'))
  })).length,0)
}
function checkView(rows,docs){
  const compare=(label,actual,expected)=>rows.push([label,actual,expected])
  const data=atlasYear&&[0,1].includes(atlasTab)?docs.filter(r=>r.year&&(atlasMode==='累计'?+r.year<=atlasYear:+r.year===atlasYear)):docs
  const countWrong=(list,field)=>list.filter(([name,items])=>!sameIds(items,data.filter(r=>r.facets[field]?.includes(name)))).length
  compare('分析样本篇数',atlasDocs.length,docs.length)
  compare('样本文献编号差异',sameIds(atlasDocs,docs)?0:1,0)
  if(atlasTab===0){
    compare('矩形分组不符',countWrong(atlasLinks,atlasField),0)
    const expected=byField(data,atlasField).filter(([k])=>k!=='未标注').slice(0,atlasLimit)
    compare('显示类别数',atlasLinks.length,expected.length)
    compare('图上数值差异',expected.filter(([k,list],i)=>$('atlasPlot')?.data?.[0]?.values?.[i]!==list.length).length,0)
  }
  if(atlasTab===1){
    compare('地图定位篇数',geoState.union.size,data.filter(r=>r.facets.国家与地区.length).length)
    for(const [k,items] of Object.entries(geoChecks(geoState)).slice(3))compare(k,new Set(items).size,0)
  }
  if(atlasTab===2){
    const model=flowGraph(data),sum=links=>links.reduce((s,v)=>s+v,0)
    compare('桑基图连接数',atlasLinks.length,model.entries.length)
    compare('连接论文不符',model.entries.filter(([k,a],i)=>atlasLinks[i]?.[0]!==k||!sameIds(atlasLinks[i][1],a)).length,0)
    compare('两段权重之和',+sum($('atlasPlot')?.data?.[0].link.value||[]).toFixed(5),2*new Set(model.entries.flatMap(x=>x[1].map(r=>r.id))).size)
  }
  if(atlasTab===3){
    const {values}=growthData(data,atlasYear||atlasYears.at(-1))
    compare('热点组数',atlasLinks.length,values.length)
    compare('热点论文或增幅不符',values.filter(([k,a,n,d],i)=>atlasLinks[i]?.[0]!==k||!sameIds(atlasLinks[i][1],a)||atlasLinks[i][2]!==n||atlasLinks[i][3]!==d).length,0)
  }
  if(atlasTab===4){
    const members=new Set(data.map(r=>r.id))
    compare('知识树越界分组',atlasLinks.filter(([k,list])=>list.some(r=>!members.has(r.id))).length,0)
  }
  if([5,7].includes(atlasTab)){
    const graph=atlasTab===5?partnerModel:topicModel
    const field=atlasTab===5?'机构':'作者关键词'
    const expected=graph.nodes.map(n=>new Set(data.filter(r=>r.facets[field].some(w=>(atlasTab===5?w:canonicalKeyword(w,topicAliases))===n.word)).map(r=>r.id)))
    compare('节点篇数不符',graph.nodes.filter((n,i)=>n.items.length!==expected[i].size||n.items.some(r=>!expected[i].has(r.id))).length,0)
    compare('共现或合作边不符',graph.edges.filter(e=>{
      const both=[...expected[e.i]].filter(id=>expected[e.j].has(id))
      return both.length!==e.items.length||e.items.some(r=>!expected[e.i].has(r.id)||!expected[e.j].has(r.id))
    }).length,0)
    compare('聚类组内去重异常',graph.clusters.filter(c=>new Set(c.ids.flatMap(i=>[...expected[i]])).size!==c.items.length).length,0)
  }
  if(atlasTab===6){
    const items=burstSeries(data,atlasYear||atlasYears.at(-1),burstMode,burstMin)
    compare('突现时段数',burstItems.length,items.length)
    compare('突现时段或分母差异',items.filter((x,i)=>['word','start','end','count','n','gain'].some(k=>burstItems[i]?.[k]!==x[k])).length,0)
  }
  if(atlasTab===8){
    const top=(key,n)=>byField(data,key).filter(([k])=>k!=='未标注').slice(0,n)
    const a=top(matrixRow,10),b=top(matrixColumn,6)
    const cells=a.flatMap(([k,list])=>b.map(([v])=>list.filter(r=>r.facets[matrixColumn].includes(v))))
    compare('交叉表格数',cellRecords.length,cells.length)
    compare('交叉表不符',cells.filter((list,i)=>!sameIds(list,cellRecords[i]||[])).length,0)
  }
  if(atlasTab===9||atlasTab===11){
    inspectGroupedLists(data,compare)
  }
}
async function verifyScreen(){
  pauseYears()
  const report=V===5,range=report?reportWindow():{start:begin,end},scopeDocs=scoped()
  const ids=new Set(scopeDocs.map(r=>r.id)),during=e=>e.at.slice(0,10)>=range.start&&e.at.slice(0,10)<=range.end
  const touchedIds=new Set(D.events.filter(during).map(e=>e.rid))
  const current=report?scopeDocs.filter(r=>touchedIds.has(r.id)):atlasDocs
  const token=atlasRevision
  const result=await api('reconcile',{...range,...(scope||scopeStage||scopeType?{ids:[...ids]}:{}),sample:current.map(r=>r.id)})
  if(token!==atlasRevision)return toast('筛选已改变，请重新验证')
  sourceNotes=result.sourceNotes||{}
  sourceEvents=result.events.filter(during)
  const touched=new Set(sourceEvents.map(e=>e.rid))
  const docs=result.records.filter(r=>(!report&&atlasTab!==10&&population==='全部筛选馆藏')||touched.has(r.id))
  const source=new Map(result.records.map(r=>[r.id,r]))
  const changed=current.filter(r=>{
    const ref=source.get(r.id)
    return !ref||['title','year','doi','journal','authors','keywords','doc_type','status'].some(k=>ref[k]!==r[k])||
      dimensions.some(k=>JSON.stringify(ref.facets[k])!==JSON.stringify(r.facets[k]))
  })
  const {current:base,previous,daily}=result.summary
  const rows=[['筛选范围',scopeDocs.length,result.records.length],['题录或分类与数据库不符',changed.length,0]]
  const compare=(k,v,n)=>rows.push([k,v,n])
  const events=D.events.filter(e=>ids.has(e.rid)&&during(e))
  const summary=progressSummary(events)
  const order=[2,3,4,7,0,1,5,6]
  const metrics=document.querySelectorAll('.report-metrics button')
  reliabilityKeys.forEach((k,i)=>{
    const button=metrics[order.indexOf(i)]
    compare(k,report?Number(button.querySelector('b').textContent):summary[i],base[k])
    if(report)compare(k+' · 较前期',Number(button.querySelector('small').textContent.replace('较前期 ','')),+(base[k]-previous[k]).toFixed(1))
  })
  const activeDays=new Map()
  for(const e of events){
    const d=e.at.slice(0,10)
    if(!activeDays.has(d))activeDays.set(d,[])
    activeDays.get(d).push(e)
  }
  compare('活动日数',activeDays.size,Object.keys(daily).length)
  compare('每日统计差异',Object.entries(daily).filter(([d,m])=>progressSummary(activeDays.get(d)||[]).some((n,i)=>n!==m[reliabilityKeys[i]])).length,0)
  if(report){
    compare('本期文献去重',current.length,docs.length)
    const selected=new Set(sourceEvents.filter(category[focusKind]).map(e=>e.rid))
    inspectGroupedLists(docs.filter(r=>selected.has(r.id)),compare)
    const lines=document.querySelectorAll('.report-paper .name')
    compare('当前页题名或分类不符',[...lines].filter(el=>{
      const id=Number(el.getAttribute('onclick').match(/\d+/)?.[0])
      const r=source.get(id)
      return !r||!selected.has(id)||el.textContent!==(r.title||r.doi)
    }).length,0)
    const actual=[...document.querySelectorAll('.treebox .metric-table tbody tr')].slice(1)
    compare('每日表格不符',actual.filter(tr=>[...tr.querySelectorAll('td')].some((td,i)=>Number(td.textContent)!==daily[tr.querySelector('th').textContent]?.[reliabilityKeys[i]])).length,0)
  }else checkView(rows,docs)
  evidenceGroups=[]
  const issues=Object.entries(result.issues).map(([key,list])=>[key,list.map(i=>source.get(i)).filter(Boolean)])
  if(changed.length)issues.push(['题录差异',changed])
  const links=items=>items.map(([label,list])=>{
    const i=evidenceGroups.push([label,list])-1
    return btn(h(label)+' · '+list.length,'inspectEvidence('+i+')')
  }).join('')
  const problems=links(issues)
  const evidence=links(Object.entries(category).map(([k,fn])=>{
    const rids=new Set(sourceEvents.filter(fn).map(e=>e.rid))
    return [k,result.records.filter(r=>rids.has(r.id))]
  }))
  const bad=rows.filter(([,a,b])=>a!==b).length
  window.showVerification=()=>panel('<h2>'+(report?'科研报告':atlasTabs[atlasTab])+' · 可信度检查</h2><div class="band">数值差异 '+bad+' 项　数据质量提示 '+issues.length+' 类</div>'+
    '<p>题录按当前样本核对。活动记录区间 '+range.start+' 至 '+range.end+'，阅读与分析按篇去重，分钟只计已结算记录。</p>'+
    reliabilityTable(rows)+'<h3>数据质量与缺失</h3><div class="row">'+(problems||'未发现所列缺失或异常')+'</div><h3>追溯活动记录</h3><div class="row">'+evidence+'</div>'+
    '<p class="sub">重新读取本地数据库并复算。部分图表沿用原算法，结果一致不代表原始题录、论文结论或聚类解释已核实。重复计时等提示需人工判断。</p>')
  showVerification()
}
async function verifyArchive(id){
  const r=await api('reconcile',{output:id})
  const rows=Object.keys(r.current).map(k=>[k,r.original[k],r.current[k]])
  panel(btn('返回报告','viewOutput('+id+')')+'<h2>历史报告验证</h2><p>'+r.start+' 至 '+r.end+'</p>'+
    '<div class="band">'+(r.hasBaseline?[r.changed?'报告文件已有改动':'报告文件与保存时一致',r.historyChanged?'活动记录已变化':'活动记录未变',r.metadataChanged?'题录样本已变化':'题录样本未变'].join(' · '):'旧报告没有保存时快照，仅可与当前记录对照。')+'</div>'+
    '<p>关键表格差异 '+r.differences.length+' 项。补录或更改题录可能导致当前数据不同。</p><pre>'+h(r.differences.join('\n'))+'</pre>'+
    (r.hasBaseline?reliabilityTable(rows).replace('显示值','保存时').replace('复算值','当前值'):''))
}
