"""Isolated migration copy. No writes to production records."""

import json, tempfile, sys, shutil, subprocess, time, sqlite3, requests, socket
from pathlib import Path
from contextlib import closing
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]


def test():
    if not (root / "data/library.db").exists():
        print("SKIP integration regression: a populated local library is required")
        return
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp).resolve()
        for name in ("app", "templates", "skills", "notes", "papers", "reviews"):
            shutil.copytree(root / name, dest / name)
        (dest / "data").mkdir()
        with (
            closing(
                sqlite3.connect(
                    (root / "data/library.db").as_uri() + "?mode=ro", uri=True
                )
            ) as db,
            closing(sqlite3.connect(dest / "data/library.db")) as d,
        ):
            db.backup(d)
            # Isolate the schedule fixture even when today's report already exists.
            d.execute("update outputs set params=json_set(params,'$.ids',json('[]')) where kind='日报' and json_extract(params,'$.ids') is null")
            d.commit()
        cfg = json.loads((root / "config.json").read_text("utf8"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cfg.update(port=port, citations_auto_refresh=False, period_reports=False)
        (dest / "config.json").write_text(json.dumps(cfg), "utf8")
        base = f"http://127.0.0.1:{port}"

        def cli(action, a):
            return json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        "-B",
                        "-X",
                        "utf8",
                        "app/cli.py",
                        action,
                        json.dumps(a),
                    ],
                    cwd=dest,
                )
            )

        proc = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", "app/server.py", "--no-scan"],
            cwd=dest,
            stdout=subprocess.DEVNULL,
        )
        try:
            for i in range(60):
                try:
                    if requests.get(base + "/api/health", timeout=1).ok:
                        break
                except requests.ConnectionError:
                    time.sleep(0.1)

            def post(k, **a):
                r = requests.post(base + "/api/study/" + k, json=a)
                assert r.ok, r.text
                return r.json()

            assert requests.get(base + "/api/health").json()["db"] == str(
                dest / "data/library.db"
            )
            assert requests.get(base + "/api/pdf/1").content.startswith(b"%PDF")
            assert (
                requests.get(
                    base + "/api/health", headers={"Origin": "https://example.org"}
                ).status_code
                == 403
            )
            assert requests.post(
                base + "/api/match", json={"items": [{"doi": "10.1126/sciadv.adf8666"}]}
            ).ok
            assert (
                "/api/pdf/10#page=8"
                in requests.get(base + "/api/study/output?id=1").json()["html"]
            )
            assert (
                "/api/study/image?id="
                in requests.get(base + "/api/study/note?id=15").json()["html"]
            )
            original = (next((dest / "notes").glob("2024-*/note.md"))).read_bytes()
            post("create", id=15)
            assert (
                original == next((dest / "notes").glob("2024-*/note.md")).read_bytes()
            )
            note = Path(post("create", id=3)["path"]) / "note.md"
            assert note.is_relative_to(dest)
            note.with_name("summary.md").write_text(
                "---\nstatus: 待整理\n---\n# 示例\n[精读笔记](note.md) · [DOI](https://doi.org/10.1121/10.0037218)\n## 一句话总结",
                encoding="utf8",
            )
            assert post("create", id=3)["path"] == str(note.parent)
            for n in (3, 1, 3):
                x = cli(
                    "insert",
                    {"id": 3, "card": f"### 图 {n}：示例\n\n我的思考：保留测试"},
                )
            assert x["result"] == "preserved"
            txt = note.read_text("utf8")
            assert (
                txt.index("图 1：") < txt.index("图 3：") and txt.count("保留测试") == 2
            )
            post("start", id=3)
            post("pause", id=3)
            post("minutes", id=3, minutes=45, date="2026-11-27")
            post("profile", id=3, stage="已精读", stars=5, topics="DAS,海洋")
            post("idea", id=3, text="测试问题")
            post("evidence", id=15, page=1, claim="测试论点", source="microcombs")
            assert (
                requests.post(
                    base + "/api/study/evidence",
                    json=dict(id=15, page=1, claim="x", source="not-in-paper-xyz"),
                ).status_code
                == 400
            )
            assert "PDF p.1" in post("review", topic="海洋", ids=[15])["text"]
            for k in ["日报", "周报", "月报", "年报", "自定义"]:
                out = post("report", kind=k, start="2026-11-01", end="2026-11-27")
                assert "45.0" in out["text"] and "每日进展" in out["text"] and "作者关键词 × 机构" in out["text"]
            ext = {"Origin": "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
            added = requests.post(
                base + "/api/records",
                json={
                    "records": [
                        {
                            "title": "Temporary integration paper",
                            "year": 2025,
                            "doi": "10.1234/test-temporary",
                        }
                    ]
                },
                headers=ext,
            )
            assert added.ok, added.text
            rid = added.json()["ids"][0]
            raw = dest / "outside.pdf"
            shutil.copy2(Path(cli("read", dict(id=15))["pdf_path"]), raw)
            patch = {"status": "downloaded", "pdf_path": str(raw)}
            rejected = requests.patch(base + "/api/records/" + str(rid), json=patch, headers=ext)
            assert not rejected.ok and raw.is_file(), rejected.text
            import pymupdf
            with pymupdf.open() as doc:
                doc.new_page().insert_text((40,50), "Temporary integration paper\n10.1234/test-temporary")
                for number in range(1,6):
                    doc.new_page().insert_text((40,70), f"Figure {number}. Test caption for the integration fixture")
                doc.save(raw)
            rec = requests.patch(
                base + "/api/records/" + str(rid), json=patch, headers=ext
            ).json()["item"]
            assert (
                Path(rec["pdf_path"]).is_relative_to(dest / "papers") and raw.is_file()
            )
            requests.patch(
                base + "/api/records/" + str(rid),
                json={"status": "todo", "pdf_path": ""},
            )
            again = requests.patch(
                base + "/api/records/" + str(rid), json=patch
            ).json()["item"]
            assert rec["downloaded_at"] == again["downloaded_at"]
            assert (
                len(
                    [
                        e
                        for e in requests.get(base + "/api/study/data").json()["events"]
                        if e["rid"] == rid and e["kind"] == "下载"
                    ]
                )
                == 1
            )
            assert len(cli("schedule", {})) >= 1 and not cli("schedule", {})
            # Simulate data damage only on the isolated copy.
            summary = note.with_name("summary.md")
            saved = summary.read_bytes()
            summary.write_text(
                "---\nstatus: 全文已核对\n---\n# 无正文\n|图9|9999|未核实|已整理|\n",
                encoding="utf8",
            )
            old = note.read_bytes()
            with note.open("a", encoding="utf8") as f:
                f.write(
                    "\n### 图 10：缺图\n![示例](assets/missing.png)\n[缺失](lost.md)\n"
                )
            with closing(sqlite3.connect(dest / "data/library.db")) as other, other:
                saved_text = other.execute(
                    "select text from pages where rid=15 and num=1"
                ).fetchone()[0]
                other.execute("update pages set text='wrong' where rid=15 and num=1")
            damaged = post("validate", deep=True)
            problems = str(damaged["issues"])
            for part in [
                "missing.png",
                "lost.md",
                "实际没有总结正文",
                "页码超出范围",
                "文本与原文不符",
            ]:
                assert part in problems, problems
            assert "missing.png" in note.read_text("utf8")
            post("index", id=15)
            with closing(sqlite3.connect(dest / "data/library.db")) as other, other:
                assert (
                    other.execute(
                        "select text from pages where rid=15 and num=1"
                    ).fetchone()[0]
                    == saved_text
                )
            note.write_bytes(old)
            summary.write_bytes(saved)
            fixed = post("validate", deep=True)
            assert fixed["previous"] == damaged["id"] and len(fixed["cleared"]) >= 5
            assert not any("missing.png" in x["text"] for x in fixed["issues"])
            print(
                "PASS damaged PDF index, broken links, missing figures, summary validation and recheck",
                flush=True,
            )
            print(
                "PASS SQLite, PDF, API, sessions, cards, reports and evidence",
                flush=True,
            )
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                page = browser.new_page(viewport={"width": 1400, "height": 950})
                page.set_default_timeout(14000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(base)
                page.locator(".stat").first.wait_for()
                page.screenshot(path=str(dest / "data/test-home.png"))

                def click(t):
                    page.get_by_text(t, exact=True).first.click()

                page.locator("nav").get_by_text("我的笔记").click()
                page.locator("#librarySearch").fill("BM3D")
                assert page.locator(".docActions").count() == 1
                page.locator(".docActions").get_by_text("图表笔记", exact=True).click()
                page.locator("#paperReader article table").first.wait_for()
                assert not page.locator("#paperReader .writing").count()
                page.keyboard.press("Escape")
                page.locator("#content .detailShortcut").first.click()
                assert page.locator("[data-pane=main]").is_visible()
                page.locator("[data-tab=work]").click()
                page.get_by_role("button",name="图表笔记 · 查看",exact=True).click()
                page.locator("#paperReader article[aria-busy=false]").wait_for()
                assert not page.locator("#paperReader .writing").count()
                page.locator("#paperReader").get_by_text("← 返回",exact=True).click()
                assert not page.get_by_role("button",name="整理与编辑",exact=True).count()
                page.evaluate("readDoc(active, 'note')")
                page.locator("article table").first.wait_for()
                assert page.locator("#figureMode").count() == 1
                assert page.get_by_text("复制全文总结指令", exact=True).count() == 0
                page.locator(".writing > summary").click()
                assert page.locator(".pickList label").count() == 26
                assert page.locator("#copyFigures").is_disabled()
                page.locator("#pickFigure4").check()
                page.locator("#pickFigure0").check()
                page.locator("#figureFilter").select_option("表")
                assert page.locator(".pickList label:visible").count() == 5
                page.locator("#pickFigure3").check()
                mixed = page.locator("#figureText").inner_text()
                assert (
                    "首次整理：图1。" in mixed
                    and "重新整理：表1、图4。" in mixed
                    and "revise-card" in mixed
                )
                assert "重新 2" in page.locator("#pickCount").inner_text()
                page.locator("#figureFilter").select_option("已整理")
                assert page.locator(".pickList label:visible").count() == 13
                assert page.locator("#pickNew").is_disabled()
                page.locator("#figureFilter").select_option("全部")
                page.locator("#pickFigure0").uncheck()
                assert "首次整理" not in page.locator("#figureText").inner_text()
                assert "跳过" not in page.locator("#figureText").inner_text()
                page.locator("#figureMode").select_option("剩余未整理图表")
                assert "重新整理" not in page.locator("#figureText").inner_text()
                page.locator("#figureMode").select_option("指定图表")
                click("清空选择")
                click("勾选当前未整理项")
                assert page.locator(".donePick input:checked").count() == 0
                assert page.locator(".pickList input:checked").count() == 13
                page.locator("#panel .docTabs").get_by_text("文献详情", exact=True).click()
                assert not page.get_by_role("button",name="整理全文分析",exact=True).count()
                page.evaluate("readDoc(active, 'summary')")
                page.locator("#panel .docTabs").wait_for()
                assert not page.locator(".docTabs").get_by_text("图表笔记").count()
                assert not page.locator("#panel .indexView").count()
                page.locator(".writing > summary").filter(
                    has_text="全文总结"
                ).wait_for()
                assert page.locator("#figureMode").count() == 0
                page.evaluate(f"readDoc({rid}, 'summary')")
                page.get_by_text("这篇论文还没有全文分析").wait_for()
                page.locator("#panel .docTabs").get_by_text("文献详情",exact=True).click()
                page.locator("[data-tab=work]").click()
                assert page.locator("input[name=framework]").count() > 0
                assert page.locator("input[name=framework]:not(:checked)").count() == 0
                page.locator("input[name=framework][value=note]").check()
                suggested = page.locator("#noteSlug").input_value()
                assert suggested.startswith(f"{rid:03d}-") and len(suggested) <= 21
                click("建立所选框架")
                page.locator(".pickList").wait_for()
                assert Path(post("create", id=rid)["path"]).name == f"P{rid:06}_" + suggested.split("-",1)[1]
                page.get_by_text("重新检查笔记", exact=True).wait_for()
                page.locator("#figureMode").select_option("指定图表")
                assert page.locator("#copyFigures").is_disabled()
                assert page.locator(".pickList label").count() == 5
                page.locator("#pickFigure2").check()
                page.locator("#pickFigure0").check()
                command = page.locator("#figureText").inner_text()
                assert f"id:{rid}" in command and "图1、图3" in command
                page.evaluate(
                    "navigator.clipboard.writeText=async t=>{window.copied=t}"
                )
                click("复制图表笔记指令")
                page.wait_for_function("t=>window.copied===t", arg=command)
                for mode in ("全部图表", "核心图表", "剩余未整理图表"):
                    page.locator("#figureMode").select_option(mode)
                    assert mode in page.locator("#figureText").inner_text()
                assert (
                    "图1、图2、图3、图4、图5"
                    in page.locator("#figureText").inner_text()
                )
                click("校验与更新")
                click("应用索引更新")
                page.locator("#catalogChanges:empty").wait_for(state="attached")
                click("校订索引")
                page.locator("#editPick").select_option("图1")
                page.locator("#editPage").fill("9999")
                click("保存校订")
                page.get_by_text("页码超出范围或起止颠倒").wait_for()
                page.locator("#editPage").fill("2")
                page.locator("#editTitle").fill("校订标题")
                click("保存校订")
                page.locator(".pickList").get_by_text("校订标题").wait_for()
                current = cli("figure-catalog", dict(id=rid))
                assert current["items"][0]["source"] == "人工校订"
                assert (
                    post("figure-update", id=rid, operation="update")["items"][0][
                        "title"
                    ]
                    == "校订标题"
                )
                assert not requests.post(
                    base + "/api/study/figure-update",
                    json=dict(id=rid, operation="edit", token="old"),
                ).ok
                page.evaluate("readDoc(15,'note')")
                page.locator(".writing > summary").click()
                page.locator("#figureMode").select_option("剩余未整理图表")
                assert "图2、图3、图4" in page.locator("#figureText").inner_text()
                print(
                    "PASS PDF auto-index, check, edit, remaining labels and clipboard",
                    flush=True,
                )
                page.keyboard.press("Escape")
                page.locator("#librarySearch").fill("")
                page.locator("#笔记范围").select_option("空框架")
                assert page.locator(".docActions").count() >= 1
                page.evaluate("readDoc(3, 'summary')")
                page.get_by_text("这是待填写的总结模板").wait_for()
                click("重新检查总结")
                page.locator("#panel .docTabs").get_by_text("文献详情",exact=True).click()
                click("完整题录")
                page.locator("#bibPanel").get_by_text(
                    "10.1121/10.0037218", exact=True
                ).wait_for()
                click("收起题录")
                click("加入综述")
                click("移出综述")
                click("加入综述")
                page.keyboard.press("Escape")
                page.evaluate("go(6)")
                page.locator("#topic").fill("待编写主题")
                page.locator("#content").get_by_text("移出综述", exact=True).click()
                assert page.locator("#topic").input_value() == "待编写主题"
                assert page.evaluate("chosen.size") == 0
                page.evaluate("go(10)")
                summary = note.with_name("summary.md")
                summary.write_text(
                    "---\nstatus: 全文已核对\n---\n# 核对示例\n\n深海对照实验\n\n[精读](note.md)",
                    encoding="utf8",
                )
                audit = post("audit-scan", doc="summary:3")
                assert len(audit["items"]) == 1
                item = audit["items"][0]
                assert item["line"] == 6
                item.update(
                    expected=item["text"],
                    reason="测试依据",
                    verdict="原文支持",
                    refs=[dict(rid=3, page=2, quote="ocean applications")],
                )
                assert (
                    cli("audit-submit", dict(run=audit["id"], items=[item]))["saved"]
                    == 1
                )
                audit_id = audit["id"]
                assert (
                    post("audit-read", run=audit_id)["items"][0]["records"][0]["actor"]
                    == "AI"
                )
                for bad in [
                    dict(rid=3, page=2, quote="not-existing-text-xyz"),
                    dict(rid=3, page=5555, marker="图 5"),
                    dict(rid=15, page=2, marker="图 1"),
                ]:
                    testitem = dict(item, verdict="确认", refs=[bad])
                    invalid=requests.post(base+"/api/study/audit-decide",json=dict(run=audit_id,items=[testitem]))
                    assert invalid.status_code==400,(invalid.status_code,invalid.text,bad)
                originalSummary = summary.read_bytes()
                page.goto(base + "/#11")
                page.reload()
                page.locator("#auditList .item").first.wait_for()
                click("核对与修改")
                page.locator("#manualReason").fill("人工核对测试")
                click("保存人工意见")
                page.get_by_text("人工意见已保存").wait_for()
                page.locator("#auditList .item").first.wait_for()
                click("核对与修改")
                page.locator("#manualReason").fill("修订说明")
                click("修改文档第 6 行")
                page.locator("#manualEdit").fill("修改后的实验")
                click("预览修改")
                click("确认备份并写入")
                page.locator(".stale").wait_for()
                result = post("audit-read", run=audit_id)
                assert result["stale"] and "修改后的实验" in summary.read_text("utf8")
                assert (
                    dest / result["items"][0]["records"][-1]["backup"]
                ).read_bytes() == originalSummary
                assert (
                    requests.post(
                        base + "/api/study/audit-decide",
                        json=dict(run=audit_id, items=[item]),
                    ).status_code
                    == 400
                )
                # Only the isolated library is edited. Move the same claim and add a new one.
                summary.write_bytes(originalSummary)
                baseline = post("audit-sync", doc="summary:3")[0]
                item["line"] = 6
                cli("audit-submit", dict(run=baseline["run"], items=[item]))
                prev = post("audit-read", run=baseline["run"])["items"][0]["records"][0]
                post(
                    "audit-decide",
                    run=baseline["run"],
                    items=[dict(item, verdict="确认", parent=prev["id"])],
                )
                summary.write_text(
                    summary.read_text("utf8").replace(
                        "深海对照实验", "新增 978651 Hz\n\n深海对照实验"
                    ),
                    encoding="utf8",
                )
                delta = post("audit-sync", doc="summary:3")[0]
                assert (
                    delta["pending"] == [6]
                    and delta["reused"] == 1
                    and delta["attention"] == 1
                ), delta
                assert post("audit-sync", doc="summary:3")[0] == delta
                current = post("audit-read", run=delta["run"])
                moved = current["items"][1]
                assert moved["line"] == 8 and moved["fromLine"] == 6
                assert [v["actor"] for v in moved["records"]] == ["AI", "人工"]
                assert moved["records"][1]["parent"] == moved["records"][0]["id"]
                assert current["items"][0]["checks"]
                print(
                    "PASS incremental versions, checks, human decisions and line moves",
                    flush=True,
                )
                reviewed = post("audit-scan", doc="review:1")
                assert reviewed["items"]
                exported = Path(
                    cli("audit-export", dict(run=reviewed["id"]))
                ).read_text("utf8")
                assert "](<../papers/" not in exported
                assert "](<../../papers/" in exported
                print(
                    "PASS audit evidence, human confirmation, backups and stale protection",
                    flush=True,
                )
                page.goto(base + "/#summary-3")
                page.reload()
                page.locator("dialog article").get_by_text("深海对照实验").wait_for()
                page.locator("#claim-8 summary").click()
                page.locator("#claim-8 blockquote").first.wait_for()
                assert (
                    page.locator("#claim-8 a").first.get_attribute("href")
                    == "/api/pdf/3#page=2"
                )
                page.locator("#claim-8").get_by_text("核对与修改").click()
                click("返回阅读")
                page.locator(".warnAudit").click()
                page.locator("#claim-6 .advice").wait_for()
                assert (
                    page.locator("article p a").first.get_attribute("href")
                    == "/#note-3"
                )
                page.keyboard.press("Escape")
                page.locator("#笔记范围").select_option("有全文分析")
                page.locator("#librarySearch").fill("深海对照实验")
                assert page.locator(".docActions").count() == 1
                page.locator(".docActions").get_by_text("全文分析", exact=True).click()
                page.locator("#paperReader article[aria-busy=false]").wait_for()
                page.locator("#paperReader").get_by_text("← 返回",exact=True).click()
                assert page.locator("#librarySearch").input_value()=="深海对照实验"
                page.locator("#content .detailShortcut").first.click()
                assert page.locator("[data-pane=main]").is_visible()
                page.locator("[data-tab=work]").click()
                page.get_by_role("button",name="全文分析 · 查看",exact=True).click()
                page.locator("#paperReader article[aria-busy=false]").wait_for()
                assert not page.locator("#paperReader .writing").count()
                page.locator("#paperReader").get_by_text("← 返回",exact=True).click()
                assert not page.get_by_role("button",name="整理全文分析",exact=True).count()
                page.evaluate("readDoc(active, 'summary')")
                page.locator(".docTabs").get_by_text("文献详情",exact=True).click()
                page.evaluate("readDoc(active, 'note')")
                page.locator("dialog article").get_by_text("保留测试").first.wait_for()
                page.keyboard.press("Escape")
                page.locator("nav").get_by_text("文献与阅读").click()
                page.locator("#筛选").select_option("有笔记")
                page.locator("#librarySearch").fill("10.1126/sciadv.adf8666")
                assert page.locator(".docActions").count() == 1
                print("PASS notebook, summary, filters and cross-reading", flush=True)
                page.locator("nav").get_by_text("图表资料库").click()
                box = page.locator("#librarySearch")
                box.fill("图 1")
                assert all(
                    x == "图1" for x in page.locator(".tile .chip").all_text_contents()
                )
                assert page.locator(".tile").count() == page.evaluate("D.figures.filter(x=>x.label==='图1').length") >= 2
                box.fill("BM3D")
                assert page.locator(".tile").count() == 2
                box.fill("hot spring")
                assert page.locator(".mini").count() == 1
                page.locator(".tile").first.click()
                assert page.locator(".sheet tr").count() == 7
                page.keyboard.press("Escape")
                box.fill("")
                tables=page.evaluate("D.figures.filter(x=>x.label.startsWith('表'))")
                click("表 "+str(len(tables)))
                assert page.locator(".mini").count()==len(tables)>=5
                click("按文献分组")
                assert page.locator(".paperGroup").count()==len({t["rid"] for t in tables})
                page.locator("#sourcePaper").select_option("15")
                assert page.locator(".tile").count() == 0
                click("重置")
                page.locator("#sourcePaper").select_option("15")
                assert page.locator(".tile").count() == 2
                page.locator("nav").get_by_text("文献与阅读").click()
                page.locator("#librarySearch").fill("10.1126/sciadv.adf8666")
                assert page.locator(".name").count() == 1
                page.locator("nav").get_by_text("数据校验").click()
                click("立即校验")
                page.locator("#decision0").first.wait_for()
                page.locator("#decision0").fill("已确认待检查")
                page.locator("button", has_text="保存复核意见").first.click()
                page.get_by_text("复核意见已记录").wait_for()
                print(
                    "PASS table cells, filters, grouping, search and review log",
                    flush=True,
                )
                for name in [
                    "图表资料库",
                    "全文检索",
                    "统计分析",
                    "科研报告",
                    "专题综述",
                    "科研灵感",
                    "使用与设置",
                    "文献与阅读",
                ]:
                    page.locator("nav").get_by_text(name).click()
                    if name == "统计分析":
                        page.locator("#atlasPlot .slice").first.wait_for()
                        page.locator("#atlasPlot .slice path").nth(1).click()
                        page.locator("dialog .item").first.wait_for()
                        page.keyboard.press("Escape")
                        click("地区地图")
                        page.locator("#geoViewport [data-region=CN]").first.wait_for()
                        click("验证分析")
                        page.locator("dialog .audit-ok").first.wait_for()
                        assert not page.locator("dialog .audit-bad").count(),page.locator("dialog").inner_text()
                        page.keyboard.press("Escape")
                        click("按年演变")
                        page.locator("#选择发表年").select_option(label="2025")
                        page.locator("#geoViewport [data-region=CN]").first.wait_for()
                        click("全部年份")
                        click("桑基图")
                        page.locator("#atlasPlot .sankey-link").first.wait_for()
                        click("热点变化")
                        page.locator(".growth strong").first.wait_for()
                        click("共现与聚类")
                        page.locator("#topicGraph svg g").first.click()
                        page.locator(".topic-links button").first.click()
                        page.locator("dialog .item").first.wait_for()
                        page.locator("#窗口位置").select_option(label="居中")
                        assert page.evaluate("Math.abs(document.querySelector('dialog').getBoundingClientRect().x*2+document.querySelector('dialog').offsetWidth-innerWidth)<3")
                        page.locator("#窗口位置").select_option(label="全屏")
                        assert page.evaluate("document.querySelector('dialog').offsetWidth===innerWidth")
                        page.locator("#窗口位置").select_option(label="自动")
                        page.keyboard.press("Escape")
                        page.locator("#主题统计口径").select_option(label="年内占比")
                        page.locator(".evolution td button").first.click()
                        page.locator("dialog .item").first.wait_for()
                        page.keyboard.press("Escape")
                        click("分层浏览")
                        page.locator("#树形分组").select_option(label="期刊")
                        page.locator(".treebox .branch summary").first.click()
                        page.locator(".twig").first.wait_for()
                        click("交叉统计")
                        page.locator("#列维度").select_option(label="机构")
                        page.locator("#统计样本").select_option(label="全部筛选馆藏")
                        page.locator(".metric-table:not(.evolution) td button").first.click()
                        page.get_by_text("交叉单元格",exact=False).first.wait_for()
                        page.keyboard.press("Escape")
                    if name == "使用与设置":
                        page.get_by_text("Codex 技能速查").wait_for()
                    if name == "全文检索":
                        page.locator("#query").fill("microcomb")
                        click("搜索原文")
                        page.locator("#hits .item").first.wait_for()
                    if name == "科研报告":
                        initial = page.evaluate("D.outputs.length")
                        page.locator("#filters input[aria-label=报告日期]").fill("2026-11-27")
                        page.locator("#filters input[aria-label=报告日期]").blur()
                        for mode in ["周报","月报","年报","日报"]:
                            click(mode)
                            page.locator(".report-paper").first.wait_for()
                            assert "45" in page.locator(".report-metrics").inner_text()
                        assert page.evaluate("D.outputs.length")==initial
                        page.locator(".yearplot button").first.click()
                        page.locator("dialog .item").first.wait_for()
                        page.keyboard.press("Escape")
                        click("验证报告")
                        page.locator("dialog .audit-ok").first.wait_for()
                        assert not page.locator("dialog .audit-bad").count(),page.locator("dialog").inner_text()
                        page.keyboard.press("Escape")
                        click("保存 Markdown 报告")
                        page.locator("dialog article").wait_for()
                        click("验证已保存报告")
                        page.get_by_text("关键表格差异 0 项",exact=False).first.wait_for()
                        page.keyboard.press("Escape")
                page.locator(".name").first.click()
                page.locator("[data-tab=read]").click()
                page.locator("#stage").select_option(label="粗读")
                click("保存进度")
                page.wait_for_timeout(350)
                page.keyboard.press("Escape")
                page.locator("input[type=checkbox]").first.check()
                page.locator("nav").get_by_text("专题综述").click()
                page.locator("#topic").fill("测试综述")
                click("生成证据工作稿")
                page.locator("#panel[open] article").wait_for()
                page.keyboard.press("Escape")
                check = cli("audit-pending", dict(doc="summary:3"))
                assert check["pending"] == 1 and check["items"][0]["line"] == 6
                pdf3 = Path(cli("read", dict(id=3))["pdf_path"])
                assert pdf3.is_relative_to(dest)
                old_pdf = pdf3.read_bytes()
                try:
                    pdf3.write_bytes(old_pdf + b"\n% changed in isolated test")
                    assert cli("figure-catalog", dict(id=3))["stale"]
                    updated = post("audit-sync", doc="summary:3")[0]
                    assert updated["reused"] == 0 and updated["pending"] == [6, 8]
                finally:
                    pdf3.write_bytes(old_pdf)
                page.evaluate("viewOutput(1)")
                page.locator("dialog article td .claimAudit").first.wait_for()
                page.keyboard.press("Escape")
                original_note = (
                    dest / "notes" / "2025-001-das-ai-technology" / "note.md"
                )
                before_bytes = original_note.read_bytes()
                for label in ("图4", "表1", "图16"):
                    ctx = cli("card-context", dict(id=1, label=label))
                    prior = original_note.read_bytes()
                    assert ctx["previous"] or label == "图16"
                    update = cli(
                        "revise-card",
                        dict(
                            id=1,
                            label=label,
                            version=ctx["version"],
                            token=ctx["token"],
                            explanation=label + " 核读示例 PDF 第 8 页",
                        ),
                    )
                    assert Path(update["backup"]).read_bytes() == prior
                    assert (
                        "核读示例"
                        in cli("card-context", dict(id=1, label=label))["previous"]
                    )
                    assert update["audits"][0]["pending"]
                after = original_note.read_text("utf-8-sig")
                assert "补充解读（图16）" in after and "补充解读（图17）" not in after
                for line in before_bytes.decode("utf-8-sig").splitlines():
                    if not line.startswith("- **简要解释**"):
                        assert line in after
                print(
                    "PASS selective revision, backups and shared figure protection",
                    flush=True,
                )
                page.goto(base + "/ledger.html")
                page.wait_for_timeout(600)
                assert "distributed" in page.locator("body").inner_text().lower()
                browser.close()
                assert not errors, errors
            print("PASS browser", flush=True)
        finally:
            proc.terminate()
            proc.wait(timeout=6)


if __name__ == "__main__":
    test()
