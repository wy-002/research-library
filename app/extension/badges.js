(()=>{
 const scholar=location.hostname.startsWith('scholar.google.')
 const eligible=()=>scholar ? location.pathname==='/scholar' :
   /^\/(wos|search)(\/|$)/i.test(location.pathname)&&!/\/(full-record|login|captcha|challenge|auth|sign-in)(\/|$)/i.test(location.pathname)
 const selector=scholar?'.gs_rt > a:not(.rks-local), .gs_rt:not(:has(a))':'a[data-ta="summary-record-title-link"]'
 let timer,busy=false,prev=''
 async function refresh(){
  if(busy||document.hidden||!eligible())return
  const nodes=[...document.querySelectorAll(selector)]
  const links=nodes.map(el=>el.href)
  if(!nodes.length)return
  const items=nodes.map(el=>({title:el.textContent.trim(),ut:((el.href||'').replace(/%3A/ig,':').match(/WOS:[a-z0-9]+/i)||[''])[0],doi:(el.href?.match(/doi\.org\/(10\.[^?#]+)/i)||['',''])[1]}))
  if(JSON.stringify(items)===prev&&nodes.every(el=>el.nextElementSibling?.classList.contains('rks-local')))return
  busy=true
  try{
   const result=[]
   for(let start=0;start<items.length;start+=100){
    const response=await chrome.runtime.sendMessage({type:'status',items:items.slice(start,start+100)}).catch(()=>null)
    result.push(...(Array.isArray(response)?response:Array(Math.min(100,items.length-start)).fill(null)))
   }
   if(!eligible()||document.hidden||nodes.some((node,i)=>node.href!==links[i]||node.textContent.trim()!==items[i].title||!node.isConnected)){
    clearTimeout(timer);timer=setTimeout(refresh,650)
    return
   }
   prev=JSON.stringify(items)
   nodes.forEach((el,i)=>{
    const raw=result[i]||'本地库未连接'
    const text=raw.split(' · ').slice(0,2).join(' · ')+(/ · 有(笔记|全文分析)/.test(raw)?' · 有笔记':'')
    const id=text.match(/P(\d+)/)?.[1]
    if(!el.isConnected)return
    if(el.nextElementSibling?.classList.contains('rks-local')){
      if(el.nextElementSibling.textContent===text)return
      el.nextElementSibling.remove()
    }
    const badge=document.createElement('a')
    badge.className='rks-local';badge.target='_blank';badge.rel='noreferrer noopener'
    badge.href='http://127.0.0.1:8876/'+(id?'#paper-'+Number(id):'#12')
    badge.textContent=text
    badge.title=!result[i]?'请启动本地服务，恢复连接后切回本页刷新':id?'在本地打开阅读详情':'前往本地导入中心'
    badge.setAttribute('aria-label',text+'，'+badge.title)
    badge.style='display:inline-block;margin:3px 8px;padding:3px 8px;border-radius:5px;font:12px sans-serif;background:'+(!result[i]?'#fff0d7;color:#895419':text.includes('有笔记')?'#ece7ff;color:#524090':text.includes('已下载')?'#def6ee;color:#006751':id?'#e6f0fc;color:#225b90':'#edf1f4;color:#455968')
    el.after(badge)
   })
  }catch{ /* Extension reloaded or site closed. Leave original links alone. */ }
  finally{busy=false}
 }
 new MutationObserver(changes=>{
   if(!eligible()||changes.every(change=>change.type==='childList'&&[...change.addedNodes,...change.removedNodes].every(n=>n.classList?.contains('rks-local'))))return
   clearTimeout(timer);timer=setTimeout(refresh,650)
 }).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['href']})
 document.addEventListener('visibilitychange',()=>{prev='';refresh()})
 refresh()
})()

