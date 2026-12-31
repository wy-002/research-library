"""Versioned, claim-level audits. Only Codex can author AI judgements via the local CLI."""

import re, hashlib, json, unicodedata, os, tempfile
from pathlib import Path
from datetime import datetime
import study


AI_VERDICTS = (
    "原文支持", "部分支持", "与原文不符", "证据不足", "原文表述不一致", "分析推断",
)


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


def norm(s):
    return re.sub(
        r"\s+", "", unicodedata.normalize("NFKC", s).replace("\xad", "")
    ).replace("−", "-")


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def source(db, doc):
    kind, ident = doc.split(":")
    if kind in ("note", "summary","analysis"):
        r = study.record(db, int(ident))
        p = study.document_path(study.folder(r), kind)
        ids = [r["id"]]
    elif kind == "review":
        row = db.execute(
            "select * from outputs where id=? and kind='专题综述'", (int(ident),)
        ).fetchone()
        if not row:
            raise ValueError("未知综述")
        p = study.secure(study.ROOT / "reviews", study.ROOT / row["path"])
        ids = list(map(int, json.loads(row["params"]).get("ids", [])))
    else:
        raise ValueError("文档类型错误")
    if p.suffix.lower() != ".md" or not p.is_file():
        raise ValueError("请先生成文档")
    raw = p.read_bytes()
    return p, ids, raw.decode("utf-8-sig"), hashlib.sha256(raw).hexdigest()


def claims(text):
    # One exact source line per record, including each Markdown data row.
    text = text.replace("\r\n", "\n")
    txt = re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    txt = re.sub(
        r"\A---\n.*?\n---\n", lambda m: "\n" * m[0].count("\n"), txt, flags=re.S
    )
    lines = txt.splitlines()
    section = label = header = ""
    personal = code = False
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(("~~~", "```")):
            code = not code
            continue
        if code:
            continue
        if s.startswith(
            (
                "筛选范围为 ",
                "尚无页级证据。",
                "- 哪些研究使用了相同的样本",
                "- 哪些结论仅在特定情境",
            )
        ):
            continue
        if s.startswith("#"):
            section = s.lstrip("# ").strip()
            personal = bool(
                re.match(
                    "我的|个人|总体想法|待读|待验证|研究设想|文献标识|参考文献|候选文献与覆盖范围|全文图表索引",
                    section,
                )
            )
            label = ""
            header = ""
            m = re.match(r"([图表])\s*([\d]+[a-z]?(?:[–—-]\d+)?)", section)
            if m:
                label = m[1] + m[2]
            continue
        if (
            personal
            or not s
            or re.match(
                r"(?:[-*]\s*)?\**(?:我的|个人|台账对应)|^> (台账对应|页级追溯|本地证据)|^!\[|^<a |^---",
                s,
            )
        ):
            continue
        if s.startswith("|"):
            if i + 1 < len(lines) and re.fullmatch(r"[\s|:-]+", lines[i + 1]):
                header = s
                continue
            if re.fullmatch(r"[\s|:-]+", s):
                continue
        else:
            header = ""
        plain = re.sub(r"\[([^\]]*)\]\([^)]+\)", r"\1", s)
        if re.fullmatch(r"(?:\[.*?\]\(.*?\)(?: · )?)+", s) or not re.search(
            "[a-zA-Z0-9一-龥]", plain
        ):
            continue
        quantities = list(
            dict.fromkeys(
                re.findall(
                    r"(?<![\d.])[±+−-]?\d+(?:,\d{3})*(?:\.\d+)?\s*(?:dBm|dB|[kmMG]?Hz|km|mm|ms|μm|m\b|s\b|FPS|%|％|倍|nε|με|pε|fε)",
                    plain,
                )
            )
        )
        yield dict(
            line=i + 1,
            text=line,
            section=section,
            label=label,
            header=header,
            values=quantities,
        )


