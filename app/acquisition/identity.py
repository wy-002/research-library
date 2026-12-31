"""Resolve a filename locally and check identity independently of the source."""

import hashlib
import re
import unicodedata
from pathlib import Path
import pymupdf
import ledger
from .sources import MAX


def filename_id(db, name):
    if (
        not isinstance(name, str)
        or len(name) > 300
        or re.search(r"[\\/:*\x00-\x1f]", name)
        or not name.lower().endswith(".pdf")
    ):
        raise ValueError("请提供单个 PDF 文件名，不含路径")
    stem = name[:-4].strip()
    number = re.match(r"^P(\d+)(?:[_ .-]|$)", stem, re.I)
    encoded = re.fullmatch(r"(10\.\d{4,9})_(\S+)", stem)
    key = ledger.title_key(stem)
    ids = set()
    if number:
        ids.add(int(number[1]))
    if encoded:
        doi = ledger.normalize_doi(encoded[1] + "/" + encoded[2])
        ids.update(
            x[0] for x in db.execute("select id from records where doi_key=?", (doi,))
        )
    if len(key) >= 12:
        ids.update(
            x[0] for x in db.execute("select id from records where title_key=?", (key,))
        )
    for rid, path in db.execute(
        "select id,pdf_path from records where pdf_path>'' union all select matched_id,path from files where matched_id is not null"
    ):
        if Path(path).name.casefold() == name.casefold():
            ids.add(rid)
    if len(ids) != 1:
        raise ValueError("文件名未唯一匹配，请指定 DOI 或 P 编号")
    return ids.pop()


