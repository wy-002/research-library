// Ranking order helpers. Q1/1区 is the best value; missing and pending never
// turn into "worse" or "better" numeric ranks.
const journalSortSystems={jcr_quartile:'jcr',cas_zone:'cas',xr_zone:'xr'}
let rankFilter=''
function setRankFilter(value){rankFilter=value}
function isJournalRankField(k){return Boolean(journalSortSystems[k])}
function journalSortValue(r,k){
  const info=rankingInfo(r,journalSortSystems[k])
  const at={confirmed:0,none:1,pending:2,missing:3}[info.status]??3
  return {at,rank:info.status==='confirmed'?Number(info.zone.match(/[1-4]/)?.[0]||9):9,info}
}
function compareJournalRanking(a,b,k,desc){
  const x=journalSortValue(a,k),y=journalSortValue(b,k)
  if(x.at!==y.at)return x.at-y.at
  if(x.at!==0)return 0
  return desc?x.rank-y.rank:y.rank-x.rank
}
function journalSortDirection(k,desc){
  if(!isJournalRankField(k))return desc?'↓ 降序':'↑ 升序'
  return desc?'最优 → 最差':'最差 → 最优'
}
function journalSortMark(k,desc){
  if(!isJournalRankField(k))return desc?' ↓':' ↑'
  return desc?' · 最优':' · 最差'
}
function journalRankCell(r,k){
  const system=journalSortSystems[k]
  return system?rankingBadge(r,system):h(r[k]??'—')
}
function journalRankFilterMatch(r){
  if(!rankFilter)return true
  const [id,zone]=rankFilter.split(':')
  const info=rankingInfo(r,id)
  return info.status==='confirmed'&&info.zone===zone
}
function journalRankFilterControl(){
  const groups=[
    ['JCR','jcr',['Q1','Q2','Q3','Q4']],
    ['中科院','cas',['1区','2区','3区','4区']],
    ['新锐','xr',['1区','2区','3区','4区']]
  ]
  return '<label>期刊分区 <select id="rankFilter" aria-label="期刊分区筛选" onchange="rankFilter=this.value;render()">'+
    '<option value="">不限</option>'+groups.map(([label,id,zones])=>
      '<optgroup label="'+label+'">'+zones.map(zone=>'<option value="'+id+':'+zone+'" '+(rankFilter===id+':'+zone?'selected':'')+'>'+
        label+' '+zone+'</option>').join('')+'</optgroup>').join('')+'</select></label>'
}
