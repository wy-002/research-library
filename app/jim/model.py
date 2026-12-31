# -*- coding: utf-8 -*-
"""JIM entity links and rebuildable read models.

The source observations and raw snapshots remain the evidence. This module
keeps journal identifiers, record-to-journal links, a category-level resolved
model and the summary used by the journal catalogue. It never writes to the
paper records themselves.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime

import ledger

from . import service


def now() -> str:
    return datetime.now().isoformat(" ", timespec="seconds")


def ensure_schema(db) -> None:
    """Add fields that older local databases do not have yet."""
    columns = {row[1] for row in db.execute("PRAGMA table_info(journal_rank_sources)")}
    if "source_type" not in columns:
        db.execute(
            "ALTER TABLE journal_rank_sources ADD COLUMN source_type TEXT DEFAULT 'public_snapshot'"
        )
    if "last_checked_at" not in columns:
        db.execute(
            "ALTER TABLE journal_rank_sources ADD COLUMN last_checked_at TEXT DEFAULT ''"
        )
    db.execute(
        "UPDATE journal_rank_sources SET source_type='public_snapshot' "
        "WHERE coalesce(source_type,'')=''"
    )


def bootstrap(db) -> None:
    """Build the read models once when upgrading an existing local database."""
    ensure_schema(db)
    ranked = db.execute("select count(*) from journal_rankings").fetchone()[0]
    summary = db.execute("select count(*) from journal_ranking_summary").fetchone()[0]
    if ranked and not summary:
        rebuild_models(db)


def sync_entities(db) -> None:
    """Refresh the identifier and name indexes from the entity table."""
    timestamp = now()
    db.execute("delete from journal_identifiers")
    db.execute("delete from journal_names")
    for row in db.execute("select journal_key,name,name_key,issn,eissn from journals"):
        identifiers = []
        for id_type, value in (("ISSN", row["issn"]), ("EISSN", row["eissn"])):
            normalized = service.normalize_issn(value)
            if normalized:
                identifiers.append(
                    (
                        row["journal_key"],
                        id_type,
                        normalized,
                        value or "",
                        int(service.valid_issn(normalized)),
                        int(bool(row["issn"]) if id_type == "ISSN" else not row["issn"] and bool(value)),
                        "ShowJCR",
                        timestamp,
                    )
                )
                if id_type == "ISSN":
                    identifiers.append(
                        (
                            row["journal_key"],
                            "ISSN-L",
                            normalized,
                            value or "",
                            int(service.valid_issn(normalized)),
                            0,
                            "ShowJCR",
                            timestamp,
                        )
                    )
        for item in identifiers:
            db.execute(
                "insert or ignore into journal_identifiers("
                "journal_key,id_type,normalized,raw,is_valid,is_primary,source,created_at"
                ") values(?,?,?,?,?,?,?,?)",
                item,
            )
        db.execute(
            "insert or ignore into journal_names("
            "journal_key,name,name_key,name_type,source,created_at"
            ") values(?,?,?,'primary','ShowJCR',?)",
            (
                row["journal_key"],
                row["name"],
                row["name_key"] or ledger.title_key(row["name"]),
                timestamp,
            ),
        )


def _fresh_links(db) -> set[int]:
    _, by_id, by_name = service._journal_index(db)
    records = list(db.execute("select id,journal,issn from records"))
    linked = set()
    db.execute("delete from record_journal_links")
    for rec in records:
        identifiers = service.split_identifiers(rec["issn"])
        candidates = set()
        used = ""
        for ident in identifiers:
            found = by_id.get(ident, set())
            if found and not used:
                used = ident
            candidates.update(found)
        status = "unmatched"
        journal = None
        method = ""
        evidence = ""
        if len(candidates) == 1:
            status = "matched"
            journal = next(iter(candidates))
            method = "ISSN/eISSN"
            evidence = "匹配 " + used if used else "匹配期刊标识"
        elif len(candidates) > 1:
            status = "ambiguous"
            method = "ISSN/eISSN"
            evidence = "标识对应多个候选：" + "、".join(sorted(candidates))
        elif not identifiers:
            name_key = ledger.title_key(rec["journal"])
            named = by_name.get(name_key, set()) if name_key else set()
            if len(named) == 1:
                status = "matched"
                journal = next(iter(named))
                method = "unique_name"
                evidence = "没有任何 ISSN/eISSN，仅按唯一刊名匹配"
            elif len(named) > 1:
                status = "ambiguous"
                method = "unique_name"
                evidence = "同名期刊有多个候选：" + "、".join(sorted(named))
            else:
                evidence = "没有 ISSN/eISSN，也没有匹配的刊名"
        else:
            evidence = "有 ISSN/eISSN，但没有对应的本地期刊记录"
        db.execute(
            "insert or replace into record_journal_links("
            "record_id,journal_key,status,method,identifier,evidence,generated_at"
            ") values(?,?,?,?,?,?,?)",
            (
                rec["id"],
                journal,
                status,
                method,
                used,
                evidence,
                now(),
            ),
        )
        if status == "matched":
            linked.add(rec["id"])
    return linked


def _rebuild_facts(db, system: str | None = None, edition: str | None = None) -> None:
    where, args = [], []
    if system:
        where.append("system=?")
        args.append(system)
    if edition:
        where.append("edition=?")
        args.append(edition)
    scope = (" where " + " and ".join(where)) if where else ""
    db.execute("delete from journal_ranking_facts" + scope, args)
    grouped = defaultdict(list)
    for row in db.execute(
        "select journal_key,system,edition,category_type,category,zone,top,warning,source"
        " from journal_rankings" + scope,
        args,
    ):
        grouped[
            (
                row["journal_key"],
                row["system"],
                row["edition"],
                row["category_type"],
                row["category"],
            )
        ].append(dict(row))
    timestamp = now()
    for (journal, sys, ver, ctype, category), items in grouped.items():
        zones = {item["zone"] for item in items if item["zone"]}
        valid = {zone for zone in zones if service._is_valid(sys, zone)}
        conflict = len(zones) > 1
        invalid = any(
            zone and zone != service.NONE and not service._is_valid(sys, zone)
            for zone in zones
        )
        if conflict or invalid:
            state, zone = "pending", ""
        elif valid:
            state, zone = "confirmed", sorted(valid)[0]
        elif service.NONE in zones:
            state, zone = "none", service.NONE
        else:
            continue
        top = int(any(bool(item["top"]) for item in items))
        warning = "；".join(sorted({item["warning"] for item in items if item["warning"]}))
        basis = [
            {
                "source": item["source"],
                "zone": item["zone"],
                "top": bool(item["top"]),
                "warning": item["warning"] or "",
            }
            for item in items
        ]
        db.execute(
            "insert into journal_ranking_facts("
            "journal_key,system,edition,category_type,category,state,zone,top,warning,"
            "basis,observation_count,updated_at) values(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                journal,
                sys,
                ver,
                ctype,
                category,
                state,
                zone,
                top,
                warning,
                json.dumps(basis, ensure_ascii=False),
                len(items),
                timestamp,
            ),
        )


def _rebuild_summary(db, system: str | None = None, edition: str | None = None) -> None:
    where, args = [], []
    if system:
        where.append("system=?")
        args.append(system)
    if edition:
        where.append("edition=?")
        args.append(edition)
    scope = (" where " + " and ".join(where)) if where else ""
    db.execute("delete from journal_ranking_summary" + scope, args)
    groups = defaultdict(list)
    for row in db.execute(
        "select journal_key,system,edition,category_type,category,state,zone,top,warning,basis"
        " from journal_ranking_facts" + scope,
        args,
    ):
        row = dict(row)
        try:
            row["basis"] = json.loads(row.get("basis") or "[]")
        except (TypeError, ValueError):
            row["basis"] = []
        groups[(row["journal_key"], row["system"], row["edition"])].append(row)
    timestamp = now()
    for (journal, sys, ver), facts in groups.items():
        pending = any(fact["state"] == "pending" for fact in facts)
        valid = [fact for fact in facts if fact["state"] == "confirmed"]
        if not pending and valid and sys != "JCR":
            major = [fact for fact in valid if fact["category_type"] == "major"]
            if major:
                valid = major
        warning = "；".join(sorted({fact["warning"] for fact in facts if fact["warning"]}))
        if pending:
            state, zone = "pending", ""
        elif valid:
            chosen = sorted(valid, key=lambda fact: (service._rank(fact["zone"]), fact["category"]))[0]
            state, zone = "confirmed", chosen["zone"]
        elif any(fact["state"] == "none" for fact in facts):
            state, zone = "none", service.NONE
        else:
            continue
        details = []
        for fact in facts:
            for item in fact["basis"]:
                details.append(
                    {
                        "category_type": fact["category_type"],
                        "category": fact["category"],
                        "zone": service.zone_label(item.get("zone", "")),
                        "top": bool(item.get("top")),
                        "warning": item.get("warning") or "",
                        "source": item.get("source") or "",
                        "edition": ver,
                        "conflict": fact["state"] == "pending",
                    }
                )
        top = int(any(bool(fact["top"]) for fact in facts)) if state == "confirmed" else 0
        db.execute(
            "insert into journal_ranking_summary("
            "journal_key,system,edition,state,zone,top,warning,details,updated_at"
            ") values(?,?,?,?,?,?,?,?,?)",
            (
                journal,
                sys,
                ver,
                state,
                zone,
                top,
                warning,
                json.dumps(details, ensure_ascii=False),
                timestamp,
            ),
        )


def rebuild_models(db, system: str | None = None, edition: str | None = None) -> None:
    """Rebuild all derived JIM tables after an import or entity change."""
    sync_entities(db)
    _fresh_links(db)
    _rebuild_facts(db, system, edition)
    _rebuild_summary(db, system, edition)


def _summary_fields(summary: dict | None, system: str, edition: str) -> dict:
    value_key, status_key, year_key, details_key, top_key, warning_key = service.SYSTEM_FIELDS[system]
    if not summary:
        result = {
            value_key: "",
            status_key: "missing",
            year_key: edition,
            details_key: [],
            top_key: False,
            warning_key: "",
        }
        if system == "XR":
            result["new_rising_zone"] = ""
        return result
    state = summary["state"]
    value = summary["zone"] if state == "confirmed" else "无分区" if state == "none" else "待核验"
    raw_details = summary.get("details") or []
    if isinstance(raw_details, str):
        try:
            details = json.loads(raw_details)
        except (TypeError, ValueError):
            details = []
    else:
        details = raw_details if isinstance(raw_details, list) else []
    result = {
        value_key: value,
        status_key: state,
        year_key: edition,
        details_key: details,
        top_key: bool(summary.get("top")),
        warning_key: summary.get("warning") or "",
    }
    if system == "XR":
        result["new_rising_zone"] = value
    return result


def _fields_for(
    journal: dict, summaries: dict, latest: dict[str, str]
) -> dict:
    item = {
        "journal_key": journal["journal_key"],
        "name": journal["name"],
        "journal": journal["name"],
        "issn": journal["issn"] or "",
        "eissn": journal["eissn"] or "",
        "paper_count": 0,
    }
    for system in service.SYSTEMS:
        item.update(
            _summary_fields(
                summaries.get((journal["journal_key"], system)),
                system,
                latest.get(system, ""),
            )
        )
    return item


def journal_catalog(
    db,
    q: str = "",
    system: str = "",
    zone: str = "",
    status: str = "",
    sort: str = "papers",
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """Paged journal read model used by the journal archive and partitions."""
    system = str(system or "").strip().upper()
    if system and system not in service.SYSTEMS:
        raise ValueError("未知分区体系")
    if (zone or status) and not system:
        raise ValueError("请先选择分区体系")
    status = str(status or "").strip()
    zone = str(zone or "").strip()
    sort = str(sort or "papers").strip()
    if sort not in (*service.SYSTEMS, "papers", "name"):
        raise ValueError("未知期刊排序方式")
    limit = max(1, min(100, int(limit or 20)))
    offset = max(0, int(offset or 0))
    latest = service._latest_editions(db)
    summaries = {}
    for row in db.execute(
        "select journal_key,system,edition,state,zone,top,warning,details"
        " from journal_ranking_summary"
    ):
        if row["edition"] == latest.get(row["system"]):
            summaries[(row["journal_key"], row["system"])] = dict(row)
    papers = dict(
        db.execute(
            "select journal_key,count(*) from record_journal_links "
            "where status='matched' group by journal_key"
        )
    )
    needle = str(q or "").strip().casefold()
    needle_key = ledger.title_key(needle)
    needle_issn = service.normalize_issn(needle)
    rows = []
    for row in db.execute("select journal_key,name,name_key,issn,eissn from journals"):
        journal = dict(row)
        if needle:
            haystacks = (
                journal["name"].casefold(),
                (journal["name_key"] or "").casefold(),
                (journal["issn"] or "").casefold(),
                (journal["eissn"] or "").casefold(),
            )
            if not any(needle in value for value in haystacks) and not (
                needle_key and needle_key in (journal["name_key"] or "")
            ) and not (needle_issn and needle_issn in (journal["issn"], journal["eissn"])):
                continue
        chosen = summaries.get((journal["journal_key"], system)) if system else None
        chosen_state = chosen["state"] if chosen else "missing"
        if status and chosen_state != status:
            continue
        if zone and (not chosen or chosen["state"] != "confirmed" or chosen["zone"] != zone):
            continue
        item = _fields_for(journal, summaries, latest)
        item["paper_count"] = papers.get(journal["journal_key"], 0)
        rows.append((item, chosen, summaries.get((journal["journal_key"], sort if sort in service.SYSTEMS else ""))))
    if sort == "name":
        rows.sort(key=lambda pair: (pair[0]["name"].casefold(), pair[0]["journal_key"]))
    elif sort == "papers":
        rows.sort(key=lambda pair: (-pair[0]["paper_count"], pair[0]["name"].casefold()))
    else:
        def zone_key(pair):
            item, _filtered, summary = pair
            if summary and summary["state"] == "confirmed":
                return (0, service._rank(summary["zone"]), item["name"].casefold())
            if not summary:
                return (3, 9, item["name"].casefold())
            return (1 if summary["state"] == "none" else 2, 9, item["name"].casefold())
        rows.sort(key=zone_key)
    total = len(rows)
    page = [item for item, _, _ in rows[offset : offset + limit]]
    return {
        "items": page,
        "total": total,
        "limit": limit,
        "offset": offset,
        "editions": latest,
        "query": {"q": q or "", "system": system, "zone": zone, "status": status, "sort": sort},
    }


def journal_detail(db, journal_key: str) -> dict:
    """Journal profile: identifiers, current summary, all editions and linked papers."""
    journal = db.execute(
        "select journal_key,name,name_key,issn,eissn,created_at,updated_at"
        " from journals where journal_key=?",
        (journal_key,),
    ).fetchone()
    if not journal:
        raise ValueError("期刊不存在")
    journal = dict(journal)
    latest = service._latest_editions(db)
    summaries = {}
    history = []
    for row in db.execute(
        "select system,edition,state,zone,top,warning,details"
        " from journal_ranking_summary where journal_key=?"
        " order by system,edition desc",
        (journal_key,),
    ):
        item = dict(row)
        try:
            item["details"] = json.loads(item.get("details") or "[]")
        except (TypeError, ValueError):
            item["details"] = []
        item["system_name"] = service.SYSTEM_NAMES.get(item["system"], item["system"])
        item["zone_label"] = (
            item["zone"]
            if item["state"] == "confirmed"
            else "无分区"
            if item["state"] == "none"
            else "待核验"
        )
        history.append(item)
        if item["edition"] == latest.get(item["system"]):
            summaries[(journal_key, item["system"])] = item
    current = _fields_for(journal, summaries, latest)
    papers = [
        dict(row)
        for row in db.execute(
            "select r.id,r.title,r.year,r.doc_type,r.journal,r.doi"
            " from record_journal_links l join records r on r.id=l.record_id"
            " where l.journal_key=? order by coalesce(r.year,0) desc,r.id desc",
            (journal_key,),
        )
    ]
    current["paper_count"] = len(papers)
    identifiers = [
        dict(row)
        for row in db.execute(
            "select id_type,normalized,raw,is_valid,is_primary,source"
            " from journal_identifiers where journal_key=? order by id_type,normalized",
            (journal_key,),
        )
    ]
    names = [
        dict(row)
        for row in db.execute(
            "select name,name_key,name_type,source from journal_names where journal_key=?",
            (journal_key,),
        )
    ]
    return {
        "journal": journal,
        "identifiers": identifiers,
        "names": names,
        "current": current,
        "history": history,
        "papers": papers,
        "repository": service.REPOSITORY,
    }


def record_sync_run(
    db,
    kind: str,
    started_at: str,
    status: str,
    errors: list[str] | str = "",
    summary: str = "",
) -> None:
    text = "；".join(errors) if isinstance(errors, list) else str(errors or "")
    db.execute(
        "insert into journal_sync_runs(kind,started_at,finished_at,status,errors,summary)"
        " values(?,?,?,?,?,?)",
        (kind, started_at, now(), status, text, summary),
    )


def recent_runs(db, limit: int = 8) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            "select kind,started_at,finished_at,status,errors,summary"
            " from journal_sync_runs order by id desc limit ?",
            (max(1, min(50, int(limit))),),
        )
    ]
