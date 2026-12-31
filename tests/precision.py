"""Regression checks on an empty project copy. No network or production writes."""
import json
import shutil
import sys
import tempfile
from pathlib import Path
from contextlib import closing
import pymupdf

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder).resolve()
    for name in ["app", "templates","skills"]:
        shutil.copytree(root/name, tmp/name)
    sys.path.insert(0, str(tmp/"app"))
    import ledger, intake, study, analysis, bibliometrics
    from acquisition.identity import verify, check
    assert study.ROOT == tmp
    inbox = tmp/"inbox/pdf"
    inbox.mkdir(parents=True)
    title = "An exact example of acoustic measurements in sandy sediments"
    doi = "10.1234/precision"
    def make(name, text, meta="", subject=""):
        path = inbox/name
        with pymupdf.open() as doc:
            doc.set_metadata(dict(title=meta, subject=subject))
            doc.new_page().insert_text((40,40), text)
            doc.save(path)
        return path

    with closing(ledger.connect()) as db, db:
        rid, _ = ledger.upsert_record(db, dict(title=title, doi=doi, year=2025))
        r = study.record(db,rid)
        for n,(text,meta,sub) in enumerate([
            ("Another paper\nAbstract\n"+title+"\n"+doi, "", ""),
            (title+"\n"+doi+"\n10.7777/wrong", "", ""),
            (title+"\n"+doi, "Different metadata", ""),
            (title+"\n"+doi, "", "10.7777/wrong"),
            ("Supplementary material\n"+title+"\n"+doi, "", ""),
            (title+" part II\n"+doi, "", ""),
            (title+"\n10.7777/unknown", title, ""),
        ]):
            bad = make(f"bad{n}.pdf",text,meta,sub)
            assert not ledger.link_pdf_file(db,bad)["matched"]
            assert intake.pdf(db,bad).startswith("待确认")
            assert not study.record(db,rid)["pdf_path"]
            assert db.execute("select count(*) from records").fetchone()[0]==1
        a = make("A.pdf", title+"\n"+doi)
        b = make("B.pdf", title+"\n"+doi+"\nNew edition")
        changes = dict(intake.scan(db,manual=True))
        assert "多份" in changes["inbox/pdf/A.pdf"] and a.exists() and b.exists()
        assert not study.record(db,rid)["pdf_path"]
        alternate = tmp/"other.pdf"
        b.rename(alternate)
        for bad in inbox.glob("bad*.pdf"):
            bad.rename(tmp/bad.name)
        db.execute("insert into files(path,doi) values(?,?)", (str(alternate),doi))
        changes = intake.scan(db,manual=True)
        assert not a.exists(),changes
        assert db.execute("select matched_id from files where path=?", (str(alternate),)).fetchone()[0] is None
        linked = study.record(db,rid)
        assert check(db,linked)["state"]=="verified"
        Path(linked["pdf_path"]).write_bytes(alternate.read_bytes())
        assert check(db,linked)["state"]=="review"
        events = [dict(rid=1,detail="",kind=k,seconds=0) for k in
                  ["全文总结","深度分析","深度分析","打开原文","图表整理"]]
        cur = analysis.counts(events)
        assert cur["本人阅读篇数"]==0 and cur["分析覆盖篇数"]==1 and cur["深度分析"]==1
        events += [dict(rid=1,detail="",kind="阅读",seconds=90)]*2
        cur = analysis.counts(events)
        assert cur["本人阅读篇数"]==1 and cur["有效计时与补录（分钟）"]==3
        assert bibliometrics.terms("DAS; das； Fiber   sensors") == ["DAS","Fiber sensors"]
        print("PASS strict PDF identity, ambiguity, fingerprint changes, reading and analysis counts")

        import reliability
        study.log(db,rid,"阅读",seconds=63,at="2026-10-01 13:00:00")
        params=dict(kind="日报",end="2026-10-01",ids=[rid])
        out=analysis.generate(db,"report",params)
        base=json.loads(db.execute("select params from outputs where id=?",(out["id"],)).fetchone()[0])["_verified"]
        assert reliability.report_diff(out["text"].replace("本人阅读 1 篇","本人阅读 25 篇"),base)
        result=reliability.saved(db,out["id"])
        assert result["hasBaseline"] and not result["differences"] and not result["changed"]
        assert result["current"]["有效计时与补录（分钟）"]==1.1
        study.log(db,rid,"阅读",seconds=60,at="2026-10-01 16:00:00")
        result=reliability.saved(db,out["id"])
        assert result["historyChanged"] and not result["changed"] and not result["differences"]
        path=Path(out["path"])
        path.write_text(out["text"].replace("|本人阅读篇数|1|","|本人阅读篇数|99|"),"utf8")
        result=reliability.saved(db,out["id"])
        assert result["changed"] and any("本人阅读篇数" in x for x in result["differences"])
        db.execute("update outputs set params=? where id=?",(json.dumps(params),out["id"]))
        assert not reliability.saved(db,out["id"])["hasBaseline"]
        print("PASS report snapshot, manual additions, altered values and legacy reports")
