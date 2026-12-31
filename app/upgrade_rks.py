"""Versioned upgrade. No legacy migration or source directory access."""

import hashlib, json
from contextlib import closing
import ledger, study, intake, rks, quality
from study import ROOT, rows


def files():
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for base in ["notes", "papers", "reviews", "wos导出"]
        for p in (ROOT / base).rglob("*")
        if p.is_file()
    }


def protected(db):
    return {
        table: rows(db, "select * from " + table + " order by rowid")
        for table in [
            "audit_runs",
            "audit_items",
            "audit_log",
            "running",
            "figures",
            "figure_catalog",
            "ideas",
            "outputs",
            "history",
            "profiles",
        ]
    }


def upgrade(db):
    old = protected(db)
    code = files()
    keep = rows(
        db,
        "select id,pdf_path,note_folder,note_path,reading_status,downloaded_at from records order by id",
    )
    if not db.in_transaction:
        db.execute("begin immediate")
    changes = intake.scan(db, True)
    if any(msg.startswith("失败") for _, msg in changes):
        raise ValueError(str(changes))
    rks.sync(db)
    # Only seed explicitly labelled statements, with earlier audit references.
    if not db.execute("select 1 from meta where key='rks_seed'").fetchone():
        for x in rows(
            db,
            """select a.doc,l.id,l.actor,i.payload from audit_items i join audit_runs a on a.id=i.run join audit_log l using(run,line)
      where a.doc like 'summary:%' and a.id=(select max(id) from audit_runs where doc=a.doc)
      and l.id=(select max(id) from audit_log where run=i.run and line=i.line)""",
        ):
            item = json.loads(x["payload"])
            kind = {
                "作者结论与未来方向": "C",
                "代表方法与对比条件": "M",
                "技术分类与发展脉络": "M",
                "关键争议与证据缺口": "G",
            }.get(item["section"])
            refs = rows(
                db, "select id from proofs where ref like ?", str(x["id"]) + "-%"
            )
            if not kind or not refs or item["text"].startswith("|"):
                continue
            if db.execute(
                "select 1 from units where body=?", (item["text"],)
            ).fetchone():
                continue
            uid = int(
                rks.api(
                    db,
                    "unit",
                    dict(
                        kind=kind,
                        id=int(x["doc"].split(":")[1]),
                        body=item["text"],
                        origin="AI",
                        conditions="既有总结 · "
                        + item["section"]
                        + "（按章节归类，未做独立验证）",
                    ),
                )[1:]
            )
            for ref in refs:
                rks.link(
                    db,
                    uid,
                    dict(
                        key="E" + str(ref["id"]), relation="来源", reason="历史核读记录"
                    ),
                )
        db.execute("insert into meta values('rks_seed','1')")
    after = protected(db)
    for k, v in old.items():
        if v != after[k][: len(v)]:
            raise RuntimeError("保护检查失败 " + k)
    if keep != rows(
        db,
        "select id,pdf_path,note_folder,note_path,reading_status,downloaded_at from records order by id limit ?",
        len(keep),
    ):
        raise RuntimeError("旧记录关联变化")
    final = files()
    if any(final.get(k) != v for k, v in code.items()):
        raise RuntimeError("原文件变化")
    check = quality.run(db, "RKS 4 升级", True)
    if any(i["level"] == "错误" for i in check["issues"]):
        raise ValueError(str(check["issues"][:3]))
    return dict(
        at=study.now(),
        before=len(keep),
        filesChecked=len(code),
        protected={k: len(v) for k, v in old.items()},
        counts=check["counts"],
        issues=check["issues"],
        batches=rows(db, "select file,total,hash from batches"),
        results=rows(db, "select state,count(*) n from intake group by state"),
        corrections=rows(
            db, "select rid,detail from history where kind='修正基金 DOI'"
        ),
        integrity=db.execute("pragma integrity_check").fetchone()[0],
    )


if __name__ == "__main__":
    with closing(ledger.connect()) as db, db:
        report = upgrade(db)
    data = intake.dump(report)
    p = ROOT / "docs" / ("迁移验收-" + report["at"].replace(":", "-") + ".json")
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
    print(data[:1200], report["results"])