def locate(item, pages):
    """Rank fragments by exact numerals, captions, units and distinctive terms; no semantic verdict."""
    clean = re.sub(r"\]\([^)]*\)", "]", item["text"])
    terms = set(re.findall(r"[a-zA-Z][a-zA-Z0-9-]{2,}|\d+\.\d+", clean))
    terms = {
        w.lower()
        for w in terms
        if w.lower() not in ("pdf", "figure", "fig", "table", "mathrm", "text")
    }
    label = item["label"]
    if not label:
        x = re.search(r"(图|表)\s*(\d+)", clean)
        if x:
            label = x[1] + x[2]
    number = re.search(r"\d+", label)
    pat = (
        re.compile(
            (r"\b(?:figs?\.?|figure)\s*" if label.startswith("图") else r"\btable\s*")
            + number[0]
            + r"(?!\d)",
            re.I,
        )
        if number
        else None
    )
    candidates = []
    for rid, n, t, compact in pages:
        hits = [
            v
            for v in item["values"]
            if re.search(r"(?<![\d.])" + re.escape(norm(v)) + r"(?![a-zA-Z])", compact)
        ]
        words = [w for w in sorted(terms) if w in t.lower()]
        cap = pat.search(t) if pat else None
        linked = bool(re.search(r"#page=" + str(n) + r"\b", item["text"]))
        score = 5 * len(hits) + min(5, len(words)) + 4 * bool(cap) + 3 * linked
        if not score:
            continue
        pos = (
            t.find(re.search(r"\d+(?:\.\d+)?", hits[0])[0])
            if hits
            else cap.start() if cap else t.lower().find(words[0]) if words else 0
        )
        candidates.append(
            dict(
                rid=rid,
                page=n,
                score=score,
                values=hits,
                marker=cap[0] if cap else "",
                snippet=t[max(0, pos - 85) : max(0, pos) + 160],
            )
        )
    return sorted(candidates, key=lambda x: -x["score"])[:3]


def versions(db, ids):
    result = {}
    for rid in ids:
        r = db.execute("select pdf_path,doi from records where id=?", (rid,)).fetchone()
        if not r or not r["pdf_path"]:
            continue
        p = Path(r["pdf_path"])
        if p.is_file() and p.suffix.lower() == ".pdf":
            result[str(rid)] = dict(hash=digest(p), doi=r["doi"])
    return result


def open_run(db, run):
    row = db.execute("select * from audit_runs where id=?", (int(run),)).fetchone()
    if not row:
        raise ValueError("复核记录不存在")
    r = dict(row)
    r["sources"] = json.loads(r["sources"])
    r["stale"] = False
    try:
        p, ids, text, version = source(db, r["doc"])
        r["stale"] = version != r["version"] or versions(db, ids) != r["sources"]
    except (OSError, ValueError):
        r["stale"] = True
    return r


def identity(i):
    return tuple(i[k] for k in ("text", "section", "label", "header"))


def automatic(db, doc):
    """Serialize version checks with insert, including across CLI and dashboard."""
    if not db.in_transaction:
        db.execute("begin immediate")
    db.execute("savepoint auto_review")
    try:
        result = scan(db, doc, incremental=True)
    except Exception:
        db.execute("rollback to auto_review")
        raise
    finally:
        db.execute("release auto_review")
    return result


def attention(i):
    if not i["records"]:
        return bool(i.get("checks"))
    last = i["records"][-1]
    if last["actor"] == "人工":
        return last["verdict"] in ("要求修改", "暂不确定")
    peer=i.get("peer",{})
    return bool(peer.get("disputed") or peer.get("suggestion") or last.get("suggestion")
                or last["verdict"] not in ("原文支持","分析推断"))


def refresh(db, docs=None):
    if docs is None:
        docs = [
            f"{kind}:{rid}"
            for rid, files in study.documents(db).items()
            for kind, file in files.items()
            if file["written"]
        ]
        docs.extend(
            "review:" + str(i[0])
            for i in db.execute("select id from outputs where kind='专题综述'")
        )
    results = []
    for doc in docs:
        try:
            r = automatic(db, doc)
            if r:
                results.append(
                    dict(
                        doc=doc,
                        run=r["id"],
                        total=len(r["items"]),
                        attention=sum(map(attention, r["items"])),
                        second=sum("peer" in i for i in r["items"]),
                        conflicts=sum(bool(i.get("peer",{}).get("disputed")) and i["records"][-1]["actor"]!="人工" for i in r["items"]),
                        reused=sum(bool(i.get("fromRun")) for i in r["items"]),
                        pending=[i["line"] for i in r["items"] if not i["records"]],
                    )
                )
        except (ValueError, OSError) as exc:
            results.append(dict(doc=doc, error=str(exc)))
    return results


