"""Rehearse the whole import in an isolated database and document tree."""

import shutil, sqlite3, tempfile, sys, json
from pathlib import Path
from contextlib import closing

root = Path(__file__).resolve().parents[1]
if not (root / "data/library.db").exists():
    print("SKIP RKS regression: a populated local library is required")
    raise SystemExit(0)
with tempfile.TemporaryDirectory() as tmp:
    dest = Path(tmp).resolve()
    for name in (
        "app",
        "templates",
        "skills",
        "notes",
        "papers",
        "reviews",
        "reports",
        "wos导出",
    ):
        shutil.copytree(root / name, dest / name)
    (dest / "data").mkdir()
    with closing(
        sqlite3.connect((root / "data/library.db").as_uri() + "?mode=ro", uri=True)
    ) as src, closing(sqlite3.connect(dest / "data/library.db")) as copy:
        src.backup(copy)
    shutil.copy(root / "config.json", dest)
    sys.path.insert(0, str(dest / "app"))
    import ledger, study, intake

    assert study.ROOT == dest
    with closing(ledger.connect()) as db, db:
        import upgrade_rks

        report = upgrade_rks.upgrade(db)
        print(report["results"])
        assert (
            db.execute("select doi from records where id=114").fetchone()[0]
            == "10.1088/1361-6501/ad7973"
        )
        print(study.rows(db, "select state,count(*) n from intake group by state"))
        print(
            study.rows(
                db,
                "select count(*) n,count(distinct json_extract(raw,'$.UT')) ut from intake",
            )
        )
        print(
            study.rows(
                db,
                "select count(*) n,count(year) yr,sum(length(abstract)>0) ab from records",
            )
        )
        assert not intake.scan(db, True)
        assert not db.execute("pragma foreign_key_check").fetchall()

        import rks, quality

        def action(k, **kw):
            return rks.api(db, k, kw)

        import verify
        assert not list(verify.label_issues("**研究标签**：海缆，锚击"))
        assert len(list(verify.label_issues("方法标签：实验，实验\n方法标签：试验，建模"))) == 2
        assert not list(verify.label_issues((dest/"templates/summary-review.md").read_text("utf8")))
        assert "**研究标签**：研究对象，具体问题\n\n**方法标签**" in (
            dest / "templates/summary-article.md"
        ).read_text("utf8")
        d = rks.overview(db)
        assert len(d["cards"]) >= 5 and len(d["proofs"]) > 100
        issues = quality.run(db, "副本", True)
        print(
            "checks", [x["text"] for x in issues["issues"] if x["level"] != "提示"][:8]
        )
        assert not any(x["level"] == "错误" for x in issues["issues"])
        assert (
            db.execute(
                "select count(*) from intake where json_extract(raw,'$.UT') is not null"
            ).fetchone()[0]
            >= 3838
        )
        assert action("card", id=1, fields={"领域": "示例"}, previous=d["cards"][1])
        original=action("depth",id=1)["text"]
        assert action("depth", id=1, create=True)["exists"]
        if original:
            assert action("depth",id=1)["text"]==original
        else:
            assert not study.documents(db)[1]["analysis"]["written"]
        uid = int(
            action("unit", kind="G", id=1, origin="AI", body="隔离副本测试缺口")[1:]
        )
        action("link", id=uid, key="E" + str(d["proofs"][0]["id"]), relation="限定")
        action(
            "judge",
            mode="uid",
            id=uid,
            level="原文一致性",
            verdict="证据不足",
            reason="副本测试",
            state="候选",
        )
        try:
            action("proof", id=1, page=99999, claim="测试")
        except ValueError:
            pass
        else:
            raise AssertionError("越界")
        for suffix, body in [
            ("ris", "TY  - JOUR\nTI  - Example\nER  - \n"),
            ("bib", "@article{x,title={Example}}"),
            ("csv", "title,year\nExample,2021\n"),
        ]:
            p = dest / ("example." + suffix)
            p.write_text(body, "utf8")
            assert intake.canonical(next(intake.parse(p)))["title"] == "Example"
        import workers, pymupdf

        try:
            action(
                "card",
                id=1,
                fields={"个人评价": "不可写入"},
                origin="AI",
                basis="摘要",
                previous=rks.overview(db)["cards"][1],
            )
        except ValueError:
            pass
        else:
            raise AssertionError("AI 越权")
        old = study.record(db, 1)
        workers.remote = lambda url: {
            "results": [{"doi": old["doi"], "cited_by_count": 99}]
        }
        assert workers.execute(db, "OpenAlex", {"ids": [1]})["received"] == 1
        assert study.record(db, 1)["citations"] == old["citations"]
        assert action("timeline", id=1)[0]["value"] == 99
        assert "P000001" in action("status", items=[{"ut": old["wos_id"]}])[0]
        testpdf = dest / "inbox/pdf/local.pdf"
        testpdf.parent.mkdir(exist_ok=True, parents=True)
        title = "An isolated test of title matching in the intake module"
        with pymupdf.open() as doc:
            doc.set_metadata({"title": title, "author": "Example Author"})
            page = doc.new_page()
            page.insert_text((30, 40), title + "\n10.9999/rks-demo-1234\n2024")
            doc.save(testpdf)
        changes = intake.scan(db, True)
        assert changes[-1][1].startswith("已归档 P"), changes
        assert not testpdf.exists() and not intake.scan(db, True)
        demo = db.execute(
            "select id from records where doi_key='10.9999/rks-demo-1234'"
        ).fetchone()[0]
        study.create(db,demo,parts=["summary"])
        assert set(study.documents(db)[demo])=={"summary"}
        ledger.scan_notes(db)
        assert study.record(db,demo)["note_folder"]
        failures=[x for x in quality.run(db,"选建",True)["issues"] if x["rid"]==demo and x["level"]=="错误"]
        assert not failures,failures
        study.create(db,demo)
        assert set(study.documents(db)[demo])=={"summary","note","analysis"}
        assert not any(x["written"] for x in study.documents(db)[demo].values())
        action("card", id=demo)
        assert not study.documents(db)[demo]["summary"]["written"]
        db.execute("update records set pdf_path='',status='todo' where id=?", (demo,))
        assert action("card", id=demo)
        demo2 = db.execute(
            "select id from records where note_folder='' and pdf_path='' limit 1"
        ).fetchone()[0]
        for parts in (["analysis"], ["note"], ["summary"], None):
            try:
                study.create(db, demo2, parts=parts)
            except ValueError as exc:
                assert "PDF" in str(exc)
            else:
                raise AssertionError("无 PDF 仍建档")
        assert not study.record(db,demo2)["note_folder"]
        damaged=dest / "papers" / "broken-fixture.pdf"
        damaged.write_bytes(b"%PDF-not-a-document")
        try:
            study.require_local_pdf({"pdf_path":str(damaged)})
        except ValueError as exc:
            assert "PDF" in str(exc)
        else:
            raise AssertionError("损坏原文未拦截")
        damaged.unlink()
        try:
            action("card", id=demo2, previous={},
                   fields={"重要性":"核心"}, origin="AI", basis="摘要")
        except ValueError:
            pass
        else:
            raise AssertionError("不得写入旧评级")
        assert demo2 not in study.documents(db)
        print(
            "PASS migration, intake PDF, card, metrics and integrity", len(d["proofs"])
        )
    import socket, subprocess, time, requests
    receipt=json.loads(subprocess.check_output([sys.executable,"-B","-X","utf8","skills/research-library/scripts/notes.py","sync","id:2"],cwd=dest))
    assert {item["doc"] for item in receipt["audits"]}=={"note:2","summary:2","analysis:2"}
    print("PASS combined sync")
    import peer,scholar
    def full_sync():
        return json.loads(subprocess.check_output([sys.executable,"-B","-X","utf8",
            "skills/research-library/scripts/notes.py","sync","id:2","--full-review"],cwd=dest))
    before = full_sync()
    after = full_sync()
    assert len(after["handoff"]) == 3 and all(x["total"]==len(x["pending"]) and not x["reused"] for x in after["audits"])
    with closing(ledger.connect()) as db:
        task = after["handoff"][0]
        assert task["doc"] == "summary:2"
        first_item = scholar.read(db,task["run"])["items"][0]
        record = dict(line=first_item["line"],expected=first_item["text"],reason="副本测试",
                      verdict="分析推断",refs=[dict(rid=2,page=1,marker="摘要")])
        submission = dict(**task,reviewer="source_verifier",context="fork_turns=none",items=[record])
        for invalid in (before["handoff"][0],dict(doc="note:2"),dict(context="unknown"),dict(items=[record,record])):
            try:
                with db: scholar.submit(db,submission|invalid,"AI")
            except ValueError: pass
            else: raise AssertionError("wrong assignment accepted")
        with db: assert scholar.submit(db,submission,"AI")["saved"]==1
        saved = scholar.read(db,task["run"])["items"][0]["records"]
        assert len(saved)==1 and saved[0]["reviewer"]=="source_verifier"
        for _ in range(2):
            assert db.execute("select count(*) from proofs where run=?",(task["run"],)).fetchone()[0]==1
            with db: scholar.sync_proofs(db,task["run"])
        assert "source_verifier" in Path(scholar.export_md(db,task["run"])).read_text("utf8")
        another = scholar.read(db,task["run"])["items"][1]
        with db:
            scholar.submit(db,submission|dict(items=[record|dict(line=another["line"],expected=another["text"])]),"AI")
        print("PASS full review handoff, role declaration, batch binding and rollback")
        spec=dict(doc="summary:2",scope="all")
        batch=peer.packet(db,spec)
        assert not ({"items","records"} & peer.packet(db,spec,brief=True).keys())
        first=batch["items"][0]
        assert not ({"records","checks","candidates","peer"} & first.keys())
        second=dict(line=first["line"],expected=first["text"],verdict="证据不足",
                    reason="副本测试",refs=[dict(rid=2,page=1,marker="摘要")])
        params=dict(doc=batch["doc"],run=batch["run"],version=batch["version"],
                    context="新会话",reviewer="test-context",blind=True,items=[second])
        def reject(data):
            try:
                with db:peer.submit(db,data)
            except ValueError:return
            raise AssertionError("unexpected second opinion accepted")
        reject(params|dict(blind=False))
        reject(params|dict(version="old"))
        reject(params|dict(items=[second|dict(expected="wrong")]))
        reject(params|dict(items=[second|dict(refs=[dict(rid=2,page=9999,marker="图")])]))
        reject(params|dict(items=[second,second]))
        with db:
            result=peer.submit(db,params)
            assert result["conflicts"]==[first["line"]]
        reject(params)
        assert peer.packet(db,spec)["remaining"]==batch["remaining"]-1
        reviewed=scholar.read(db,batch["run"])["items"][0]
        assert reviewed["peer"]["disputed"] and scholar.attention(reviewed)
        manual=second|dict(verdict="确认",parent=reviewed["records"][-1]["id"])
        try:
            with db:scholar.submit(db,dict(run=batch["run"],items=[manual]),"人工")
        except ValueError:pass
        else:raise AssertionError("stale manual opinion")
        assert "独立核验来源" in Path(scholar.export_md(db,batch["run"])).read_text("utf8")
        print("PASS blinded review, conflicts, stale and duplicate guards")
    from playwright.sync_api import sync_playwright

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "app/server.py",
            "--port",
            str(port),
            "--no-scan",
        ],
        cwd=dest,
        stdout=subprocess.DEVNULL,
    )
    try:
        for i in range(60):
            try:
                if requests.get(url + "/api/health").ok:
                    break
            except requests.RequestException:
                time.sleep(0.3)
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="chrome", headless=True)
            p = b.new_page()
            p.set_default_timeout(10000)
            errors = []
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.goto(url + "/#12")
            p.locator("button", has_text="查看文献").first.click()
            p.locator("#显示方式").select_option("表格")
            p.locator(".rtable .name").first.wait_for()
            p.locator("nav").get_by_text("文献与阅读").click()
            p.locator("#显示方式").select_option("表格")
            first=p.locator(".rtable .name").first.inner_text()
            p.locator(".pager").first.get_by_text("下一页").click()
            assert first!=p.locator(".rtable .name").first.inner_text()
            p.locator(".pager select").first.select_option("10")
            assert p.locator(".rtable .name").count()==10
            p.locator("#显示方式").select_option("卡片")
            assert p.locator("#content .list .item").count()==10
            assert p.locator("#content .paperMetrics .wos").count()==10
            p.evaluate("go(10)")
            p.locator(".paperMetrics .oa").first.wait_for()
            p.evaluate("go(1)")
            p.locator("#显示方式").select_option("表格")
            p.locator(".screenConfig summary").click()
            assert not p.locator("#screenTerms").count()
            p.locator("#scoreFloor").fill("70")
            p.get_by_text("应用并降序",exact=True).click()
            assert p.evaluate("subset.length>0 && subset.every((r,i)=>r.screenScore>=70 && (!i||subset[i-1].screenScore>=r.screenScore))")
            p.locator(".screenConfig summary").click()
            p.locator(".screenConfig").get_by_text("重置",exact=True).click()
            assert p.evaluate("subset.length===D.records.length")
            p.evaluate("browse(13)")
            p.get_by_text("隔离副本测试缺口").first.wait_for()
            p.evaluate("compareRK()")
            p.locator("dialog .compareRK tbody tr").first.wait_for()
            p.evaluate("browse(14,1)")
            p.locator("#rresults .item").first.wait_for()
            p.evaluate("detail(114)")
            p.locator("#paperAbstract summary").wait_for()
            assert p.locator(".keyFinding").count()==0
            assert not p.locator("#paperView .jointAction").is_visible()
            assert p.locator("#paperView input[name=framework]:checked").count()==0
            p.locator("[data-tab=work]").click()
            assert p.locator("[data-pane=work] .pdfNotice").count()==1
            assert not p.locator("input[name=framework]").count()
            assert not p.locator("[data-pane=work] .paperChecks").count()
            assert not p.locator("[data-pane=work] .moduleEdit").count()
            p.get_by_role("button",name="深度分析 · 预览",exact=True).click()
            p.locator("#paperReader .pdfNotice").wait_for()
            p.keyboard.press("Escape")
            assert not p.evaluate("R[114].note_folder")
            p.evaluate("detail(114);switchDetail('skills')")
            p.evaluate("navigator.clipboard.writeText=async t=>{window.copied=t}")
            assert p.evaluate(
                "(()=>{const d=document.createElement('div');d.innerHTML='<p><strong>研究标签</strong>：甲\\n<strong>方法标签</strong>：乙</p>';breakResearchLabels(d);return d.querySelectorAll('br').length===1})()"
            )
            assert [x.strip() for x in p.locator("#paperView [data-tab]").all_inner_texts()] == [
                "概览", "研究分析", "技能指令", "图表索引", "本人阅读", "证据与管理"
            ]
            assert p.locator("[data-pane=work] #figureMode").count() == 0
            p.get_by_role("button", name="复制全文分析指令", exact=True).click()
            p.wait_for_function("window.copied && window.copied.includes('仅做全文分析')")
            assert "仅做全文分析" in p.evaluate("window.copied")
            assert "summary.md" in p.evaluate("window.copied")
            p.locator("#skillDepthMode").select_option(index=1)
            p.get_by_role("button", name="复制深度分析指令", exact=True).click()
            p.wait_for_function("window.copied && window.copied.includes('验证缺口与假设')")
            assert "验证缺口与假设" in p.evaluate("window.copied")
            assert "analysis:114" in p.evaluate("window.copied")
            p.locator("#figureMode").select_option("核心图表")
            p.get_by_role("button", name="复制图表笔记指令", exact=True).click()
            p.wait_for_function("window.copied && window.copied.includes('note.md')")
            assert "id:114" in p.evaluate("window.copied")
            assert "note.md" in p.evaluate("window.copied")
            p.locator(".skillCombined > summary").click()
            p.get_by_text("复制三项分析指令",exact=True).click()
            assert all(token in p.evaluate("window.copied") for token in ["P000114","summary.md","analysis.md","note.md","补齐","analysis:114"])
            standard = p.evaluate("window.copied")
            assert "source_verifier" in standard and "evidence_reviewer" not in standard
            p.get_by_text("复制含独立二审的指令",exact=True).click()
            assert p.evaluate("window.copied").startswith(standard)
            assert "evidence_reviewer" in p.evaluate("window.copied")
            p.evaluate("detail(1)")
            p.locator(".scoreBadge").wait_for()
            assert not p.locator("#cf0").count()
            assert "信息卡" not in p.locator("#paperView").inner_text()
            p.locator("#paperAbstract summary").wait_for()
            assert p.locator(".keyFinding").count() >= 1
            assert "复核待关注" not in p.locator("[data-pane=main]").inner_text()
            p.locator("#task").evaluate("el=>el.value='未保存的阅读计划'")
            for label in ("全文分析","图表笔记","深度分析"):
                p.locator("#paperView .docActions").get_by_text(label,exact=True).click()
                p.locator("#paperReader article[aria-busy=false] h1").first.wait_for()
                assert not p.locator("#paperReader .claimAudit:visible,#paperReader .writing,#paperReader .docTabs").count()
                p.locator("#paperReader .paperDirectory").select_option(index=1)
                mode=p.locator("#paperReader select[aria-label=阅读模式]")
                mode.select_option("标准阅读")
                assert p.locator("#paperReader .claimAudit:visible").count()>0
                mode.select_option("复核模式")
                assert p.locator("#paperReader .claimAudit[open]").count()>0
                mode.select_option("简洁阅读")
                assert not p.locator("#paperReader .claimAudit:visible").count()
                p.locator("#paperReader").get_by_text("← 返回",exact=True).click()
                assert p.locator("#task").input_value()=="未保存的阅读计划"
            p.locator("#paperView .docActions button").first.click()
            p.locator("#paperReader").get_by_text("关闭 ×",exact=True).click()
            assert not p.locator("dialog[open]").count()
            p.evaluate("detail(1)")
            assert not p.locator("#paperView .detailShortcut").count()
            p.locator("[data-tab=work]").click()
            for label,mode in zip(("全文分析","图表笔记","深度分析"),("居中","右侧","全屏")):
                p.get_by_role("button",name=label+" · 查看",exact=True).click()
                p.locator("#paperReader article[aria-busy=false]").wait_for()
                p.get_by_label("展示位置").select_option(mode)
                assert p.locator("#paperReader").get_attribute("data-layout")==mode
                assert p.locator("#paperReader .readBar strong").inner_text()==label
                p.keyboard.press("Escape")
                assert p.locator("[data-pane=work]").is_visible()
                assert p.locator("#panel select[data-placement]").input_value()==mode
            p.locator("#panel select[data-placement]").select_option("自动")
            p.locator("[data-tab=read]").click()
            p.locator("#stage").wait_for()
            p.locator("[data-tab=more]").click()
            p.locator("#evidence").wait_for()
            p.evaluate("readDoc(1,'summary')")
            p.locator(".sectionRefs button").first.click()
            p.locator("article.note .sectionRefs button").first.click()
            p.locator("article.summary").wait_for()
            p.evaluate("deepCard(1)")
            p.locator("dialog.reader").wait_for()
            assert p.locator("#depthMode option").count()==4
            p.locator(".writing > summary").click()
            for ix in range(4):
                p.locator("#depthMode").select_option(index=ix)
                p.get_by_text("复制深度分析指令",exact=True).click()
                assert p.locator("#depthMode option:checked").inner_text() in p.evaluate("window.copied")
            assert len(p.evaluate("D.outlines.analysis"))==6
            if p.locator(".claimAudit").count():
                p.get_by_text("展开所有章节").click()
                assert not p.locator(".researchSection:not([open])").count()
            p.evaluate("readDoc(2,'note')")
            assert '<a id=' not in p.locator("article").inner_text()
            assert p.locator("article.note .researchSection").count()>=1
            p.evaluate("readDoc(2,'summary')")
            assert p.locator("article.summary .researchSection[open]").count()>1
            p.get_by_text("只看首节",exact=True).click()
            assert p.locator("article.summary .researchSection[open]").count()==1
            p.locator("select[aria-label=目录]").select_option(index=3)
            assert p.locator("article.summary .researchSection[open]").count()==2
            p.get_by_text("只看首节",exact=True).click()
            p.get_by_text("标准阅读",exact=True).click()
            p.locator(".auditSummary .warnAudit").click()
            assert p.locator(".researchSection[open] .claimAudit.priority[open]").count()==1
            p.evaluate("auditTarget('summary:2')")
            p.locator(".peerBar").wait_for()
            assert "核验代理 · 本批 2 条" in p.locator("#auditBody").inner_text()
            p.get_by_text("分歧待裁决 1",exact=True).click()
            assert p.locator("#auditList .item").count()==1
            p.get_by_text("复制重点核验指令",exact=True).click()
            assert "peer-brief" in p.evaluate("window.copied")
            p.get_by_text("核对与修改",exact=True).first.click()
            assert "副本测试" in p.locator(".secondOpinion").inner_text()
            p.keyboard.press("Escape")
            p.evaluate("browse(13)")
            p.locator("#rkSearch").fill("去噪基线")
            assert "**" not in p.locator(".claimText").first.inner_text()
            p.evaluate("go(4)")
            p.get_by_role("button", name="阅读进展", exact=True).click()
            p.get_by_text("知识积累 · 当前时段及所选文献").wait_for()
            p.evaluate("go(1)")
            p.locator("#librarySearch").fill("P000001")
            assert p.locator(".rtable .name").count() == 1
            p.evaluate("readDoc(1,'summary')")
            p.get_by_text("简洁阅读", exact=True).click()
            p.get_by_text("复核模式", exact=True).click()
            assert p.locator(".claimAudit[open]").count() > 0
            p.keyboard.press("Escape")
            p.evaluate(
                "document.body.innerHTML='<a data-ta=summary-record-title-link href=/full-record/WOS:001429211100001>Example</a>';window.chrome.runtime={sendMessage:async msg=>await fetch('/api/study/rks-status',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(msg)}).then(r=>r.json())}"
            )
            p.evaluate("history.replaceState(null, '', '/wos/woscc/summary/test')")
            p.add_script_tag(path=str(dest / "app/extension/badges.js"))
            p.locator(".rks-local").wait_for()
            assert "P000001" in p.locator(".rks-local").inner_text()
            b.close()
            assert not errors, errors
            print("PASS full-corpus browser")
    finally:
        proc.terminate()
        proc.wait()
