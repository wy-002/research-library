"""Research workspace. The ledger and CLI use the same transaction boundaries."""

import re, sys, hashlib, os
from pathlib import Path
from datetime import datetime, date, timedelta
import ledger, quality

ROOT = Path(__file__).resolve().parents[1]
NOTES = ROOT / "notes"
sys.path.insert(0, str(ROOT / "skills/research-library/scripts"))
import notes


def rows(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def now():
    return datetime.now().isoformat(" ", timespec="seconds")


def log(db, rid, kind, detail="", who="本人", seconds=0, at=None):
    db.execute(
        "insert into history(rid,kind,at,actor,detail,seconds) values(?,?,?,?,?,?)",
        (rid, kind, at or now(), who, detail, seconds),
    )


def init(db):
    db.executescript((ROOT / "app/schema.sql").read_text("utf8"))
    import jim

    with db:
        jim.ensure_schema(db)
        jim.bootstrap(db)
    with db:
        old = db.execute("select value from meta where key='root'").fetchone()
        if old and old[0] != str(ROOT):
            db.execute("drop trigger if exists invalidate_index")
            for tab, col in [
                ("records", "pdf_path"),
                ("records", "note_path"),
                ("files", "path"),
            ]:
                for (s,) in db.execute(
                    f"select {col} from {tab} where {col}<>''"
                ).fetchall():
                    if Path(s).is_relative_to(old[0]):
                        db.execute(
                            f"update {tab} set {col}=? where {col}=?",
                            (str(ROOT / Path(s).relative_to(old[0])), s),
                        )
        db.execute("insert or replace into meta values('root',?)", (str(ROOT),))
    if old and old[0] != str(ROOT):
        db.executescript((ROOT / "app/schema.sql").read_text("utf8"))


def record(db, rid):
    r = db.execute(
        "select r.*,p.* from records r join profiles p on r.id=p.rid where r.id=?",
        (rid,),
    ).fetchone()
    if not r:
        raise ValueError("文献不存在")
    return dict(r)


def secure(base, name):
    p = (base / name).resolve()
    if not p.is_relative_to(base.resolve()):
        raise ValueError("文件必须位于库内")
    return p


def folder(r):
    if not r["note_folder"]:
        raise ValueError("请先建立笔记")
    p = secure(NOTES, r["note_folder"])
    if p.parent != NOTES or p != Path(r["note_path"]):
        raise ValueError("笔记路径不在当前库内")
    return p


def optional_note(d):
    return (d / ".without-figures").is_file() and not (d / "note.md").exists()


def require_local_pdf(r):
    """Reject missing, out-of-library, locked or unreadable originals before writing."""
    import pymupdf

    try:
        path = secure(ROOT / "papers", r["pdf_path"] or "")
        if path.suffix.lower() != ".pdf" or not path.is_file():
            raise ValueError()
        with pymupdf.open(path) as doc:
            if not doc.is_pdf or doc.needs_pass or not doc.page_count:
                raise ValueError()
            doc.load_page(0)
    except (ValueError, RuntimeError, OSError, IndexError) as exc:
        raise ValueError("请先关联可正常打开的本地 PDF，再建立分析框架。") from exc


def create(db, rid, slug=None, short=None, parts=None):
    allowed = {"summary", "note", "analysis"}
    if parts is not None and (not isinstance(parts,list) or not all(isinstance(x,str) and x in allowed for x in parts)):
        raise ValueError("未知框架类型")
    chosen = allowed if parts is None else set(parts)
    if not db.in_transaction:
        db.execute("begin immediate")
    r = record(db, rid)
    require_local_pdf(r)
    note = folder(r) / "note.md" if r["note_folder"] else notes.existing(NOTES, r, ledger)
    if not note:
        if not r["title"]:
            raise ValueError("请补齐题名")
        slug = slug or ledger._note_slug(r["title"], rid)
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug) or len(slug) > 56:
            raise ValueError(
                "目录短名仅支持小写英文字母、数字和单个连接符，最多 56 个字符"
            )
        prefix = f"P{rid:06}_" + re.sub(r"^\d+-", "", slug)
        d = NOTES / prefix
        n = 1
        while d.exists():
            n += 1
            d = NOTES / f"{prefix}-{n}"
        d.mkdir()
        note = d / "note.md"
        log(db, rid, "建档", d.name, "系统")
    d = note.parent
    marker = secure(d, ".without-figures")
    if "note" in chosen and not note.exists():
        content = notes.render(
            (ROOT / "templates/figure-note.md").read_text("utf-8-sig"), r, d.name, short
        )
        (d / "assets").mkdir(exist_ok=True)
        if "summary" not in chosen and not document_path(d,"summary").exists():
            content = content.replace("[全文总结](summary.md)", "")
        with note.open("x", encoding="utf8") as f:
            f.write(content)
        marker.unlink(missing_ok=True)
    elif not note.exists() and not r["note_folder"]:
        marker.touch(exist_ok=False)
    summary = document_path(d, "summary")
    if "summary" in chosen and not summary.exists():
        kind = "review" if "review" in (r["doc_type"] or "").lower() else "article"
        content = (ROOT / f"templates/summary-{kind}.md").read_text("utf8")
        if not note.exists():
            content = content.replace("[图表笔记](note.md)", "")
        with summary.open("x", encoding="utf8") as f:
            f.write(
                content.replace("{{title}}", r["title"]).replace(
                    "{{doi}}", r["doi"] or ""
                )
            )
    depth = document_path(d, "analysis")
    if "analysis" in chosen and not depth.exists():
        with depth.open("x", encoding="utf8") as f:
            f.write((ROOT / "templates/analysis.md").read_text("utf8").replace("{{title}}",r["title"]))
    if note.is_file():
        result = ledger._set_note_fields(db, rid, d, ledger._note_meta(note))
    elif optional_note(d):
        db.execute("update records set note_folder=?,note_path=? where id=?", (d.name,str(d),rid))
        result = dict(id=rid,folder=d.name,path=str(d))
    else:
        raise ValueError("图表笔记已丢失，请先检查目录")
    index_notes(db)
    import figindex

    if r["pdf_path"] and Path(r["pdf_path"]).is_file():
        try:
            pdf_index(db,r)
        except (OSError,ValueError,RuntimeError):
            result["indexWarning"] = "PDF 不可读，请在数据校验中检查原文"
    figindex.ensure(db, record(db, rid))
    import rks

    rks.ensure(db, record(db, rid))
    result["indexedFigures"] = len(figindex.saved(db, rid).get("items", []))
    return result