def sync_proofs(db, run=None):
    """Materialize references in the same transaction as their audit entries."""
    for x in study.rows(
        db,
        """select l.*,i.payload item,r.sources from audit_log l join audit_items i using(run,line) join audit_runs r on r.id=l.run""" + (" where l.run=?" if run is not None else ""),
        *((run,) if run is not None else ()),
    ):
        for j, ref in enumerate(json.loads(x["payload"]).get("refs", [])):
            rid = ref["rid"]
            ver = json.loads(x["sources"]).get(str(rid), {}).get("hash", "")
            db.execute(
                "insert or ignore into proofs(rid,page,marker,quote,claim,origin,version,run,ref,at)values(?,?,?,?,?,?,?,?,?,?)",
                (
                    rid,
                    ref["page"],
                    ref.get("marker", ""),
                    ref.get("quote", ""),
                    json.loads(x["item"])["text"],
                    x["actor"],
                    ver,
                    x["run"],
                    f"{x['id']}-{j}",
                    x["at"],
                ),
            )


def scan(db, doc, incremental=False):
    from collections import Counter

    p, ids, text, version = source(db, doc)
    sources = versions(db, ids)
    reusable = {}
    prev = None
    if incremental:
        row = db.execute(
            "select * from audit_runs where doc=? order by id desc limit 1", (doc,)
        ).fetchone()
        if row and json.loads(row["sources"]) == sources:
            if row["version"] == version:
                return read(db, row["id"])
            prev = read(db, row["id"])
    found = list(claims(text))
    if not found:
        if incremental:
            return None
        raise ValueError("尚无可复核正文，请先补充内容")
    if prev:
        before = Counter(map(identity, prev["items"]))
        after = Counter(map(identity, found))
        reusable = {
            identity(i): i
            for i in prev["items"]
            if before[identity(i)] == after[identity(i)] == 1
            and i["records"]
            and i["records"][-1]["verdict"] != "已修订"
        }
    pages = []
    for rid in ids:
        if str(rid) not in sources:
            continue
        rec = study.record(db, rid)
        if rec["fingerprint"] != sources[str(rid)]["hash"]:
            continue
        for n, t in db.execute(
            "select num,text from pages where rid=? order by num", (rid,)
        ):
            txt = " ".join(t.split())
            pages.append((rid, n, txt, norm(txt)))
    run = db.execute(
        "insert into audit_runs(doc,version,sources,at,path) values(?,?,?,?,?)",
        (
            doc,
            version,
            dumps(sources),
            study.now(),
            p.relative_to(study.ROOT).as_posix(),
        ),
    ).lastrowid
    for x in found:
        old = reusable.get(identity(x))
        if old:
            x.update(
                fromRun=prev["id"], fromLine=old["line"], candidates=old["candidates"]
            )
            if "checks" in old:
                x["checks"] = old["checks"]
        else:
            x["candidates"] = locate(x, pages)
            flags = []
            if len(sources) < len(set(ids)) or not sources:
                flags.append("来源 PDF 缺失")
            if len({pg[0] for pg in pages}) < len(sources):
                flags.append("原文索引缺失或过期")
            if pages:
                # Only check unambiguous, single-paper citations against that paper.
                if len(ids) == 1:
                    cited = set(
                        int(n)
                        for n in re.findall(
                            r"(?:#page=|PDF\s*第\s*)(\d+)", x["text"], re.I
                        )
                    )
                    for n in sorted(cited - {pg[1] for pg in pages}):
                        flags.append(f"PDF 第 {n} 页不在当前索引中")
                for value in x["values"]:
                    if not any(
                        re.search(
                            r"(?<![\d.])" + re.escape(norm(value)) + r"(?![a-zA-Z\d])",
                            pg[3],
                        )
                        for pg in pages
                    ):
                        flags.append("全文未精确匹配数值与单位 " + value)
                if not x["candidates"]:
                    flags.append("未定位到候选页")
            x["checks"] = flags
        db.execute(
            "insert into audit_items(run,line,payload) values(?,?,?)",
            (run, x["line"], dumps(x)),
        )
        if old:
            parent = 0
            for entry in old["records"]:
                payload = {
                    k: v for k, v in entry.items() if k not in ("id", "actor", "at")
                }
                payload.update(
                    parent=parent,
                    originalRecord=entry.get("originalRecord", entry["id"]),
                )
                parent = db.execute(
                    "insert into audit_log(run,line,actor,at,payload) values(?,?,?,?,?)",
                    (run, x["line"], entry["actor"], entry["at"], dumps(payload)),
                ).lastrowid
    if reusable:
        sync_proofs(db, run)
    result = read(db, run)
    if result["stale"]:
        raise ValueError("检查期间文档或来源变化，请稍后刷新")
    return result


