"""Four-card workspace and versioned evidence links."""

import json, re
from pathlib import Path
import study, intake, scholar, ledger
from study import rows, now, record, ROOT
from intake import dump

fields = "重要性 领域 主题 对象 目标 方法 性质 一句话概括 核心贡献 潜在关联 关注原因 阅读目的 个人评价".split()


def ensure(db, r):
    d = study.folder(r)
    db.execute("insert or ignore into cards(rid,at)values(?,?)", (r["id"], now()))
    row = db.execute("select * from cards where rid=?", (r["id"],)).fetchone()
    p = study.secure(d, "index.md")
    vals = json.loads(row["fields"])
    text = f"# P{r['id']:06} · {r['title']}\n\n{r['authors']} · {r['journal']} · {r['year'] or ''}\n\nDOI {r['doi']}"
    links = []
    for key,label in [("summary","全文分析"),("note","图表笔记"),("analysis","深度分析")]:
        path = study.document_path(d,key)
        if path.is_file():
            links.append(f"[{label}]({path.name})")
    text += "\n\n" + " · ".join(links)
    text += "\n\n" + "\n\n".join(f"**{k}**　{vals[k]}" for k in fields[:7] if vals.get(k))
    if p.exists() and study.hashtext(p.read_text("utf8")) != row["snapshot"]:
        return "已保护人工快照"
    if row["snapshot"] != study.hashtext(text) or not p.exists():
        p.write_text(text, "utf8")
        db.execute(
            "update cards set snapshot=? where rid=?", (study.hashtext(text), r["id"])
        )
    return "已同步"


def sync(db):
    for x in rows(db, "select id from records where note_folder<>''"):
        r = record(db, x["id"])
        if Path(r["note_path"]).is_dir() and (not (Path(r["note_path"])/"index.md").exists() or not db.execute("select 1 from cards where rid=?", (r["id"],)).fetchone()):
            ensure(db, r)
    scholar.sync_proofs(db)


def depth(r):
    p = study.document_path(study.folder(r), "analysis")
    return p.read_text("utf-8-sig") if p.is_file() else ""


def overview(db):
    sync(db)
    stale = {
        x[0]: scholar.open_run(db, x[0])["stale"]
        for x in db.execute("select distinct run from proofs where run is not null")
    }
    proofs = rows(
        db,
        """select e.*,a.payload,a.line from proofs e left join audit_log a on a.id=cast(e.ref as integer) order by e.id desc""",
    )
    fps = {}
    for e in proofs:
        i = e["rid"]
        if i not in fps:
            fps[i] = scholar.versions(db, [i]).get(str(i), {}).get("hash")
        e["stale"] = bool(stale.get(e["run"]) or not fps[i] or e["version"] != fps[i])
        e["audit"] = json.loads(e.pop("payload") or "{}")
    return dict(
        proofs=proofs,
        units=[
            dict(u, version=study.hashtext(dump([u["body"], u["conditions"]])))
            for u in rows(db, "select * from units order by id desc")
        ],
        edges=rows(db, "select * from edges"),
        judgments=rows(db, "select * from judgments order by id desc"),
        cards={
            x["rid"]: json.loads(x["fields"]) for x in rows(db, "select * from cards")
        },
        provenance=rows(db, "select * from field_history order by id desc"),
        revisions=rows(db, "select * from unit_history order by id desc"),
        batches=rows(
            db,
            """select b.*,sum(i.state='新增') added,sum(i.rid is null and i.state!='排除') pending,sum(i.state='补空') filled from batches b join intake i on b.id=i.batch group by b.id order by b.id desc""",
        ),
        pending=rows(
            db,
            "select batch,id,state,raw from intake where rid is null and state!='排除'",
        ),
        inbox=rows(db, "select * from inbox_log"),
        jobs=rows(db, "select * from jobs order by id desc"),
        schedule=bool(
            db.execute("select 1 from meta where key='online' and value='1'").fetchone()
        ),
    )


def required(a, k):
    v = str(a.get(k) or "").strip()
    if not v:
        raise ValueError("缺少 " + k)
    return v


def link(db, u, a):
    k = required(a, "key").upper()
    if not re.fullmatch("[PEQCMAGHDIT][0-9]+", k):
        raise ValueError("请使用完整编号")
    i = int(k[1:])
    field = {"P": "rid", "E": "pid"}.get(k[0], "target")
    if field == "target" and (
        i == u
        or not db.execute(
            "select 1 from units where id=? and kind=?", (i, k[0])
        ).fetchone()
    ):
        raise ValueError("目标编号无效")
    db.execute(
        "insert into edges(uid," + field + ",relation,reason,at)values(?,?,?,?,?)",
        (u, i, required(a, "relation"), a.get("reason", ""), now()),
    )