def hashtext(s):
    return hashlib.sha256(s.encode()).hexdigest()


CARD = re.compile(r"(?m)^###\s*(图|表)\s*(\d+[a-zA-Z]?(?:[–—-]\d+)?)[：: \t]+([^\n]+)")


def cards(text):
    text = re.sub("<!--.*?-->", "", text, flags=re.S)
    for m in CARD.finditer(text):
        body = re.split(r"(?m)^#{1,3} ", text[m.end() :], 1)[0].strip()
        files = re.findall(r"!\[.*?\]\(assets/([^)\n]+)\)", body)
        labels = re.split("[–—-]", m[2])
        for i, number in enumerate(labels):
            yield (
                m[1] + number,
                m[3],
                (files[min(i, len(files) - 1)] if files else ""),
                body,
            )


def index_notes(db):
    for r in rows(
        db,
        "select r.*,p.* from records r join profiles p on r.id=p.rid where note_folder<>''",
    ):
        try:
            d = folder(r)
        except ValueError:
            continue
        if not (d / "note.md").exists() and not optional_note(d):
            continue
        try:
            s = "" if optional_note(d) else secure(d, "note.md").read_text("utf-8-sig")
        except (ValueError, OSError):
            continue
        try:
            summary = document_path(d, "summary").read_text("utf-8-sig")
        except (OSError, ValueError):
            summary = ""
        ai = "待整理" if summary else "未整理"
        if quality.verify.prose(summary):
            ai = {"全文已核对": "全文总结", "摘要已核对": "仅摘要"}.get(
                quality.verify.summary_state(summary), ai
            )
        if r["ai"] != ai and ai in ("全文总结", "仅摘要"):
            log(db, r["id"], ai, who="AI")
        # First sync establishes a baseline, without dating old work to today.
        key = f"depth:{r['id']}"
        try:
            path = document_path(d, "analysis")
            raw = path.read_text("utf-8-sig") if path.is_file() else ""
        except (OSError, ValueError):
            raw = None
        if raw is not None:
            digest = hashtext(raw) if quality.verify.prose(raw) else ""
            old_depth = db.execute("select value from meta where key=?", (key,)).fetchone()
            if not old_depth or old_depth[0] != digest:
                if old_depth and digest:
                    log(db, r["id"], "深度分析", "更新" if old_depth[0] else "新增", "文件同步")
                db.execute("insert or replace into meta values(?,?)", (key, digest))
        h = hashtext(s)
        if h != r["notehash"]:
            changed = bool(r["notehash"])
            if changed:
                log(db, r["id"], "更新笔记", who="文件同步")
            old = {
                x["label"]: x
                for x in rows(db, "select * from figures where rid=?", r["id"])
            }
            for seq, (label, title, file, body) in enumerate(cards(s)):
                if changed and label not in old:
                    log(db, r["id"], "图表整理", label, "文件同步")
                old.pop(label, None)
                db.execute(
                    """insert into figures(rid,label,title,file,body,seq) values(?,?,?,?,?,?)
                 on conflict(rid,label) do update set title=excluded.title,file=excluded.file,body=excluded.body,seq=excluded.seq""",
                    (r["id"], label, title, file, body, seq),
                )
            for v in old.values():
                db.execute("delete from figures where id=?", (v["id"],))
        if ai != r["ai"] or h != r["notehash"]:
            db.execute(
                "update profiles set ai=?,notehash=? where rid=?", (ai, h, r["id"])
            )


