"""Local-only fixtures for WoS imports, publisher pages and status checks."""
from pathlib import Path
import json
import sqlite3
import sys
import tempfile
from unittest.mock import patch
import openpyxl
from playwright.sync_api import sync_playwright

app=Path(__file__).resolve().parents[1]/"app"
sys.path.insert(0,str(app))
import bibliometrics, intake, rks, ledger, study

db=sqlite3.connect(":memory:")
db.row_factory=sqlite3.Row
db.executescript("""
create table intake(batch,id,rid,raw);
create table records(id,status,pdf_path,note_folder,title_key,wos_id,doi_key);
create table profiles(rid,stage,ai);
""")
with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)
    file=root/"sample.xlsx"
    wb=openpyxl.Workbook()
    wb.active.append(["Affiliations","Addresses","Keywords Plus","Web of Science Categories","Open Access Designations","Research Areas"])
    wb.active.append(["A; a; B","[A; B] Univ, England.","DAS; das","Ocean","gold, Green Submitted","Engineering"])
    wb.save(file)
    raw=next(intake.parse(file))
    assert intake.canonical(raw)==dict(keywords_plus="DAS; das",wos_categories="Ocean",research_areas="Engineering")
    ranked=root/"ranked.xlsx"
    wb=openpyxl.Workbook()
    wb.active.append(["Article Title","JCR Quartile","Journal Impact Factor","中科院分区"])
    wb.active.append(["Ranked test article","Q1","5.2","1区"])
    wb.save(ranked)
    ranked_raw=next(intake.parse(ranked))
    assert intake.canonical(ranked_raw)==dict(
        title="Ranked test article",jcr_quartile="Q1",if_value="5.2",cas_zone="1区"
    )
    text=root/"sample.txt"
    text.write_text("PT J\nC3 A; C\nWE SCI\nER\nEF","utf8")
    for i,row in enumerate([raw,raw,next(intake.parse(text))]):
        db.execute("insert into intake values(?,1,1,?)",(i,json.dumps(row)))
    r=dict(id=1,keywords="optics",journal="J",year=2026,research_areas="",doc_type="Article")
    bibliometrics.enrich(db,[r])
    f=r["facets"]
    assert f["国家与地区"]==["UK"] and f["机构"]==["A","B"] and f["扩展关键词"]==["DAS"]
    assert f["开放获取类型"]==["gold","Green Submitted"] and f["WoS 索引"]==["SCI"]
    assert r["sourceDifferences"]==["机构"]
    assert len(study.api(db,"GET","import-fields",{"id":1}))==3
    pdf=root/"papers"/"unique-example-001.pdf"
    pdf.parent.mkdir()
    title="A long and specific title of a paper on marine engineering"
    db.execute("insert into records values(1,'downloaded',?,'',?,'','10.1234/example')",(str(pdf),ledger.title_key(title)))
    with patch.object(rks,"ROOT",root):
        def status(**kw):
            return rks.local_status(db,dict(article=True,**kw))
        assert "待核查" in status(doi="10.1234/example")
        pdf.write_bytes(b"%PDF-1.7")
        assert status(doi="10.1234/example")=="已收录 P000001 · 已下载"
        assert "可能" in status(filename=pdf.name)
        assert "可能" in status(title=title)
        assert "P000001" not in status(doi="10.1234/other",title=title)
        assert "P000001" not in status(doi="10.1234/example",title=title+" another topic")
        db.execute("insert into records select 2,status,pdf_path,note_folder,title_key,wos_id,doi_key from records")
        assert "多条" in status(filename=pdf.name)
        assert "多条" in status(doi="10.1234/example")
        db.execute("alter table records add column note_path")
        d=root/"notes"/"example"
        d.mkdir(parents=True)
        db.execute("update records set note_folder='example',note_path=? where id=1",(str(d.resolve()),))
        db.execute("delete from records where id=2")
        with patch.object(study,'NOTES',d.parent.resolve()):
            for name in ('summary.md','analysis.md','note.md'):
                path=d/name
                path.write_text('# Title\n## Header\n','utf8')
                item=dict(doi='10.1234/example')
                assert rks.local_status(db,item)=='已收录 P000001 · 已下载'
                path.write_text('# Title\nTest paragraph','utf8')
                assert rks.local_status(db,item)=='已收录 P000001 · 已下载 · 有笔记'
                path.unlink()
db.close()
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="chrome",headless=True)
    page=browser.new_page()
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    manifest=json.loads((app/"extension/manifest.json").read_text("utf8"))
    assert not manifest.get("permissions")
    assert len(manifest["content_scripts"])==1
    script=manifest["content_scripts"][0]
    assert script["js"]==["badges.js"]
    assert all(x.startswith(("https://www.webofscience.com/","https://webofscience.clarivate.cn/","https://scholar.google.")) for x in script["matches"])
    for host,markup,expected in [
        ("www.webofscience.com/search",'<a data-ta="summary-record-title-link" href="/full-record/WOS:123">Example</a>',1),
        ("scholar.google.com/scholar",'<h3 class="gs_rt"><a href="https://doi.org/10.1234/ref">Example</a></h3>',1),
        ("www.webofscience.com/wos/login",'<a data-ta="summary-record-title-link">Example</a>',0),
        ("www.webofscience.com/wos/woscc/full-record/WOS:123",'<a data-ta="summary-record-title-link">Example</a>',0),
        ("scholar.google.com/scholar_settings",'<h3 class="gs_rt">Example</h3>',0),
        ("www.webofscience.com/full-record/WOS:123",'<h1 data-ta="FullRTa-fullRecordtitle-0">Example</h1>',0)]:
        page.route("**/*",lambda r:r.fulfill(content_type="text/html",body=markup))
        page.goto("https://"+host)
        page.evaluate("window.queries=[];window.chrome.runtime={sendMessage:async msg=>{queries.push(msg.items);return ['已收录 P000001 · 已下载 · 已建档 · 有笔记 · 精读']}}")
        page.add_script_tag(path=app/"extension/badges.js")
        page.wait_for_timeout(800)
        assert page.locator(".rks-local").count()==expected
        assert page.evaluate("queries.length")==expected
        if expected:
            assert page.locator(".rks-local").inner_text()=="已收录 P000001 · 已下载 · 有笔记"
            assert page.locator(".rks-local").get_attribute("href")=="http://127.0.0.1:8876/#paper-1"
            assert page.locator("a:not(.rks-local)").first.get_attribute("href") in ("/full-record/WOS:123","https://doi.org/10.1234/ref")
    assert not errors,errors
    browser.close()
print("PASS WoS import, two result sites, links unchanged and no publisher injection")