def read(db, run):
    r = open_run(db, run)
    items = {
        x["line"]: json.loads(x["payload"]) | dict(records=[])
        for x in db.execute(
            "select * from audit_items where run=? order by line", (r["id"],)
        )
    }
    for x in db.execute("select * from audit_log where run=? order by id", (r["id"],)):
        items[x["line"]]["records"].append(
            json.loads(x["payload"]) | dict(at=x["at"], actor=x["actor"], id=x["id"])
        )
    if db.execute("select 1 from sqlite_master where type='table' and name='audit_peer'").fetchone():
        for x in db.execute("select * from audit_peer where run=?", (r["id"],)):
            item=items[x["line"]]
            item["peer"]=json.loads(x["payload"]) | dict(id=x["id"],reviewer=x["reviewer"],at=x["at"],actor="AI 二审")
    r["items"] = list(items.values())
    return r


def validated_refs(db,run,x,cache):
    import pymupdf
    line = int(x['line'])
    refs = []
    for ref in x.get("refs", []):
        rid = int(ref["rid"])
        pg = int(ref["page"])
        if str(rid) not in run["sources"]:
            raise ValueError("证据不在当前文档的原文范围内")
        if (rid, pg) not in cache:
            with pymupdf.open(study.record(db, rid)["pdf_path"]) as pdf:
                if not 1 <= pg <= len(pdf):
                    raise ValueError("PDF 页码超出范围")
                cache[rid, pg] = pdf[pg - 1].get_text()
        quote = ref.get("quote", "").strip()
        if quote and (
            len(norm(quote)) < 4 or norm(quote) not in norm(cache[rid, pg])
        ):
            raise ValueError(
                f"第 {line} 行摘录未在 #{rid} 第 {pg} 页找到：{quote[:45]}"
            )
        if not quote and not ref.get("marker"):
            raise ValueError("请提供原文短摘录或图表编号")
        refs.append(
            dict(rid=rid, page=pg, marker=ref.get("marker", ""), quote=quote)
        )
    return refs


def check_peer_revision(db,run,line,item):
    row=db.execute("select id from audit_peer where run=? and line=?",(run,line)).fetchone()
    if (row[0] if row else 0)!=item.get("peerId",0):
        raise ValueError("独立意见已变化，请刷新后重新核对")


def require_current(db, run, doc):
    latest = db.execute("select max(id) from audit_runs where doc=?", (doc,)).fetchone()[0]
    if run["doc"] != doc or run["id"] != latest or run["stale"]:
        raise ValueError("文档或批次已变化，请重新交接最新版本")


