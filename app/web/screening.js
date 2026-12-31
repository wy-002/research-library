// Percentiles use the full library, independent of search terms and pagination.
function percentiles(rows,key){
  const ranks=new Map()
  rows.sort((a,b)=>a[key]-b[key])
  for(let i=0,j;i<rows.length;i=j){
    j=i+1
    while(j<rows.length && +rows[j][key]===+rows[i][key])j++
    const mid=50*(i+j)/rows.length
    for(let k=i;k<j;k++)ranks.set(rows[k],mid)
  }
  return ranks
}
function hasCitations(v){
  return v!=null && String(v).trim()!=='' && Number.isInteger(+v) && +v>=0
}
function rankLibrary(records,year){
  for(const r of records){
    const y=Number(r.year)
    r.rankInfo={year:y>=1500 && Number.isInteger(y) && y<=year+1?y:null,sources:[]}
  }
  for(const key of ['wos','oa']){
    const rows=records.filter(r=>hasCitations(r[key]))
    const global=percentiles(rows,key),cohorts=new Map()
    for(const r of rows){
      const y=r.rankInfo.year
      if(!cohorts.has(y))cohorts.set(y,[])
      cohorts.get(y).push(r)
    }
    for(const [y,group] of cohorts){
      const n=group.length,annual=percentiles(group,key)
      // Small cohorts borrow more weight from the full collection.
      const weight=y ? .65*n/(n+10):0
      for(const r of group){
        const overall=global.get(r),sameYear=annual.get(r)
        r.rankInfo.sources.push({key,n,sameYear,overall,weight,pct:weight*sameYear+(1-weight)*overall})
      }
    }
  }
  for(const r of records){
    const sources=r.rankInfo.sources
    r.screenScore=sources.length?Math.round(sources.reduce((sum,x)=>sum+x.pct,0)/sources.length):null
  }
}
let scoreFloor=0
function scoreCollection(){
  rankLibrary(D.records,new Date().getFullYear())
}
function applyScreen(clear=false){
  scoreFloor=clear?0:Math.max(0,Math.min(100,Math.round(Number($('scoreFloor').value)||0)))
  settings.sort='screenScore'
  settings.desc=true
  localStorage.rksView=JSON.stringify(settings)
  refreshResults()
}
function screenTools(){
  return '<details class="screenConfig"><summary>按分数筛选'+(scoreFloor?' · ≥ '+scoreFloor+' 分':'')+'</summary>'+
    '<div class="row"><label>最低分 <input type="number" id="scoreFloor" min="0" max="100" value="'+scoreFloor+'"></label>'+
    btn('应用并降序','applyScreen()','primary')+btn('重置','applyScreen(true)')+'</div>'+
    '<p>按同年和全库被引排名综合计算。WoS 与 OpenAlex 分别排名后取平均。缺少两项时显示 —，设置正数门槛后排除。</p></details>'
}
function scoreText(r){
  return Number.isFinite(r.screenScore)?r.screenScore+' 分':'—'
}
function scoreExplanation(r){
  const m=r.rankInfo
  const sources=m.sources.map(s=>(s.key==='wos'?'WoS':'OpenAlex')+' '+h(r[s.key])+' 次 · '+
    (m.year?'同年 '+s.n+' 篇，百分位 '+s.sameYear.toFixed(1)+' × '+(100*s.weight).toFixed(1)+'% ＋ ':'')+
    '全库百分位 '+s.overall.toFixed(1)+' × '+(100*(1-s.weight)).toFixed(1)+'% ≈ '+s.pct.toFixed(1)+' 分')
  return '<details class="scoreExplain"><summary>评分依据</summary><p>'+(sources.join('<br>')||'暂无有效引用数据，暂不评分。')+'</p>'+
    '<p>同年权重为 65% × 同年样本数 ÷（同年样本数 + 10），其余为全库权重。缺年份只用全库排名。同引用取并列中点，零引用参与排名。取可用来源均分后四舍五入，不累加引用次数。分数只反映库内被引表现。</p></details>'
}
const rankingKinds={
  jcr:{label:'JCR',value:'jcr_quartile',status:'jcr_status',year:'jcr_year',details:'jcr_details',top:'jcr_top',warning:'jcr_warning',note:'jcr_note'},
  cas:{label:'中科院',value:'cas_zone',status:'cas_status',year:'cas_year',details:'cas_details',top:'cas_top',warning:'cas_warning',note:'cas_note'},
  xr:{label:'新锐',value:'xr_zone',status:'xr_status',year:'xr_year',details:'xr_details',top:'xr_top',warning:'xr_warning',note:'xr_note'}
}
function jcrValue(raw){
  const value=String(raw||'').trim().toUpperCase().replace(/^([1-4])$/,'Q$1')
  return /^Q[1-4]$/.test(value)?value:''
}
function zoneValue(raw){
  const match=String(raw||'').trim().match(/^([1-4])/u)
  return match?match[1]+'区':''
}
function rankingInfo(r,id){
  const cfg=rankingKinds[id],raw=String(r[cfg.value]||'').trim()
  const normalize=id==='jcr'?jcrValue:zoneValue
  let status=r[cfg.status]||''
  let zone=normalize(raw)
  if(!status){
    if(zone)status='confirmed'
    else if(/^(无分区|未分区|N\/A|NA|NONE)$/i.test(raw))status='none'
    else if(raw)status='pending'
    else status='missing'
  }
  if(status==='confirmed'&&!zone)zone=normalize(raw)
  if(status==='none')zone='无分区'
  if(status==='pending')zone='待核验'
  return {status,zone:status==='missing'?'':zone,top:!!r[cfg.top],warning:r[cfg.warning]||'',
    year:r[cfg.year]||'',details:Array.isArray(r[cfg.details])?r[cfg.details]:[],note:r[cfg.note]||''}
}
function rankingTitle(r,id,info){
  const cfg=rankingKinds[id]
  let title=''
  if(info.status==='confirmed')title='已确认'+cfg.label+'分区'+(info.year?' · '+info.year:'')
  else if(info.status==='none')title='来源明确标记为无分区'
  else if(info.status==='pending')title=info.note||'同一期刊、体系、版本和类别存在冲突或异常，待核验'
  else title='当前库尚未录入或匹配该期刊的 '+cfg.label+' 分区，不代表无分区'
  if(info.details.length){
    title+='；'+info.details.map(d=>{
      const kind={major:'大类',minor:'小类',jcr:'JCR',legacy:'历史字段'}[d.category_type]||d.category_type
      return kind+' '+d.category+'：'+d.zone+(d.conflict?'（冲突）':'')+(d.top?' · Top':'')
    }).join('；')
  }
  if(info.warning)title+='；预警：'+info.warning
  return title
}
function rankingBadge(r,id){
  const cfg=rankingKinds[id],info=rankingInfo(r,id)
  const level=info.status==='confirmed'?'q'+(id==='jcr'?info.zone.slice(1):info.zone[0]):
    info.status==='none'?'none':info.status==='pending'?'pending':'unknown'
  let label=cfg.label+' '+(info.status==='confirmed'?info.zone:info.status==='none'?'无分区':info.status==='pending'?'待核验':'未录入')
  if(info.status==='confirmed'&&info.top)label+=' · Top'
  if(info.warning)label+=' · 预警'
  const cls=(id==='jcr'?'jcrBadge':'rankBadge '+id)+' '+level
  const open=r.journal_key?' data-journal="'+h(r.journal_key)+'" onclick="journalDetail(this.dataset.journal)" onkeydown="if(event.key===\'Enter\')journalDetail(this.dataset.journal)" role="link" tabindex="0"':''
  return '<span class="'+cls+'"'+open+' title="'+h(rankingTitle(r,id,info))+'">'+h(label)+'</span>'
}
function citationBadges(r){
  return ['jcr','cas','xr'].map(id=>rankingBadge(r,id)).join('')+
    ['wos','oa'].map(k=>'<span class="citeBadge '+k+'">'+(k==='wos'?'WoS':'OpenAlex')+' '+(hasCitations(r[k])?Number(r[k]).toLocaleString('zh-CN'):'—')+'</span>').join('')
}
function rankingDetails(r){
  const typeNames={jcr:'JCR 类别',major:'大类',minor:'小类',legacy:'历史字段'}
  const sections=['jcr','cas','xr'].map(id=>{
    const info=rankingInfo(r,id),name=id==='cas'?'中科院':rankingKinds[id].label
    const status={confirmed:'已确认',none:'无分区',pending:'待核验',missing:'未录入'}[info.status]
    const rows=info.details.map(d=>'<div class="rankDetailRow'+(d.conflict?' conflict':'')+'">'+
      '<span>'+h(typeNames[d.category_type]||d.category_type)+' · '+h(d.category)+'</span>'+
      '<strong>'+h(d.zone)+(d.conflict?'（冲突）':'')+(d.top?' · Top':'')+'</strong>'+
      '<small>'+h([d.edition,d.source].filter(Boolean).join(' · '))+'</small></div>').join('')
    return '<section><h4>'+h(name)+(info.year?' · '+h(info.year):'')+
      ' <span class="rankStatus '+h(info.status)+'">'+h(status)+'</span></h4>'+
      (rows||'<p class="sub">'+(info.note||{confirmed:'已确认分区',none:'来源明确标记为无分区',pending:'存在冲突或异常，暂不形成结论',missing:'本地没有匹配到分区记录，不代表无分区'}[info.status])+'</p>')+
      (info.warning?'<p class="sub">预警：'+h(info.warning)+'</p>':'')+'</section>'
  }).join('')
  return '<details class="rankingDetails"><summary>期刊分区明细 <small>JCR / 中科院 / 新锐分别核对，不参与被引评分</small></summary>'+
    (r.rank_identity==='ambiguous'?'<p class="pdfNotice">该文献的期刊身份匹配到多个候选，分区均显示“待核验”。</p>':'')+
    '<div class="rankDetailGrid">'+sections+'</div></details>'
}
function scoreBadge(r){
  return '<span class="paperMetrics"><span class="listScore" title="评分（百分制）">'+scoreText(r)+'</span>'+citationBadges(r)+'</span>'
}
