// Standalone test of browser projections. No database or network.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict')
const ctx={localStorage:{getItem:()=>null}}
for(const file of ['screening','detail']){
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../app/web/'+file+'.js'),'utf8'),ctx)
}
const records=Array.from({length:100},(_,i)=>({title:'Study '+i,keywords:'',wos:i,year:2025}))
records.push({title:'Zero',wos:0,year:2025},{title:'Missing',year:2025},{title:'None'},{year:2025,oa:12},{year:2027,wos:20})
ctx.rankLibrary(records,2026)
assert.equal(records[0].screenScore,records[100].screenScore)
assert.equal(records[101].screenScore,null)
assert.equal(records[102].screenScore,null)
assert.equal(records[103].screenScore,50)
assert.ok(records[104].rankInfo.sources[0].weight<.1)
assert.equal(records[99].rankInfo.sources[0].n,101)
assert.ok(records[99].screenScore>records[10].screenScore)
const prev=records[99].screenScore
Object.assign(records[99],{stars:5,importance:'基石',pdf_path:'test',topics:'test'})
ctx.rankLibrary(records,2026)
assert.equal(records[99].screenScore,prev)
records[99].wos=0
ctx.rankLibrary(records,2026)
assert.ok(records[99].screenScore<prev)
records[99].keywords='Anchor, submarine cable'
ctx.rankLibrary(records,2026,'锚击|anchor，管道|submarine cable')
assert.equal(records[99].screenScore,records[0].screenScore)
assert.ok(records[99].screenScore<records[98].screenScore)
assert.ok(records.every(r=>r.screenScore===null||Number.isInteger(r.screenScore)&&r.screenScore>=0&&r.screenScore<=100))
const text='## 一句话总结\n\n实测结果\n\n**研究标签**：海缆，锚击\n**方法标签**：试验，建模\n## 背景\n其它'
assert.equal(ctx.digestFor({summary:{text,written:false}}).brief,'')
const digest=ctx.digestFor({summary:{text,written:true}})
assert.equal(digest.methods.join(','),'试验,建模')
assert.equal(digest.topics.join(','),'海缆,锚击')
assert.equal(digest.brief,'实测结果')
console.log('PASS screening, missing values, independent sources, ties, refresh, tags, blank templates')