def submit(db, a, actor):

    if actor == "AI" and not db.in_transaction:
        db.execute("begin immediate")
    run = open_run(db, a["run"])
    if run["stale"]:
        raise ValueError("文件版本已变化，请重新定位后复核")
    provenance = {}
    if actor == "AI":
        require_current(db, run, a.get("doc", run["doc"]))
        if "reviewer" in a or "context" in a:
            if (a.get("reviewer") != "source_verifier"
                    or a.get("context") not in ("fork_turns=none", "新会话")
                    or a.get("doc") != run["doc"]):
                raise ValueError("请核对首审角色、上下文及文档")
            provenance = dict(reviewer=a["reviewer"], context=a["context"])
    valid = {
        "AI": AI_VERDICTS,
        "人工": ["确认", "要求修改", "暂不确定"],
    }[actor]
    cache = {}
    for x in a["items"]:
        line = int(x["line"])
        row = db.execute(
            "select payload from audit_items where run=? and line=?", (run["id"], line)
        ).fetchone()
        if not row or x["verdict"] not in valid or not x["reason"].strip():
            raise ValueError("请核对行号、结论与依据")
        original = json.loads(row[0])["text"]
        if x.get("expected") != original:
            raise ValueError("复核行内容不匹配，请重新读取")
        refs = validated_refs(db,run,x,cache)
        if actor == "AI" and x["verdict"] != "证据不足" and not refs:
            raise ValueError("必须提供原文依据")
        prev = db.execute(
            "select id,actor from audit_log where run=? and line=? order by id desc limit 1",
            (run["id"], line),
        ).fetchone()
        if actor=="人工":
            check_peer_revision(db,run["id"],line,x)
        if actor == "人工" and int(x.get("parent", 0)) != (prev[0] if prev else 0):
            raise ValueError("记录已更新，请刷新复核记录")
        if actor == "AI" and prev:
            raise ValueError("已有复核意见，请使用新批次")
        data = dict(
            reason=x["reason"],
            verdict=x["verdict"],
            refs=refs,
            suggestion=x.get("suggestion", ""),
            parent=prev[0] if prev else 0,
            **provenance,
        )
        if actor == "人工" and x["verdict"] == "确认" and not refs and not prev:
            raise ValueError("请先填写核对页码及依据")
        db.execute(
            "insert into audit_log(run,line,actor,at,payload) values(?,?,?,?,?)",
            (run["id"], line, actor, study.now(), dumps(data)),
        )
    sync_proofs(db, run["id"])
    return dict(saved=len(a["items"]))


def history(db):
    return study.rows(
        db,
        """select r.id,r.doc,r.path,r.at,
    (select count(*) from audit_items where run=r.id) total,
    (select count(distinct line) from audit_log where run=r.id and actor='AI') ai,
    (select count(distinct line) from audit_log where run=r.id and actor='人工') human
    from audit_runs r order by r.id desc""",
    )


def amend(db, a):
    """Only after explicit UI confirmation. Never use AI suggestions as replacements."""
    run = open_run(db, a["run"])
    if run["stale"]:
        raise ValueError("版本已变，请先新建批次")
    if a.get("confirm") != "replace-line" or not a.get("reason", "").strip():
        raise ValueError("需要明确确认和修订原因")
    latest = db.execute(
        "select max(id) from audit_log where run=? and line=?",
        (run["id"], int(a["line"])),
    ).fetchone()[0]
    check_peer_revision(db,run["id"],int(a["line"]),a)
    if (latest or 0) != a.get("parent"):
        raise ValueError("意见有更新，请刷新")
    p, ids, raw, version = source(db, run["doc"])
    num = int(a["line"])
    item = db.execute(
        "select payload from audit_items where run=? and line=?", (run["id"], num)
    ).fetchone()
    lines = raw.splitlines(keepends=True)
    if (
        not item
        or version != run["version"]
        or a["expected"] != json.loads(item[0])["text"]
        or lines[num - 1].rstrip("\r\n") != a["expected"]
    ):
        raise ValueError("请重新核对当前行")
    new = a["replacement"]
    if (
        not new.strip()
        or new == a["expected"]
        or len(new.splitlines()) != 1
        or "\n" in new
        or "\r" in new
    ):
        raise ValueError("请输入修改后的一行正文")
    if a["expected"].strip().startswith("|") and (
        new.count("|") != a["expected"].count("|") or not new.strip().startswith("|")
    ):
        raise ValueError("表格修改须保留列数和分隔符")
    if any(
        w in a["expected"] for w in ("我的想法", "我的思考", "个人思考", "个人批注")
    ):
        raise ValueError("个人内容请用本地编辑器修改")
    copy = p.read_bytes()
    if hashlib.sha256(copy).hexdigest() != version:
        raise ValueError("内容有变，请刷新")
    backup = (
        study.ROOT
        / "backups"
        / "revisions"
        / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        / p.relative_to(study.ROOT)
    )
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(copy)
    lines[num - 1] = new + lines[num - 1][len(a["expected"]) :]
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as tmp:
        tmp.write(
            "".join(lines).encode(
                "utf-8-sig" if copy.startswith(b"\xef\xbb\xbf") else "utf8"
            )
        )
    stage = Path(tmp.name)
    try:
        if digest(p) != version:
            raise ValueError("文件已在外部修改")
        os.replace(stage, p)
    finally:
        stage.unlink(missing_ok=True)
    note = dict(
        verdict="已修订",
        reason=a["reason"],
        refs=[],
        replacement=new,
        backup=str(backup.relative_to(study.ROOT)),
        suggestion="",
    )
    db.execute(
        "insert into audit_log(run,line,actor,at,payload) values(?,?,?,?,?)",
        (run["id"], num, "人工", study.now(), dumps(note)),
    )
    note["audits"] = refresh(db, [run["doc"]])
    return note


