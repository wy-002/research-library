"""Local import boundary. Never infer a match from a fuzzy title."""

import hashlib, json, re, shutil, time, unicodedata
from pathlib import Path
import ledger, study
from study import ROOT, now, rows

FALLBACK_TITLE = 25


def dump(x):
    return json.dumps(x, ensure_ascii=False, default=str)


tags = dict(
    TI="title",
    AU="authors",
    SO="journal",
    J9="journal_abbr",
    SN="issn",
    PY="year",
    VL="volume",
    IS="issue",
    PU="publisher",
    PM="pmid",
    DT="doc_type",
    AB="abstract",
    DE="keywords",
    ID="keywords_plus",
    SC="research_areas",
    WC="wos_categories",
    FU="funding",
    LA="language",
    NR="references_count",
    DI="doi",
    UT="wos_id",
    TC="tc",
)
headers = {
    "ut (unique id)": "wos_id",
    "times cited, wos core collection": "tc",
    "research areas": "research_areas",
    "web of science categories": "wos_categories",
    "wos categories": "wos_categories",
    "keywords plus": "keywords_plus",
    "keywords plus®": "keywords_plus",
    "funding orgs": "funding",
    "funding orgs.": "funding",
    "funding agencies": "funding",
    "document types": "doc_type",
    "cited reference count": "references_count",
    "article title": "title",
    "source title": "journal",
    "publication year": "year",
    "ut (unique wos id)": "wos_id",
    "author keywords": "keywords",
    "times cited, wos core": "tc",
    "document type": "doc_type",
    "unique id": "wos_id",
    "journal impact factor": "if_value",
    "impact factor": "if_value",
    "jif": "if_value",
    "影响因子": "if_value",
    "if_value": "if_value",
    "jcr quartile": "jcr_quartile",
    "jcr quartile (jcr)": "jcr_quartile",
    "jcr分区": "jcr_quartile",
    "jcr_quartile": "jcr_quartile",
    "cas zone": "cas_zone",
    "中科院分区": "cas_zone",
    "cas_zone": "cas_zone",
}


def parse(p):
    if p.suffix.lower() == ".txt":
        text = p.read_text("utf-8-sig")
        if re.search(r"(?m)^PT ", text):
            if not text.rstrip().endswith("EF"):
                raise ValueError("WoS 缺少 EF，等待完整文件")
            rec = None
            k = "PT"  # First field of every WoS record.
            for line in text.splitlines():
                if line.startswith("PT "):
                    if rec is not None:
                        raise ValueError("记录缺少 ER")
                    rec = {}
                if rec is None:
                    continue
                if line.strip() == "ER":
                    yield rec
                    rec = None
                elif line.startswith("   "):
                    rec[k] += (
                        "; " if k in ("AU", "AF", "CR", "C1") else " "
                    ) + line.strip()
                elif line.strip():
                    k = line[:2]
                    rec[k] = line[3:].strip()
            if rec is not None:
                raise ValueError("末条缺少 ER")
            return
    if p.suffix.lower() == ".ris":
        item = {}
        for line in p.read_text("utf-8-sig").splitlines():
            if line.startswith("ER  -"):
                yield item
                item = {}
                continue
            if "  - " in line:
                k, v = line.split("  - ", 1)
                k = {
                    "T1": "TI",
                    "DO": "DI",
                    "JO": "SO",
                    "JF": "SO",
                    "T2": "SO",
                    "KW": "DE",
                    "Y1": "PY",
                    "SP": "BP",
                    "A1": "AU",
                    "SN": "SN",
                    "N2": "AB",
                }.get(k, k)
                item[k] = (item.get(k, "") + "; " + v).strip("; ")
        if item:
            raise ValueError("RIS 缺少 ER")
        return
    if p.suffix.lower() == ".bib":
        import sys

        sys.path.insert(0, str(ROOT / "app/vendor"))
        import bibtexparser

        for x in bibtexparser.loads(p.read_text("utf-8-sig")).entries:
            yield {
                ("authors" if k == "author" else k): v
                for k, v in x.items()
                if k != "ID"
            }
        return
    yield from ledger._read_table(p)