def fingerprint(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def title_present(first, key):
    # Exact normalized line span. A substring in an abstract is insufficient.
    lines = []
    for line in first[:3200].splitlines():
        if re.match(r"(?i)^\s*(?:abstract\b|摘要|introduction\b|keywords\b|参考文献)", line):
            break
        part = ledger.title_key(line)
        if part:
            lines.append(part)
    for i in range(min(48, len(lines))):
        span = ""
        for part in lines[i:i+12]:
            span += part
            if span == key:
                return True
            if not key.startswith(span):
                break
    return False


def verify(p, r, allow_missing_doi=False, *, db=None, facts=None):
    try:
        return _verify(p, dict(r), allow_missing_doi, db, facts)
    except pymupdf.mupdf.FzErrorBase as exc:
        raise ValueError("PDF 内部对象无法解析，需核对") from exc


def _verify(p, r, allow_missing_doi, db, facts):
    number = re.match(r"^P(\d+)(?:[_ .-]|$)", p.stem, re.I)
    if db is not None and len(ledger.title_key(p.stem)) >= 25:
        named = {x[0] for x in db.execute("select id from records where title_key=?", (ledger.title_key(p.stem),))}
        if named and r.get("id") not in named:
            raise ValueError("文件名题名指向其他文献")
    if number and int(number[1]) != r.get("id"):
        raise ValueError("文件名 P 编号与候选不符")
    encoded = re.fullmatch(r"(10\.\d{4,9})_(\S+)", p.stem)
    if encoded and ledger.normalize_doi(encoded[1]+"/"+encoded[2]) != r["doi_key"]:
        raise ValueError("文件名 DOI 与候选不符")
    before = p.stat()
    if before.st_size > MAX:
        raise ValueError("超过 100 MiB")
    with p.open("rb") as f:
        if not f.read(8).startswith(b"%PDF-"):
            raise ValueError("非 PDF")
        f.seek(max(0, before.st_size - 2048))
        if b"%%EOF" not in f.read():
            raise ValueError("PDF 尾部不完整")
    digest = fingerprint(p)
    with pymupdf.open(p) as doc:
        if doc.needs_pass or not len(doc) or doc.is_repaired:
            raise ValueError("文件损坏或加密")
        if doc.embfile_count():
            raise ValueError("含嵌入文件或脚本，待核对")
        if doc.xref_length() > 150000:
            raise ValueError("PDF 对象过多，需人工核对")
        for n in range(1, doc.xref_length()):
            try:
                action = doc.xref_get_key(n, "S")[1]
            except pymupdf.mupdf.FzErrorFormat as exc:
                if "cannot find object in xref" not in str(exc):
                    raise
                continue
            except (ValueError, RuntimeError):
                continue
            if action in ("/JavaScript", "/Launch"):
                raise ValueError("含主动操作，待核对")
        cat = doc.pdf_catalog()
        kind, _ = doc.xref_get_key(cat, "OpenAction")
        if kind not in ("null", "array"):

            def key(name):
                return doc.xref_get_key(cat, "OpenAction/" + name)

            if (
                kind not in ("dict", "xref")
                or key("S") != ("name", "/GoTo")
                or key("D")[0] not in ("array", "name", "string")
                or any(key(k)[0] != "null" for k in ("Next", "JS", "F"))
            ):
                raise ValueError("自动动作待核对")
        for page in doc:
            if page.rect.is_empty:
                raise ValueError("空页面尺寸")
            if page.number == 0:
                first = unicodedata.normalize("NFKC", page.get_text())
        first = re.split(
            r"(?im)^\s*(references|bibliography|literature cited|参考文献)\s*:?\s*$", first
        )[0][:12000]
        if re.search(
            r"(?im)^\s*(supporting information|supplement(?:al|ary)? (material|information|data)|correction (?:to|for)|erratum|corrigendum|retraction notice|preprint|supplementary appendix|补充材料|勘误|撤稿|预印本)\b",
            first[:2400],
        ):
            raise ValueError("疑似附件或更正")
        dois = {ledger.normalize_doi(x) for x in ledger.iter_dois(first)}
        doi = r["doi_key"]
        if not dois:
            if not allow_missing_doi:
                raise ValueError("缺少可核验的主文 DOI")
        else:
            if not doi or doi not in dois:
                raise ValueError("主文 DOI 不符")
            if len(dois) != 1:
                raise ValueError("首页存在多个 DOI")
        key = r["title_key"] or ""
        if len(key) < 12 or len(key) >= 240 or not title_present(first, key):
            raise ValueError("首页题名未独立完整命中或长度不可靠")
        meta = (doc.metadata.get("title") or "").strip()
        meta_key = ledger.title_key(meta)
        # Publisher production codes with a page span are not article titles.
        if dois and re.fullmatch(r"[A-Z]{2,8}-\d{4}-?\d{3,8}\s+\d+\.\.\d+", meta):
            meta_key = ""
        if meta_key and meta_key != key and meta_key not in {"untitled", "无标题"}:
            raise ValueError("PDF 元数据题名冲突")
        meta_dois = {ledger.normalize_doi(x) for field in ("subject", "keywords")
                     for x in ledger.iter_dois(doc.metadata.get(field) or "")}
        if meta_dois - {doi}:
            raise ValueError("PDF 元数据 DOI 冲突")
        if not dois:
            if not doi or len(key) < 25 or db is None:
                raise ValueError("无首页 DOI，题名证据不足")
            candidates = [x[0] for x in db.execute("select id from records where title_key=?", (key,))]
            if candidates != [r["id"]]:
                raise ValueError("无首页 DOI，同题名多候选或题录已变化")
            if meta_key != key and filename_id(db, p.name) != r["id"]:
                raise ValueError("无首页 DOI，缺少文件名或元数据佐证")
        if facts is not None:
            facts["doi"] = bool(dois)
        if re.match(
            r"(?i)^\s*(supporting information|supplementary material|erratum|corrigendum)\b",
            meta,
        ):
            raise ValueError("元数据标记为附件或勘误")
        if doc.is_repaired:
            raise ValueError("文件需要修复")
    after = p.stat()
    if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
        raise ValueError("核验期间文件变化")
    if db is not None:
        owner = db.execute("select rid from download_files where sha=?", (digest,)).fetchone()
        historic = db.execute("select sha from download_files where rid=? and path=?", (r.get("id"),str(p.resolve()))).fetchone()
        if historic and historic[0] != digest:
            raise ValueError("文件指纹与归档时不一致")
        if owner and owner[0] != r.get("id"):
            raise ValueError("指纹已属于其他文献")
    return digest


def check(db, r):
    if not r["pdf_path"]:
        return dict(state="missing", reason="尚无已关联文件")
    p = Path(r["pdf_path"]).resolve()
    if not p.is_relative_to((ledger.BASE_DIR.parent / "papers").resolve()):
        return dict(state="review", reason="文件不在项目归档目录")
    try:
        facts = {}
        sha = verify(p, r, allow_missing_doi=True, db=db, facts=facts)
        old = db.execute(
            "select sha from download_files where rid=? and doi=? and path=?",
            (r["id"], r["doi_key"], str(p)),
        ).fetchone()
        if old and old[0] != sha:
            return dict(state="review", reason="文件指纹与归档时不一致")
        return dict(
            state="verified",
            reason=("主文 DOI、题名及 PDF 结构通过" if facts["doi"] else "无首页 DOI，唯一题名辅助核验通过")
            + ("，归档指纹一致" if old else "，无历史指纹"),
            sha=sha,
        )
    except (OSError, RuntimeError, ValueError) as e:
        return dict(
            state="review",
            reason=str(e) if type(e) is ValueError else "文件缺失或不可解析",
        )