def image(db, i):
    f = db.execute("select * from figures where id=?", (i,)).fetchone()
    if not f:
        raise ValueError("图不存在")
    path = secure(folder(record(db, f["rid"])), "assets/" + f["file"])
    if path.suffix.lower() not in (".png", ".webp", ".jpg", ".jpeg", ".gif"):
        raise ValueError("图片格式无效")
    return path


def pdf_index(db, r, force=False):
    import pymupdf

    p = Path(r["pdf_path"] or "")
    if not p.is_file() or p.suffix.lower() != ".pdf":
        raise ValueError("无 PDF 原文")
    with p.open("rb") as handle:
        fp = hashlib.file_digest(handle, "sha256").hexdigest()
    if force or fp != r["fingerprint"]:
        with pymupdf.open(p) as doc:
            pages = [(r["id"], pg.number + 1, pg.get_text()) for pg in doc]
        db.execute("delete from pages where rid=?", (r["id"],))
        db.executemany("insert into pages values(?,?,?)", pages)
        db.execute("update profiles set fingerprint=? where rid=?", (fp, r["id"]))
    return fp


def document_path(directory, kind):
    if kind == "note":
        return secure(directory, "note.md")
    if kind == "analysis":
        return secure(directory, "analysis.md")
    if kind != "summary":
        raise ValueError("未知文件类型")
    primary = secure(directory, "summary.md")
    if not primary.exists() and (directory / "summery.md").is_file():
        return secure(directory, "summery.md")
    return primary


