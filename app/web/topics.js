// Keyword network calculated locally from the same filtered records as the matrix.
let topicAliases='保留原词', topicDensity='突出强关联'
let topicLimit=24, topicMinimum=2, topicModel, topicSelected=-1, topicScale='篇数'
const topicColors=['#006d67','#415da1','#ad521d','#804794','#487330','#a53c62','#336879','#80611d']
function computeTopics(docs,limit,minimum,mergeDAS=false,field="作者关键词"){
  const wordsFor=doc=>new Set((doc.facets[field]||[]).map(w=>mergeDAS?canonicalKeyword(w,mergeDAS===true?'合并 DAS 词形':mergeDAS):w))
  const byTerm=new Map()
  let covered=0
  for(const r of docs){
    const terms=wordsFor(r)
    if(terms.size)covered++
    for(const word of terms){
      if(!byTerm.has(word))byTerm.set(word,[])
      byTerm.get(word).push(r)
    }
  }
  const nodes=[...byTerm].sort(([a,x],[b,y])=>y.length-x.length||a.localeCompare(b,'zh'))
    .slice(0,limit).map(([word,items],i)=>({word,items,i,degree:0}))
  const index=new Map(nodes.map(n=>[n.word,n.i])), pairs=new Map()
  for(const doc of docs){
    const ids=[...wordsFor(doc)].map(w=>index.get(w)).filter(i=>i!==undefined).sort((a,b)=>a-b)
    for(let a=0;a<ids.length;a++)for(let b=a+1;b<ids.length;b++){
      const i=ids[a],j=ids[b],key=i*limit+j
      if(!pairs.has(key))pairs.set(key,{i,j,items:[]})
      pairs.get(key).items.push(doc)
    }
  }
  const edges=[...pairs.values()].filter(e=>e.items.length>=minimum)
  let total=0
  for(const e of edges){
    const x=nodes[e.i],y=nodes[e.j]
    e.w=e.items.length/Math.sqrt(x.items.length*y.items.length)
    x.degree+=e.w;y.degree+=e.w;total+=e.w
  }
  edges.sort((a,b)=>b.w-a.w||a.i-b.i||a.j-b.j)
  // Greedy modularity maximization on the cosine-weighted undirected graph.
  const parts=nodes.filter(n=>n.degree>0).map(n=>[n.i])
  while(parts.length>1){
    const owner=[],sum=parts.map((ids,k)=>ids.reduce((s,i)=>{owner[i]=k;return s+nodes[i].degree},0))
    const between=parts.map(()=>parts.map(()=>0))
    for(const e of edges){
      const a=owner[e.i],b=owner[e.j]
      between[a][b]+=e.w;between[b][a]+=e.w
    }
    let gain=1e-12,merge
    for(let a=0;a<parts.length;a++)for(let b=a+1;b<parts.length;b++){
      const delta=between[a][b]-sum[a]*sum[b]/(2*total)
      if(delta>gain){gain=delta;merge=[a,b]}
    }
    if(!merge)break
    const [a,b]=merge
    parts[a].push(...parts[b]);parts.splice(b,1)
  }
  const clusters=parts.map((ids,k)=>{
    ids.sort((a,b)=>a-b)
    ids.forEach(i=>nodes[i].group=k)
    const items=[...new Set(ids.flatMap(i=>nodes[i].items))]
    return {ids,items,label:ids.slice(0,2).map(i=>nodes[i].word).join(' / ')}
  })
  const years=new Map()
  for(const r of docs)if(/^\d{4}$/.test(String(r.year))){
    const y=String(r.year)
    if(!years.has(y))years.set(y,[])
    years.get(y).push(r)
  }
  const strong=new Set()
  for(const n of nodes){
    edges.filter(e=>e.i===n.i||e.j===n.i).slice(0,3).forEach(e=>strong.add(e))
  }
  return {nodes,edges,clusters,strong,covered,years:[...years].sort(([a],[b])=>b.localeCompare(a))}
}
function topicColor(n){return n.group===undefined?'#71818d':topicColors[n.group%topicColors.length]}
function positionTopics(nodes,edges){
  const order=[...nodes].sort((a,b)=>(a.group??100)-(b.group??100)||a.i-b.i)
  order.forEach((n,i)=>{
    const angle=i*2*Math.PI/nodes.length
    n.x=310+230*Math.cos(angle);n.y=200+150*Math.sin(angle)
    n.r=10+15*Math.sqrt(n.items.length/nodes[0].items.length)
  })
  for(let step=0;step<145;step++){
    for(const n of nodes){n.dx=(310-n.x)*.018;n.dy=(200-n.y)*.018}
    function push(a,b,f){
      a.dx+=f*(b.x-a.x);a.dy+=f*(b.y-a.y)
      b.dx-=f*(b.x-a.x);b.dy-=f*(b.y-a.y)
    }
    for(const a of nodes)for(const b of nodes)if(a.i<b.i){
      const d=Math.max(.1,Math.hypot(a.x-b.x,a.y-b.y))
      push(a,b,-(13000/(d*d)+Math.max(0,a.r+b.r+16-d)*.45)/d)
    }
    for(const e of edges)push(nodes[e.i],nodes[e.j],.008+.3*e.w)
    for(const n of nodes){
      const t=Math.min(1,(145-step)/40)
      n.x=Math.min(590,Math.max(30,n.x+t*Math.max(-8,Math.min(8,n.dx))))
      n.y=Math.min(370,Math.max(30,n.y+t*Math.max(-8,Math.min(8,n.dy))))
    }
  }
  // Keep labels separate even when strong edges pull adjacent terms together.
  for(let pass=0;pass<100;pass++){
    let adjusted=false
    for(const a of nodes)for(const b of nodes)if(a.i<b.i){
      const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)
      const shift=(a.r+b.r+6-d)/2
      if(shift<=.01)continue
      const x=d?dx/d:1,y=d?dy/d:0
      a.x=Math.max(30,Math.min(590,a.x-shift*x))
      b.x=Math.max(30,Math.min(590,b.x+shift*x))
      a.y=Math.max(30,Math.min(370,a.y-shift*y))
      b.y=Math.max(30,Math.min(370,b.y+shift*y))
      adjusted=true
    }
    if(!adjusted)break
  }
}
function topicGraph(){
  const {nodes,edges}=topicModel, chosen=topicSelected
  const active=edges.filter(e=>chosen<0||e.i===chosen||e.j===chosen)
  const visible=new Set(active.flatMap(e=>[e.i,e.j]))
  const paths=edges.map((e,k)=>{
    if(chosen<0&&topicDensity==='突出强关联'&&!topicModel.strong.has(e))return ''
    const a=nodes[e.i],b=nodes[e.j]
    return '<line x1="'+a.x+'" y1="'+a.y+'" x2="'+b.x+'" y2="'+b.y+'" stroke="#477687" stroke-width="'+(1+9*e.w)+'" opacity="'+(active.includes(e)?.52:.055)+'" onclick="topicPair('+k+')"><title>'+h(a.word+' × '+b.word+' · '+e.items.length+' 篇')+'</title></line>'
  }).join('')
  const dots=nodes.map(n=>'<g transform="translate('+n.x+' '+n.y+')" opacity="'+(chosen<0||n.i===chosen||visible.has(n.i)?1:.25)+'" onclick="selectTopic('+n.i+')"><title>'+h(n.word)+' · '+n.items.length+' 篇</title><circle r="'+n.r+'" fill="'+topicColor(n)+'" stroke="'+(chosen===n.i?'#172f37':'white')+'" stroke-width="2"/><text text-anchor="middle" y="4" font-size="12" fill="white">'+(n.i+1)+'</text></g>').join('')
  const legend=nodes.map(n=>'<button aria-pressed="'+(chosen===n.i)+'" onclick="selectTopic('+n.i+')"><b style="background:'+topicColor(n)+'">'+(n.i+1)+'</b><span>'+h(n.word)+'</span><strong>'+n.items.length+'</strong></button>').join('')
  const n=nodes[chosen]
  const pairs=active.slice(0,8).map(e=>btn(h(nodes[e.i].word+' × '+nodes[e.j].word)+' · '+e.items.length+' 篇','topicPair('+edges.indexOf(e)+')','link')).join('')
  return '<div class="topic-grid"><svg viewBox="0 0 620 400" aria-label="作者关键词共现网络">'+paths+dots+'</svg><div class="topic-key">'+legend+'</div></div>'+
    '<div class="row">'+(n?btn('显示全部','selectTopic(-1)')+btn(h(n.word)+' · 查看 '+n.items.length+' 篇','topicDocs(topicModel.nodes[topicSelected].items,topicModel.nodes[topicSelected].word)','primary'):'')+'</div>'+
    '<h3>'+(n?'相关关键词对':'关联最强的关键词对')+' · 按余弦相似度排序</h3><div class="topic-links">'+(pairs||'当前阈值下无连线，可降低共现篇数。')+'</div>'
}
function selectTopic(i){
  topicSelected=topicSelected===i?-1:i
  const box=$('topicGraph'),scroll=box.querySelector('.topic-key').scrollTop
  box.innerHTML=topicGraph()
  box.querySelector('.topic-key').scrollTop=scroll
}
function topicDocs(docs,title){
  const show=()=>panel('<h2>'+h(title)+' · '+docs.length+' 篇</h2>'+paged('topicDocs',docs,title,part=>lines(part.map(r=>paper(r))),show))
  show()
}
function topicPair(i){
  const {nodes,edges}=topicModel,e=edges[i]
  topicDocs(e.items,nodes[e.i].word+' × '+nodes[e.j].word)
}
function topicYear(k,j){
  const {clusters,years}=topicModel
  topicDocs(clusters[k].items.filter(r=>String(r.year)===years[j][0]),years[j][0]+' · '+clusters[k].label)
}
function topicEvolution(){
  const {clusters,years,nodes}=topicModel
  if(!clusters.length)return empty('没有形成主题组。请降低共现阈值或扩大文献范围。')
  const list=clusters.map((c,k)=>'<details class="branch"><summary><strong style="color:'+topicColor(nodes[c.ids[0]])+'">T'+(k+1)+'</strong>　'+h(c.label)+' · '+c.items.length+' 篇</summary><div>'+c.ids.map(i=>btn(h(nodes[i].word)+' ('+nodes[i].items.length+')','topicDocs(topicModel.nodes['+i+'].items,topicModel.nodes['+i+'].word)','link')).join(' ')+btn('查看整组','topicDocs(topicModel.clusters['+k+'].items,topicModel.clusters['+k+'].label)')+'</div></details>').join('')
  const rows=clusters.map(c=>{
    const counts=new Map(tally(c.items,r=>String(r.year)))
    return years.map(([y,all])=>{const count=counts.get(y)||0;return topicScale==='篇数'?count:100*count/all.length})
  })
  const max=Math.max(1,...rows.flat())
  const table='<div class="metric-scroll"><table class="metric-table evolution"><thead><tr><th>主题 / 样本量</th>'+years.map(([y,all])=>'<th>'+y+'<br>n='+all.length+'</th>').join('')+'</tr></thead><tbody>'+rows.map((row,k)=>'<tr><th>T'+(k+1)+' · '+h(clusters[k].label)+'</th>'+row.map((v,j)=>'<td style="background:rgba(9,126,112,'+(.48*v/max)+')">'+(v?btn(topicScale==='篇数'?v:v.toFixed(1)+'%','topicYear('+k+','+j+')','link'):'0')+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
  return list+'<div class="spread"><h3>主题演化 · 按发表年</h3>'+select('主题统计口径',['篇数','年内占比'],topicScale,"topicScale=this.value;$('topicEvolution').innerHTML=topicEvolution()")+'</div>'+(years.length?table:empty('缺少发表年份'))+
    '<small>每年分母为筛选样本中当年发表的所有论文，含缺关键词的论文。每篇在组内只计一次，可跨组。颜色按表内最大值缩放。点击非零单元格查原始文献。</small>'
}
function topicExplorer(docs){
  topicSelected=-1
  topicModel=computeTopics(docs,topicLimit,topicMinimum,topicAliases)
  const {nodes,edges,clusters,covered,years}=topicModel
  positionTopics(nodes,edges)
  const controls='<div class="row">高频词上限 '+select('高频词上限',[12,24,36],topicLimit,'topicLimit=+this.value;render()')+' 最少共现篇数 '+select('最少共现篇数',[1,2,3,5,10,20],topicMinimum,'topicMinimum=+this.value;render()')+
    select('网络连线',['突出强关联','全部连线'],topicDensity,'topicDensity=this.value;render()')+
    select('关键词处理',keywordModes,topicAliases,'topicAliases=this.value;render()')+'</div>'
  const summary='<p class="sub">作者关键词覆盖 '+covered+' / '+docs.length+' 篇 · '+nodes.length+' 个词 · '+edges.length+' 条连线 · '+clusters.length+' 个主题组 · 缺发表年 '+(docs.length-years.reduce((s,x)=>s+x[1].length,0))+' 篇</p>'
  return frame('关键词共现网络',controls+summary+(nodes.length?
    (topicDensity==='突出强关联'?'<small>默认显示各词关联最强的三条边的并集，选中词后显示其全部关联。聚类始终使用全部达标连线。</small>':'')+
    (topicAliases==='常用词归一'?keywordChanges(docs):'')+
    (topicAliases==='合并 DAS 词形'?'<p>本图将 DAS、Distributed acoustic sensing 及其带 (DAS) 的写法合并并按篇去重。请留意缩写歧义。</p>':'')+
    '<p>圆越大，出现篇数越多。连线越粗，共现关联越强。点击圆点或词名查看邻近词，点击连线查看共同文献。</p><div id="topicGraph">'+topicGraph()+'</div>'+
    '<h2>主题聚类与演化</h2><div id="topicEvolution">'+topicEvolution()+'</div>'+
    '<details><summary>统计方法与限制</summary><p>按作者关键词篇频选取高频词，同篇重复词只计一次。保留达到阈值的共现对，以共同篇数除以两词篇频乘积的平方根作为边权。按加权模块度增益贪心合并，灰色孤立词不入组，按组内高频词命名。全期固定分组后逐年回看，统计的是主题覆盖变化。词形处理按当前选项执行，阈值和样本选择会影响分组。仅反映本地样本。</p></details>':empty('暂无作者关键词，请调整筛选。')))
}
