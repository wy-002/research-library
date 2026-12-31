// No permissions to download, capture records or write to a page's account.
const base='http://127.0.0.1:8876'
chrome.runtime.onMessage.addListener((m,sender,send)=>{
 if(m?.type!=='status'||!sender.tab)return
 fetch(base+'/api/study/rks-status',{method:'POST',redirect:'error',credentials:'omit',referrerPolicy:'no-referrer',headers:{'Content-Type':'application/json'},signal:AbortSignal.timeout(5500),body:JSON.stringify({items:m.items})})
 .then(r=>r.ok?r.json():null).then(send).catch(()=>send(null))
 return true
})
chrome.action.onClicked.addListener(()=>chrome.tabs.create({url:base}))
