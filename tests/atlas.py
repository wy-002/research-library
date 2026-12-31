"""Exercise the live report using synthetic history and read-only HTTP fixtures."""
from pathlib import Path
from playwright.sync_api import sync_playwright
web = Path(__file__).resolve().parents[1]/"app/web"
import sqlite3,sys
sys.path.insert(0,str(web.parent))
import bibliometrics,reliability
from regions import countries
if not (web.parent.parent/"data/library.db").exists():
    print("SKIP atlas regression: a populated local library is required")
    raise SystemExit(0)
assert countries("[A; B] Test Univ, CA 90210 USA.; [C] Univ, England.; Inst, Wales.")==["UK","USA"]
assert countries("Unknown Institute, Unverified.")==[]
db=sqlite3.connect((web.parent.parent/"data/library.db").as_uri()+"?mode=ro",uri=True)
db.row_factory=sqlite3.Row
rows=[dict(r) for r in db.execute("select id,title,year,journal,keywords,doc_type,research_areas,doi,authors,status from records")]
bibliometrics.enrich(db,rows)
events=list(map(dict,db.execute("select * from history order by at desc,id desc")))
data=dict(records=rows,events=events,running=[],outputs=[],documents={},rks=dict(proofs=[],edges=[],units=[],judgments=[],cards={}),now='2026-12-30 10:00:00')
writes=[]
def route(r):
    if r.request.url.endswith("/api/study/reconcile"):
        return r.fulfill(json=reliability.check(db,r.request.post_data_json))
    if r.request.method!="GET":
        writes.append(r.request.url)
        return r.abort()
    path=r.request.url.split("8876/")[-1]
    if path.startswith("api/study/import-fields?id="):
        import study
        return r.fulfill(json=study.api(db,"GET","import-fields",{"id":int(path.split("=")[1])}))
    if path.startswith("api/records/"):
        return r.fulfill(json={"item":next(row for row in rows if row["id"]==int(path.split("/")[-1]))})
    if path.startswith("api/study/data"):
        return r.fulfill(json=data)
    file=web/(path or "index.html")
    if file.is_file():
        return r.fulfill(path=file)
    r.abort()
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="chrome",headless=True)
    page=browser.new_page(viewport={"width":1280,"height":800})
    page.set_default_timeout(6500)
    page.route("**/*",route)
    errors=[]
    page.on("pageerror",lambda e:errors.append(e.stack))
    page.goto("http://127.0.0.1:8876/#4")
    def click(label):
        page.locator('#atlas').get_by_role('button',name=label,exact=True).first.click()
    try:
        page.locator("#atlasPlot .slice.cursor-pointer path").first.wait_for()
        assert page.evaluate("""() => {
          const raw=[{year:2019,facets:{机构:['i','j'],作者关键词:['a','b'],期刊:['x']}},
                     {year:2022,facets:{机构:['i'],作者关键词:['q'],期刊:['x']}}]
          const flow=flowGraph(raw)
          const total=flow.trace.link.value.reduce((a,b)=>a+b,0)
          const hot=growthData([raw[0],raw[1],raw[1],raw[1]],2022)
          return Math.abs(total-4)<1e-8 && hot.values[0][3]===100 &&
            Object.keys(chartSpec.tiles).every(k=>tileCodes[k]) &&
            new Set(Object.values(tileCodes)).size===Object.keys(chartSpec.tiles).length
        }""")
        page.locator("#atlasPlot .slice path").nth(1).click()
        page.locator("dialog .item").first.wait_for()

        assert page.locator('dialog h2').first.inner_text().startswith(page.locator('.atlas-key button span').first.inner_text())
        page.keyboard.press("Escape")
        click("地区地图")
        assert page.locator("#playYears").count()==0
        assert "中国" in page.locator(".geo-pin").first.text_content()
        page.locator("#geoViewport [data-region=CN]").wait_for()
        for width in [1920, 820, 1280]:
            page.set_viewport_size({"width":width,"height":800})
            assert page.locator("#geoViewport").evaluate("""el=>{
                const svg=el.querySelector('svg'), b=svg.getBBox(), v=svg.viewBox.baseVal
                return b.x>=v.x && b.y>=v.y && b.y+b.height<=v.y+v.height &&
                    b.x+b.width<=v.x+v.width && el.scrollHeight<=el.clientHeight+1 &&
                    el.scrollWidth<=el.clientWidth+1
            }""")
        click("隐藏标注")
        assert not page.locator(".geo-pin").count()
        click("显示标注")
        page.locator(".geo-pin").first.click()
        page.locator('dialog .item').first.wait_for()
        assert 'China' in page.locator('dialog h2').first.inner_text()
        page.keyboard.press("Escape")
        click("按年演变")
        page.locator("#选择发表年").select_option(label="2025")
        page.locator("#geoViewport [data-region=CN]").wait_for()
        click("地址明细")
        page.locator("dialog h2").first.wait_for()
        assert "图形与论文数不符 0" in page.locator("dialog").inner_text()
        page.keyboard.press("Escape")
        page.locator("#地图样式").select_option(label="方格图")
        assert page.locator("#geoViewport rect").count()>70
        page.locator("#地图样式").select_option(label="世界地图")
        click("全部年份")
        assert page.evaluate("geoState.union.size===new Set(atlasDocs.filter(r=>r.facets.国家与地区.length).map(r=>r.id)).size")
        assert page.evaluate("Object.values(geoChecks(geoState)).slice(3).every(a=>!a.length)")
        page.evaluate("document.querySelector('#geoViewport [data-region=CN]').dataset.count='0'")
        assert page.evaluate("geoChecks(geoState)['图形与论文数不符'].length>0")
        page.evaluate("paintAtlas()")
        page.set_viewport_size(dict(width=390,height=780))
        page.locator("#geoViewport svg").wait_for()
        assert page.evaluate("document.body.scrollWidth<=innerWidth"),page.evaluate("document.body.scrollWidth")
        assert page.evaluate("document.querySelector('#geoViewport').scrollWidth<=document.querySelector('#geoViewport').clientWidth+1")
        click("放大 +")
        assert page.evaluate("geoZoom===1.5")
        click("复位")
        page.set_viewport_size(dict(width=1280,height=800))
        page.locator("#选择发表年").select_option(label="2025")
        y=page.evaluate("geoState.union.size")
        page.locator("#展示方式").select_option(label="累计")
        assert page.evaluate("geoState.union.size")>=y
        page.locator("#展示方式").select_option(label="逐年")
        click("全部年份")
        click("机构合作")
        page.locator("#atlasBody .topic-links button").first.click()
        page.locator("dialog .item").first.wait_for()
        page.keyboard.press("Escape")
        click("关键词突现")
        page.locator("#突现词处理").select_option(label="常用词归一")
        page.locator("#atlasBody tbody button").first.click()
        page.locator("dialog .item").first.wait_for()
        page.keyboard.press("Escape")
        assert page.evaluate("""() => {
          const data=Array.from({length:100},(_,i)=>({year:2010+Math.floor(i/10),facets:{作者关键词:i>=80?['DAS','Distributed acoustic sensing']:['other']}}))
          const hits=burstSeries(data,2019,'常用词归一',5)
          return hits.some(r=>r.start===2018&&r.end===2019&&r.count===20&&r.n===20&&r.items.length===20)
            && !burstSeries(data,2017,'常用词归一',5).length
        }""")
        click("桑基图")
        page.locator("#atlasPlot .sankey-link").first.wait_for()
        page.locator("#atlasPlot .sankey-link").first.click(force=True)
        page.locator('dialog .item').first.wait_for()
        assert '→' in page.locator('dialog h2').first.inner_text()
        page.keyboard.press("Escape")
        click("热点变化")
        page.locator(".growth strong").first.wait_for()
        click("知识树")
        page.locator("#atlas .branch summary").first.click()
        click("矩形树图")
        click("按年演变")
        page.locator("#playYears").click()
        page.wait_for_function("atlasYear>atlasYears[0]")
        page.locator("#playYears").click()
        for label in ["矩形树图","地区地图","机构合作","分类排行","共现与聚类","热点变化","关键词突现","分层浏览","交叉统计","知识树","桑基图","阅读进展"]:
            click(label)
            if label=="分层浏览":
                page.locator("#树形分组").select_option(label="WoS 分类")
                page.locator("#二级分组").select_option(label="扩展关键词")
                page.locator(".collection-tree summary").first.click()
                page.locator(".collection-tree .twig").first.wait_for()
            if label in ["矩形树图","桑基图"]:
                page.locator("#atlasPlot .main-svg").first.wait_for()
            page.get_by_role("button",name="验证分析",exact=True).click()
            page.locator("dialog .audit-ok").first.wait_for()
            assert not page.locator("dialog .audit-bad").count(),(label,page.locator("dialog").inner_text())
            page.keyboard.press("Escape")
        page.locator("nav").get_by_text("科研报告").click()
        page.evaluate("document.querySelector('.report-metrics b').textContent='99999'")
        page.get_by_role("button",name="验证报告",exact=True).click()
        page.locator("dialog .audit-bad").first.wait_for()
        page.keyboard.press("Escape")
        target=next(row for row in rows if row["facets"]["机构"])
        page.evaluate("""id=>panel('<button onclick="toggleMetadata('+id+',this)">完整题录</button><div id="bibPanel" hidden></div>')""",target["id"])
        page.get_by_role("button",name="完整题录",exact=True).click()
        page.locator("#bibPanel summary").click()
        page.locator("#bibPanel details[data-loaded]").wait_for()
        assert "作者地址" in page.locator("#bibPanel details").inner_text()
        assert "机构" in page.locator("#bibPanel details").inner_text()
        assert not errors and not writes,(errors,writes)
        print("PASS offline charts and year animation")
    finally:
        if errors: print(errors)
        browser.close()
        db.close()