def figure_index(summary, note):
    """Use only the index section, never unrelated tables in the summary."""
    block = re.search(
        r"<!--\s*index:start\s*-->(.*?)(?:<!--\s*index:end\s*-->|^## |\Z)",
        summary,
        re.M | re.S,
    )
    if not block:
        block = re.search(
            r"^##[ \t]+全文图表索引[^\n]*\n(.*?)(?=^## |\Z)", summary, re.M | re.S
        )
    if not block:
        return []
    done = {card[0] for card in cards(note)}
    result = {}
    for row in block[1].splitlines():
        m = re.match(
            r"^\s*\|\s*([图表])\s*(\d+[a-zA-Z]?)\s*\|([^|]*)\|((?:\\\||[^|])*)\|", row
        )
        if m:
            label = m[1] + m[2]
            result.setdefault(
                label,
                dict(
                    label=label,
                    page=m[3].strip(),
                    title=m[4].strip().replace(r"\|", "|"),
                    done=label in done,
                ),
            )
    return list(result.values())


def documents(db, rid=None):
    catalog = {}
    query = "select id,note_path,note_folder from records where note_folder<>''"
    records = rows(db, query) if rid is None else rows(db, query+" and id=?", rid)
    for r in records:
        try:
            d = folder(r)
        except ValueError:
            continue
        docs = {}
        for kind in ["note", "summary", "analysis"]:
            try:
                path = document_path(d, kind)
                if not path.is_file():
                    continue
                raw = path.read_text("utf-8-sig")
                body = re.sub(r"\A---\n.*?\n---\n|<!--.*?-->", "", raw, flags=re.S)
                clean = re.sub(
                    r"(?m)^(?:# .+|> 台账对应：.*|\[.*?\]\((?:note|summ[ae]ry)\.md\)(?:\s*·\s*\[DOI\]\([^\n]+\))?)$",
                    "",
                    body,
                )
                written = re.sub(
                    r"(?m)^(?:#{1,2} .+|\|编号\|原文页码.*|\|[-|: ]+\|)$", "", clean
                ).strip()
                if kind in ("summary", "analysis"):
                    import verify

                    written = verify.prose(raw)
                docs[kind] = dict(
                    name=path.name,
                    updated=datetime.fromtimestamp(path.stat().st_mtime).strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                    text=clean.strip(),
                    written=bool(written),
                )
            except (ValueError, OSError):
                continue
        if docs:
            catalog[r["id"]] = docs
    return catalog


def data(db):
    import scholar

    index_notes(db)
    import rks

    queue = scholar.refresh(db)
    records = rows(
        db,
        """select id,title,doi,year,journal,issn,doc_type,authors,keywords,research_areas,cas_zone,jcr_quartile,
      status,pdf_path,note_folder,reading_status,added_at,downloaded_at,stage,stars,topics,project,ai,task,if_value,wos_id,source,citations legacy,
      (select value from metrics where rid=records.id and source='WoS' order by rowid desc limit 1) wos,
      (select value from metrics where rid=records.id and source='OpenAlex' order by rowid desc limit 1) oa,
      (select value from metrics where rid=records.id and source='WoS' order by rowid desc limit 1) - (select value from metrics where rid=records.id and source='WoS' order by rowid desc limit 1 offset 1) growth
      from records join profiles on id=rid order by stars desc,id""",
    )
    import bibliometrics
    bibliometrics.enrich(db, records)
    import jim

    jim.enrich(db, records)
    for rec in records:
        rec["pdfReady"] = rks.pdf_state(rec) == "已下载"
        if not rec["note_folder"]:
            rec["suggestedSlug"] = ledger._note_slug(rec["title"], rec["id"])
    return dict(
        rks=rks.overview(db),
        auditQueue=queue,
        records=records,
        events=rows(db, "select * from history order by at desc,id desc"),
        figures=quality.library_cards(db),
        documents=documents(db),
        outlines={name: re.findall(r"(?m)^## (.+)$",(ROOT/"templates"/(name+".md")).read_text("utf8"))
                  for name in ("summary-article","summary-review","analysis")},
        quality=quality.history(db),
        audits=scholar.history(db),
        ideas=rows(db, "select * from ideas order by id desc"),
        evidence=rows(db, "select * from evidence order by id desc"),
        outputs=rows(db, "select * from outputs order by id desc"),
        running=rows(db, "select * from running"),
        now=now(),
    )


