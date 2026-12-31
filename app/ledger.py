# -*- coding: utf-8 -*-
"""文献台账核心库：SQLite 存储、检索、导入导出、PDF 归档对账。

被 server.py（本地服务 / 浏览器插件后端）、scan_pdfs.py 和命令行共用。
"""
from __future__ import annotations

import argparse
import csv
import difflib
import io
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DATA_DIR = BASE_DIR.parent / "data"
DB_PATH = DATA_DIR / "library.db"
CONFIG_PATH = BASE_DIR.parent / "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "port": 8876,
    "pdf_roots": ["../papers"],
    "scan_on_start": True,
    "scan_interval_sec": 300,
    "enrich_crossref": True,
    "rename_pdfs": False,
    "pdf_name_template": "{year}-{title}",
    "notes_root": "../notes",
    "notes_scan_on_start": True,
    "notes_scan_interval_sec": 300,
    "citations_auto_refresh": True,
    "citations_stale_days": 7,
}

STATUS_LABELS = {
    "todo": "待下载",
    "downloaded": "已下载",
    "moved": "已移动",
    "skipped": "不感兴趣",
    "unavailable": "无权限/找不到",
}
STATUSES = tuple(STATUS_LABELS)

DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9<>]+", re.I)
DOI_FILENAME_RE = re.compile(r"(10\.\d{4,9})[_-]([A-Za-z0-9._()\-]+)")
DOI_LINE_BREAK = re.compile(r"[ \t]*\r?\n[ \t]*")
DOI_CONTINUATION = re.compile(r"[-._;()/:A-Za-z0-9<>]+")


# ---------------------------------------------------------------- 基础工具
def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_doi(value: Any) -> str:
    doi = str(value or '').strip().lower()
    if re.fullmatch(r'10\.\d{4,9}/\S+',doi): return doi.rstrip('.,;')
    doi = clean_text(value).lower()
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*|https?://doi\.org/)", "", doi)
    doi = doi.strip().strip(".,;)]}>\"'")
    if not doi.startswith("10."):
        m = DOI_RE.search(doi)
        doi = m.group(0) if m else ""
    doi = doi.rstrip(".,;")
    return doi


def iter_dois(text: str):
    """Yield DOI candidates, rejoining one wrapped across lines after a connector.

    HAL cover pages and some publisher PDFs break a long DOI after a hyphen or
    slash. Only the connector-led continuation is joined so ordinary sentences
    after the DOI are not swallowed.
    """
    position = 0
    while True:
        match = DOI_RE.search(text, position)
        if not match:
            break
        end = match.end()
        parts = [match.group(0)]
        while end < len(text) and text[end - 1] in "-/_":
            br = DOI_LINE_BREAK.match(text, end)
            if not br:
                break
            cont = DOI_CONTINUATION.match(text, br.end())
            if not cont or not re.search(r"[A-Za-z0-9]", cont.group()):
                break
            end = cont.end()
            parts.append(cont.group(0))
        yield "".join(parts)
        position = end


def title_key(value: Any) -> str:
    """用于模糊比对的标题键：去标点、去空白、统一宽度、小写。"""
    text = unicodedata.normalize("NFKC", clean_text(value)).lower()
    text = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text)
    return text[:240]


def parse_year(value: Any) -> int | None:
    m = re.search(r"(1[89]\d{2}|20\d{2})", str(value or ""))
    return int(m.group(1)) if m else None


def safe_filename(value: Any, limit: int = 120) -> str:
    """Windows 合法文件名：去掉 <>:"/\\|?* 和控制字符，限长。"""
    text = clean_text(value)
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    if len(text) > limit:
        text = text[:limit].rstrip(" .")
    return text or "untitled"


def pdf_target_name(record: dict[str, Any], date_str: str | None = None) -> str:
    cfg = load_config()
    template = cfg.get("pdf_name_template") or "{date} {title} ({year})"
    date = date_str or datetime.now().strftime("%Y-%m-%d")
    try:
        name = template.format(
            date=date,
            title=safe_filename(record.get("title") or "", 110),
            year=record.get("year") or "",
            journal=safe_filename(record.get("journal") or "", 40),
            doi=(record.get("doi") or "").replace("/", "_"),
        )
    except (KeyError, IndexError):
        name = f"{date} {safe_filename(record.get('title') or '', 110)}"
    name = re.sub(r"\(\s*\)", "", name)
    name = re.sub(r"\s+", " ", name).strip(" ._-")
    return safe_filename(name, 150) + ".pdf"


def split_authors(value: Any) -> str:
    """把 WoS 的 'Xenaki, Angeliki; Gerstoft, Peter' 或列表统一成 '; ' 分隔。"""
    if isinstance(value, (list, tuple)):
        parts = [clean_text(v) for v in value]
    else:
        text = clean_text(value)
        if not text:
            return ""
        text = re.sub(r"\s*\band\b\s*", "; ", text)
        parts = re.split(r"[;；]", text)
    out: list[str] = []
    for part in parts:
        part = clean_text(part).strip(",")
        if part and part not in out:
            out.append(part)
    return "; ".join(out)


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def managed_pdf_roots(cfg: dict[str, Any] | None = None) -> list[Path]:
    """配置里的 PDF 目录；只有这些目录内的文件才允许自动改名。"""
    values = (cfg or load_config()).get("pdf_roots") or []
    roots: list[Path] = []
    for value in values:
        path = Path(os.path.expandvars(os.path.expanduser(str(value))))
        if not path.is_absolute():
            path = BASE_DIR / path
        roots.append(path.resolve(strict=False))
    return roots


def is_managed_pdf(path: str | Path, cfg: dict[str, Any] | None = None) -> bool:
    target = Path(str(path)).resolve(strict=False)
    for root in managed_pdf_roots(cfg):
        try:
            target.relative_to(root)
            return True
        except ValueError:
            continue
    return False


# ---------------------------------------------------------------- 数据库
SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    doi           TEXT DEFAULT '',
    doi_key       TEXT,
    title         TEXT NOT NULL DEFAULT '',
    title_key     TEXT NOT NULL DEFAULT '',
    authors       TEXT DEFAULT '',
    journal       TEXT DEFAULT '',
    journal_abbr  TEXT DEFAULT '',
    issn          TEXT DEFAULT '',
    year          INTEGER,
    volume        TEXT DEFAULT '',
    issue         TEXT DEFAULT '',
    pages         TEXT DEFAULT '',
    publisher     TEXT DEFAULT '',
    pmid          TEXT DEFAULT '',
    doc_type      TEXT DEFAULT '',
    if_value      TEXT DEFAULT '',
    jcr_quartile  TEXT DEFAULT '',
    cas_zone      TEXT DEFAULT '',
    ei            INTEGER DEFAULT 0,
    rank_note     TEXT DEFAULT '',
    abstract      TEXT DEFAULT '',
    keywords      TEXT DEFAULT '',
    keywords_plus TEXT DEFAULT '',
    research_areas TEXT DEFAULT '',
    wos_categories TEXT DEFAULT '',
    funding       TEXT DEFAULT '',
    language      TEXT DEFAULT '',
    references_count INTEGER DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'todo',
    pdf_path      TEXT DEFAULT '',
    pdf_size      INTEGER DEFAULT 0,
    pdf_mtime     REAL DEFAULT 0,
    wos_id        TEXT DEFAULT '',
    source        TEXT DEFAULT 'manual',
    notes         TEXT DEFAULT '',
    tags          TEXT DEFAULT '',
    added_at      TEXT,
    updated_at    TEXT,
    downloaded_at TEXT,
    detail_at     TEXT,
    citations     INTEGER DEFAULT 0,
    citations_at  TEXT,
    note_folder   TEXT DEFAULT '',
    note_path     TEXT DEFAULT '',
    reading_status TEXT DEFAULT '',
    note_mtime    TEXT DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_records_doi ON records(doi_key) WHERE doi_key IS NOT NULL AND doi_key <> '';
