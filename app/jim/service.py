# -*- coding: utf-8 -*-
"""Journal ranking snapshots, matching and local verification.

The bundled source is ShowJCR's public snapshot of JCR, the 2025 CAS table and
the 2026 new-rising table. It is third-party reference data, not an official
live service. Rankings never participate in the citation score.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import ledger

ROOT = Path(__file__).resolve().parents[2]
IMPORT_DIR = ROOT / "imports" / "journal-rankings"
SOURCE_NAME = "ShowJCR"
REPOSITORY = "https://github.com/hitfyd/ShowJCR"
REPOSITORY_DIR = "中科院分区表及JCR原始数据文件"
CATALOGUE_URL = (
    "https://api.github.com/repos/hitfyd/ShowJCR/contents/"
    + urllib.parse.quote(REPOSITORY_DIR)
    + "?ref=master"
)
SYSTEMS = ("JCR", "CAS", "XR")
SYSTEM_NAMES = {"JCR": "JCR", "CAS": "中科院", "XR": "新锐"}
SYSTEM_FIELDS = {
    "JCR": ("jcr_quartile", "jcr_status", "jcr_year", "jcr_details", "jcr_top", "jcr_warning"),
    "CAS": ("cas_zone", "cas_status", "cas_year", "cas_details", "cas_top", "cas_warning"),
    "XR": ("xr_zone", "xr_status", "xr_year", "xr_details", "xr_top", "xr_warning"),
}
NONE = "NONE"
NONE_MARKERS = {"N/A", "NA", "NONE", "无分区", "未分区", "无", "查询不到"}
VALID_ZONES = {
    "JCR": {f"Q{i}" for i in range(1, 5)},
    "CAS": {f"{i}区" for i in range(1, 5)},
    "XR": {f"{i}区" for i in range(1, 5)},
}
ISSUE_LABELS = {
    "conflict": "同键多值",
    "invalid-zone": "无效分区",
    "invalid-issn": "ISSN 校验位",
    "duplicate-identifier": "标识重复",
    "duplicate-name": "同名多候选",
    "missing-identifier": "缺少 ISSN",
    "missing-source": "来源缺失",
    "marker-conflict": "标记不一致",
}


def now() -> str:
    return datetime.now().isoformat(" ", timespec="seconds")


def _clean(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\ufeff", "")).strip()


def _year(filename: str, system: str) -> int:
    match = {
        "JCR": re.search(r"^JCR(\d{4})-", filename),
        "CAS": re.search(r"^FQBJCR(\d{4})-", filename),
        "XR": re.search(r"^XR(\d{4})-", filename),
    }[system]
    if not match:
        raise ValueError("文件名不含数据版本")
    return int(match.group(1))


def detect_system(filename: str) -> str | None:
    for system, pattern in (
        ("JCR", r"^JCR\d{4}-.*\.csv$"),
        ("CAS", r"^FQBJCR\d{4}-.*\.csv$"),
        ("XR", r"^XR\d{4}-.*\.csv$"),
    ):
        if re.match(pattern, Path(filename).name, re.I):
            return system
    return None


def normalize_issn(value) -> str:
    text = str(value or "").strip().upper().replace("–", "-")
    if not text or text in NONE_MARKERS or text == "-":
        return ""
    compact = re.sub(r"[^0-9X]", "", text)
    if re.fullmatch(r"\d{7}[\dX]", compact):
        return compact[:4] + "-" + compact[4:]
    return ""


def valid_issn(value) -> bool:
    text = normalize_issn(value)
    if not text:
        return False
    compact = text.replace("-", "")
    total = sum((8 - i) * int(ch) for i, ch in enumerate(compact[:7]))
    remainder = (11 - total % 11) % 11
    expected = "X" if remainder == 10 else str(remainder)
    return compact[-1] == expected


def split_identifiers(value) -> list[str]:
    """Extract ISSN/eISSN pairs such as ``1234-5678/1234-567X``."""
    text = str(value or "").strip().upper()
    if not text or text in NONE_MARKERS:
        return []
    result = []
    for token in re.split(r"[/,;|\s]+", text):
        token = token.strip()
        if not token or token in NONE_MARKERS:
            continue
        normalized = normalize_issn(token)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def normalize_zone(system: str, value) -> str:
    text = _clean(value).upper()
    if not text:
        return ""
    if text in NONE_MARKERS:
        return NONE
    if system == "JCR":
        match = re.fullmatch(r"Q?\s*([1-4])", text)
        return "Q" + match.group(1) if match else text
    match = re.match(r"^([1-4])\s*(?:区)?(?:\s*\[.*)?$", text)
    return match.group(1) + "区" if match else text


def _is_valid(system: str, zone: str) -> bool:
    return zone in VALID_ZONES[system]


def zone_label(zone: str) -> str:
    if zone == NONE:
        return "无分区"
    return zone or "未录入"


def _top(value) -> int:
    return int(str(value or "").strip().lower() in {"是", "top", "1", "true", "yes", "y"})


def _warning(value) -> str:
    text = _clean(value)
    return "" if text in {"", "-", "—", "－", "否"} else text


def read_rows(raw: bytes) -> list[dict]:
    text = None
    for encoding in ("utf-8-sig", "gb18030", "gbk"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("分区文件不是可识别的 UTF-8 或 GB18030 文本")
    return [
        {str(key or "").strip().lstrip("\ufeff"): value for key, value in row.items()}
        for row in csv.DictReader(io.StringIO(text))
    ]


def _validate_rows(system: str, rows: list[dict], filename: str) -> None:
    if not rows:
        raise ValueError("分区文件没有数据行")
    headers = set(rows[0])
    required = {
        "JCR": {"Journal", "ISSN", "EISSN", "Category_1"},
        "CAS": {"Journal", "ISSN/EISSN", "大类", "大类分区", "Top"},
        "XR": {"Journal", "ISSN", "EISSN", "大类中文名", "大类英文名", "大类新锐分区", "小类1新锐分区"},
    }[system]
    missing = sorted(required - headers)
    if missing:
        raise ValueError("分区文件表头不匹配，缺少字段：" + "、".join(missing))
    if system == "JCR" and not any(re.fullmatch(r"IF Quartile\(\d{4}\)_1", key) for key in headers):
        raise ValueError("JCR 文件缺少 IF Quartile 字段")


def _quartile_key(row: dict, index: int) -> str | None:
    for key in row:
        if re.fullmatch(rf"IF Quartile\(\d{{4}}\)_{index}", key):
            return key
    return None


def observations(system: str, row: dict):
    """Yield (category_type, category, zone, top, warning) from one source row."""
    if system == "JCR":
        for index in range(1, 7):
            category = _clean(row.get(f"Category_{index}"))
            key = _quartile_key(row, index)
            zone = normalize_zone("JCR", row.get(key)) if key else ""
            if not category and not zone:
                continue
            yield "jcr", category or "未分类", zone, 0, ""
        return

    if system == "CAS":
        top = _top(row.get("Top"))
        category = _clean(row.get("大类"))
        zone = normalize_zone("CAS", row.get("大类分区"))
        if category or zone:
            yield "major", category or "未分类", zone, top, ""
        for index in range(1, 7):
            category = _clean(row.get(f"小类{index}"))
            zone = normalize_zone("CAS", row.get(f"小类{index}分区"))
            if category or zone:
                yield "minor", category or "未分类", zone, 0, ""
        return

    warning = _warning(row.get("预警标记"))
    for suffix, top_key in (("", "Top"), ("2", "大类2Top")):
        english = _clean(row.get(f"大类{suffix}英文名"))
        chinese = _clean(row.get(f"大类{suffix}中文名"))
        category = chinese or english
        zone = normalize_zone("XR", row.get(f"大类{suffix}新锐分区"))
        if category or zone:
            yield "major", category or "未分类", zone, _top(row.get(top_key)), warning
    for index in range(1, 7):
        english = _clean(row.get(f"小类{index}英文名"))
        chinese = _clean(row.get(f"小类{index}中文名"))
        category = chinese or english
        zone = normalize_zone("XR", row.get(f"小类{index}新锐分区"))
        if category or zone:
            yield "minor", category or "未分类", zone, 0, warning


def _source_identifiers(system: str, row: dict) -> tuple[list[str], str, str]:
    if system == "JCR":
        primary = split_identifiers(row.get("ISSN"))
        electronic = split_identifiers(row.get("EISSN"))
        return list(dict.fromkeys(primary + electronic)), (primary[0] if primary else ""), (
            electronic[0] if electronic else ""
        )
    if system == "CAS":
        ids = split_identifiers(row.get("ISSN/EISSN"))
        return ids, (ids[0] if ids else ""), (ids[1] if len(ids) > 1 else "")
    primary = split_identifiers(row.get("ISSN"))
    electronic = split_identifiers(row.get("EISSN"))
    return list(dict.fromkeys(primary + electronic)), (primary[0] if primary else ""), (
        electronic[0] if electronic else ""
    )


class JournalStore:
    """Identity index kept in memory during one import."""

    def __init__(self, db):
        self.db = db
        self.entries: dict[str, dict] = {}
        self.by_id: dict[str, set[str]] = defaultdict(set)
        self.by_name: dict[str, set[str]] = defaultdict(set)
        for row in db.execute(
            "select journal_key,name,name_key,issn,eissn from journals"
        ):
            self._remember(dict(row))

    def _remember(self, entry: dict) -> None:
        key = entry["journal_key"]
        self.entries[key] = entry
        for ident in (normalize_issn(entry.get("issn")), normalize_issn(entry.get("eissn"))):
            if ident:
                self.by_id[ident].add(key)
        if entry.get("name_key"):
            self.by_name[entry["name_key"]].add(key)

    def _add_identifier(self, key: str, ident: str) -> None:
        if ident:
            self.by_id[ident].add(key)

    def _create(self, name: str, name_key: str, primary: str, electronic: str, timestamp: str) -> str:
        key = ("issn:" + (primary or electronic)) if (primary or electronic) else (
            "name:" + hashlib.sha1(name_key.encode("utf8")).hexdigest()[:16]
        )
        base = key
        n = 2
        while key in self.entries:
            key = f"{base}-{n}"
            n += 1
        entry = {
            "journal_key": key,
            "name": name,
            "name_key": name_key,
            "issn": primary,
            "eissn": electronic,
        }
        self.db.execute(
            "insert into journals(journal_key,name,name_key,issn,eissn,created_at,updated_at) "
            "values(?,?,?,?,?,?,?)",
            (key, name, name_key, primary, electronic, timestamp, timestamp),
        )
        self._remember(entry)
        return key

    def find_or_create(
        self, name: str, ids: list[str], primary: str, electronic: str
    ) -> tuple[str | None, str]:
        name = _clean(name) or "未命名期刊"
        name_key = ledger.title_key(name)
        matches: set[str] = set()
        for ident in ids:
            matches.update(self.by_id.get(ident, set()))
        if len(matches) > 1:
            return None, "同一组 ISSN 对应多本期刊：" + "、".join(sorted(matches))
        if not matches and not ids:
            named = self.by_name.get(name_key, set())
            if len(named) > 1:
                return None, "同名期刊有多个候选：" + name
            matches.update(named)
        timestamp = now()
        if matches:
            key = next(iter(matches))
            entry = self.entries[key]
            changed = False
            if not entry.get("issn") and primary:
                entry["issn"] = primary
                changed = True
            if not entry.get("eissn") and electronic:
                entry["eissn"] = electronic
                changed = True
            if changed:
                self.db.execute(
                    "update journals set issn=?,eissn=?,updated_at=? where journal_key=?",
                    (entry["issn"], entry["eissn"], timestamp, key),
                )
            else:
                self.db.execute(
                    "update journals set updated_at=? where journal_key=?", (timestamp, key)
                )
            for ident in (primary, electronic):
                self._add_identifier(key, ident)
            return key, ""
        return self._create(name, name_key, primary, electronic, timestamp), ""


def import_rows(
    db,
    rows: list[dict],
    system: str,
    edition: str,
    filename: str,
    source: str = SOURCE_NAME,
    url: str = "",
) -> dict:
    """Atomically replace one source/system/edition snapshot in the current transaction."""
    _validate_rows(system, rows, filename)
    timestamp = now()
    store = JournalStore(db)
    db.execute(
        "delete from journal_rankings where system=? and source=? and edition=?",
        (system, source, edition),
    )
    inserted = 0
    skipped: list[str] = []
    for row in rows:
        name = _clean(row.get("Journal") or row.get("刊名"))
        ids, primary, electronic = _source_identifiers(system, row)
        key, warning = store.find_or_create(name, ids, primary, electronic)
        if not key:
            skipped.append(warning)
            continue
        for category_type, category, zone, top, warning in observations(system, row):
            cursor = db.execute(
                "insert or ignore into journal_rankings("
                "journal_key,system,edition,category_type,category,zone,top,warning,source,imported_at"
                ") values(?,?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    system,
                    str(edition),
                    category_type,
                    category,
                    zone,
                    top,
                    warning,
                    source,
                    timestamp,
                ),
            )
            inserted += 1 if cursor.rowcount else 0
    notes = f"写入分区记录 {inserted} 条；跳过期刊 {len(skipped)} 行"
    if skipped:
        notes += "。" + "；".join(skipped[:3])
    db.execute(
        "insert into journal_rank_sources("
        "system,source,edition,url,sha256,imported_at,rows,notes,source_type,last_checked_at)"
        " values(?,?,?,?,?,?,?,?,?,?) "
        "on conflict(system,source,edition) do update set "
        "url=CASE WHEN excluded.url<>'' THEN excluded.url ELSE journal_rank_sources.url END,"
        "sha256=excluded.sha256,"
        "imported_at=excluded.imported_at,rows=excluded.rows,notes=excluded.notes,"
        "source_type=excluded.source_type,last_checked_at=excluded.last_checked_at",
        (
            system,
            source,
            str(edition),
            url,
            hashlib.sha256(_rows_bytes(rows)).hexdigest(),
            timestamp,
            len(rows),
            notes,
            "public_snapshot",
            timestamp,
        ),
    )
    from . import model

    model.rebuild_models(db, system=system, edition=str(edition))
    return {
        "system": system,
        "edition": str(edition),
        "rows": len(rows),
        "inserted": inserted,
        "skipped": len(skipped),
        "notes": notes,
    }


def _rows_bytes(rows: list[dict]) -> bytes:
    """Stable representation for synthetic imports that have no original payload."""
    output = io.StringIO()
    if rows:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return output.getvalue().encode("utf8")


def import_path(
    db,
    path: str | Path,
    system: str | None = None,
    edition: str | None = None,
    source: str = SOURCE_NAME,
    url: str = "",
) -> dict:
    path = Path(path)
    system = system or detect_system(path.name)
    if system not in SYSTEMS:
        raise ValueError("无法识别分区文件类型")
    raw = path.read_bytes()
    rows = read_rows(raw)
    resolved_edition = str(edition or _year(path.name, system))
    _validate_rows(system, rows, path.name)
    timestamp = now()
    # Parse and validate before touching the current source snapshot.
    store = JournalStore(db)
    plan = []
    for row in rows:
        name = _clean(row.get("Journal") or row.get("刊名"))
        ids, primary, electronic = _source_identifiers(system, row)
        key, warning = store.find_or_create(name, ids, primary, electronic)
        plan.append((row, key, warning))
    db.execute(
        "delete from journal_rankings where system=? and source=? and edition=?",
        (system, source, resolved_edition),
    )
    inserted = 0
    skipped: list[str] = []
    for row, key, warning in plan:
        if not key:
            skipped.append(warning)
            continue
        for category_type, category, zone, top, warning in observations(system, row):
            cursor = db.execute(
                "insert or ignore into journal_rankings("
                "journal_key,system,edition,category_type,category,zone,top,warning,source,imported_at"
                ") values(?,?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    system,
                    resolved_edition,
                    category_type,
                    category,
                    zone,
                    top,
                    warning,
                    source,
                    timestamp,
                ),
            )
            inserted += 1 if cursor.rowcount else 0
    notes = f"写入分区记录 {inserted} 条；跳过期刊 {len(skipped)} 行"
    if skipped:
        notes += "。" + "；".join(skipped[:3])
    db.execute(
        "insert into journal_rank_sources("
        "system,source,edition,url,sha256,imported_at,rows,notes,source_type,last_checked_at)"
        " values(?,?,?,?,?,?,?,?,?,?) "
        "on conflict(system,source,edition) do update set "
        "url=CASE WHEN excluded.url<>'' THEN excluded.url ELSE journal_rank_sources.url END,"
        "sha256=excluded.sha256,"
        "imported_at=excluded.imported_at,rows=excluded.rows,notes=excluded.notes,"
        "source_type=excluded.source_type,last_checked_at=excluded.last_checked_at",
        (
            system,
            source,
            resolved_edition,
            url,
            hashlib.sha256(raw).hexdigest(),
            timestamp,
            len(rows),
            notes,
            "public_snapshot",
            timestamp,
        ),
    )
    from . import model

    model.rebuild_models(db, system=system, edition=resolved_edition)
    return {
        "system": system,
        "edition": resolved_edition,
        "rows": len(rows),
        "inserted": inserted,
        "skipped": len(skipped),
        "notes": notes,
    }


def _latest_editions(db) -> dict[str, str]:
    return {
        system: edition
        for system, edition in db.execute(
            "select system,max(edition) from journal_rankings group by system"
        )
    }


def _journal_index(db):
    journals = {}
    by_id: dict[str, set[str]] = defaultdict(set)
    by_name: dict[str, set[str]] = defaultdict(set)
    for row in db.execute(
        "select journal_key,name,name_key,issn,eissn from journals"
    ):
        item = dict(row)
        journals[item["journal_key"]] = item
        for ident in (normalize_issn(item.get("issn")), normalize_issn(item.get("eissn"))):
            if ident:
                by_id[ident].add(item["journal_key"])
        if item.get("name_key"):
            by_name[item["name_key"]].add(item["journal_key"])
    return journals, by_id, by_name


def _match_records(db, records) -> tuple[dict[int, str], set[int], dict[int, list[str]]]:
    _, by_id, by_name = _journal_index(db)
    matched: dict[int, str] = {}
    ambiguous: set[int] = set()
    reasons: dict[int, list[str]] = {}
    for rec in records:
        ids = split_identifiers(rec.get("issn"))
        candidates: set[str] = set()
        for ident in ids:
            candidates.update(by_id.get(ident, set()))
        if len(candidates) == 1:
            matched[rec["id"]] = next(iter(candidates))
            continue
        if len(candidates) > 1:
            ambiguous.add(rec["id"])
            reasons[rec["id"]] = ["ISSN 对应多个期刊候选：" + "、".join(sorted(candidates))]
            continue
        if ids:
            continue
        name = ledger.title_key(rec.get("journal"))
        named = by_name.get(name, set()) if name else set()
        if len(named) == 1:
            matched[rec["id"]] = next(iter(named))
        elif len(named) > 1:
            ambiguous.add(rec["id"])
            reasons[rec["id"]] = ["同名期刊有多个候选：" + "、".join(sorted(named))]
    return matched, ambiguous, reasons


def _ranking_rows(db, keys: set[str], latest: dict[str, str]) -> dict[str, dict[str, list[dict]]]:
    result: dict[str, dict[str, list[dict]]] = {system: defaultdict(list) for system in latest}
    ordered = sorted(keys)
    for system, edition in latest.items():
        for start in range(0, len(ordered), 800):
            chunk = ordered[start : start + 800]
            marks = ",".join("?" for _ in chunk)
            rows = db.execute(
                "select journal_key,category_type,category,zone,top,warning,source,edition "
                f"from journal_rankings where system=? and edition=? and journal_key in ({marks}) "
                "order by category_type,category,zone,source",
                (system, edition, *chunk),
            )
            for row in rows:
                result[system][row["journal_key"]].append(dict(row))
    return result


def _rank(value: str) -> int:
    match = re.search(r"[1-4]", value or "")
    return int(match.group()) if match else 9


def _one_system(system: str, rows: list[dict], edition: str) -> dict:
    details = []
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        groups[(row["category_type"], row["category"])].append(row)
        details.append(
            {
                "category_type": row["category_type"],
                "category": row["category"],
                "zone": zone_label(row["zone"]),
                "top": bool(row["top"]),
                "warning": row.get("warning") or "",
                "source": row["source"],
                "edition": row["edition"],
            }
        )
    conflict = False
    invalid = False
    conflict_keys = set()
    for key, items in groups.items():
        zones = {item["zone"] for item in items if item["zone"]}
        if len(zones) > 1:
            conflict = True
            conflict_keys.add(key)
        if any(zone and zone != NONE and not _is_valid(system, zone) for zone in zones):
            invalid = True
    for detail in details:
        detail["conflict"] = (detail["category_type"], detail["category"]) in conflict_keys
    top = any(bool(row["top"]) for row in rows)
    warning = "；".join(sorted({row["warning"] for row in rows if row.get("warning")}))
    if conflict or invalid:
        return {
            "state": "pending",
            "value": "待核验",
            "zone": "待核验",
            "top": top,
            "warning": warning,
            "year": edition,
            "details": details,
            "reason": "同一期刊、体系、版本和类别存在冲突或无效分区",
        }
    valid = [row for row in rows if _is_valid(system, row["zone"])]
    none = any(row["zone"] == NONE for row in rows)
    if valid:
        candidates = valid
        if system != "JCR":
            major = [row for row in valid if row["category_type"] == "major"]
            if major:
                candidates = major
        chosen = sorted(candidates, key=lambda row: (_rank(row["zone"]), row["category"]))[0]
        return {
            "state": "confirmed",
            "value": chosen["zone"],
            "zone": chosen["zone"],
            "top": any(bool(row["top"]) for row in candidates if row["zone"] == chosen["zone"]) or top,
            "warning": warning,
            "year": edition,
            "details": details,
            "reason": "",
        }
    if none:
        return {
            "state": "none",
            "value": "无分区",
            "zone": "无分区",
            "top": False,
            "warning": warning,
            "year": edition,
            "details": details,
            "reason": "来源明确标记为无分区",
        }
    return {
        "state": "missing",
        "value": "",
        "zone": "",
        "top": False,
        "warning": warning,
        "year": edition,
        "details": details,
        "reason": "该版本没有该期刊的有效分区记录",
    }


def _legacy(system: str, raw: str) -> dict:
    zone = normalize_zone(system, raw)
    if _is_valid(system, zone):
        return {
            "state": "confirmed",
            "value": zone,
            "zone": zone,
            "top": False,
            "warning": "",
            "year": "",
            "details": [
                {
                    "category_type": "legacy",
                    "category": "历史题录字段",
                    "zone": zone,
                    "top": False,
                    "warning": "",
                    "source": "旧题录字段",
                    "edition": "",
                    "conflict": False,
                }
            ],
            "reason": "",
        }
    if zone == NONE:
        return {
            "state": "none",
            "value": "无分区",
            "zone": "无分区",
            "top": False,
            "warning": "",
            "year": "",
            "details": [],
            "reason": "旧题录明确标记为无分区",
        }
    if zone:
        return {
            "state": "pending",
            "value": "待核验",
            "zone": "待核验",
            "top": False,
            "warning": "",
            "year": "",
            "details": [],
            "reason": "旧题录分区值无法识别",
        }
    return {
        "state": "missing",
        "value": "",
        "zone": "",
        "top": False,
        "warning": "",
        "year": "",
        "details": [],
        "reason": "本地未录入",
    }


def enrich(db, records) -> list[dict]:
    """Attach one display status per system while retaining every category detail."""
    legacy_by_id = {}
    for rec in records:
        legacy_by_id[rec["id"]] = {
            "JCR": rec.get("jcr_quartile") or "",
            "CAS": rec.get("cas_zone") or "",
            "XR": rec.get("new_rising_zone") or "",
        }
        for system, (value_key, status_key, year_key, details_key, top_key, warning_key) in SYSTEM_FIELDS.items():
            rec[value_key] = ""
            rec[status_key] = "missing"
            rec[year_key] = ""
            rec[details_key] = []
            rec[top_key] = False
            rec[warning_key] = ""
            if system == "XR":
                rec["new_rising_zone"] = ""
        rec["rank_identity"] = "missing"
        rec["journal_key"] = ""
    if not records:
        return records
    latest = _latest_editions(db)
    matched, ambiguous, reasons = _match_records(db, records)
    all_rows = _ranking_rows(db, set(matched.values()), latest) if matched and latest else {}
    by_journal = {system: defaultdict(dict) for system in SYSTEMS}
    for system in latest:
        for journal, values in all_rows.get(system, {}).items():
            by_journal[system][journal] = values
    for rec in records:
        rid = rec["id"]
        if rid in ambiguous:
            rec["rank_identity"] = "ambiguous"
            for system, (value_key, status_key, year_key, details_key, top_key, warning_key) in SYSTEM_FIELDS.items():
                rec[value_key] = "待核验"
                if system == "XR":
                    rec["new_rising_zone"] = "待核验"
                rec[status_key] = "pending"
                rec[reason_key(system)] = "；".join(reasons.get(rid, []))
            continue
        journal = matched.get(rid)
        if journal:
            rec["rank_identity"] = "matched"
            rec["journal_key"] = journal
        for system in SYSTEMS:
            value_key, status_key, year_key, details_key, top_key, warning_key = SYSTEM_FIELDS[system]
            rows = by_journal[system].get(journal, []) if journal else []
            if rows:
                result = _one_system(system, rows, latest.get(system, ""))
            else:
                result = _legacy(system, legacy_by_id.get(rid, {}).get(system, ""))
            rec[value_key] = result["value"]
            if system == "XR":
                rec["new_rising_zone"] = result["value"]
            rec[status_key] = result["state"]
            rec[year_key] = result["year"]
            rec[details_key] = result["details"]
            rec[top_key] = bool(result["top"])
            rec[warning_key] = result["warning"]
            rec[reason_key(system)] = result["reason"]
    return records


def reason_key(system: str) -> str:
    return {"JCR": "jcr_note", "CAS": "cas_note", "XR": "xr_note"}[system]


def issues(db) -> list[dict]:
    """Return deterministic checks over identifiers and every stored ranking snapshot."""
    result: list[dict] = []
    journal_names = dict(db.execute("select journal_key,name from journals"))
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    rows = db.execute(
        "select journal_key,system,edition,category_type,category,zone,top,warning,source "
        "from journal_rankings order by system,edition,journal_key,category_type,category,source,zone"
    )
    for row in rows:
        grouped[
            (row["journal_key"], row["system"], row["edition"], row["category_type"], row["category"])
        ].append(dict(row))
        if row["zone"] and row["zone"] != NONE and not _is_valid(row["system"], row["zone"]):
            result.append(
                {
                    "kind": "invalid-zone",
                    "level": "error",
                    "system": row["system"],
                    "edition": row["edition"],
                    "title": "分区值不符合体系规范",
                    "subject": f"{journal_names.get(row['journal_key'], row['journal_key'])} · "
                    f"{SYSTEM_NAMES[row['system']]} {row['edition']} · {row['category']}",
                    "detail": f"分区值“{row['zone']}”不是有效的 "
                    f"{'Q1–Q4' if row['system'] == 'JCR' else '1–4区'}；来源 {row['source']}。",
                }
            )
    for key, items in grouped.items():
        zones = sorted({row["zone"] for row in items if row["zone"]})
        if len(zones) > 1:
            journal_key, system, edition, category_type, category = key
            evidence = "；".join(f"{row['source']}：{zone_label(row['zone'])}" for row in items)
            result.append(
                {
                    "kind": "conflict",
                    "level": "error",
                    "system": system,
                    "edition": edition,
                    "title": "同一期刊、体系、版本和类别存在多个结论",
                    "subject": f"{journal_names.get(journal_key, journal_key)} · {SYSTEM_NAMES[system]} "
                    f"{edition} · {category}",
                    "detail": evidence + "。主徽标将显示“待核验”，不会自动选一个。",
                }
            )
        tops = {bool(row["top"]) for row in items}
        if len(tops) > 1:
            journal_key, system, edition, category_type, category = key
            result.append(
                {
                    "kind": "marker-conflict",
                    "level": "warning",
                    "system": system,
                    "edition": edition,
                    "title": "同一分区键的 Top 标记不一致",
                    "subject": f"{journal_names.get(journal_key, journal_key)} · {SYSTEM_NAMES[system]} "
                    f"{edition} · {category}",
                    "detail": "来源记录中 Top 既有“是”也有“否”，保留分区与来源证据供核对。",
                }
            )
        warnings = {
            row.get("warning") or ""
            for row in items
        }
        if len(warnings) > 1:
            journal_key, system, edition, category_type, category = key
            result.append(
                {
                    "kind": "marker-conflict",
                    "level": "warning",
                    "system": system,
                    "edition": edition,
                    "title": "同一分区键的预警标记不一致",
                    "subject": f"{journal_names.get(journal_key, journal_key)} · {SYSTEM_NAMES[system]} "
                    f"{edition} · {category}",
                    "detail": "来源记录的预警/Under Review 标记不同，保留原值供核对。",
                }
            )
    identifier_journals: dict[str, set[str]] = defaultdict(set)
    for row in db.execute("select journal_key,name,issn,eissn from journals"):
        ids = [normalize_issn(row["issn"]), normalize_issn(row["eissn"])]
        for ident in {item for item in ids if item}:
            identifier_journals[ident].add(row["journal_key"])
        if not any(ids):
            result.append(
                {
                    "kind": "missing-identifier",
                    "level": "warning",
                    "system": "",
                    "edition": "",
                    "title": "期刊缺少 ISSN/eISSN",
                    "subject": row["name"] or row["journal_key"],
                    "detail": "只能使用刊名匹配；同名多候选时不会自动关联。",
                }
            )
        if row["issn"] and not valid_issn(row["issn"]):
            result.append(
                {
                    "kind": "invalid-issn",
                    "level": "warning",
                    "system": "",
                    "edition": "",
                    "title": "ISSN 校验位不符",
                    "subject": f"{row['name']} · {row['issn']}",
                    "detail": "来自公开数据快照；保留原值供核对，不据此删除期刊。",
                }
            )
        if row["eissn"] and not valid_issn(row["eissn"]):
            result.append(
                {
                    "kind": "invalid-issn",
                    "level": "warning",
                    "system": "",
                    "edition": "",
                    "title": "eISSN 校验位不符",
                    "subject": f"{row['name']} · {row['eissn']}",
                    "detail": "来自公开数据快照；保留原值供核对，不据此删除期刊。",
                }
            )
    for ident, journals in identifier_journals.items():
        if len(journals) > 1:
            result.append(
                {
                    "kind": "duplicate-identifier",
                    "level": "error",
                    "system": "",
                    "edition": "",
                    "title": "同一 ISSN/eISSN 对应多本期刊",
                    "subject": ident,
                    "detail": "候选：" + "、".join(
                        f"{journal_names.get(key, key)}（{key}）" for key in sorted(journals)
                    ),
                }
            )
    names: dict[str, list[dict]] = defaultdict(list)
    for row in db.execute("select journal_key,name,name_key,issn,eissn from journals"):
        names[row["name_key"]].append(dict(row))
    for items in names.values():
        if len(items) > 1:
            result.append(
                {
                    "kind": "duplicate-name",
                    "level": "warning",
                    "system": "",
                    "edition": "",
                    "title": "存在同名期刊候选",
                    "subject": items[0]["name"],
                    "detail": "候选 ISSN/eISSN：" + "、".join(
                        row["issn"] or row["eissn"] or "无 ISSN" for row in items
                    )
                    + "。没有 ISSN 时才使用唯一刊名匹配。",
                }
            )
    if not db.execute("select 1 from journal_rank_sources limit 1").fetchone():
        result.append(
            {
                "kind": "missing-source",
                "level": "error",
                "system": "",
                "edition": "",
                "title": "尚未导入分区快照",
                "subject": "本地数据库",
                "detail": "请检查公开更新或导入本地快照。",
            }
        )
    result.sort(key=lambda issue: (issue["level"] != "error", issue["kind"], issue["subject"]))
    return result


def _sources(db) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            "select system,source,edition,url,sha256,imported_at,rows,notes,source_type,last_checked_at "
            "from journal_rank_sources order by system,edition desc,imported_at desc"
        )
    ]


def _coverage(db):
    records = [
        dict(row)
        for row in db.execute(
            "select id,journal,issn,jcr_quartile,cas_zone from records"
        )
    ]
    enrich(db, records)
    total = len(records)
    coverage = []
    ambiguous = sum(1 for rec in records if rec.get("rank_identity") == "ambiguous")
    for system in SYSTEMS:
        status_key = SYSTEM_FIELDS[system][1]
        counts = Counter(rec.get(status_key, "missing") for rec in records)
        coverage.append(
            {
                "system": system,
                "total": total,
                "confirmed": counts["confirmed"],
                "none": counts["none"],
                "pending": counts["pending"],
                "missing": counts["missing"],
            }
        )
    return coverage, ambiguous


def overview(db) -> dict:
    import sqlite3
    from . import model

    coverage, ambiguous = _coverage(db)
    checks = issues(db)
    counts = Counter(issue["kind"] for issue in checks)
    last = {}
    try:
        for key in ("rankings_last_check", "rankings_last_error"):
            row = db.execute("select value from meta where key=?", (key,)).fetchone()
            last[key] = row[0] if row else ""
    except sqlite3.DatabaseError:
        pass
    return {
        "sources": _sources(db),
        "coverage": coverage,
        "ambiguousRecords": ambiguous,
        "issues": checks,
        "issueCounts": dict(counts),
        "journals": db.execute("select count(*) from journals").fetchone()[0],
        "rankings": db.execute("select count(*) from journal_rankings").fetchone()[0],
        "lastCheck": last.get("rankings_last_check", ""),
        "lastError": last.get("rankings_last_error", ""),
        "repository": REPOSITORY,
        "generatedAt": now(),
        "runs": model.recent_runs(db),
        "note": "数据来自 ShowJCR 公开整理的第三方快照，仅供本机个人科研参考，不代表官方实时数据，请勿二次分发。",
    }


def _fetch(url: str, timeout: int = 90) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "LocalResearchLibrary/5 (+local personal research use)",
            "Accept": "application/vnd.github+json,text/csv;q=0.9,*/*;q=0.5",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _remote_targets() -> tuple[list[dict], list[str]]:
    raw = json.loads(_fetch(CATALOGUE_URL, 30).decode("utf8"))
    if not isinstance(raw, list):
        raise ValueError("公开目录返回格式异常")
    chosen: dict[str, dict] = {}
    errors: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        system = detect_system(name)
        url = str(item.get("download_url") or "")
        if not system or not url:
            continue
        try:
            year = _year(name, system)
        except ValueError:
            continue
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "raw.githubusercontent.com":
            errors.append(f"{name} 的下载地址不是允许的公开 GitHub 地址，已忽略")
            continue
        url = urllib.parse.urlunsplit(
            (
                parsed.scheme,
                parsed.netloc,
                urllib.parse.quote(parsed.path, safe="/%"),
                parsed.query,
                "",
            )
        )
        if system not in chosen or year > chosen[system]["year"]:
            chosen[system] = {
                "system": system,
                "year": year,
                "edition": str(year),
                "filename": name,
                "url": url,
            }
    return [chosen[system] for system in SYSTEMS if system in chosen], errors


def _store_check(db, error: str = "") -> None:
    db.execute(
        "insert or replace into meta(key,value) values('rankings_last_check',?)", (now(),)
    )
    db.execute(
        "insert or replace into meta(key,value) values('rankings_last_error',?)", (error,)
    )


def _finish_sync(db, kind: str, started: str, result: dict) -> None:
    from . import model

    errors = result.get("errors") or []
    changed = result.get("updated", 0)
    status = "成功" if not errors else ("部分成功" if changed else "失败")
    concise = (
        f"检查 {result.get('checked', 0)}，下载 {result.get('downloaded', 0)}，"
        f"更新 {changed}，未变化 {result.get('skipped', 0)}"
    )
    model.record_sync_run(db, kind, started, status, errors, concise)


def refresh(db, fetch=None) -> dict:
    """Check the public ShowJCR directory, save new snapshots and import each atomically."""
    started = now()
    fetch = fetch or _fetch
    result = {"checked": 0, "downloaded": 0, "updated": 0, "skipped": 0, "items": [], "errors": []}
    try:
        targets, errors = _remote_targets()
        result["errors"].extend(errors)
    except Exception as exc:
        result["errors"].append("读取公开目录失败：" + str(exc))
        _store_check(db, result["errors"][0])
        _finish_sync(db, "public-refresh", started, result)
        result["overview"] = overview(db)
        return result
    if not targets:
        result["errors"].append("公开目录中没有找到 JCR/中科院/新锐 CSV")
        _store_check(db, result["errors"][0])
        _finish_sync(db, "public-refresh", started, result)
        result["overview"] = overview(db)
        return result
    day_dir = IMPORT_DIR / datetime.now().strftime("%Y%m%d")
    for target in targets:
        result["checked"] += 1
        name = target["filename"]
        system = target["system"]
        edition = target["edition"]
        try:
            payload = fetch(target["url"], 150)
            if len(payload) < 100 or payload.lstrip().startswith(b"<"):
                raise ValueError("下载内容不是分区 CSV")
            digest = hashlib.sha256(payload).hexdigest()
            rows = read_rows(payload)
            _validate_rows(system, rows, name)
            day_dir.mkdir(parents=True, exist_ok=True)
            path = day_dir / name
            if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                path = day_dir / f"{path.stem}-{digest[:8]}{path.suffix}"
            if not path.exists():
                temp = path.with_suffix(path.suffix + ".part")
                temp.write_bytes(payload)
                temp.replace(path)
            result["downloaded"] += 1
            existing = db.execute(
                "select sha256 from journal_rank_sources where system=? and source=? and edition=?",
                (system, SOURCE_NAME, edition),
            ).fetchone()
            current_rows = db.execute(
                "select count(*) from journal_rankings where system=? and source=? and edition=?",
                (system, SOURCE_NAME, edition),
            ).fetchone()[0]
            if existing and existing[0] == digest and current_rows:
                db.execute(
                    "update journal_rank_sources set url=?,last_checked_at=? "
                    "where system=? and source=? and edition=?",
                    (target["url"], now(), system, SOURCE_NAME, edition),
                )
                result["skipped"] += 1
                result["items"].append(
                    {"system": system, "edition": edition, "status": "unchanged", "sha256": digest}
                )
                continue
            outcome = import_path(
                db, path, system=system, edition=edition, source=SOURCE_NAME, url=target["url"]
            )
            result["updated"] += 1
            result["items"].append(
                {
                    "system": system,
                    "edition": edition,
                    "status": "updated",
                    "inserted": outcome["inserted"],
                    "sha256": digest,
                }
            )
        except Exception as exc:
            result["errors"].append(f"{SYSTEM_NAMES[system]} {edition}：{exc}")
    _store_check(db, "；".join(result["errors"]))
    _finish_sync(db, "public-refresh", started, result)
    result["overview"] = overview(db)
    return result


def import_local(db) -> dict:
    started = now()
    result = {"updated": 0, "items": [], "errors": [], "overview": None}
    latest: dict[str, tuple[int, Path]] = {}
    if IMPORT_DIR.exists():
        for path in IMPORT_DIR.rglob("*.csv"):
            system = detect_system(path.name)
            if not system:
                continue
            try:
                year = _year(path.name, system)
            except ValueError:
                continue
            if system not in latest or year > latest[system][0]:
                latest[system] = (year, path)
    for system, (year, path) in latest.items():
        try:
            outcome = import_path(db, path, system=system, edition=str(year))
            result["updated"] += 1
            result["items"].append(outcome)
        except Exception as exc:
            result["errors"].append(f"{SYSTEM_NAMES[system]}：{exc}")
    if not latest:
        result["errors"].append("imports/journal-rankings 中没有可识别的公开快照 CSV")
    _store_check(db, "；".join(result["errors"]))
    _finish_sync(db, "import-local", started, result)
    result["overview"] = overview(db)
    return result


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="期刊分区数据管理")
    parser.add_argument("action", choices=["import-local", "refresh", "overview", "verify"])
    parser.add_argument("--db", default=str(ledger.DB_PATH))
    args = parser.parse_args(argv)
    import sqlite3

    db = sqlite3.connect(args.db)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    with db:
        if args.action == "import-local":
            outcome = import_local(db)
            outcome.pop("overview", None)
        elif args.action == "refresh":
            outcome = refresh(db)
            outcome.pop("overview", None)
        elif args.action == "verify":
            outcome = {"issues": issues(db)}
        else:
            outcome = overview(db)
    print(json.dumps(outcome, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