def save_session(db, rid, begin, end):
    t = begin
    while t < end:
        cut = min(
            end, datetime.combine(t.date() + timedelta(days=1), datetime.min.time())
        )
        log(
            db,
            rid,
            "阅读",
            seconds=int((cut - t).total_seconds()),
            at=t.isoformat(" ", timespec="seconds"),
        )
        t = cut


def stop(db, rid):
    active = db.execute("select started from running where rid=?", (rid,)).fetchone()
    if active:
        save_session(
            db, rid, datetime.fromisoformat(active[0]), datetime.fromisoformat(now())
        )
        db.execute("delete from running where rid=?", (rid,))


def preview(db, p, doc=None):
    """Render markdown with raw HTML disabled and only local images."""
    from markdown_it import MarkdownIt
    from urllib.parse import unquote, urlsplit

    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    import scholar

    audit = scholar.automatic(db, doc) if doc else None
    raw = p.read_bytes()
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    if audit and (
        audit["stale"] or audit["version"] != hashlib.sha256(raw).hexdigest()
    ):
        raise ValueError("阅读文件正在变化，请重新打开")
    content = re.sub(
        r"\A---\n.*?\n---\n|<!--.*?-->",
        lambda m: "\n" * m[0].count("\n"),
        text,
        flags=re.S,
    )
    # Preserve source line numbers and keep arbitrary HTML disabled.
    content = re.sub(r"""(?im)^[ \t]*<a\s+id=["'](?:fig|table)\d+[a-z]?["']\s*></a>[ \t]*$""", "", content)
    tokens = md.parse(content)
    for block in tokens:
        if block.map and block.type in ("paragraph_open", "tr_open"):
            block.attrSet("data-start", str(block.map[0] + 1))
            block.attrSet("data-end", str(block.map[1]))
        for tok in block.children or []:
            if tok.type not in ("link_open", "image"):
                continue
            attr = "src" if tok.type == "image" else "href"
            u = urlsplit(tok.attrGet(attr) or "")
            replacement = None
            if (
                u.scheme == "https"
                and u.hostname in ["doi.org", "dx.doi.org"]
                and attr == "href"
            ):
                replacement = u.geturl()
            elif not u.scheme and not u.netloc:
                path = (p.parent / unquote(u.path)).resolve()
                if path.is_relative_to(ROOT / "papers") and attr == "href":
                    r = db.execute(
                        "select id from records where pdf_path=?", (str(path),)
                    ).fetchone()
                    if r:
                        replacement = (
                            "/api/pdf/"
                            + str(r[0])
                            + (
                                "#" + u.fragment
                                if re.fullmatch(r"page=\d+", u.fragment)
                                else ""
                            )
                        )
                elif path.is_relative_to(NOTES):
                    if attr == "src":
                        for f in rows(
                            db, "select id from figures where file=?", path.name
                        ):
                            if image(db, f["id"]) == path:
                                replacement = "/api/study/image?id=" + str(f["id"])
                    elif path.name in ("note.md", "summary.md", "summery.md"):
                        r = db.execute(
                            "select id from records where note_path=?",
                            (str(path.parent),),
                        ).fetchone()
                        if r:
                            kind = "note" if path.name == "note.md" else "summary"
                            fragment = (
                                ":" + u.fragment
                                if re.fullmatch(r"(fig|table)\d+[a-z]?", u.fragment)
                                else ""
                            )
                            replacement = f"/#{kind}-{r[0]}{fragment}"
            if replacement:
                tok.attrSet(attr, replacement)
                if attr == "href":
                    tok.attrSet("target", "_blank")
                    tok.attrSet("rel", "noopener noreferrer")
            else:
                tok.attrs.pop(attr, None)
    return dict(text=text, html=md.renderer.render(tokens, md.options, {}), audit=audit)


