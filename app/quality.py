"""Read-only document checks. Persist snapshots and human assessments separately."""

import hashlib, json, re
from pathlib import Path
from markdown_it import MarkdownIt
from PIL import Image
import study, verify

md = MarkdownIt("commonmark", {"html": False}).enable("table")


def table_data(body):
    result = []
    inside = False
    for token in md.parse(body):
        if token.type == "table_open":
            result.append([])
            inside = True
        elif token.type == "table_close":
            inside = False
        elif token.type == "tr_open":
            result[-1].append([])
        elif (
            inside
            and token.type == "inline"
            and token.level >= 4
            and result
            and result[-1]
        ):
            result[-1][-1].append(
                "".join(
                    x.content
                    for x in token.children or []
                    if x.type in ("text", "code_inline", "softbreak")
                )
            )
    return result


def library_cards(db):
    figures = study.rows(db, "select * from figures order by rid,seq")
    for f in figures:
        f["tables"] = table_data(f["body"]) if "|" in f["body"] else []
        if f["file"]:
            try:
                f["missing"] = not study.image(db, f["id"]).is_file()
            except (ValueError, OSError):
                f["missing"] = True
    return figures


def run(db, source, deep=False):
    issues = []

    def flag(rid, area, msg, level="错误", file="", line=None):
        issues.append(
            dict(rid=rid, area=area, text=msg, level=level, file=file, line=line)
        )

    docs = study.rows(db, "select r.*,p.* from records r join profiles p on r.id=p.rid")
    total = {
        "题录": len(docs),
        "PDF": 0,
        "笔记": 0,
        "图片": 0,
        "表格": 0,
        "证据": 0,
        "输出": 0,
    }
    bydoi = {}
    for r in docs:
        rid = r["id"]
        doi = study.notes.doi(r["doi"])
        if doi and doi in bydoi:
            flag(rid, "题录", f"DOI 与 #{bydoi[doi]} 相同")
        if doi:
            bydoi[doi] = rid
        if not r["title"] or not r["year"]:
            flag(rid, "题录", "题名或年份缺失", "待核对")
        pdf = Path(r["pdf_path"] or "")
        if r["status"] == "downloaded" or r["pdf_path"]:
            total["PDF"] += 1
            try:
                if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
                    raise ValueError()
                with pdf.open("rb") as f:
                    fp = hashlib.file_digest(f, "sha256").hexdigest()
                if fp != r["fingerprint"]:
                    flag(rid, "PDF", "原文版本和页索引不一致，请更新原文索引", "待核对")
                for e in study.rows(db, "select * from evidence where rid=?", rid):
                    total["证据"] += 1
                    row = db.execute(
                        "select text from pages where rid=? and num=?", (rid, e["page"])
                    ).fetchone()
                    norm = lambda s: re.sub(r"\s+", "", s).casefold()
                    if (
                        fp != e["fingerprint"]
                        or not row
                        or (e["source"] and norm(e["source"]) not in norm(row[0]))
                    ):
                        flag(
                            rid, "证据", f"证据 #{e['id']} 的页码、摘录或原文版本不一致"
                        )
                    elif not e["source"]:
                        flag(
                            rid,
                            "证据",
                            f"第 {e['page']} 页无文字摘录，需目视核实",
                            "待核对",
                        )
            except (OSError, ValueError):
                flag(rid, "PDF", "文件不存在、不可读或扩展名不符")
        elif r["downloaded_at"]:
            flag(rid, "PDF", "有历史下载时间，当前无关联文件", "待核对")
        if (
            not r["pdf_path"]
            and db.execute("select 1 from evidence where rid=?", (rid,)).fetchone()
        ):
            flag(rid, "证据", "证据缺少关联 PDF")
        if not r["note_folder"]:
            continue
        total["笔记"] += 1
        try:
            d = study.folder(r)
            p = study.secure(d, "note.md")
            text = "" if study.optional_note(d) else p.read_text("utf-8-sig")
        except (OSError, ValueError):
            flag(rid, "笔记", "笔记路径或文件异常")
            continue
        import figindex

        try:
            inventory = figindex.info(db, r)
            for warning in inventory["warnings"]:
                flag(rid, "图表", warning, "待核对")
            if deep and inventory["available"] and not inventory["stale"]:
                prev = figindex.saved(db, rid)
                fresh = figindex.scan(r)
                if prev and fresh["items"] != prev["items"]:
                    flag(
                        rid,
                        "图表",
                        "PDF 复提取结果有变化，请校验并更新图表索引",
                        "待核对",
                    )
        except (OSError, ValueError) as exc:
            flag(rid, "图表", "无法核对图表索引：" + str(exc), "待核对")
        if study.optional_note(d):
            continue
        meta = study.ledger._note_meta(p)
        if doi and meta["doi"] and doi != study.notes.doi(meta["doi"]):
            flag(rid, "笔记", "笔记 DOI 与题录不符")
        elif study.notes.key(meta["title"]) != study.notes.key(r["title"]):
            flag(rid, "笔记", "题名和台账不一致", "待核对")
        indexed = {
            f["label"]: f
            for f in study.rows(db, "select * from figures where rid=?", rid)
        }
        seen = set()
        for label, title, file, body in study.cards(text):
            if label in seen:
                flag(rid, "图表", label + " 编号重复")
            seen.add(label)
            item = indexed.get(label)
            if not item or (title, file, body) != (
                item["title"],
                item["file"],
                item["body"],
            ):
                flag(rid, "图表", label + " 索引和笔记不一致")
            if label.startswith("表"):
                total["表格"] += 1
                tables = table_data(body)
                if not file and not any(len(t) > 1 for t in tables):
                    flag(rid, "表格", label + " 无有效数据行或表格图片")
                for token in md.parse(body):
                    if token.type == "table_open":
                        i, j = token.map
                        widths = [
                            len(re.split(r"(?<!\\)\|", line.strip().strip("|")))
                            for line in body.splitlines()[i:j]
                        ]
                        if len(set(widths)) > 1:
                            flag(
                                rid,
                                "表格",
                                label + " 各行列数不同，请核对原文",
                                "待核对",
                            )
            elif not file:
                flag(rid, "图片", label + " 未引用本地图片", "待核对")
            if file:
                total["图片"] += 1
                try:
                    with Image.open(study.secure(d / "assets", file)) as im:
                        im.verify()
                except (ValueError, OSError, SyntaxError):
                    flag(rid, "图片", label + " 缺失或无法解码：" + file)
        for label in indexed.keys() - seen:
            flag(rid, "图表", label + " 在原笔记中不存在")
    for out in study.rows(db, "select path from outputs"):
        total["输出"] += 1
        try:
            if not study.secure(study.ROOT, out["path"]).is_file():
                raise ValueError()
        except (OSError, ValueError):
            flag(None, "报告", "找不到输出文件 " + out["path"])
    if (
        db.execute("pragma quick_check").fetchone()[0] != "ok"
        or db.execute("pragma foreign_key_check").fetchone()
    ):
        flag(None, "数据库", "数据库或关联约束异常，请先备份再排查")
    verify.cross(db, docs, total, flag, deep)
    import scholar

    latest = study.rows(db, "select doc,max(id) id from audit_runs group by doc")
    total["复核文档"] = len(latest)
    for item in latest:
        batch = scholar.open_run(db, item["id"])
        if batch["stale"]:
            kind, ident = item["doc"].split(":")
            flag(
                int(ident) if kind != "review" else None,
                "科研复核",
                f"批次 #{item['id']} 的文档或 PDF 已变更，请建立新批次",
                "待核对",
                batch["path"],
            )
    total["已建档"] = db.execute("select count(*) from cards").fetchone()[0]
    total["知识条目"] = db.execute("select count(*) from units").fetchone()[0]
    total["原文证据"] = db.execute("select count(*) from proofs").fetchone()[0]
    for item in study.rows(
        db,
        "select p.id,p.rid,p.page,p.version,f.fingerprint,(select count(*) from pages where rid=p.rid and num=p.page) ok from proofs p join profiles f on f.rid=p.rid",
    ):
        if item["version"] != item["fingerprint"] or not item["ok"]:
            flag(item["rid"], "证据", f"E{item['id']:06} 版本或页码需重核", "待核对")
    for b in study.rows(
        db,
        "select b.id from batches b where total<>(select count(*) from intake i where i.batch=b.id)",
    ):
        flag(None, "题录", f"导入批次 {b['id']} 数量异常")
    issues.sort(key=lambda x: ["错误", "待核对", "提示"].index(x["level"]))
    result = dict(counts=total, issues=issues, mode="深度" if deep else "常规")
    verify.compare(db, result)
    cur = db.execute(
        "insert into checks(at,source,payload) values(?,?,?)",
        (study.now(), source, json.dumps(result, ensure_ascii=False)),
    )
    result["id"] = cur.lastrowid
    return result


def history(db):
    runs = study.rows(db, "select * from checks order by id desc limit 30")
    for r in runs:
        r.update(json.loads(r.pop("payload")))
    return dict(
        runs=runs,
        decisions=study.rows(
            db,
            "select * from decisions where run_id in (select id from checks order by id desc limit 30) order by id desc",
        ),
    )


def decide(db, a):
    run_id, num = int(a["run"]), int(a["number"])
    row = db.execute("select payload from checks where id=?", (run_id,)).fetchone()
    if not row or not 0 <= num < len(json.loads(row[0])["issues"]):
        raise ValueError("检查项不存在")
    status = a.get("status", "已记录")
    if status not in ["已记录", "待处理", "已确认", "已修复待复查"]:
        raise ValueError("复核状态错误")
    text = a["text"].strip()
    if not text:
        raise ValueError("请填写复核依据或处理意见")
    db.execute(
        "insert into decisions(run_id,number,at,detail) values(?,?,?,?)",
        (run_id, num, study.now(), "【" + status + "】" + text),
    )
    return dict(ok=True)
