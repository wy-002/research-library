"""Exercise the live report using synthetic history and read-only HTTP fixtures."""
from pathlib import Path
from playwright.sync_api import sync_playwright
web = Path(__file__).resolve().parents[1]/"app/web"
record = dict(id=1,title="Test reading",year=2021,journal="Sample",authors="Example",keywords="DAS",
              doc_type="Article",stage="浏览",facets={"发表年":["2021"],"期刊":["Sample"],"机构":["A"],"作者关键词":["DAS"]})
events=[dict(rid=1,at=d+" 10:00:00",kind=k,seconds=s,detail="") for d,k,s in [
    ("2024-03-01","打开原文",0),("2024-02-29","阅读",120),("2024-02-29","深度分析",0),
    ("2024-02-28","阅读",180),("2024-02-27","全文总结",0)]]
data=dict(records=[record],events=events,outputs=[],running=[],now="2024-03-01 13:00:00")
writes=[]
def route(r):
    if r.request.method!="GET":
        writes.append(r.request.url)
        return r.abort()
    path=r.request.url.split("8876/")[-1]
    if path.startswith("api/study/data"):
        return r.fulfill(json=data)
    file=web/(path or "index.html")
    if file.is_file():
        return r.fulfill(path=file)
    r.abort()
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="chrome",headless=True)
    page=browser.new_page(viewport={"width":1280,"height":800})
    page.set_default_timeout(3500)
    page.route("**/*",route)
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto("http://127.0.0.1:8876/#5")
    def click(label):
        page.get_by_text(label,exact=True).first.click()
    def values():
        return page.locator(".report-metrics b").all_text_contents()
    page.locator(".report-metrics").wait_for()
    assert values()[0]=="0"
    click("最近阅读日")
    assert values()[:4]==["1","0","2","1"],values()
    page.locator(".time-strip button").nth(12).click()
    assert values()[:4]==["1","0","3","0"]
    click("最近阅读日")
    click("月报")
    assert values()[:4]==["1","0","5","1"],values()
    assert page.locator(".yearplot").first.locator("button").count()==29
    click("周报")
    assert page.evaluate("reportWindow().start")=="2024-02-26"
    click("年报")
    page.locator(".yearplot").first.locator("button").nth(1).click()
    assert page.evaluate("reportWindow().end")=="2024-02-29"
    click("上一期")
    assert page.evaluate("reportWindow().start")=="2024-01-01"
    click("下一期")
    click("自定义")
    page.locator("[aria-label=报告起日]").fill("2024-01-01")
    assert not writes and not errors,(writes,errors)
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    print("PASS live report, date drilldown, leap day, deduplication and no automatic export")
    result=page.evaluate("""() => {
      const fixtures=[['A','A','B'],['B','A'],['C','D'],['D','C'],['B','C'],['X'],[]]
        .map((words,id)=>({id,year:id<2?2024:2025,facets:{作者关键词:words}}))
      const model=computeTopics(fixtures,12,2)
      const names=model.clusters.map(c=>c.ids.map(i=>model.nodes[i].word).sort().join('')).sort()
      const target=document.createElement('div')
      target.id='fixture'
      document.body.append(target)
      target.innerHTML=topicExplorer(fixtures)
      return [model.covered,model.edges.length,names,model.clusters.map(c=>c.items.length),
              model.nodes.find(n=>n.word==='A').items.length,model.edges[0].w]
    }""")
    assert result[:5]==[6,2,["AB","CD"],[3,3],2],result
    assert abs(result[-1]-2/(2*3)**0.5)<1e-9
    page.locator('#主题统计口径').select_option(label='年内占比')
    assert '100.0%' in page.locator('.evolution').inner_text()
    page.locator('#topicGraph svg g').first.click()
    assert page.locator('.topic-key [aria-pressed=true]').count()==1
    page.evaluate("panel('<h2>Layout test</h2>')")
    for name in ['自动','右侧','全屏','居中']:
        page.locator('#窗口位置').select_option(label=name)
        left,width,viewport=page.evaluate("""() => {
          const rect=document.querySelector('dialog').getBoundingClientRect()
          return [rect.x,rect.width,innerWidth]
        }""")
        if name=='右侧':
            assert abs(left+width-viewport)<2 and left>0
        else:
            assert abs(left*2+width-viewport)<2
    page.set_viewport_size(dict(width=390,height=780))
    assert page.locator('dialog').bounding_box()['width']==390
    assert page.evaluate("""() => {
      const docs=[{facets:{作者关键词:['DAS','Distributed acoustic sensing']}},
                  {facets:{作者关键词:['Distributed acoustic sensing (DAS)']}}]
      const raw=computeTopics(docs,24,1),merged=computeTopics(docs,24,1,true)
      return raw.nodes.length===3&&merged.nodes.length===1&&merged.nodes[0].items.length===2
    }""")
    assert not errors,errors
    print("PASS weighted co-occurrence, cluster membership, yearly shares, layout modes and mobile width")
    browser.close()