def pdf_state(r):
    if r["pdf_path"]:
        try:
            path = study.secure(ROOT / "papers", r["pdf_path"])
            if path.suffix.lower()==".pdf" and path.is_file():
                with path.open("rb") as f:
                    if f.read(5)==b"%PDF-":
                        return "已下载"
        except (OSError, ValueError, RuntimeError):
            pass
        return "PDF 待核查"
    return "PDF 待核查" if r["status"]=="downloaded" else "未下载"


def local_status(db, x):
    doi = ledger.normalize_doi(x.get("doi"))
    ut = x.get("ut", "")
    title = ledger.title_key(x.get("title", ""))
    filename = x.get("filename") or ""
    if x.get("doi") and not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        return "DOI 待核对"
    sql = """select id,status,pdf_path,note_folder,title_key,wos_id,doi_key
             from records where """
    if doi or ut:
        found = rows(db, sql+("doi_key=?" if doi else "wos_id=?"), doi or ut)
        if not found and (title or ut and doi):
            if (title and db.execute("select 1 from records where title_key=?", (title,)).fetchone()
                or ut and doi and db.execute("select 1 from records where wos_id=?", (ut,)).fetchone()):
                return "标识未命中 · 有候选待核对"
    elif len(title)>=25:
        found = rows(db, sql+"title_key=?", title)
    elif re.fullmatch(r"[^/\\:?#]{12,245}\.pdf",filename,re.I):
        found = [r for r in rows(db, sql+"pdf_path<>''")
                 if Path(r["pdf_path"]).name.casefold()==filename.casefold()]
    else:
        return "信息不足 · 请手动核对"
    if len(found)!=1:
        return "多条候选 · 请核对" if found else ("未收录" if doi or ut else "未找到精确匹配")
    r = found[0]
    if (ut and r["wos_id"] and ut!=r["wos_id"]) or (
        doi and len(title)>=25 and r["title_key"] and title!=r["title_key"]
    ):
        return "标识或题名不一致 · 请核对"
    label = "已收录" if doi or ut else "可能已收录"
    result = f"{label} P{r['id']:06} · {pdf_state(r)}"
    if x.get("article"):
        return result
    if r["note_folder"]:
        docs = study.documents(db, r["id"]).get(r["id"], {})
        if any(doc["written"] for doc in docs.values()):
            result += " · 有笔记"
    return result


