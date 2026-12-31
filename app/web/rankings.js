// Journal ranking snapshots and verification. Reference data only; never part of citation scores.
let RG=null,rankLoading=false,rankError='',rankBusy=false
let RJTab='catalog',RC=null,RCLoading=false,RCError=''
let RCFilters={q:'',system:'',zone:'',status:'',sort:'papers',limit:20,offset:0}
function loadRankings(){
  if(rankLoading)return
  rankLoading=true;rankError=''
  api('rankings').then(d=>{
    RG=d;rankLoading=false
    if(V===17)render()
  }).catch(e=>{
    rankLoading=false;rankError=e.message
    if(RG)toast('读取分区核验失败：'+e.message)
    if(V===17)render()
  })
}
function rankingSources(){
  const sources=RG.sources||[]
  if(!sources.length)return empty('尚未导入分区快照；可检查公开更新或导入本地快照。')
  return '<div class="metric-scroll"><table class="metric-table rankSourceTable"><thead><tr>'+
    '<th>体系</th><th>版本</th><th>整理来源</th><th>原始行数</th><th>导入时间</th><th>文件指纹</th><th>说明</th>'+
    '</tr></thead><tbody>'+sources.map(s=>'<tr><td>'+h({JCR:'JCR',CAS:'中科院',XR:'新锐'}[s.system]||s.system)+
      '</td><td>'+h(s.edition)+'</td><td><a href="'+h(s.url||RG.repository||'')+'" target="_blank" rel="noopener">'+
      h(s.source)+' ↗</a><br><small>'+h(s.source_type==='public_snapshot'?'公开第三方快照':s.source_type||'')+'</small></td><td>'+Number(s.rows||0).toLocaleString('zh-CN')+
      '</td><td>'+h(s.imported_at||'')+'</td><td><code title="'+h(s.sha256)+'">'+h(String(s.sha256||'').slice(0,12))+
      '…</code></td><td>'+h(s.notes||'')+'</td></tr>').join('')+'</tbody></table></div>'
}
function rankingCoverage(){
  const coverage=RG.coverage||[]
  return '<div class="rankCoverage">'+coverage.map(c=>{
    const total=Math.max(1,c.total||0)
    const seg=(value,cls)=>value?'<i class="'+cls+'" style="width:'+(100*value/total).toFixed(2)+'%" title="'+value+' 篇"></i>':''
    return '<article><div class="spread"><strong>'+h({JCR:'JCR',CAS:'中科院',XR:'新锐'}[c.system]||c.system)+
      '</strong><small>共 '+total.toLocaleString('zh-CN')+' 篇</small></div>'+
      '<div class="rankBar">'+seg(c.confirmed,'confirmed')+seg(c.none,'none')+seg(c.pending,'pending')+seg(c.missing,'missing')+'</div>'+
      '<div class="rankCounts"><span><b>'+c.confirmed+'</b> 有效分区</span><span><b>'+c.none+'</b> 无分区</span>'+
      '<span><b>'+c.pending+'</b> 待核验</span><span><b>'+c.missing+'</b> 未录入</span></div></article>'
  }).join('')+'</div>'
}
function rankingIssue(issue){
  const sys=issue.system?({JCR:'JCR',CAS:'中科院',XR:'新锐'}[issue.system]||issue.system):'期刊表'
  return '<div class="item rankIssue '+h(issue.level)+'">'+
    '<div class="spread"><span><span class="rankIssueKind">'+h(sys)+'</span> <strong>'+h(issue.title)+'</strong></span>'+
    '<small>'+h(issue.edition||'')+'</small></div>'+
    '<div class="rankIssueSubject">'+h(issue.subject)+'</div>'+
    '<p class="sub">'+h(issue.detail)+'</p></div>'
}
function rankingRuns(){
  const runs=RG.runs||[]
  if(!runs.length)return '<p class="sub">还没有本次升级后的检查任务记录；点击“检查公开更新”后会在这里留下结果与失败原因。</p>'
  return '<div class="metric-scroll"><table class="metric-table"><thead><tr><th>类型</th><th>开始</th><th>结束</th><th>状态</th><th>摘要</th><th>错误</th></tr></thead><tbody>'+
    runs.map(r=>'<tr><td>'+h(r.kind==='public-refresh'?'公开检查':'本地导入')+'</td><td>'+h(r.started_at||'')+
      '</td><td>'+h(r.finished_at||'')+'</td><td>'+h(r.status||'')+'</td><td>'+h(r.summary||'')+
      '</td><td>'+h(r.errors||'')+'</td></tr>').join('')+'</tbody></table></div>'
}
function journalTabs(){
  const tab=(key,label)=>'<button role="tab" aria-selected="'+(RJTab===key)+'" class="'+(RJTab===key?'active':'')+'" onclick="switchJournalTab(\''+key+'\')">'+label+'</button>'
  return '<div class="journalTabs" role="tablist">'+tab('catalog','期刊档案')+tab('verify','核验与来源')+'</div>'
}
function switchJournalTab(tab){
  RJTab=tab
  if(tab==='catalog'&&!RC&&!RCLoading&&!RCError){loadCatalog();return}
  render()
}
function rankingsPage(){
  if(!RG){
    if(!rankError&&!rankLoading)loadRankings()
    return journalTabs()+frame('期刊',rankError?'<p class="pdfNotice">读取失败：'+h(rankError)+' '+btn('重试','loadRankings()')+'</p>':'<p class="sub">正在读取本地期刊数据…</p>')
  }
  return journalTabs()+(RJTab==='catalog'?journalCatalogPage():rankingsVerifyPage())
}
function rankingsVerifyPage(){
  const counts=RG.issueCounts||{}
  const issueLabels={conflict:'同键多值','invalid-zone':'无效分区','invalid-issn':'ISSN 校验位','duplicate-identifier':'标识重复','duplicate-name':'同名多候选','missing-identifier':'缺少 ISSN','missing-source':'来源缺失','marker-conflict':'标记不一致'}
  const checks=RG.issues||[]
  const head=frame('期刊分区数据与核验',
    '<p class="sub">JCR、中科院分区、新锐分区分别匹配、分别显示。<strong>不参与现有 WoS/OpenAlex 被引评分。</strong>分区数据来自公开整理快照，AI 不生成或补齐分区事实。</p>'+
    '<div class="row"><button class="primary" '+(rankBusy?'disabled':'')+' onclick="rankAction(\'rankings-refresh\')">'+
    (rankBusy?'正在检查并导入…':'检查公开更新')+'</button>'+
    '<button '+(rankBusy?'disabled':'')+' onclick="rankAction(\'rankings-local\')">导入本地快照</button>'+
    '<button '+(rankBusy?'disabled':'')+' onclick="loadRankings()">重新核验</button>'+
    '<a class="btn" href="'+h(RG.repository||'')+'" target="_blank" rel="noopener">ShowJCR 来源仓库 ↗</a></div>'+
    '<p class="sub">上次检查：'+h(RG.lastCheck||'尚未检查')+
    (RG.lastError?' · <span class="rankWarn">'+h(RG.lastError)+'</span>':'')+
    ' · 当前 '+Number(RG.journals||0).toLocaleString('zh-CN')+' 本期刊、'+Number(RG.rankings||0).toLocaleString('zh-CN')+' 条分区记录。</p>'+
    '<p class="sub">'+h(RG.note||'')+'</p>', '<small>独立期刊指标</small>')
  const summary='<div class="rankSummary">'+
    '<div><b>'+checks.length+'</b><span>核验条目</span></div>'+
    '<div><b>'+checks.filter(i=>i.level==='error').length+'</b><span>硬错误</span></div>'+
    '<div><b>'+checks.filter(i=>i.level!=='error').length+'</b><span>提示项</span></div>'+
    '<div><b>'+Number(RG.ambiguousRecords||0).toLocaleString('zh-CN')+'</b><span>文献身份多候选</span></div>'+
    Object.entries(issueLabels).filter(([kind])=>counts[kind]).map(([kind,label])=>
      '<div class="minor"><b>'+counts[kind]+'</b><span>'+h(label)+'</span></div>').join('')+
    '</div>'
  const issues=(checks.length?paged('rankIssues',checks,JSON.stringify([RG.generatedAt,checks.length]),
    part=>lines(part.map(rankingIssue))):empty('当前数据没有发现异常。'))+
    '<p class="sub">核验规则：同一期刊、同一体系、同一年份/版本、同一类别只能有一个结论；发现多个值或无效分区时主徽标显示“待核验”，不会自动取最高值。不同类别、不同年份可以分别保留。没有记录显示“未录入”，只有来源明确写无分区/未分区/N/A/NA/NONE 才显示“无分区”。</p>'
  const notes='<div class="rankNotes">'+
    '<div><strong>来源边界</strong><p>批量来源仅使用无需申请、无需 Key、无需付费且允许公开下载的 ShowJCR 整理 CSV。JCR 的 Q1–Q4、中科院与 2026 新锐分区不是同一指标体系；SCImago 的 SJR 分区不混作 JCR。</p></div>'+
    '<div><strong>更新与核验</strong><p>“检查公开更新”只读取 ShowJCR 的公开 GitHub 目录和原始 CSV，按来源、体系和版本保存；下载或表头校验失败时不覆盖现有数据。旧版本快照保留用于对照，不在页面混作当前值。</p></div>'+
    '<div><strong>缺失与冲突</strong><p>匹配优先使用 ISSN/eISSN，没有标识时才尝试唯一刊名；同名多候选不自动关联。空值、来源明确无分区、多来源冲突分别是“未录入”“无分区”“待核验”。</p></div>'+
    '</div>'
  return head+frame('覆盖率 · 文献匹配状态',rankingCoverage()+'<p class="sub">按当前本地文献逐篇统计；同一篇文献的三个体系独立计数。</p>')+
    frame('核验结果',summary+issues)+
    frame('数据来源与版本',rankingSources())+
    frame('最近检查与导入',rankingRuns())+
    frame('使用边界',notes)
}
async function rankAction(action){
  if(rankBusy)return
  rankBusy=true;render()
  try{
    const result=await api(action,{})
    RG=result.overview||RG
    RC=null
    await load()
    const errors=result.errors||[]
    if(errors.length)toast((action==='rankings-refresh'?'公开更新部分失败：':'本地导入未完成：')+errors.join('；'))
    else toast(action==='rankings-refresh'?'已检查公开更新：更新 '+result.updated+' 个版本，'+result.skipped+' 个未变化':'已导入本地快照：'+result.updated+' 个版本')
  }catch(e){toast(e.message)}
  finally{rankBusy=false;if(V===17)render()}
}