def canonical(raw):
    out = {}
    for k, v in raw.items():
        if not k or v is None:
            continue
        name = (
            tags.get(k)
            or headers.get(k.lower())
            or ledger.CSV_HEADER_MAP.get(k.lower(), k.lower())
        )
        if name in {*tags.values(), "pages", "if_value", "jcr_quartile", "cas_zone"} and str(v).strip():
            out[name] = str(v).strip()
    if raw.get("AU"):
        out["authors"] = raw["AU"]
    if raw.get("BP"):
        out["pages"] = "-".join(str(raw[x]) for x in ["BP", "EP"] if raw.get(x))
    if not out.get("authors") and raw.get("AF"):
        out["authors"] = raw["AF"]
    if re.match("^(ARTN|UNSP) ", out.get("doi", "")):
        out.pop("doi")
    if "year" in out:
        out["year"] = ledger.parse_year(out["year"])
    return out


def put(db, x, b):
    title = x.get("title", "")
    key = ledger.title_key(title)
    doi = ledger.normalize_doi(x.get("doi", ""))
    ut = x.get("wos_id", "")
    if x.get("doi") and not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        return None, "DOI 异常"
    if not key:
        return None, "缺少题名"
    ids = set()
    for col, val in [("doi_key", doi), ("wos_id", ut), ("title_key", key)]:
        if col == "title_key" and (
            ids
            or ut
            and db.execute(
                "select 1 from records where title_key=? and wos_id<>''", (key,)
            ).fetchone()
        ):
            continue
        if val:
            ids.update(
                v[0]
                for v in db.execute(
                    "select id from records where " + col + "=?", (val,)
                )
            )
    if len(ids) > 1:
        return None, "多个候选"
    tc = x.pop("tc", "")
    x.update(title_key=key)
    if doi:
        x.update(doi=doi, doi_key=doi)
    if ids:
        rid = ids.pop()
        old = study.record(db, rid)
        # Guard against a legacy browser capture of a funder DOI instead of DI.
        if (
            ut
            and ut == old["wos_id"]
            and key == old["title_key"]
            and x.get("authors") == old["authors"]
            and x.get("year") == old["year"]
            and doi
            and (old["doi_key"] or "").startswith("10.13039/")
            and old["doi_key"] in x.get("funding", "").lower()
            and doi != old["doi_key"]
            and not old["note_folder"]
            and not old["pdf_path"]
        ):
            study.log(
                db,
                rid,
                "修正基金 DOI",
                dump(
                    dict(batch=b, ut=ut, previous=old["doi"], DI=doi, FU=x["funding"])
                ),
                "系统",
            )
            old["doi"] = old["doi_key"] = ""
        if any(
            old.get(k) and x.get(k) and old[k] != x[k] for k in ["doi_key", "wos_id"]
        ):
            return None, "标识冲突"
        strong = (doi and doi == old["doi_key"]) or (ut and ut == old["wos_id"])
        if not strong and (
            len(key) < 22 or not x.get("year") or old["year"] != x["year"]
        ):
            return None, "题名需确认"
        if strong and old["title_key"] and key != old["title_key"]:
            from difflib import SequenceMatcher

            if SequenceMatcher(None, key, old["title_key"]).ratio() < 0.85:
                return None, "题名与标识不符"
        patch = {k: v for k, v in x.items() if v and not old[k]}
        if patch:
            db.execute(
                "update records set "
                + ",".join(k + "=?" for k in patch)
                + " where id=?",
                (*patch.values(), rid),
            )
        state = "补空" if patch else "已有"
    else:
        x.update(source="WoS" if ut else "import", added_at=now(), updated_at=now())
        rid = db.execute(
            "insert into records("
            + ",".join(x)
            + ")values("
            + ",".join("?" for _ in x)
            + ")",
            tuple(x.values()),
        ).lastrowid
        state = "新增"
    if ut and str(tc).isdigit():
        db.execute(
            "insert or ignore into metrics values(?,?,?,?,?)",
            (rid, "WoS", now(), int(tc), str(b)),
        )
    return rid, state


