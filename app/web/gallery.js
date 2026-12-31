let kind='',paperId=0,grouped=false,checkId=0
function normalizeQuery(s){
  return String(s??'').normalize('NFKC').toLowerCase().replace(/\s+/g,' ').trim()
}
function matchTerms(values,query=search){
  const full=normalizeQuery(values.join(' '))
  return normalizeQuery(query).split(' ').every(q=>full.includes(q))
}
function searchControl(){
  const hint=V===2?'搜索图表编号、标题、表内数据、图片文件名或所属文献':'检索题名、DOI、文件名、标签、作者、课题或关键词'
  return '<input type="search" id="librarySearch" class="fill" aria-label="搜索" placeholder="'+hint+'" value="'+h(search)+'">'
}
function cardControls(){
  const ids=[...new Set(D.figures.map(f=>f.rid))]
  return '<div class="row mb">'+searchControl()+'<select aria-label="所属文献" id="sourcePaper" onchange="paperId=Number(this.value);render()"><option value="0">全部文献（'+ids.length+'）</option>'+
    ids.map(i=>'<option value="'+i+'" '+(paperId===i?'selected':'')+'>#'+i+' · '+h(R[i].title)+'</option>').join('')+'</select>'+btn('重置',"kind='';paperId=0;search='';render()")+'</div>'
}
function cardTable(t,mini){
  const show=mini?t.slice(0,5):t
  return '<div class="'+(mini?'mini':'sheet')+'"><table>'+show.map((row,i)=>{
    let tag=i===0?'th':'td'
    return '<tr>'+(mini?row.slice(0,Math.min(4,t[0].length)):row).map(c=>'<'+tag+' title="'+h(c)+'">'+h(c)+'</'+tag+'>').join('')+'</tr>'
  }).join('')+'</table></div>'
}
function tile(f){
  const t=f.tables?.[0]
  const cover=t?cardTable(t,true):f.file&&!f.missing?'<img alt="'+h(f.label)+'" loading="lazy" src="/api/study/image?id='+f.id+'">':'<div class="thumb">'+(f.missing?'图片缺失':'尚无预览')+'</div>'
  return '<div class="tile" tabindex="0" role="button" onkeydown="if(event.key===\'Enter\')this.click()" onclick="showFig('+f.id+')">'+cover+chip(f.label)+(t?' <small> '+(t.length-1)+' 行 × '+t[0].length+' 列</small>':'')+'<strong>'+h(f.title)+'</strong>'+(grouped?'':'<small>'+h(R[f.rid].title)+'</small>')+'</div>'
}
function gallery(){
  const query=normalizeQuery(search)
  const ref=query.match(/^(图|表|fig(?:ure)?\.?|table)\s*(\d+[a-z]?)(?=\s|$)/)
  const label=ref?(/^(表|table)/.test(ref[1])?'表':'图')+ref[2]:''
  const terms=ref?query.slice(ref[0].length).trim():query
  const matches=D.figures.filter(f=>{
    const r=R[f.rid]
    if(!r||(paperId&&r.id!==paperId)||(label&&f.label.toLowerCase()!==label))return false
    return matchTerms([f.label,f.label.replace('图','Figure ').replace('表','Table '),f.title,f.body,f.file,r.title,r.doi,r.journal,r.id,r.authors,r.year,r.pdf_path,r.project,r.topics,r.keywords,r.note_folder],terms)
  })
  const filtered=matches.filter(f=>f.label.startsWith(kind))
  const ids=[...new Set(filtered.map(f=>f.rid))]
  const strip='<div class="spread mb"><div class="row">'+['','图','表'].map(k=>btn((k||'全部')+' '+matches.filter(f=>f.label.startsWith(k)).length,"kind='"+k+"';refreshResults()",kind===k?'primary':'')).join('')+'</div><div class="row"><small>'+ids.length+' 篇文献</small>'+btn('平铺','grouped=false;refreshResults()',grouped?'':'primary')+btn('按文献分组','grouped=true;refreshResults()',grouped?'primary':'')+'</div></div>'
  const tiles=fs=>'<div class="gallery">'+fs.map(tile).join('')+'</div>'
  if(!filtered.length)return strip+empty('没有匹配图表。请更换关键词或重置筛选。')
  return strip+paged('gallery',grouped?ids:filtered,JSON.stringify([grouped,paperId,search,kind]),page=>grouped?page.map(i=>{
    const fs=filtered.filter(f=>f.rid===i)
    return '<details open class="paperGroup"><summary>#'+i+' · '+h(R[i].title)+'　'+chip(fs.length+' 项')+'</summary>'+tiles(fs)+'</details>'
  }).join(''):tiles(page))
}
function showFig(i){
  const f=D.figures.find(x=>x.id===i)
  const t=f.tables||[]
  const text=f.body.replace(/!\[.*?\]\(assets\/[^)]+\)/g,'').replace(/<a id="[^"]+"><\/a>/g,'').split('\n').filter(line=>!t.length||!line.trim().startsWith('|')).join('\n').trim()
  panel('<h2>'+h(f.label+' '+f.title)+'</h2><p class="sub">'+h(R[f.rid].title)+'</p><div class="row">'+btn('打开笔记',"readDoc("+f.rid+",'note','"+f.label.replace('图','fig').replace('表','table')+"')")+btn('查看所属文献','detail('+f.rid+')')+btn('只看该文献',"$('panel').close();paperId="+f.rid+";search='';kind='';render()")+(R[f.rid].status==='downloaded'?pdfLink(f.rid):'')+'</div><div class="block">'+t.map(a=>cardTable(a,false)).join('')+(f.file&&!f.missing?'<img src="/api/study/image?id='+i+'">':'')+'<div class="claimText">'+rich(text)+'</div></div>')
  if(t.length)$('panel').classList.add('wide')
}
function refreshResults(){
  $('content').innerHTML=V===10?notebook():V===2?gallery():list()
}
function bindSearch(){
  const input=$('librarySearch')
  if(input)input.addEventListener('input',()=>{search=input.value;refreshResults()})
}