function catalogSelect(id,options,value,change){
  return '<select id="'+id+'" aria-label="'+id+'" onchange="'+change+'">'+options.map(([key,label])=>
    '<option value="'+h(key)+'"'+(String(key)===String(value)?' selected':'')+'>'+h(label)+'</option>').join('')+'</select>'
}
function journalFilter(key,value){
  if(key!=='q'&&$('journalSearch'))RCFilters.q=$('journalSearch').value.trim()
  RCFilters[key]=value
  if(key==='system'){RCFilters.zone='';RCFilters.status=''}
  RCFilters.offset=0;RC=null;RCError=''
  loadCatalog()
}
function journalSearch(){
  RCFilters.q=(($('journalSearch')?.value)||'').trim()
  RCFilters.offset=0;RC=null;RCError=''
  loadCatalog()
}
function setCatalogLimit(value){
  RCFilters.limit=Number(value)||20;RCFilters.offset=0;RC=null;RCError=''
  loadCatalog()
}
function loadCatalog(offset){
  if(offset!=null)RCFilters.offset=Math.max(0,Number(offset)||0)
  RCLoading=true;RCError=''
  const wanted=JSON.stringify(RCFilters)
  if(V===17)render()
  api('jim-catalog',RCFilters).then(d=>{
    RCLoading=false
    if(JSON.stringify(RCFilters)!==wanted)return
    RC=d
    if(V===17)render()
  }).catch(e=>{
    RCLoading=false;RCError=e.message
    if(V===17)render()
  })
}
function catalogPager(){
  const total=RC.total||0,limit=RC.limit||20,offset=RC.offset||0
  const pages=Math.max(1,Math.ceil(total/limit)),page=Math.floor(offset/limit)+1
  const prev=Math.max(0,offset-limit),next=Math.min((pages-1)*limit,offset+limit)
  return '<div class="pager journalPager"><span>'+(total?offset+1+'–'+Math.min(total,offset+limit)+' / '+total:'0 / 0')+
    '</span><label>每页 '+catalogSelect('journalPageSize',[[20,'20'],[50,'50'],[100,'100']],limit,'setCatalogLimit(this.value)')+
    '</label><button '+(page<=1?'disabled':'')+' onclick="loadCatalog('+prev+')">上一页</button>'+
    '<span>第 '+page+' / '+pages+' 页</span><button '+(page>=pages?'disabled':'')+' onclick="loadCatalog('+next+')">下一页</button></div>'
}
function journalCatalogPage(){
  if(!RC){
    if(!RCLoading&&!RCError)loadCatalog()
    return frame('期刊档案',RCError?'<p class="pdfNotice">读取失败：'+h(RCError)+' '+btn('重试','loadCatalog()')+'</p>':
      '<p class="sub">正在读取期刊档案…</p>')
  }
  const system=RC.query.system||''
  const versions=RC.editions||{}
  const systemOptions=[['','全部体系'],['JCR','JCR'],['CAS','中科院'],['XR','新锐']]
  let zoneOptions=[['','全部分区']]
  if(system==='JCR')zoneOptions=zoneOptions.concat(['Q1','Q2','Q3','Q4'].map(x=>[x,x]))
  if(system==='CAS'||system==='XR')zoneOptions=zoneOptions.concat(['1区','2区','3区','4区'].map(x=>[x,x]))
  const statusOptions=[['','全部状态'],['confirmed','有效分区'],['none','无分区'],['pending','待核验'],['missing','未录入']]
  const sortOptions=[['papers','本库论文数'],['name','刊名'],['JCR','JCR 分区：优→劣'],['CAS','中科院分区：优→劣'],['XR','新锐分区：优→劣']]
  const filters='<div class="row journalFilters"><input id="journalSearch" class="fill" type="search" placeholder="期刊名、ISSN 或 eISSN" value="'+h(RC.query.q||'')+
    '" onkeydown="if(event.key===\'Enter\')journalSearch()">'+
    catalogSelect('journalSystem',systemOptions,system,"journalFilter('system',this.value)")+
    catalogSelect('journalZone',zoneOptions,RC.query.zone||'',"journalFilter('zone',this.value)")+
    catalogSelect('journalStatus',statusOptions,RC.query.status||'',"journalFilter('status',this.value)")+
    catalogSelect('journalSort',sortOptions,RC.query.sort||'papers',"journalFilter('sort',this.value)")+
    btn('检索','journalSearch()','primary')+'</div>'
  const rows=RC.items||[]
  const list=rows.length?lines(rows.map(item=>{
    const badge=['jcr','cas','xr'].map(id=>rankingBadge(item,id)).join('')
    return '<div class="item journalCatalogItem"><div class="spread"><button class="link name" onclick="journalDetail(\''+h(item.journal_key)+'\')">'+
      h(item.name)+'</button><span class="journalPaperCount">本库 '+Number(item.paper_count||0).toLocaleString('zh-CN')+' 篇</span></div>'+
      '<div class="pub">'+badge+'</div><div class="journalMeta">'+
      h([item.issn&&'ISSN '+item.issn,item.eissn&&'eISSN '+item.eissn].filter(Boolean).join(' · ')||'无 ISSN/eISSN')+'</div></div>'
  })):empty('没有符合当前条件的期刊')
  return frame('期刊档案',
    '<p class="sub">以期刊实体为单位浏览。点击期刊查看标识、分区明细和本库论文；点击文献列表中的徽标也可打开这里。分区不参与论文被引评分。</p>'+
    filters+'<p class="sub">JCR '+(versions.JCR||'未录入')+' · 中科院 '+(versions.CAS||'未录入')+' · 新锐 '+(versions.XR||'未录入')+
    '；共 '+Number(RC.total||0).toLocaleString('zh-CN')+' 本匹配。</p>'+list+catalogPager(),
    '<small>独立期刊档案</small>')
}
function journalProfile(d){
  const j=d.journal||{},current=Object.assign({},d.current,{journal_key:''})
  const ids=(d.identifiers||[]).map(x=>(x.id_type==='ISSN-L'?'ISSN-L':x.id_type)+' '+x.normalized+(x.is_valid?'':'（校验位不符）'))
  const badges=['jcr','cas','xr'].map(id=>rankingBadge(current,id)).join('')
  const papers=d.papers||[]
  const history=(d.history||[]).map(x=>'<tr><td>'+h(x.system_name||x.system)+'</td><td>'+h(x.edition)+'</td><td>'+h(x.zone_label)+
    '</td><td>'+h(x.warning||'')+'</td></tr>').join('')
  const profile='<div id="journalView"><div class="paperHead"><div class="paperEyebrow">期刊档案 · '+h(j.journal_key||'')+'</div>'+
    '<h2>'+h(j.name||'未命名期刊')+'</h2><p>'+h(ids.join(' · ')||'无 ISSN/eISSN')+'</p>'+
    '<div class="pub">'+badges+'</div></div>'+
    rankingDetails(current)+
    '<details class="journalHistory"><summary>全部版本记录 · '+(d.history||[]).length+'</summary><div class="metric-scroll">'+
    '<table class="metric-table"><thead><tr><th>体系</th><th>版本</th><th>主结论</th><th>预警</th></tr></thead><tbody>'+history+'</tbody></table></div>'+
    '<p class="sub">后续年度快照会按体系、版本和类别分别保留；此处不会用采集时间代替数据版本。</p></details>'+
    '<h3 class="journalPapersTitle">本库论文 · '+papers.length+' 篇</h3>'+
    (papers.length?lines(papers.map(p=>'<div class="item"><div class="spread"><button class="link name" onclick="detail('+p.id+')">'+
      h(p.title||p.doi||paperID(p.id))+'</button><small>'+h([p.year,p.doc_type].filter(Boolean).join(' · '))+'</small></div>'+
      '<div class="muted">'+paperID(p.id)+' · '+h(p.journal||'')+'</div></div>')):empty('本库还没有与该期刊关联的论文'))+
    '<p class="sub">来源：ShowJCR 公开整理快照，仅供本机个人科研参考；期刊信息与论文评分相互独立。</p></div>'
  panel(profile)
}
async function journalDetail(key){
  if(!key)return
  try{
    journalProfile(await api('jim-journal',{journal_key:key}))
  }catch(e){toast('读取期刊档案失败：'+e.message)}
}
