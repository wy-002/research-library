"""Offline coverage of PDF detection, version invalidation and reversible edits."""

import sys, tempfile, sqlite3
from pathlib import Path
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import study, figindex


def test():
    with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
        create table figure_catalog(rid integer primary key,payload text);
        create table figure_catalog_history(id integer primary key,rid integer,at text,payload text);
        """)
        study.NOTES = Path(tmp).resolve()
        d = study.NOTES / "sample"
        d.mkdir()
        (d / "note.md").write_text("### 图 1：原有笔记\n个人内容\n", encoding="utf8")
        pdf = d / "example.pdf"
        r = dict(id=1, note_folder=d.name, note_path=str(d), pdf_path=str(pdf))
        figindex.ensure(db, r)
        assert not figindex.saved(db, 1)
        with pymupdf.open() as doc:
            p = doc.new_page()
            p.insert_text((32, 40), "Figure 2 shows the results. See also Fig. 3.")
            p.insert_text((32, 90), "Fig. 1. Test caption")
            p.insert_text((32, 120), "TABLE I. Parameters")
            p = doc.new_page()
            p.insert_text((32, 70), "TABLE I (continued)")
            p.insert_text((32, 100), "Figure 3. New findings")
            p = doc.new_page()
            p.insert_text((32, 70), "图 4 传感架构示意图", fontname="china-s")
            p.insert_text((32, 130), "表 2 样本划分", fontname="china-s")
            doc.new_page()
            doc.save(pdf)
        figindex.ensure(db, r)
        state = figindex.info(db, r)
        print(state["warnings"])
        assert [i["label"] for i in state["items"]] == [
            "图1",
            "表1",
            "图3",
            "图4",
            "表2",
        ], state
        assert state["items"][1]["page"] == "1–2" and state["items"][0]["done"]
        assert "图2" in str(state["warnings"]) and "文字层" in str(state["warnings"])

        def edit(op, k, **kw):
            return figindex.manage(
                db,
                r,
                dict(operation=op, label=k, token=figindex.info(db, r)["token"], **kw),
            )

        assert len(edit("edit", "图2", page="1", title="补录")["items"]) == 6
        assert len(edit("exclude", "图2")["items"]) == 5
        assert not edit("reset", "图2")["manual"]
        assert not (d / "summary.md").exists()
        pdf.write_bytes(pdf.read_bytes() + b"\n% changed")
        assert figindex.info(db, r)["stale"]
        assert not figindex.info(db, r)["items"]
        assert not figindex.manage(db, r, dict(operation="update"))["stale"]
        assert (d / "note.md").read_text("utf8") == "### 图 1：原有笔记\n个人内容\n"
        print("PASS captions, references, continuation, manual correction, stale PDF")


if __name__ == "__main__":
    test()