CREATE INDEX IF NOT EXISTS idx_records_status ON records(status);
CREATE INDEX IF NOT EXISTS idx_records_title_key ON records(title_key);
CREATE INDEX IF NOT EXISTS idx_records_year ON records(year);

CREATE TABLE IF NOT EXISTS files (
    path        TEXT PRIMARY KEY,
    mtime       REAL,
    size        INTEGER,
    doi         TEXT DEFAULT '',
    title_hint  TEXT DEFAULT '',
    matched_id  INTEGER,
    scanned_at  TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT,
    kind TEXT,
    payload TEXT
);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=20000')
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    init_db(conn)
    import study
    study.init(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(records)")}
    if "detail_at" not in columns:
        conn.execute("ALTER TABLE records ADD COLUMN detail_at TEXT")
    if "citations" not in columns:
        conn.execute("ALTER TABLE records ADD COLUMN citations INTEGER DEFAULT 0")
    if "citations_at" not in columns:
        conn.execute("ALTER TABLE records ADD COLUMN citations_at TEXT")
    for column, definition in (
        ("keywords_plus", "TEXT DEFAULT ''"),
        ("research_areas", "TEXT DEFAULT ''"),
        ("wos_categories", "TEXT DEFAULT ''"),
        ("funding", "TEXT DEFAULT ''"),
        ("language", "TEXT DEFAULT ''"),
        ("references_count", "INTEGER DEFAULT 0"),
        ("note_folder", "TEXT DEFAULT ''"),
        ("note_path", "TEXT DEFAULT ''"),
        ("reading_status", "TEXT DEFAULT ''"),
        ("note_mtime", "TEXT DEFAULT ''"),
    ):
        if column not in columns:
            conn.execute(f"ALTER TABLE records ADD COLUMN {column} {definition}")
    conn.commit()


def log_event(conn: sqlite3.Connection, kind: str, payload: Any) -> None:
    try:
        conn.execute(
            "INSERT INTO events(ts, kind, payload) VALUES(?,?,?)",
            (now_iso(), kind, json.dumps(payload, ensure_ascii=False)[:2000]),
        )
        conn.commit()
    except Exception:
        pass


# ---------------------------------------------------------------- 记录读写
FIELD_ALIASES = {
    "doi": ["doi", "DI", "DOI", "Digital Object Identifier"],
    "title": ["title", "TI", "Article Title", "标题", "篇名", "文献标题"],
    "authors": ["authors", "AU", "Authors", "作者", "Author Full Names", "AF"],
    "journal": ["journal", "SO", "Source Title", "来源出版物", "期刊", "刊名", "Source"],
    "journal_abbr": ["journal_abbr", "J9", "Abbreviated Source Title", "Jabbr", "简称刊名"],
    "issn": ["issn", "SN", "ISSN", "ISSN/ISBN"],
    "year": ["year", "PY", "Publication Year", "出版年", "年份"],
    "volume": ["volume", "VL", "Volume", "卷"],
    "issue": ["issue", "IS", "Issue", "期"],
    "pages": ["pages", "BP", "Page", "Pages", "页码", "起止页"],
    "publisher": ["publisher", "PU", "Publisher", "出版商", "出版社"],
    "pmid": ["pmid", "PM", "PubMed ID", "PMID"],
    "doc_type": ["doc_type", "DT", "Document Type", "文献类型"],
    "abstract": ["abstract", "AB", "Abstract", "摘要"],
    "keywords": ["keywords", "DE", "Author Keywords", "关键词"],
    "keywords_plus": ["keywords_plus", "Keywords Plus", "KP", "关键词扩展"],
    "research_areas": ["research_areas", "Research Areas", "研究方向"],
    "wos_categories": ["wos_categories", "Web of Science Categories", "WC", "WoS Categories", "WoS分类"],
    "funding": ["funding", "Funding", "Funding Agencies", "Funding Text", "基金", "资助"],
    "language": ["language", "LA", "Language", "语言"],
    "references_count": ["references_count", "References", "Reference Count", "参考文献数"],
    "note_folder": ["note_folder", "笔记文件夹", "笔记目录"],
    "note_path": ["note_path", "笔记路径"],
    "reading_status": ["reading_status", "阅读状态", "笔记状态"],
    "note_mtime": ["note_mtime", "笔记更新时间"],
    "wos_id": ["wos_id", "UT", "Accession Number", "WoS ID", "入藏号"],
    "source": ["source"],
    "notes": ["notes", "备注"],
    "tags": ["tags", "标签"],
    "if_value": ["if_value", "Journal Impact Factor", "IF", "影响因子"],
    "jcr_quartile": ["jcr_quartile", "JCR Quartile", "JCR分区", "分区"],
    "cas_zone": ["cas_zone", "中科院分区", "CAS Zone"],
    "citations": ["citations", "Citation Count", "Times Cited", "引用次数", "被引次数", "TC"],
    "status": ["status", "状态"],
}


def _pick(data: dict[str, Any], field: str) -> Any:
    for alias in FIELD_ALIASES.get(field, [field]):
        if alias in data and data[alias] not in (None, ""):
            return data[alias]
        lower = alias.lower()
        for key, value in data.items():
            if str(key).strip().lower() == lower and value not in (None, ""):
                return value
    return None


def record_from_dict(data: dict[str, Any]) -> dict[str, Any]:
    """把任意来源（插件、CSV、API）的字段整理成数据库列。"""
    rec: dict[str, Any] = {}
    doi = normalize_doi(_pick(data, "doi"))
    rec["doi"] = doi
    rec["doi_key"] = doi or None
    rec["title"] = clean_text(_pick(data, "title"))
    rec["title_key"] = title_key(rec["title"])
    rec["authors"] = split_authors(_pick(data, "authors"))
    for field in ("journal", "journal_abbr", "issn", "publisher", "pmid", "doc_type",
                  "volume", "issue", "pages", "if_value", "jcr_quartile", "cas_zone",
                  "wos_id", "source", "notes", "tags", "abstract", "keywords",
                  "keywords_plus", "research_areas", "wos_categories", "funding",
                  "language", "rank_note", "note_folder", "note_path", "reading_status", "note_mtime"):
        rec[field] = clean_text(data.get(field) if field in data else _pick(data, field))
    rec["year"] = parse_year(_pick(data, "year"))
    rec["ei"] = 1 if str(_pick(data, "ei") or "").lower() in ("1", "true", "yes", "ei") else 0
    try:
        rec["references_count"] = int(str(_pick(data, "references_count") or "0").replace(",", "").strip() or 0)
    except ValueError:
        rec["references_count"] = 0
    try:
        rec["citations"] = int(str(_pick(data, "citations") or "0").replace(",", "").strip() or 0)
    except ValueError:
        rec["citations"] = 0
    status = clean_text(_pick(data, "status")).lower()
    rec["status"] = status if status in STATUSES else "todo"
    rec["pdf_path"] = clean_text(data.get("pdf_path"))
    rec["source"] = rec["source"] or "manual"
    return rec


def find_existing(conn: sqlite3.Connection, rec: dict[str, Any]) -> sqlite3.Row | None:
    if rec.get("doi_key"):
        row = conn.execute("SELECT * FROM records WHERE doi_key = ?", (rec["doi_key"],)).fetchone()
        if row:
            return row
    if not rec.get("doi_key") and len(rec.get("title_key") or "") >= 25:
        hits = conn.execute("SELECT * FROM records WHERE title_key=? LIMIT 2", (rec["title_key"],)).fetchall()
        if len(hits) > 1:
            raise ValueError("同题名多个候选，请补 DOI")
        if hits:
            if rec.get("year") and hits[0]["year"] and rec["year"] != hits[0]["year"]:
                raise ValueError("同名文献年份冲突")
            return hits[0]
    return None


def upsert_record(conn: sqlite3.Connection, data: dict[str, Any], overwrite: bool = False) -> tuple[int, bool]:
    """新增或合并一条记录；overwrite=True 时用非空新值覆盖旧元数据（引用、PDF 除外）。"""
    rec = record_from_dict(data)
    if not rec["title"] and not rec["doi"]:
        raise ValueError("缺少 title 或 doi")
    # Metadata imports cannot bypass the file association gate.
    if rec.get("pdf_path"):
        raise ValueError("请先导入题录，再通过关联 PDF 核验文件")
    if rec.get("status") == "downloaded":
        rec["status"] = "todo"
    ts = now_iso()
    if rec.get("abstract") or rec.get("volume") or rec.get("issn"):
        rec["detail_at"] = ts
    if rec.get("citations"):
        rec["citations_at"] = ts
    existing = find_existing(conn, rec)
    if existing is None:
        cols = [k for k in rec if rec[k] not in (None, "")]
        sql = (
            f"INSERT INTO records ({', '.join(cols)}, added_at, updated_at) "
            f"VALUES ({', '.join('?' for _ in cols)}, ?, ?)"
        )
        cur = conn.execute(sql, [rec[c] for c in cols] + [ts, ts])
        conn.commit()
        return int(cur.lastrowid), True

    row = existing
    if rec.get("title_key") and row["title_key"] and rec["title_key"] != row["title_key"]:
        raise ValueError("DOI 与现有题名冲突，请核对")
    updates: dict[str, Any] = {}
    for key, value in rec.items():
        if value in (None, "", 0) and key != "status":
            continue
        if key in ("status", "doi", "doi_key", "title", "title_key"):
            continue
        current = row[key] if key in row.keys() else None
        if current in (None, ""):
            updates[key] = value
        elif overwrite and key not in ("citations", "pdf_path", "downloaded_at", "source"):
            updates[key] = value
    if rec["doi_key"] and not row["doi_key"]:
        updates["doi"] = rec["doi"]
        updates["doi_key"] = rec["doi_key"]
    if rec["status"] == "downloaded" and row["status"] != "downloaded":
        updates["status"] = "downloaded"
        if not row["downloaded_at"]: updates.setdefault("downloaded_at", ts)
    if (rec.get("abstract") or rec.get("volume") or rec.get("issn")) and not row["detail_at"]:
        updates["detail_at"] = ts
    # 引用次数会随时间变化：新值大于 0 且与旧值不同就覆盖
    incoming_citations = int(rec.get("citations") or 0)
    if incoming_citations > 0 and incoming_citations != int(row["citations"] or 0):
        updates["citations"] = incoming_citations
        updates["citations_at"] = ts
    if updates:
        updates["updated_at"] = ts
        sets = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE records SET {sets} WHERE id = ?", list(updates.values()) + [row["id"]])
        conn.commit()
    return int(row["id"]), False


def update_record(conn: sqlite3.Connection, record_id: int, patch: dict[str, Any]) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        return None
    if patch.get("status") == "downloaded":
        candidate = patch.get("pdf_path") or row["pdf_path"]
        if not candidate or not Path(str(candidate)).is_file():
            raise ValueError("「已下载」必须有本地 PDF 文件：请用「关联 PDF」或扫描文件夹")
    allowed = {
        "title", "authors", "journal", "journal_abbr", "issn", "year", "volume", "issue",
        "pages", "publisher", "pmid", "doc_type", "if_value", "jcr_quartile", "cas_zone",
        "ei", "rank_note", "abstract", "keywords", "status", "pdf_path", "wos_id",
        "source", "notes", "tags", "doi", "citations",
        "keywords_plus", "research_areas", "wos_categories", "funding", "language",
        "references_count", "note_folder", "note_path", "reading_status", "note_mtime",
    }
    updates: dict[str, Any] = {}
    for key, value in patch.items():
        if key not in allowed:
            continue
        if key == "doi":
            doi = normalize_doi(value)
            updates["doi"] = doi
            updates["doi_key"] = doi or None
        elif key == "title":
            updates["title"] = clean_text(value)
            updates["title_key"] = title_key(value)
        elif key == "year":
            updates["year"] = parse_year(value)
        elif key == "ei":
            updates["ei"] = 1 if str(value).lower() in ("1", "true", "yes", "on") else 0
        elif key == "citations":
            try:
                updates["citations"] = int(str(value).replace(",", "").strip() or 0)
            except ValueError:
                updates["citations"] = 0
            updates["citations_at"] = now_iso()
        elif key == "references_count":
            try:
                updates["references_count"] = int(str(value).replace(",", "").strip() or 0)
            except ValueError:
                updates["references_count"] = 0
        elif key == "status":
            if value in STATUSES:
                updates["status"] = value
                if value == "downloaded" and not row["downloaded_at"]:
                    updates["downloaded_at"] = now_iso()
        else:
            updates[key] = clean_text(value) if isinstance(value, str) else value
    digest = None
    if row["pdf_path"] and updates.get("pdf_path",row["pdf_path"]) and (
        updates.get("doi_key",row["doi_key"]) != row["doi_key"] or
        updates.get("title_key",row["title_key"]) != row["title_key"]
    ):
        raise ValueError("已关联原文，修改身份字段前请先核对并解除关联")
    if updates.get("pdf_path") and updates.get("pdf_path")!=row["pdf_path"]:
        from acquisition.identity import verify, fingerprint
        if updates.get("doi_key",row["doi_key"]) != row["doi_key"] or updates.get("title_key",row["title_key"]) != row["title_key"]:
            raise ValueError("请分开修改题录与关联文件")
        source = Path(updates["pdf_path"])
        digest = verify(source, row, db=conn)
        if row["pdf_path"] and Path(row["pdf_path"]).is_file() and fingerprint(Path(row["pdf_path"])) != digest:
            raise ValueError("已有不同版本，保留原文待核对")
        target = archive_pdf(source,row["year"],row)
        if fingerprint(target) != digest:
            raise ValueError("归档指纹不符")
        updates.update(pdf_path=str(target), pdf_size=target.stat().st_size, pdf_mtime=target.stat().st_mtime)
    if not updates:
        return dict(row)
    updates["updated_at"] = now_iso()
    sets = ", ".join(f"{k} = ?" for k in updates)
    conn.execute(f"UPDATE records SET {sets} WHERE id = ?", list(updates.values()) + [record_id])
    if digest:
        conn.execute("insert into download_files values(?,?,?,?,?,?,unixepoch()) "
                     "on conflict(sha) do update set path=excluded.path where rid=excluded.rid",
                     (digest,record_id,row["doi_key"],"本地关联","unknown",updates["pdf_path"]))
    conn.commit()
    if updates.get("pdf_path"):
        new_path = maybe_rename_pdf(conn, record_id, updates["pdf_path"])
        mark_file_matched(conn, record_id, new_path)
        if str(new_path) != str(updates["pdf_path"]):
            try:
                stat = new_path.stat()
                conn.execute(
                    "UPDATE records SET pdf_path = ?, pdf_size = ?, pdf_mtime = ? WHERE id = ?",
                    (str(new_path), stat.st_size, stat.st_mtime, record_id),
                )
                conn.commit()
            except OSError:
                pass
    return dict(conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone())


def archive_pdf(path,year,record=None):
    """Keep a local copy, without moving or renaming the original download."""
    import shutil,filecmp
    path=path.resolve()
    if not path.is_file() or path.suffix.lower()!=".pdf":raise ValueError("无效的 PDF 文件")
    with path.open("rb") as f:
        if b"%PDF-" not in f.read(1024):raise ValueError("文件内容不是 PDF")
    library=BASE_DIR.parent/"papers"
    if path.is_relative_to(library):return path
    d=library/(str(year) if re.fullmatch(r"[12]\d{3}",str(year)) else "inbox")
    d.mkdir(parents=True,exist_ok=True)
    if record is not None:
        author=re.sub(r"[^\w-]","",re.split(r"[,; ]",record["authors"] or "")[0])[:24]
        name="_".join(s for s in [f"P{record['id']:06}",str(year or "") if str(year).isdigit() else "",author] if s)+".pdf"
    else:name=path.name
    dst=d/name
    i=1
    while dst.exists():
        if filecmp.cmp(path,dst,shallow=False):return dst
        i+=1
        dst=d/(Path(name).stem+"-"+str(i)+".pdf")
    with path.open("rb") as src,dst.open("xb") as copy:
        shutil.copyfileobj(src,copy)
    return dst


def maybe_rename_pdf(
    conn: sqlite3.Connection,
    record_id: int,
    src_path: str | Path,
    date_hint: str | None = None,
) -> Path:
    """把 PDF 改成「日期 标题 (年份).pdf」。只改配置 PDF 目录内的文件，外部下载保持原名。"""
    src = Path(str(src_path))
    cfg = load_config()
    if not cfg.get("rename_pdfs", False) or not src.is_file():
        return src
    if not src.resolve().is_relative_to(BASE_DIR.parent/"papers") or not is_managed_pdf(src, cfg):
        return src
    row = conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        return src
    target_name = pdf_target_name(dict(row), date_hint)
    if src.name == target_name:
        return src
    target = src.with_name(target_name)
    if target.exists():
        try:
            if target.resolve() == src.resolve():
                return src
        except OSError:
            pass
        stem, suffix = target.stem, target.suffix
        for index in range(2, 100):
            candidate = target.with_name(f"{stem} ({index}){suffix}")
            if not candidate.exists():
                target = candidate
                break
        else:
            return src
    try:
        src.rename(target)
    except OSError:
        return src
    conn.execute("UPDATE files SET path = ? WHERE path = ?", (str(target), str(src)))
    conn.execute("UPDATE download_files SET path=? WHERE rid=? AND path=?", (str(target),record_id,str(src)))
    conn.commit()
    return target


def verify_pdf_files(conn: sqlite3.Connection) -> dict[str, Any]:
    """「已下载」以本地文件为准：文件不在就标「已移动」（保留原路径，便于重新关联）。"""
    rows = conn.execute(
        "SELECT id, pdf_path, status, downloaded_at FROM records WHERE status IN ('downloaded', 'moved') OR pdf_path <> ''"
    ).fetchall()
    moved = 0
    restored = 0
    cleared = 0
    for row in rows:
        path = (row["pdf_path"] or "").strip()
        exists = bool(path) and Path(path).is_file()
        if exists:
            if row["status"] in ("moved", "todo"):
                conn.execute(
                    "UPDATE records SET status = 'downloaded', downloaded_at = COALESCE(downloaded_at, ?), "
                    "updated_at = ? WHERE id = ?",
                    (now_iso(), now_iso(), row["id"]),
                )
                restored += 1
            continue
        if row["status"] == "downloaded":
            # 保留 pdf_path 和下载时间，标签显示「已移动」，方便找回后一键重新关联
            conn.execute(
                "UPDATE records SET status = 'moved', updated_at = ? WHERE id = ?",
                (now_iso(), row["id"]),
            )
            moved += 1
        elif row["status"] == "moved":
            if not path:
                conn.execute(
                    "UPDATE records SET status = 'todo', updated_at = ? WHERE id = ?",
                    (now_iso(), row["id"]),
                )
            moved += 1
        elif path:
            conn.execute(
                "UPDATE records SET pdf_path = '', pdf_size = 0, pdf_mtime = 0 WHERE id = ?",
                (row["id"],),
            )
            cleared += 1
    conn.commit()
    return {"checked": len(rows), "moved": moved, "restored": restored, "cleared": cleared}


def mark_file_matched(conn: sqlite3.Connection, record_id: int, path: str | Path, *, commit=True) -> None:
    """Only mark the verified path. Other files sharing its DOI may be attachments."""
    stat = Path(path).stat()
    doi = conn.execute("select doi_key from records where id=?", (record_id,)).fetchone()[0]
    conn.execute(
        "insert into files(path,mtime,size,doi,title_hint,matched_id,scanned_at) values(?,?,?,?,?,?,?) "
        "on conflict(path) do update set mtime=excluded.mtime,size=excluded.size,doi=excluded.doi,"
        "matched_id=excluded.matched_id,scanned_at=excluded.scanned_at",
        (str(path),stat.st_mtime,stat.st_size,doi or "","",record_id,now_iso()))
    if commit: conn.commit()


def delete_record(conn: sqlite3.Connection, record_id: int) -> bool:
    cur = conn.execute("DELETE FROM records WHERE id = ?", (record_id,))
    conn.commit()
    return cur.rowcount > 0


def list_records(
    conn: sqlite3.Connection,
    status: str = "",
    query: str = "",
    year: str = "",
    journal: str = "",
    limit: int = 50,
    offset: int = 0,
    order: str = "added_desc",
    has_note: bool = False,
) -> tuple[int, list[dict[str, Any]]]:
    where, params = [], []
    if status and status in STATUSES:
        where.append("status = ?")
        params.append(status)
    if year:
        where.append("year = ?")
        params.append(parse_year(year))
    if journal:
        where.append("journal = ?")
        params.append(journal)
    if has_note:
        where.append("note_path <> ''")
    if query:
        like = f"%{query.strip()}%"
        where.append(
            "(title LIKE ? OR authors LIKE ? OR journal LIKE ? OR doi LIKE ? OR tags LIKE ? OR notes LIKE ? "
            "OR keywords LIKE ? OR keywords_plus LIKE ? OR research_areas LIKE ? OR wos_categories LIKE ? OR funding LIKE ?)"
        )
        params.extend([like] * 11)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) c FROM records {clause}", params).fetchone()["c"]
    order_sql = {
        "added_desc": "added_at DESC, id DESC",
        "added_asc": "id ASC",
        "year_desc": "year DESC NULLS LAST, id DESC",
        "year_asc": "year ASC NULLS LAST, id ASC",
        "cites_desc": "citations DESC, id DESC",
        "title": "title COLLATE NOCASE ASC",
    }.get(order, "added_at DESC, id DESC")
    rows = conn.execute(
        f"SELECT * FROM records {clause} ORDER BY {order_sql} LIMIT ? OFFSET ?",
        params + [max(1, min(int(limit), 500)), max(0, int(offset))],
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["pdf_ok"] = bool(item.get("pdf_path")) and Path(item["pdf_path"]).is_file()
        items.append(item)
    return int(total), items


def stats(conn: sqlite3.Connection) -> dict[str, Any]:
    by_status = {s: 0 for s in STATUSES}
    for row in conn.execute("SELECT status, COUNT(*) c FROM records GROUP BY status"):
        by_status[row["status"]] = int(row["c"])
    total = sum(by_status.values())
    downloaded = by_status["downloaded"]
    journals = [
        {"journal": r["journal"], "count": int(r["c"])}
        for r in conn.execute(
            "SELECT journal, COUNT(*) c FROM records WHERE journal <> '' GROUP BY journal ORDER BY c DESC LIMIT 30"
        )
    ]
    years = [
        {"year": r["year"], "count": int(r["c"])}
        for r in conn.execute(
            "SELECT year, COUNT(*) c FROM records WHERE year IS NOT NULL GROUP BY year ORDER BY year DESC LIMIT 20"
        )
    ]
    recent = [
        dict(r) for r in conn.execute("SELECT * FROM records ORDER BY added_at DESC, id DESC LIMIT 5")
    ]
    return {
        "total": total,
        "downloaded": downloaded,
        "todo": by_status["todo"],
        "moved": by_status["moved"],
        "skipped": by_status["skipped"],
        "unavailable": by_status["unavailable"],
        "notes": int(conn.execute("SELECT COUNT(*) c FROM records WHERE note_path <> ''").fetchone()["c"]),
        "by_status": by_status,
        "percent": round(downloaded * 100.0 / total, 1) if total else 0.0,
        "journals": journals,
        "years": years,
        "recent": recent,
        "db_path": str(DB_PATH),
    }


def match_items(conn: sqlite3.Connection, items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """插件用：给定 {doi,title,wos_id} 列表，返回库中命中情况。"""
    rows = conn.execute("SELECT id, doi_key, title_key, status, pdf_path, detail_at, citations, note_folder, reading_status FROM records").fetchall()
    doi_map = {r["doi_key"]: r for r in rows if r["doi_key"]}
    title_map = {}
    for r in rows:
        key = r["title_key"] or ""
        if len(key) >= 25:
            title_map[key] = None if key in title_map else r
    out = []
    for item in items:
        doi = normalize_doi(item.get("doi"))
        key = title_key(item.get("title"))
        hit = doi_map.get(doi) if doi else title_map.get(key)
        if hit and key and hit["title_key"] != key:
            hit = None
        out.append(
            {
                "doi": doi,
                "title": clean_text(item.get("title")),
                "wos_id": clean_text(item.get("wos_id")),
                "matched": hit is not None,
                "id": hit["id"] if hit else None,
                "status": hit["status"] if hit else None,
                "has_pdf": bool(hit and hit["pdf_path"] and Path(hit["pdf_path"]).is_file()) if hit else False,
                "needs_detail": bool(hit and not hit["detail_at"]) if hit else False,
                "citations": int(hit["citations"] or 0) if hit else 0,
                "note_folder": clean_text(hit["note_folder"]) if hit else "",
                "reading_status": clean_text(hit["reading_status"]) if hit else "",
            }
        )
    return out


# ---------------------------------------------------------------- PDF 对账
def extract_pdf_doi(path: Path) -> tuple[str, str]:
    """返回 (doi, title_hint)。优先 PyMuPDF，失败返回空。"""
    doi, hint = "", ""
    try:
        with open(path, "rb") as handle:
            if handle.read(5) != b"%PDF-":
                return "", ""
    except OSError:
        return "", ""
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz

        with fitz.open(str(path)) as doc:
            meta_title = clean_text((doc.metadata or {}).get("title"))
            if len(meta_title) > 8 and not re.search(r"\.(doc|pdf|dvi)$", meta_title, re.I):
                hint = meta_title[:300]
            text = ""
            for page in doc.pages(0, 1):
                text += page.get_text("text") + "\n"
            text = text[:60000]
    except Exception:
        try:
            import pypdf

            reader = pypdf.PdfReader(str(path))
            text = ""
            for page in reader.pages[:1]:
                text += (page.extract_text() or "") + "\n"
        except Exception:
            return "", ""
    found = next(iter_dois(text), "")
    if found:
        doi = normalize_doi(found)
    if not doi:
        m = DOI_FILENAME_RE.search(path.stem)
        if m:
            doi = normalize_doi(f"{m.group(1)}/{m.group(2)}")
    if not hint:
        # 用首页第一行较长的文本作为标题线索（多数出版商 PDF 首行即标题）
        for line in text.splitlines()[:15]:
            line = clean_text(line)
            if 20 <= len(line) <= 300 and not re.search(r"(doi|issn|journal|vol\.|http)", line, re.I):
                hint = line
                break
    return doi, hint


def verified_candidate(conn, path, doi):
    from acquisition.identity import verify
    if not doi:
        raise ValueError("未找到 DOI，请移至 inbox/pdf 做题名辅助核验")
    matches = conn.execute("SELECT * FROM records WHERE doi_key=?", (doi,)).fetchall()
    if len(matches) != 1:
        raise ValueError("DOI 未唯一匹配")
    verify(path, matches[0], db=conn)
    return matches[0]


def scan_pdfs(
    conn: sqlite3.Connection,
    roots: Iterable[str] | None = None,
    limit: int = 20000,
    progress: Any = None,
) -> dict[str, Any]:
    cfg = load_config()
    root_values = list(roots) if roots else list(cfg.get("pdf_roots") or ["pdf"])
    resolved: list[Path] = []
    for value in root_values:
        p = Path(os.path.expandvars(os.path.expanduser(str(value))))
        if not p.is_absolute():
            p = BASE_DIR / p
        if p.exists() and p.is_dir():
            resolved.append(p.resolve())
    started = time.time()
    files = []
    for root in resolved:
        for path in root.rglob("*"):
            if len(files) >= limit:
                break
            if path.is_file() and path.suffix.lower() == ".pdf" and not path.name.startswith("~$"):
                files.append(path)
    cutoff = started - 2  # 刚创建、可能仍在写入的文件留给下次扫描
    reasons = []
    matched, unmatched, skipped = [], [], 0
    seen: set[str] = set()
    for idx, path in enumerate(files):
        seen.add(str(path))
        try:
            st = path.stat()
        except OSError:
            continue
        if st.st_mtime > cutoff:
            skipped += 1
            continue
        cached = conn.execute("SELECT * FROM files WHERE path = ?", (str(path),)).fetchone()
        if cached and cached["mtime"] == st.st_mtime and cached["size"] == st.st_size:
            doi, hint = cached["doi"], cached["title_hint"]
            if not doi:
                doi, hint = extract_pdf_doi(path)
        else:
            doi, hint = extract_pdf_doi(path)
            conn.execute(
                "INSERT INTO files(path, mtime, size, doi, title_hint, matched_id, scanned_at) "
                "VALUES(?,?,?,?,?,NULL,?) ON CONFLICT(path) DO UPDATE SET "
                "mtime=excluded.mtime, size=excluded.size, doi=excluded.doi, "
                "title_hint=excluded.title_hint, scanned_at=excluded.scanned_at",
                (str(path), st.st_mtime, st.st_size, doi, hint, now_iso()),
            )
            conn.commit()
        try:
            record = verified_candidate(conn, path, doi)
            rec_id = record["id"]
        except (OSError, RuntimeError, ValueError) as exc:
            unmatched.append(str(path))
            reasons.append({"file": path.name, "reason": str(exc)[:120]})
            conn.execute("UPDATE files SET matched_id=NULL WHERE path=?", (str(path),))
            continue
        existing = record["pdf_path"] or ""
        if existing and existing != str(path) and Path(existing).is_file():
            from acquisition.identity import fingerprint
            if fingerprint(path) != fingerprint(Path(existing)):
                unmatched.append(str(path))
                reasons.append({"file":path.name,"reason":"同 DOI 的不同文件，保留待比对"})
                conn.execute("UPDATE files SET matched_id=NULL WHERE path=?", (str(path),))
                continue
            conn.execute("UPDATE files SET matched_id = ? WHERE path = ?", (rec_id, str(path)))
            conn.commit()
            continue
        if existing != str(path) or record["status"] != "downloaded":
            linked = update_record(conn, rec_id, {"status":"downloaded", "pdf_path":str(path)})
            seen.add(linked["pdf_path"])
            matched.append({"id": rec_id, "title": record["title"], "path": linked["pdf_path"]})
        conn.execute("UPDATE files SET matched_id=? WHERE path=?", (rec_id,str(path)))
        conn.commit()
        if progress:
            progress(idx + 1, len(files), path.name)
    # 清理已从磁盘删除的 PDF 缓存
    for row in conn.execute("SELECT path FROM files").fetchall():
        if row["path"] not in seen and not Path(row["path"]).exists() and any(Path(row["path"]).is_relative_to(root) for root in resolved):
            conn.execute("DELETE FROM files WHERE path = ?", (row["path"],))
    conn.commit()
    return {
        "roots": [str(p) for p in resolved],
        "scanned": len(files) - skipped,
        "matched": matched,
        "unmatched": unmatched[:200],
        "unmatched_count": len(unmatched), "review": reasons[:200],
        "skipped_recent": skipped,
        "duration_sec": round(time.time() - started, 1),
    }


# ---------------------------------------------------------------- 阅读笔记
NOTE_STATUS_LABELS = {
    "": "未开笔记",
    "downloaded": "仅下载",
    "quick-note": "速记",
    "deep-reading": "精读",
    "done": "已读完",
}


def notes_root_path(cfg: dict[str, Any] | None = None) -> Path | None:
    cfg = cfg or load_config()
    value = str(cfg.get("notes_root") or "").strip()
    if not value:
        return None
    path = Path(os.path.expandvars(os.path.expanduser(value)))
    if not path.is_absolute():
        path = BASE_DIR / path
    return path.resolve(strict=False)


def _note_meta(note_path: Path) -> dict[str, Any]:
    """轻量解析 note.md 的 frontmatter，不依赖 PyYAML。"""
    meta: dict[str, Any] = {"title": "", "year": None, "doi": "", "status": "", "type": ""}
    try:
        text = note_path.read_text(encoding="utf-8", errors="replace")[:20000]
    except OSError:
        return meta
    block = ""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end > 0:
            block = text[3:end]
    if block:
        for key in ("title", "year", "doi", "status", "type"):
            match = re.search(rf"(?im)^{re.escape(key)}\s*:\s*(.+?)\s*$", block)
            if not match:
                continue
            value = match.group(1).strip().strip("'\"")
            if key == "year":
                meta["year"] = parse_year(value)
            else:
                meta[key] = value
    if not meta["title"]:
        heading = re.search(r"(?m)^#\s+(.+?)\s*$", text)
        if heading:
            meta["title"] = re.sub(r"\s*图表笔记\s*$", "", heading.group(1).strip())
    meta["doi"] = normalize_doi(meta.get("doi"))
    meta["status"] = str(meta.get("status") or "").strip().lower()
    if meta["status"] not in NOTE_STATUS_LABELS:
        meta["status"] = ""
    return meta


def _note_slug(title: str, rid: int) -> str:
    """A stable record number and a short topic, never a partial word."""
    text = unicodedata.normalize("NFKD", title or "").lower()
    for pattern, abbr in [
        (r"distributed[ -]+acoustic[ -]+sensing|分布式声学传感", "das"),
        (r"artificial[ -]+intelligence|人工智能", "ai"),
        (r"machine[ -]+learning", "ml"),
        (r"deep[ -]+learning", "dl"),
        (r"[φϕ][ -]*otdr", "phi-otdr"),
    ]:
        text = re.sub(pattern, " "+abbr+" ", text)
    words = re.findall(r"[a-z0-9]+", text.encode("ascii","ignore").decode())
    stop = set("a an the of for and on in with to by using based from through via as at or into its is new study research review overview theory applications application driven analysis".split())
    if "das" in words:
        words.insert(0,"das")
    parts = [f"{int(rid):03d}"]
    for w in dict.fromkeys(words):
        if w in stop or len(w)<2 or len("-".join(parts+[w]))>21:
            continue
        parts.append(w)
        if len(parts)==4:
            break
    return "-".join(parts)


def _set_note_fields(
    conn: sqlite3.Connection,
    record_id: int,
    folder: Path,
    meta: dict[str, Any],
) -> dict[str, Any] | None:
    note = folder / "note.md"
    if not note.is_file():
        return None
    try:
        mtime = datetime.fromtimestamp(note.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        mtime = now_iso()
    row = conn.execute("SELECT reading_status FROM records WHERE id = ?", (record_id,)).fetchone()
    status = meta.get("status") or (row["reading_status"] if row else "") or "quick-note"
    if conn.execute("SELECT 1 FROM records WHERE id=? AND note_path=? AND reading_status=? AND note_mtime=?",(record_id,str(folder),status,mtime)).fetchone():
        return {"id":record_id,"path":str(folder),"folder":folder.name,"reading_status":status,"note_mtime":mtime,"title":meta.get("title"),"doi":meta.get("doi")}
    conn.execute(
        "UPDATE records SET note_folder = ?, note_path = ?, reading_status = ?, note_mtime = ?, updated_at = ? "
        "WHERE id = ?",
        (folder.name, str(folder), status, mtime, now_iso(), record_id),
    )
    return {
        "id": record_id,
        "folder": folder.name,
        "path": str(folder),
        "reading_status": status,
        "title": meta.get("title") or "",
        "doi": meta.get("doi") or "",
        "note_mtime": mtime,
    }


def scan_notes(conn: sqlite3.Connection, root: str | Path | None = None) -> dict[str, Any]:
    """扫描笔记根目录下的一篇一文件夹，按 DOI/标题自动关联到台账。"""
    cfg = load_config()
    notes_root = Path(root).resolve() if root else notes_root_path(cfg)
    result: dict[str, Any] = {
        "root": str(notes_root or ""),
        "total": 0,
        "matched": [],
        "unmatched": [],
        "cleared": 0,
    }
    if notes_root is None or not notes_root.is_dir():
        return result

    rows = [dict(r) for r in conn.execute(
        "SELECT id, doi_key, title_key, year, journal, note_path, note_folder, reading_status FROM records"
    )]
    doi_map = {r["doi_key"]: r["id"] for r in rows if r["doi_key"]}
    title_map = {r["title_key"]: r["id"] for r in rows if r["title_key"]}
    candidates = [(r["id"], r["title_key"], r["year"], r["journal"]) for r in rows]
    linked_records: set[int] = set()

    notes: list[dict[str, Any]] = []
    for folder in sorted(notes_root.iterdir(), key=lambda p: p.name.lower()):
        if not folder.is_dir() or folder.name.startswith(("_", ".")):
            continue
        note = folder / "note.md"
        if not note.is_file():
            continue
        meta = _note_meta(note)
        notes.append({"folder": folder, "note": note, "meta": meta})
    result["total"] = len(notes)

    for item in notes:
        folder = item["folder"]
        meta = item["meta"]
        record_id = doi_map.get(meta.get("doi")) if meta.get("doi") else None
        bound=next((r for r in rows if r["note_path"]==str(folder)),None)
        if bound and not record_id and not meta.get("doi") and bound["title_key"]==title_key(meta.get("title")):
            record_id=bound["id"]
        if record_id is None and not meta.get("doi") and meta.get("title"):
            key = title_key(meta["title"])
            record_id = title_map.get(key)
            if record_id is None:
                record_id = _best_title_match(key, meta.get("year"), candidates)
        if record_id is None or record_id in linked_records:
            result["unmatched"].append({
                "folder": folder.name,
                "path": str(folder),
                "title": meta.get("title") or "",
                "doi": meta.get("doi") or "",
            })
            continue
        current = next((r for r in rows if r["id"] == record_id), None)
        existing = (current or {}).get("note_path") or ""
        if existing and existing != str(folder) and (Path(existing) / "note.md").is_file():
            result["unmatched"].append({
                "folder": folder.name,
                "path": str(folder),
                "title": meta.get("title") or "",
                "doi": meta.get("doi") or "",
            })
            continue
        linked = _set_note_fields(conn, record_id, folder, meta)
        if linked:
            linked_records.add(record_id)
            result["matched"].append(linked)

    # 笔记文件夹被删除/改名后，清掉失效关联
    for row in rows:
        path = (row.get("note_path") or "").strip()
        if path and not (Path(path) / "note.md").is_file() and not (Path(path) / ".without-figures").is_file():
            conn.execute(
                "UPDATE records SET note_folder = '', note_path = '', reading_status = '', note_mtime = '', "
                "updated_at = ? WHERE id = ?",
                (now_iso(), row["id"]),
            )
            result["cleared"] += 1
    conn.commit()
    return result


def link_note(conn: sqlite3.Connection, record_id: int, folder_path: str | Path) -> dict[str, Any]:
    folder = Path(str(folder_path))
    if folder.name == "note.md":
        folder = folder.parent
    if not (folder / "note.md").is_file():
        raise ValueError("这个文件夹里没有 note.md")
    meta = _note_meta(folder / "note.md")
    if folder.resolve().parent != BASE_DIR.parent/"notes":raise ValueError("请先复制到新库 notes 文件夹")
    linked = _set_note_fields(conn, record_id, folder.resolve(), meta)
    if not linked:
        raise ValueError("关联失败")
    conn.commit()
    return linked


def create_note(conn: sqlite3.Connection, record_id: int) -> dict[str, Any]:
    import study
    with conn:
        return study.create(conn,record_id)


def open_note(conn: sqlite3.Connection, record_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT note_path FROM records WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        raise ValueError("记录不存在")
    folder = Path(row["note_path"] or "")
    note = folder / "note.md"
    if not note.is_file():
        raise ValueError("这篇还没有关联笔记")
    try:
        os.startfile(str(note))
    except OSError as exc:
        raise ValueError(f"打开笔记失败：{exc}") from exc
    return {"path": str(note)}


# ---------------------------------------------------------------- PDF 对账
def link_pdf_file(conn: sqlite3.Connection, path: str | Path) -> dict[str, Any]:
    """浏览器下载完成后调用：直接读这个 PDF 的 DOI/标题并入库（不用手动扫描）。"""
    pdf = Path(str(path))
    if not pdf.is_file():
        return {"matched": False, "error": "文件不存在"}
    doi, hint = extract_pdf_doi(pdf)
    try:
        record = verified_candidate(conn, pdf, doi)
        record_id = record["id"]
    except (OSError, RuntimeError, ValueError) as exc:
        return {"matched": False, "doi": doi, "title_hint": hint, "error": str(exc)[:120]}
    existing = (record["pdf_path"] or "").strip()
    if existing and existing != str(pdf) and Path(existing).is_file():
        from acquisition.identity import fingerprint
        if fingerprint(pdf) != fingerprint(Path(existing)):
            return {"matched":False,"id":record_id,"error":"同 DOI 的不同文件，保留待比对"}
        return {"matched": True, "id": record_id, "title": record["title"], "path": existing, "kept": True, "renamed": False}
    linked = update_record(conn, record_id, {"status":"downloaded", "pdf_path":str(pdf)})
    final = Path(linked["pdf_path"])
    return {
        "matched": True,
        "id": record_id,
        "title": record["title"],
        "path": str(final),
        "doi": doi,
        "renamed": str(final) != str(pdf),
    }


# ---------------------------------------------------------------- 导入 / 导出
CSV_HEADER_MAP = {alias.lower(): field for field, aliases in FIELD_ALIASES.items() for alias in aliases}
EXPORT_COLUMNS = [
    ("id", "ID"), ("status", "状态"), ("title", "标题"), ("authors", "作者"), ("journal", "期刊"),
    ("journal_abbr", "期刊缩写"), ("year", "年份"), ("volume", "卷"), ("issue", "期"),
    ("pages", "页码"), ("doi", "DOI"), ("pmid", "PMID"), ("issn", "ISSN"), ("publisher", "出版商"),
    ("doc_type", "文献类型"), ("if_value", "影响因子"), ("jcr_quartile", "JCR分区"),
    ("cas_zone", "中科院分区"), ("citations", "引用次数"), ("wos_id", "WoS入藏号"), ("tags", "标签"), ("notes", "备注"),
    ("keywords", "作者关键词"), ("keywords_plus", "Keywords Plus"), ("research_areas", "研究方向"),
    ("wos_categories", "WoS分类"), ("funding", "基金"), ("language", "语言"), ("references_count", "参考文献数"),
    ("note_folder", "笔记文件夹"), ("reading_status", "阅读状态"), ("note_mtime", "笔记更新时间"),
    ("pdf_path", "PDF路径"), ("added_at", "收录时间"), ("downloaded_at", "下载时间"),
]


def _read_table(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        wb.close()
        if not rows:
            return []
        header = [clean_text(h) for h in rows[0]]
        return [dict(zip(header, row)) for row in rows[1:] if any(row)]
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if suffix in (".tsv", ".txt") and "\t" in text.splitlines()[0]:
        reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    elif suffix == ".json":
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("records") or data.get("items") or [data]
        return [dict(item) for item in data]
    else:
        try:
            dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t")
        except Exception:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    return [dict(row) for row in reader]


def import_file(conn: sqlite3.Connection, path: Path) -> dict[str, Any]:
    rows = _read_table(path)
    created = updated = skipped = 0
    for raw in rows:
        mapped: dict[str, Any] = {}
        for key, value in raw.items():
            if key is None:
                continue
            field = CSV_HEADER_MAP.get(clean_text(key).lower())
            if field:
                mapped[field] = value
        if not mapped.get("title") and not mapped.get("doi"):
            skipped += 1
            continue
        try:
            _id, was_created = upsert_record(conn, mapped)
            created += 1 if was_created else 0
            updated += 0 if was_created else 1
        except Exception:
            skipped += 1
    conn.commit()
    return {"file": str(path), "rows": len(rows), "created": created, "updated": updated, "skipped": skipped}


def export_csv(conn: sqlite3.Connection, out: Path | None = None, status: str = "") -> str:
    total, rows = list_records(conn, status=status, limit=500, offset=0, order="added_desc")
    if total > 500:
        rows = [dict(r) for r in conn.execute("SELECT * FROM records ORDER BY added_at DESC")]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([label for _key, label in EXPORT_COLUMNS])
    for row in rows:
        writer.writerow([row.get(key, "") for key, _label in EXPORT_COLUMNS])
    text = buffer.getvalue()
    if out:
        out.write_text(text, encoding="utf-8-sig")
    return text


def export_ris(conn: sqlite3.Connection, status: str = "") -> str:
    where, params = ("WHERE status = ?", [status]) if status in STATUSES else ("", [])
    rows = conn.execute(f"SELECT * FROM records {where} ORDER BY added_at DESC", params).fetchall()
    blocks = []
    for row in rows:
        lines = ["TY  - JOUR" if (row["doc_type"] or "").lower() in ("journal article", "article", "") else "TY  - GEN"]
        if row["title"]:
            lines.append(f"TI  - {row['title']}")
        for author in [a for a in (row["authors"] or "").split(";") if a.strip()]:
            lines.append(f"AU  - {author.strip()}")
        if row["journal"]:
            lines.append(f"JO  - {row['journal']}")
        if row["year"]:
            lines.append(f"PY  - {row['year']}")
        for tag, key in (("VL", "volume"), ("IS", "issue"), ("SP", "pages"), ("SN", "issn"), ("DO", "doi")):
            if row[key]:
                lines.append(f"{tag}  - {row[key]}")
        if row["abstract"]:
            lines.append(f"AB  - {row['abstract'][:4000]}")
        for kw in [k for k in (row["keywords"] or "").split(";") if k.strip()]:
            lines.append(f"KW  - {kw.strip()}")
        if row["doi"]:
            lines.append(f"UR  - https://doi.org/{row['doi']}")
        if row["notes"]:
            lines.append(f"N1  - {row['notes']}")
        lines.append("ER  - ")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def export_json(conn: sqlite3.Connection) -> str:
    rows = [dict(r) for r in conn.execute("SELECT * FROM records ORDER BY id")]
    return json.dumps({"exported_at": now_iso(), "records": rows}, ensure_ascii=False, indent=2)


def copy_missing(conn: sqlite3.Connection) -> str:
    rows = conn.execute(
        "SELECT title, authors, journal, year, doi FROM records WHERE status = 'todo' ORDER BY added_at"
    ).fetchall()
    lines = []
    for row in rows:
        doi = f"  https://doi.org/{row['doi']}" if row["doi"] else ""
        lines.append(f"- {row['title']} ({row['journal'] or '?'}, {row['year'] or '?'}){doi}")
    return "\n".join(lines)


# ---------------------------------------------------------------- Crossref 补全
# ---------------------------------------------------------------- Crossref / OpenAlex 补全
def refresh_citations(conn: sqlite3.Connection, limit: int = 100, stale_days: int = 0) -> dict[str, Any]:
    """用 OpenAlex 批量更新引用次数（不需要 WoS 登录）。"""
    import urllib.parse
    import urllib.request

    where = "doi IS NOT NULL AND doi <> ''"
    params: list[Any] = []
    if stale_days > 0:
        cutoff = (datetime.now() - timedelta(days=stale_days)).strftime("%Y-%m-%d %H:%M:%S")
        where += " AND (citations_at IS NULL OR citations_at < ?)"
        params.append(cutoff)
    rows = conn.execute(
        f"SELECT id, doi FROM records WHERE {where} "
        "ORDER BY citations_at IS NULL DESC, citations_at ASC LIMIT ?",
        params + [limit],
    ).fetchall()
    by_doi: dict[str, int] = {}
    for row in rows:
        doi = normalize_doi(row["doi"])
        if doi:
            by_doi[doi] = int(row["id"])
    if not by_doi:
        return {"checked": 0, "updated": 0, "failed": 0}

    updated = 0
    failed = 0
    items = list(by_doi.items())
    for start in range(0, len(items), 40):
        chunk = items[start:start + 40]
        flt = "|".join(doi for doi, _ in chunk)
        query = urllib.parse.urlencode(
            {"filter": f"doi:{flt}", "per-page": 50, "select": "doi,cited_by_count", "mailto": "wos-ledger@local"}
        )
        req = urllib.request.Request(
            f"https://api.openalex.org/works?{query}",
            headers={"User-Agent": "WosLedger/1.0 (personal library)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception:
            failed += len(chunk)
            continue
        found: set[int] = set()
        for work in payload.get("results", []):
            record_id = by_doi.get(normalize_doi(work.get("doi", "")))
            if record_id is None:
                continue
            count = int(work.get("cited_by_count") or 0)
            conn.execute(
                "insert or ignore into metrics values(?,?,?,?,?)",
                (record_id,"OpenAlex",now_iso(),count,now_iso()),
            )
            found.add(record_id)
            updated += 1
        failed += len(chunk) - len(found)
        conn.commit()
        time.sleep(0.35)
    return {"checked": len(items), "updated": updated, "failed": failed}


def enrich_records(conn: sqlite3.Connection, limit: int = 20, only_missing_doi: bool = True) -> dict[str, Any]:
    import urllib.parse
    import urllib.request

    where = "WHERE status != 'skipped'"
    if only_missing_doi:
        where += " AND (doi IS NULL OR doi = '')"
    rows = conn.execute(f"SELECT * FROM records {where} AND title <> '' ORDER BY id LIMIT ?", (limit,)).fetchall()
    filled, failed = [], []
    for row in rows:
        query = urllib.parse.urlencode(
            {
                "query.bibliographic": row["title"],
                "rows": 1,
                "select": "DOI,title,author,container-title,ISSN,published,volume,issue,page,publisher,type",
            }
        )
        req = urllib.request.Request(
            f"https://api.crossref.org/works?{query}",
            headers={"User-Agent": "WosLedger/1.0 (local personal library)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            items = payload.get("message", {}).get("items", [])
            if not items:
                failed.append({"id": row["id"], "reason": "no result"})
                continue
            item = items[0]
            cr_title = clean_text((item.get("title") or [""])[0])
            score = difflib.SequenceMatcher(None, title_key(row["title"]), title_key(cr_title)).ratio()
            if score < 0.85:
                failed.append({"id": row["id"], "reason": f"title mismatch {score:.2f}"})
                continue
            patch: dict[str, Any] = {"doi": item.get("DOI", "")}
            if not row["journal"] and item.get("container-title"):
                patch["journal"] = item["container-title"][0]
            if not row["issn"] and item.get("ISSN"):
                patch["issn"] = item["ISSN"][0]
            if not row["publisher"] and item.get("publisher"):
                patch["publisher"] = item["publisher"]
            if not row["volume"] and item.get("volume"):
                patch["volume"] = item["volume"]
            if not row["issue"] and item.get("issue"):
                patch["issue"] = item["issue"]
            if not row["pages"] and item.get("page"):
                patch["pages"] = item["page"]
            if not row["year"]:
                parts = (item.get("published") or {}).get("date-parts") or [[None]]
                patch["year"] = parts[0][0]
            if not row["authors"] and item.get("author"):
                names = []
                for author in item["author"]:
                    name = f"{author.get('family', '')}, {author.get('given', '')}".strip(", ")
                    if name:
                        names.append(name)
                patch["authors"] = "; ".join(names)
            update_record(conn, int(row["id"]), patch)
            filled.append({"id": row["id"], "doi": patch.get("doi")})
        except Exception as exc:  # 网络异常不阻断
            failed.append({"id": row["id"], "reason": str(exc)[:120]})
    return {"checked": len(rows), "filled": filled, "failed": failed}


# ---------------------------------------------------------------- CLI
def _print(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    try:
        if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="文献台账 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="初始化数据库")
    p_add = sub.add_parser("add", help="新增/合并记录（JSON 参数或 --file）")
    p_add.add_argument("json", nargs="?", help="记录 JSON 字符串")
    p_add.add_argument("--file", help="包含 JSON / CSV / XLSX 的文件路径")
    p_list = sub.add_parser("list", help="列出记录")
    p_list.add_argument("--status", default="")
    p_list.add_argument("--q", default="")
    p_list.add_argument("--limit", type=int, default=50)
    p_list.add_argument("--offset", type=int, default=0)
    p_list.add_argument("--json", action="store_true")
    sub.add_parser("stats", help="统计")
    p_scan = sub.add_parser("scan", help="扫描 PDF 目录并标记已下载")
    p_scan.add_argument("--root", action="append", help="PDF 目录，可多次指定")
    p_import = sub.add_parser("import", help="导入 CSV/XLSX/JSON")
    p_import.add_argument("file")
    p_export = sub.add_parser("export", help="导出")
    p_export.add_argument("--format", choices=["csv", "ris", "json"], default="csv")
    p_export.add_argument("--out")
    p_enrich = sub.add_parser("enrich", help="用 Crossref 补全 DOI 等元数据")
    p_enrich.add_argument("--limit", type=int, default=10)
    p_cite = sub.add_parser("citations", help="用 OpenAlex 更新引用次数")
    p_cite.add_argument("--limit", type=int, default=50)
    p_cite.add_argument("--days", type=int, default=0)
    sub.add_parser("missing", help="输出待下载清单（Markdown）")

    args = parser.parse_args(argv)
    if args.cmd == "init":
        conn = connect()
        _print({"db": str(DB_PATH), "ok": True})
        return 0
    conn = connect()
    if args.cmd == "add":
        items: list[dict[str, Any]] = []
        if args.file:
            result = import_file(conn, Path(args.file))
            _print(result)
            return 0
        if args.json:
            data = json.loads(args.json)
            items = data if isinstance(data, list) else data.get("records", [data])
        created = updated = 0
        ids = []
        for item in items:
            rid, was_created = upsert_record(conn, item)
            ids.append(rid)
            created += 1 if was_created else 0
            updated += 0 if was_created else 1
        _print({"created": created, "updated": updated, "ids": ids})
        return 0
    if args.cmd == "list":
        total, rows = list_records(conn, status=args.status, query=args.q, limit=args.limit, offset=args.offset)
        if args.json:
            _print({"total": total, "items": rows})
        else:
            for row in rows:
                print(f"[{row['id']:>4}] {STATUS_LABELS.get(row['status'], row['status']):<6} "
                      f"{(row['year'] or '????')} | {(row['journal'] or '')[:32]:<32} | {row['title'][:80]}")
            print(f"-- 共 {total} 条")
        return 0
    if args.cmd == "stats":
        _print(stats(conn))
        return 0
    if args.cmd == "scan":
        result = scan_pdfs(conn, roots=args.root)
        _print({k: result[k] for k in ("roots", "scanned", "unmatched_count", "duration_sec")})
        _print({"matched": [m["title"] for m in result["matched"]][:30]})
        return 0
    if args.cmd == "import":
        _print(import_file(conn, Path(args.file)))
        return 0
    if args.cmd == "export":
        if args.format == "csv":
            text = export_csv(conn)
        elif args.format == "ris":
            text = export_ris(conn)
        else:
            text = export_json(conn)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8-sig" if args.format == "csv" else "utf-8")
            _print({"out": args.out, "bytes": len(text.encode("utf-8"))})
        else:
            sys.stdout.write(text)
        return 0
    if args.cmd == "enrich":
        _print(enrich_records(conn, limit=args.limit))
        return 0
    if args.cmd == "citations":
        _print(refresh_citations(conn, limit=args.limit, stale_days=args.days))
        return 0
    if args.cmd == "missing":
        print(copy_missing(conn))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