def api(db, method, action, a):
    import analysis, scholar

    rid = int(a.get("id") or 0)
    if method == "GET":
        if action == "import-fields":
            import bibliometrics
            return [source for _, source in bibliometrics.sources(db, rid)]
        if action == "data":
            return data(db)
        if action == "rankings":
            import jim

            return jim.overview(db)
        if action == "output":
            item = db.execute(
                "select path,kind from outputs where id=?", (rid,)
            ).fetchone()
            if not item:
                raise ValueError("无报告")
            return preview(
                db,
                secure(ROOT, item[0]),
                f"review:{rid}" if item[1] == "专题综述" else None,
            )
        if action == "search":
            q = a["q"].strip()
            if len(q) < 2:
                raise ValueError("至少两个字符")
            return dict(
                items=rows(
                    db,
                    """select rid,num,substr(text,max(1,instr(lower(text),lower(?))-90),300) snippet
                from pages where instr(lower(text),lower(?))>0 and (?=0 or rid=?) limit 150""",
                    q,
                    q,
                    rid,
                    rid,
                )
            )
        r = record(db, rid)
        if action in ("figure-index", "figure-catalog"):
            import figindex

            info = figindex.info(db, r)
            return info["items"] if action == "figure-index" else info
        if action == "note":
            kind = a.get("file") or "note"
            return preview(db, document_path(folder(r), kind), f"{kind}:{rid}")
        if action == "page":
            return dict(
                items=rows(
                    db, "select * from pages where rid=? and num=?", rid, int(a["page"])
                )
            )
        raise ValueError("未知查询")
    if method != "POST":
        raise ValueError("不支持")
    if action.startswith("download-"):
        import acquisition
        return acquisition.api(db, action[9:], a)
    if action.startswith("rks-"):
        import rks

        return rks.api(db, action[4:], a)
    if action == "rankings-refresh":
        import jim

        return jim.refresh(db)
    if action == "rankings-local":
        import jim

        return jim.import_local(db)
    if action == "jim-catalog":
        import jim

        return jim.journal_catalog(
            db,
            q=a.get("q", ""),
            system=a.get("system", ""),
            zone=a.get("zone", ""),
            status=a.get("status", ""),
            sort=a.get("sort", "papers"),
            limit=a.get("limit", 20),
            offset=a.get("offset", 0),
        )
    if action == "jim-journal":
        import jim

        return jim.journal_detail(db, a.get("journal_key", ""))
    if action == "audit-sync":
        return scholar.refresh(db, [a["doc"]] if a.get("doc") else None)
    if action == "audit-amend":
        return scholar.amend(db, a)
    if action == "audit-scan":
        return scholar.scan(db, a["doc"])
    if action == "audit-read":
        return scholar.read(db, a["run"])
    if action == "audit-decide":
        return scholar.submit(db, a, "人工")
    if action == "audit-history":
        return scholar.history(db)
    if action == "reconcile":
        import reliability
        return reliability.check(db,a)
    if action == "validate":
        return quality.run(db, "手动检查", a.get("deep") is True)
    if action == "decision":
        return quality.decide(db, a)
    if action in ("report", "review"):
        out = analysis.generate(db, action, a)
        if action == "review":
            out["audits"] = scholar.refresh(db, ["review:" + str(out["id"])])
        quality.run(db, "报告生成" if action == "report" else "专题综述")
        return out
    if action == "sync":
        ledger.scan_notes(db)
        index_notes(db)
        audits = scholar.refresh(db)
        quality.run(db, "同步笔记")
        return dict(ok=True, audits=audits)
    r = record(db, rid)
    if action == "figure-update":
        import figindex

        return figindex.manage(db, r, a)
    if action == "opened":
        log(db, rid, "打开原文", who="看板")
    elif action == "profile":
        stage = a.get("stage", r["stage"])
        stars = int(a.get("stars", r["stars"]))
        if (
            stage not in "未记录 未读 浏览 粗读 精读中 已精读 暂缓 放弃".split()
            or not 0 <= stars <= 5
        ):
            raise ValueError("无效状态")
        if stage != r["stage"]:
            log(db, rid, "完成精读" if stage == "已精读" else "阅读状态", stage)
            if stage in ["已精读", "暂缓", "放弃"]:
                stop(db, rid)
        db.execute(
            "update profiles set stage=?,stars=?,topics=?,project=?,task=? where rid=?",
            (
                stage,
                stars,
                *[a.get(k, r[k]) for k in ("topics", "project", "task")],
                rid,
            ),
        )
    elif action == "start":
        if db.execute("select * from running").fetchone():
            raise ValueError("请先暂停当前计时")
        db.execute("insert into running values(1,?,?)", (rid, now()))
        db.execute(
            "update profiles set stage='精读中' where rid=? and stage not in ('已精读','精读中')",
            (rid,),
        )
        log(db, rid, "开始阅读")
    elif action == "pause":
        stop(db, rid)
    elif action == "minutes":
        minutes = int(a["minutes"])
        day = date.fromisoformat(a.get("date") or str(date.today()))
        if not 0 < minutes <= 1440 or day > date.today():
            raise ValueError("请填写有效日期和 1–1440 分钟")
        log(
            db, rid, "阅读", "手工补录", seconds=minutes * 60, at=str(day) + " 00:00:00"
        )
        db.execute(
            "update profiles set stage='浏览' where rid=? and stage in ('未读','未记录')",
            (rid,),
        )
    elif action == "idea":
        text = a["text"].strip()
        if not text:
            raise ValueError("请填写想法")
        db.execute("insert into ideas(rid,text,at) values(?,?,?)", (rid, text, now()))
        log(db, rid, "个人思考", text)
    elif action == "idea_state":
        if a["state"] not in ["待验证", "待讨论", "已计划", "已完成", "搁置"]:
            raise ValueError("状态错误")
        db.execute(
            "update ideas set state=? where id=? and rid=?",
            (a["state"], int(a["idea"]), rid),
        )
    elif action == "create":
        return create(db, rid, a.get("slug"), a.get("short"), a.get("parts"))
    elif action == "index":
        pdf_index(db, r, force=True)
        quality.run(db, "重建原文索引")
    elif action == "open":
        d = folder(r)
        target = (
            d
            if a.get("file") == "folder"
            else document_path(d, a.get("file") or "note")
        )
        if not target.exists():
            raise ValueError("文件不存在，请刷新笔记")
        os.startfile(str(target))
    elif action == "evidence":
        fp = pdf_index(db, r)
        pg = int(a["page"])
        source = db.execute(
            "select text from pages where rid=? and num=?", (rid, pg)
        ).fetchone()
        if not source or not a["claim"].strip():
            raise ValueError("核对 PDF 页码和论点")
        quote = a.get("source", "").strip()
        norm = lambda t: re.sub(r"\s+", "", t).casefold()
        if quote and norm(quote) not in norm(source[0]):
            raise ValueError("摘录与该页文本不符，请核对。图像证据可留空摘录")
        db.execute(
            "insert into evidence(rid,page,claim,method,conditions,result,limits,source,at,fingerprint) values(?,?,?,?,?,?,?,?,?,?)",
            (
                rid,
                pg,
                *[
                    a.get(k, "")
                    for k in ["claim", "method", "conditions", "result", "limits"]
                ],
                quote,
                now(),
                fp,
            ),
        )
        log(db, rid, "证据", f"PDF p.{pg} " + a["claim"], a.get("actor", "本人"))
    else:
        raise ValueError("未知操作")
    return dict(ok=True)