def api(db, key, a):
    rid = int(a.get("id") or 0)
    if key == "stamp":
        return [
            db.execute("select count(*) from records").fetchone()[0],
            db.execute("select count(*) from metrics").fetchone()[0],
            db.execute("select count(*) from jobs where state!='执行中'").fetchone()[0],
            db.execute("select max(id) from history").fetchone()[0],
            db.execute("select max(id) from audit_peer").fetchone()[0],
            db.execute("select max(rowid) from download_files").fetchone()[0],
        ]
    if key == "job":
        import workers

        return workers.submit(a)
    if key == "online":
        db.execute(
            "insert or replace into meta values('online',?)",
            ("1" if a.get("enabled") else "0",),
        )
        return True
    if key == "members":
        return [
            i[0]
            for i in db.execute(
                "select rid from intake where batch=? and rid is not null", (rid,)
            )
        ]
    if key == "scan":
        return intake.scan(db, True)
    if key == "sync":
        sync(db)
        return True
    if key == "batch":
        db.execute("update batches set query=? where id=?", (a["query"], rid))
        return True
    if key == "resolve":
        row = db.execute(
            "select raw from intake where rid is null and batch=? and id=?",
            (a["batch"], a["line"]),
        ).fetchone()
        if not row:
            raise ValueError("已处理")
        if rid:
            record(db, rid)
        db.execute(
            "update intake set rid=?,state=? where batch=? and id=?",
            (rid or None, "人工关联" if rid else "排除", a["batch"], a["line"]),
        )
        return True
    if key == "status":
        return [local_status(db, x) for x in a["items"][:100]]
    if key == "timeline":
        return rows(db, "select * from metrics where rid=? order by at desc", rid)
    if key == "read":
        x = overview(db)
        if rid:
            x["proofs"] = [e for e in x["proofs"] if e["rid"] == rid]
            refs = {e["id"] for e in x["proofs"]}
            x["edges"] = [e for e in x["edges"] if e["rid"] == rid or e["pid"] in refs]
            x["units"] = [
                v for v in x["units"] if any(e["uid"] == v["id"] for e in x["edges"])
            ]
            x["cards"] = {rid: x["cards"].get(rid)}
        return {k: x[k] for k in ("cards", "units", "edges", "proofs")}
    if key == "revise":
        u = db.execute("select * from units where id=?", (rid,)).fetchone()
        if not u or u["body"] != a["previous"]:
            raise ValueError("条目已更新，请重新加载")
        db.execute(
            "insert into unit_history(uid,previous,at)values(?,?,?)",
            (rid, dump(dict(u)), now()),
        )
        db.execute(
            "update units set body=?,conditions=?,origin='个人',state='候选',at=? where id=?",
            (required(a, "body"), a.get("conditions", ""), now(), rid),
        )
        return True
    if key == "card":
        if a.get("origin") == "AI" and "fields" in a:
            raise ValueError("基础资料仅使用题录和程序生成，研究标签请写入全文分析")
        r = record(db, rid)
        if not r["note_folder"]:
            study.create(db, rid)
            r = record(db, rid)
        if r["pdf_path"] and Path(r["pdf_path"]).is_file():
            study.pdf_index(db, r)
        ensure(db, r)
        if "fields" in a:
            old = db.execute("select fields from cards where rid=?", (rid,)).fetchone()[
                0
            ]
            vals = json.loads(old)
            if a.get("previous") != vals:
                raise ValueError("历史字段有变化，请重新打开")
            for k, v in a["fields"].items():
                if k not in fields or str(v).strip() == vals.get(k, ""):
                    continue
                origin = a.get("origin", "个人")
                db.execute(
                    "insert into field_history(rid,field,before,value,origin,basis,at)values(?,?,?,?,?,?,?)",
                    (
                        rid,
                        k,
                        vals.get(k, ""),
                        str(v).strip(),
                        origin,
                        a.get("basis", ""),
                        now(),
                    ),
                )
                vals[k] = str(v).strip()
            db.execute(
                "update cards set fields=?,at=? where rid=?", (dump(vals), now(), rid)
            )
        return ensure(db, r)
    if key == "depth":
        r = record(db, rid)
        p = study.document_path(study.folder(r), "analysis")
        if a.get("create") and not p.exists():
            study.require_local_pdf(r)
            with p.open("x", encoding="utf8") as f:
                f.write(
                    (ROOT / "templates/analysis.md")
                    .read_text("utf8")
                    .replace("{{title}}", r["title"])
                )
            ensure(db, r)
        return dict(text=depth(r), path=str(p), exists=p.is_file())
    if key == "unit":
        kind = required(a, "kind")
        if kind not in list("QCMAGHDIT"):
            raise ValueError("无效类型")
        body = required(a, "body")
        if db.execute(
            "select 1 from units where kind=? and body=?", (kind, body)
        ).fetchone():
            raise ValueError("相同条目已存在，请关联已有编号")
        u = db.execute(
            "insert into units(kind,body,origin,conditions,state,at)values(?,?,?,?,?,?)",
            (kind, body, required(a, "origin"), a.get("conditions", ""), "候选", now()),
        ).lastrowid
        if rid:
            link(db, u, dict(key="P" + str(rid), relation="来源"))
        if a.get("key"):
            link(db, u, a)
        return kind + str(u).zfill(6)
    if key == "link":
        link(db, rid, a)
        return True
    if key == "proof":
        r = record(db, rid)
        fp = study.pdf_index(db, r)
        page = int(a["page"])
        row = db.execute(
            "select text from pages where rid=? and num=?", (rid, page)
        ).fetchone()
        if not row:
            raise ValueError("PDF 页码无效")
        quote = a.get("quote", "").strip()
        if quote and re.sub(r"\s", "", quote) not in re.sub(r"\s", "", row[0]):
            raise ValueError("摘录与该页文本不一致，请核对")
        if not quote:
            required(a, "marker")
        return db.execute(
            "insert into proofs(rid,page,marker,quote,claim,origin,version,at)values(?,?,?,?,?,?,?,?)",
            (
                rid,
                page,
                a.get("marker", ""),
                quote,
                required(a, "claim"),
                a.get("origin", "个人"),
                fp,
                now(),
            ),
        ).lastrowid
    if key == "judge":
        mode = a.get("mode")
        if mode not in ["uid", "pid"]:
            raise ValueError("未知对象")
        version = ""
        if mode == "uid":
            u = db.execute(
                "select body,conditions from units where id=?", (rid,)
            ).fetchone()
            if not u:
                raise ValueError("无条目")
            version = study.hashtext(dump(list(u)))
        if mode == "pid":
            item = next(x for x in overview(db)["proofs"] if x["id"] == rid)
            if item["stale"]:
                raise ValueError("历史版本不可核验，请重新核读")
            version = item["version"]
        elif a.get("state") in ["候选", "收录", "搁置"]:
            db.execute("update units set state=? where id=?", (a["state"], rid))
        db.execute(
            "insert into judgments("
            + mode
            + ",level,verdict,actor,version,reason,at)values(?,?,?,?,?,?,?)",
            (
                rid,
                required(a, "level"),
                required(a, "verdict"),
                "人工",
                version,
                required(a, "reason"),
                now(),
            ),
        )
        return True
    raise ValueError("未知工作台操作")
