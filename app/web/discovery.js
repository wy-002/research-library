const keywordModes=['保留原词','合并 DAS 词形','常用词归一']
const keywordFamilies=[
  ['Distributed acoustic sensing (DAS)','distributed acoustic sensing','das','distributed acoustic sensor','distributed acoustic sensors'],
  ['Distributed temperature sensing (DTS)','distributed temperature sensing','dts'],
  ['Optical fiber sensors','optical fiber sensor','fiber optic sensors','fiber optic sensor'],
  ['Artificial intelligence (AI)','artificial intelligence','ai'],
  ['Machine learning','machine learning (ml)'],
  ['Deep learning','deep learning (dl)'],
  ['Convolutional neural network','convolutional neural networks','convolutional neural network (cnn)','cnn'],
  ['Phase-sensitive OTDR','phase sensitive optical time domain reflectometry','phase sensitive otdr','φotdr','φ otdr']
]
function canonicalKeyword(word,mode){
  if(mode==='保留原词')return word
  if(mode==='合并 DAS 词形')return /^(?:das|distributed acoustic sensing(?:\s*\(das\))?)$/i.test(word)?keywordFamilies[0][0]:word
  const key=word.normalize('NFKC').toLowerCase().replace(/fibre/g,'fiber').replace(/[-–‑]+/g,' ').replace(/\s+/g,' ').trim()
  return keywordFamilies.find(row=>row.some(w=>w.toLowerCase().replaceAll('-',' ')===key))?.[0]||word
}
function keywordChanges(docs){
  const changes=new Map()
  for(const r of docs)for(const w of r.facets.作者关键词){
    const target=canonicalKeyword(w,'常用词归一')
    if(target===w)continue
    if(!changes.has(target))changes.set(target,new Set())
    changes.get(target).add(w)
  }
  return '<details><summary>检查归一规则 · '+changes.size+' 组</summary><p>仅在当前分析中按篇合并，缩写可能有歧义，可切回原词。</p>'+
    [...changes].map(([k,v])=>'<p>'+h([...v].join('、'))+' → <b>'+h(k)+'</b></p>').join('')+'</details>'
}
let partnerCount=24,partnerMin=2,partnerModel,partnerChosen=-1
function partnerTools(){
  return '<div class="row">高频机构 '+select('机构数量',[12,24,36],partnerCount,'partnerCount=+this.value;paintAtlas()')+
    ' 至少共同署名 '+select('共同署名篇数',[1,2,3,5,10],partnerMin,'partnerMin=+this.value;paintAtlas()')+' 篇</div>'
}
function drawPartners(docs){
  partnerModel=computeTopics(docs,partnerCount,partnerMin,false,'机构')
  partnerChosen=-1
  const {nodes,edges,covered}=partnerModel
  positionTopics(nodes,edges)
  edges.sort((a,b)=>b.items.length-a.items.length)
  $('atlasFoot').textContent='机构字段覆盖 '+covered+' / '+docs.length+' 篇。每篇对同一机构对只计一次。连线宽度表示共同署名篇数，颜色表示聚类。机构与下属单位可能同时出现，需结合原文判断合作关系。'
  if(!covered){$('atlasBody').innerHTML=empty('无机构数据');return}
  showPartners(-1)
}
function showPartners(i){
  const {nodes,edges}=partnerModel
  partnerChosen=i
  const links=edges.map((e,j)=>{
    if(i!==-1&&i!==e.i&&i!==e.j)return ''
    const a=nodes[e.i],b=nodes[e.j]
    return '<line x1="'+a.x+'" y1="'+a.y+'" x2="'+b.x+'" y2="'+b.y+'" stroke="#508898" opacity=".58" stroke-width="'+(1+Math.sqrt(e.items.length))+'" onclick="partnerPair('+j+')"><title>'+h(a.word+' × '+b.word)+' · '+e.items.length+' 篇</title></line>'
  }).join('')
  const dots=nodes.map(n=>'<g transform="translate('+n.x+' '+n.y+')" onclick="showPartners('+n.i+')"><title>'+h(n.word)+'</title><circle r="'+n.r+'" fill="'+topicColor(n)+'" stroke="'+(i===n.i?'#222':'white')+'" stroke-width="2"/><text text-anchor="middle" y="4" font-size="12" fill="white">'+(n.i+1)+'</text></g>').join('')
  const key=nodes.map(n=>'<button aria-pressed="'+(n.i===i)+'" onclick="showPartners('+n.i+')"><b style="background:'+topicColor(n)+'">'+(n.i+1)+'</b><span>'+h(n.word)+'</span><strong>'+n.items.length+'</strong></button>').join('')
  const pairs=edges.map((e,j)=>i<0||e.i===i||e.j===i?btn(h(nodes[e.i].word+' × '+nodes[e.j].word)+' · '+e.items.length+' 篇','partnerPair('+j+')','link'):'').filter(Boolean)
  $('atlasBody').innerHTML='<div class="topic-grid"><svg viewBox="0 0 620 400" aria-label="机构合作网络">'+links+dots+'</svg><div class="topic-key">'+key+'</div></div>'+
    (i<0?'':btn('显示全部','showPartners(-1)')+btn('查看该机构全部论文','atlasPapers(partnerModel.nodes[partnerChosen].items,partnerModel.nodes[partnerChosen].word)'))+
    '<h3>共同署名 · '+pairs.length+' 对</h3><div class="topic-links treebox">'+(pairs.join('')||'当前阈值下无合作对')+'</div>'
}
function partnerPair(j){
  const {nodes,edges}=partnerModel,e=edges[j]
  atlasPapers(e.items,nodes[e.i].word+' × '+nodes[e.j].word)
}
let burstMode='保留原词', burstMin=5,burstItems=[]
function burstTools(){
  return '<div class="row">'+select('突现词处理',keywordModes,burstMode,'burstMode=this.value;paintAtlas()')+
    ' 至少出现 '+select('突现篇数',[3,5,10,20],burstMin,'burstMin=+this.value;paintAtlas()')+' 篇</div>'
}
// Two-state binomial model. Entry into the elevated state incurs a log-length penalty.
function burstSeries(docs,cutoff,mode,minimum){
  const years=new Map(),words=new Map()
  for(const r of docs){
    const year=Number(r.year)
    if(!year||year>cutoff||!r.facets.作者关键词.length)continue
    years.set(year,(years.get(year)||0)+1)
    for(const w of new Set(r.facets.作者关键词.map(x=>canonicalKeyword(x,mode)))){
      if(!words.has(w))words.set(w,[])
      words.get(w).push(r)
    }
  }
  const axis=[...years.keys()].sort((a,b)=>a-b),total=[...years.values()].reduce((a,b)=>a+b,0),results=[]
  if(axis.length<3)return []
  for(const [word,rows] of words){
    if(rows.length<minimum||rows.length===total)continue
    const base=rows.length/total,high=Math.min(2*base,.999999),penalty=Math.log(axis.length)
    let gain=0,start=0
    const hits=new Map(tally(rows,r=>+r.year))
    const trace=[]
    for(const y of axis){
      const k=hits.get(y)||0,n=years.get(y)
      const ll=k*Math.log(high/base)+(n-k)*Math.log((1-high)/(1-base))
      trace.push({y,ll,k,n})
    }
    // Recover disjoint intervals from the optimal state path. Gaps break intervals.
    let low=0,up=-Infinity
    for(let j=0;j<trace.length;j++){
      const t=trace[j],gap=j>0&&t.y>trace[j-1].y+1
      t.prevLow=up>low
      const best=Math.max(low,up)
      t.prevHigh=!gap&&up>low-penalty
      up=(gap?best-penalty:Math.max(up,low-penalty))+t.ll
      if(gap)t.prevHigh=t.prevLow
      low=best
    }
    let active=up>low
    for(let j=trace.length-1;j>=0;j--){
      const t=trace[j]
      t.active=active;active=active?t.prevHigh:t.prevLow
    }
    for(let j=0;j<trace.length;j++){
      if(!trace[j].active)continue
      gain=-penalty;start=trace[j].y
      let count=0,n=0
      do{
        gain+=trace[j].ll;count+=trace[j].k;n+=trace[j].n;j++
      }while(j<trace.length&&trace[j].active&&trace[j].y===trace[j-1].y+1)
      const end=trace[--j].y
      if(gain>0&&count>=3)results.push({word,start,end,gain,count,n,base,items:rows.filter(r=>r.year>=start&&r.year<=end)})
    }
  }
  return results.sort((a,b)=>b.gain-a.gain)
}
function drawBursts(){
  const cutoff=atlasYear||atlasYears.at(-1)
  burstItems=burstSeries(atlasDocs,cutoff,burstMode,burstMin)
  const top=burstItems.slice(0,25)
  $('atlasBody').innerHTML=(burstMode==='常用词归一'?keywordChanges(atlasDocs):'')+
    '<h3>截至 '+(cutoff||'—')+' 年 · '+burstItems.length+' 个候选时段</h3>'+
    (top.length?'<div class="metric-scroll"><table class="metric-table"><thead><tr><th>关键词 · 前 25</th><th>时段</th><th>篇数 / 样本</th><th>期内占比</th><th>全期占比</th><th>得分</th></tr></thead><tbody>'+
      top.map((r,i)=>'<tr><th>'+btn(h(r.word),'atlasPapers(burstItems['+i+'].items,burstItems['+i+'].word)','link')+'</th><td>'+r.start+'–'+r.end+'</td><td>'+r.count+' / '+r.n+'</td><td>'+(100*r.count/r.n).toFixed(1)+'%</td><td>'+(100*r.base).toFixed(1)+'%</td><td style="background:rgba(20,150,130,'+(.42*r.gain/top[0].gain)+')">'+r.gain.toFixed(2)+'</td></tr>').join('')+'</tbody></table></div>':empty('没有达到条件的突现词，至少需要三个有关键词的发表年。'))
  $('atlasFoot').textContent='仅使用有作者关键词的论文。二状态二项模型以全期篇频占比为基线，高状态为两倍基线（上限接近 1），进入惩罚为有效年份数的自然对数。按对数似然增益扣除惩罚排序，时段内至少 3 篇。仅用于筛选，得分不是显著性，末年可能不完整。'
}