def batch(db, name, digest, records, query=""):
    if db.execute("select 1 from batches where hash=?", (digest,)).fetchone():
        return
    b = db.execute(
        "insert into batches(hash,file,at,query,total)values(?,?,?,?,?)",
        (digest, name, now(), query, len(records)),
    ).lastrowid
    if not records:
        raise ValueError("未识别到题录")
    for i, x in enumerate(records, 1):
        rid, state = put(db, canonical(x), b)
        if rid and state=="新增":
            db.execute("update download_tasks set batch=? where rid=?", (f"导入 B{b}",rid))
        db.execute("insert into intake values(?,?,?,?,?)", (b, i, rid, state, dump(x)))
    return b


def pdf(db, p):
    import pymupdf
    from acquisition.identity import filename_id, verify, fingerprint
    from acquisition.sources import MAX
    if p.stat().st_size > MAX:
        return "待确认 · 超过 100 MiB"

    with pymupdf.open(p) as doc:
        first = unicodedata.normalize("NFKC", doc[0].get_text())
        first = re.split(
            r"(?im)^\s*(references|bibliography|literature cited|参考文献)\s*:?\s*$", first
        )[0][:12000]
        dois = {ledger.normalize_doi(x) for x in ledger.iter_dois(first)}
        meta_title = doc.metadata.get("title", "").strip()
        title = ledger.title_key(meta_title)
        page_key = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", first.lower())
        author = doc.metadata.get("author", "")
        years = re.findall(r"\b(?:19|20)\d{2}\b", first)
    basis = ""
    if len(dois) == 1:
        matches = rows(db, "select * from records where doi_key=?", next(iter(dois)))
    elif not dois:
        ids = set()
        if len(title) >= FALLBACK_TITLE:
            ids.update(
                row[0]
                for row in db.execute("select id from records where title_key=?", (title,))
            )
        file_id = None
        try:
            file_id = filename_id(db, p.name)
            ids.add(file_id)
        except ValueError:
            pass
        matches = []
        if len(ids) == 1:
            found = rows(db, "select * from records where id=?", next(iter(ids)))
            if found:
                candidate = found[0]
                if (
                    candidate["doi_key"]
                    and len(candidate["title_key"] or "") >= FALLBACK_TITLE
                    and (len(title) < FALLBACK_TITLE or title == candidate["title_key"])
                ):
                    matches = found
                    parts = []
                    if file_id == candidate["id"]:
                        parts.append("文件名")
                    if len(title) >= FALLBACK_TITLE and title == candidate["title_key"]:
                        parts.append("元数据题名")
                    parts.append("首页题名")
                    basis = "+".join(parts)
    else:
        matches = []
    if (
        not matches
        and len(dois) == 1
        and len(title) > 30
        and title in page_key
        and years
        and len(set(years)) == 1
    ):
        if db.execute("select 1 from records where title_key=?", (title,)).fetchone():
            return "待确认 · 首页 DOI 未收录，已有同名题录"
        try:
            digest = verify(p, dict(doi_key=next(iter(dois)), title_key=title), db=db)
        except (ValueError, RuntimeError) as exc:
            return "待确认 · " + str(exc)[:90]
        raw = dict(TI=meta_title, DI=next(iter(dois)), AU=author, PY=years[0])
        b = batch(db, p.name, digest, [raw], "PDF 元信息与首页一致，未独立核验")
        if b:
            matches = rows(
                db,
                "select r.* from records r join intake i on i.rid=r.id where i.batch=?",
                b,
            )
    if (
        len(matches) != 1
        or not matches[0]["title_key"]
        or matches[0]["title_key"] not in page_key
    ):
        return (
            "待确认 · 无首页DOI，文件名/题名未唯一匹配或存在冲突"
            if not dois
            else "待确认 · 请先导入题录或在台账关联"
        )
    r = matches[0]
    if r["pdf_path"]:
        existing = Path(r["pdf_path"]).resolve()
        if (existing.is_relative_to((ROOT / "papers").resolve()) and existing.is_file()
            and existing.stat().st_size == p.stat().st_size and fingerprint(existing)==fingerprint(p)):
            suffix = f" · 无首页DOI，按{basis}核验" if basis else ""
            return "相同副本 · 已保留归档与收件源文件" + suffix
        return "已有原文，保留新文件待比对"
    try:
        checked=verify(p, r, allow_missing_doi=not dois, db=db)
    except (ValueError,RuntimeError) as exc:
        return "待确认 · "+str(exc)[:90]
    author = re.split(r"[,; ]", r["authors"] or "")[0]
    name = "_".join(
        t
        for t in [
            f"P{r['id']:06}",
            str(r["year"] or ""),
            re.sub(r"[^\w-]", "", author)[:24],
        ]
        if t
    )
    dest = study.secure(
        ROOT / "papers", str(r["year"] or "inbox") + "/" + name + ".pdf"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if fingerprint(dest) != checked:
            return "同名待确认"
        existing = db.execute(
            "select rid from download_files where sha=?", (checked,)
        ).fetchone()
        if existing and existing[0] != r["id"]:
            return "同名待确认 · 文件内容已关联其他文献"
        db.execute(
            "update records set pdf_path=?,pdf_size=?,pdf_mtime=?,status='downloaded',downloaded_at=coalesce(nullif(downloaded_at,''),?) where id=?",
            (str(dest), dest.stat().st_size, dest.stat().st_mtime, now(), r["id"]),
        )
        if not existing:
            db.execute(
                "insert into download_files values(?,?,?,?,?,?,unixepoch())",
                (
                    checked,
                    r["id"],
                    r["doi_key"],
                    "收件目录",
                    "unknown",
                    str(dest),
                ),
            )
        ledger.mark_file_matched(db, r["id"], dest, commit=False)
        suffix = f" · 无首页DOI，按{basis}核验" if basis else ""
        return "已归档 " + dest.name + suffix
    with p.open("rb") as src, dest.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    db.execute(
        "update records set pdf_path=?,pdf_size=?,pdf_mtime=?,status='downloaded',downloaded_at=coalesce(nullif(downloaded_at,''),?) where id=?",
        (str(dest), dest.stat().st_size, dest.stat().st_mtime, now(), r["id"]),
    )
    if fingerprint(dest)!=checked:raise ValueError("归档指纹不符")
    db.execute("insert into download_files values(?,?,?,?,?,?,unixepoch())",(checked,r["id"],r["doi_key"],"收件目录","unknown",str(dest)))
    ledger.mark_file_matched(db, r["id"], dest, commit=False)
    suffix = f" · 无首页DOI，按{basis}核验" if basis else ""
    return "已归档 " + dest.name + suffix


def scan(db, manual=False, only=None):
    changes = []
    only = set(only) if only is not None else None
    conflicts = set()
    inbox = ROOT / "inbox/pdf"
    pending = [p for p in inbox.glob("*.pdf") if p.is_file() and not p.is_symlink()]
    unchanged_group = len(pending) > 1 and not manual and not any(
        not db.execute("select 1 from inbox_log where file=? and signature in (?,?)",
                       (p.relative_to(ROOT).as_posix(), sig, sig+"-multiple")).fetchone()
        for p in pending for sig in [f"{p.stat().st_size}-{p.stat().st_mtime_ns}"]
    )
    if len(pending) > 1 and not unchanged_group:
        from acquisition.identity import fingerprint
        from acquisition.sources import MAX
        groups = {}
        for path in pending:
            if path.stat().st_size <= MAX:
                doi, _ = ledger.extract_pdf_doi(path)
                if doi:
                    groups.setdefault(doi, []).append(path)
        for paths in groups.values():
            if len(paths) > 1 and len({fingerprint(p) for p in paths}) > 1:
                conflicts.update(paths)
    for sub in ["wos导出", "inbox/metadata", "inbox/pdf"]:
        if unchanged_group and sub.endswith("pdf"):
            continue
        if only is not None and not sub.endswith("pdf"):
            continue
        folder = ROOT / sub
        if not folder.exists():
            continue
        for p in sorted(
            folder.iterdir(), key=lambda p: tuple(map(int, re.findall(r"\d+", p.name)))
        ):
            if (
                not p.is_file()
                or p.name.startswith("~")
                or not p.resolve().is_relative_to(ROOT)
                or p.suffix.lower()
                not in (
                    [".pdf"]
                    if sub.endswith("pdf")
                    else [".txt", ".csv", ".tsv", ".xlsx", ".ris", ".bib"]
                )
            ):
                continue
            if only is not None and p.name not in only:
                continue
            st = p.stat()
            sig = f"{st.st_size}-{st.st_mtime_ns}"
            if p in conflicts:
                sig += "-multiple"
            name = p.relative_to(ROOT).as_posix()
            if not manual and time.time() - st.st_mtime < 8:
                continue
            prev = db.execute(
                "select signature,result from inbox_log where file=?", (name,)
            ).fetchone()
            if (
                prev
                and prev[0] == sig
                and (not manual or prev[1].startswith(("已归档", "批次", "已导入","相同副本")))
            ):
                # Never delete on a cached size/mtime match. Recheck the actual bytes.
                if not (sub.endswith("pdf") and prev[1].startswith(("已归档 ", "相同副本"))):
                    continue
            db.execute("savepoint single_file")
            try:
                if sub.endswith("pdf"):
                    result = "待确认 · 同一 DOI 存在多份不同文件，请比对版本" if p in conflicts else pdf(db, p)
                else:
                    digest = hashlib.sha256(p.read_bytes()).hexdigest()
                    b = batch(db, name, digest, list(parse(p)))
                    result = "批次 " + str(b) if b else "已导入"
                if p.stat().st_mtime_ns != st.st_mtime_ns:
                    raise ValueError("文件仍在写入")
            except Exception as exc:
                db.execute("rollback to single_file")
                result = "失败 " + str(exc)
            db.execute(
                "insert or replace into inbox_log values(?,?,?)", (name, sig, result)
            )
            db.execute("release single_file")
            if sub.endswith("pdf") and result.startswith(("已归档 ", "相同副本")):
                try:
                    from acquisition.identity import fingerprint
                    archived = db.execute(
                        "select pdf_path from records where pdf_path <> '' and status='downloaded' and pdf_size=?",
                        (st.st_size,)).fetchall()
                    digest = fingerprint(p)
                    if not any(Path(x[0]).resolve().is_relative_to((ROOT/"papers").resolve())
                               and Path(x[0]).is_file() and fingerprint(Path(x[0])) == digest for x in archived):
                        raise OSError("未找到一致归档")
                    p.unlink()
                    result = (
                        result.replace(" · 已保留归档与收件源文件", "")
                        + " · 收件源文件已删除"
                    )
                except OSError:
                    result = (
                        result.replace(" · 已保留归档与收件源文件", "")
                        + " · 收件源文件未删除"
                    )
                db.execute(
                    "update inbox_log set result=? where file=?", (result, name)
                )
            changes.append([name, result])
    if changes or manual:
        db.execute(
            "insert into jobs(kind,at,state,details)values('扫描',?,'完成',?)",
            (now(), dump(changes)),
        )
    return changes