def export_md(db, num):
    """Append a portable Markdown snapshot, never modify the reviewed file."""
    r = read(db, num)
    target = study.ROOT / "reports" / "audits"
    target.mkdir(exist_ok=True, parents=True)
    output = target / f"复核-{r['id']}-{datetime.now():%Y%m%d-%H%M%S-%f}.md"
    lines = [
        f"# 科研内容复核 · 批次 {r['id']}",
        "",
        f"文件：{r['path']}  ",
        f"批次建立时间：{r['at']}  ",
        f"文件版本：{r['version']}  ",
        (
            "版本已变化，旧记录仅供参考。"
            if r["stale"]
            else "导出时文档和来源 PDF 与批次一致。"
        ),
        "",
        "复核按 Markdown 正文行或表格行记录。页码从 PDF 第一页计起。AI 意见与人工判断分开保存。",
        "",
    ]
    priority = []
    for x in r["items"]:
        if attention(x):
            v=x["records"][-1] if x["records"] else {}
            label="两次 AI 意见分歧" if x.get("peer",{}).get("disputed") and v.get("actor")!="人工" else v.get("verdict","待核读")
            priority.append(f"- 第 {x['line']} 行 · {label} · {v.get('suggestion') or v.get('reason','')}")
    if priority:
        lines += ["## 建议优先核对", "", *priority, ""]
    for x in r["items"]:
        lines += [f"## 第 {x['line']} 行 · {x['section'] or '正文'}", ""]
        if x["header"]:
            lines += ["> " + x["header"], ""]
        excerpt = x["text"]
        # Review excerpts move one level deeper, from reviews/ to reports/audits/.
        if r["doc"].startswith("review:"):
            excerpt = re.sub(
                r"(\]\(<?)\.\./(papers|notes)/", r"\g<1>../../\2/", excerpt
            )
        lines += ["> " + excerpt, ""]
        if not x["records"]:
            lines += ["待核读。", ""]
        opinions=list(x["records"])
        if x.get("peer"):
            peer=x["peer"]
            lines += [f"独立核验来源（提交者声明） · {peer['reviewer']} · {peer['context']}",""]
            opinions.insert(1,peer)
        for v in opinions:
            if v["actor"] == "AI" and v.get("reviewer") == "source_verifier":
                origin = f"沿用批次 {x['fromRun']}" if x.get("fromRun") else "本批核读"
                lines += [f"原文首审（提交者声明） · source_verifier · {v['context']} · {origin}", ""]
            lines += [
                f"**{v['actor']} · {v['verdict']}**　{v['at']}",
                "",
                v["reason"],
                "",
            ]
            for ref in v["refs"]:
                rid = ref["rid"]
                p = Path(study.record(db, rid)["pdf_path"] or "")
                title = f"文献 {rid} · PDF 第 {ref['page']} 页 · {ref['marker']}"
                if p.is_relative_to(study.ROOT) and p.is_file():
                    title = f"[{title}](<../../{p.relative_to(study.ROOT).as_posix()}#page={ref['page']}>)"
                lines += [f"- {title}　{ref['quote']}"]
            if v.get("suggestion"):
                lines += ["", "修改建议：" + v["suggestion"]]
            if v.get("replacement"):
                lines += ["", "修订后：" + v["replacement"]]
            lines += [""]
    lines += ["## 来源版本", ""]
    for rid, src in r["sources"].items():
        lines += [f"- #{rid} · {src['doi']} · SHA-256 {src['hash']}"]
    with output.open("x", encoding="utf8") as f:
        f.write("\n".join(lines))
    return str(output)
