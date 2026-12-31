"""Read-only reconciliation of dashboard and archived period reports."""
from collections import Counter, defaultdict
from datetime import date, timedelta
import hashlib
import json
import re
from pathlib import Path

import bibliometrics
import ledger
import study


def stamp(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def metrics(events):
    """Independent of analysis.counts and browser calculations."""
    ids = defaultdict(set)
    occurrences = Counter()
    seconds = 0
    for e in events:
        kind, rid = e["kind"], e["rid"]
        ids[kind].add(rid)
        occurrences[kind] += 1
        if kind == "阅读":
            seconds += e["seconds"]
        if kind in {"阅读", "开始阅读", "完成精读"} or (
            kind == "阅读状态" and e["detail"] in {"浏览", "粗读", "精读中"}
        ):
            ids["本人阅读"].add(rid)
    return {
        "收录": len(ids["收录"]), "下载": len(ids["下载"]),
        "本人阅读篇数": len(ids["本人阅读"]), "完成精读篇数": len(ids["完成精读"]),
        "有效计时与补录（分钟）": (seconds + 3) // 6 / 10,
        "全文总结": len(ids["全文总结"]), "深度分析": len(ids["深度分析"]),
        "分析覆盖篇数": len(ids["全文总结"] | ids["深度分析"]),
        "仅摘要": len(ids["仅摘要"]),
        **{k: occurrences[k] for k in ["图表整理", "更新笔记", "个人思考", "证据"]},
    }


def periods(events, lo, hi):
    start, end = date.fromisoformat(lo), date.fromisoformat(hi)
    if end < start:
        raise ValueError("无效时间范围")
    prev = str(start - (end-start) - timedelta(days=1))
    daily = defaultdict(list)
    present, past = [], []
    for event in events:
        day = event["at"][:10]
        if lo <= day <= hi:
            daily[day].append(event)
            present.append(event)
        elif prev <= day < lo:
            past.append(event)
    return dict(current=metrics(present), previous=metrics(past),
                daily={day:metrics(rows) for day, rows in daily.items()},
                events=stamp(sorted(past+present,key=lambda x:x["id"])))


def scope_rows(db, ids):
    records=study.rows(db, """select id,title,year,doi,keywords,journal,doc_type,research_areas,
        authors,status,pdf_path,added_at,downloaded_at,note_folder from records order by id""")
    if ids is not None:
        allowed=set(map(int,ids))
        records=[r for r in records if r["id"] in allowed]
    bibliometrics.enrich(db,records)
    pool={r["id"] for r in records}
    events=[e for e in study.rows(db,"select * from history order by id") if e["rid"] in pool]
    return records,events


def snapshot(db, params, text):
    import analysis
    lo,hi=map(str,analysis.period(params))
    records,events=scope_rows(db,params.get("ids"))
    values=periods(events,lo,hi)
    active={e["rid"] for e in events if lo<=e["at"][:10]<=hi}
    values.update(start=lo,end=hi,version=2,metadata=stamp(records),papers=sorted(active),
                  file=hashlib.sha256(text.encode()).hexdigest())
    return values


def report_diff(text, baseline):
    """Compare the period and daily Markdown tables against source counts."""
    differences=[]
    table={}
    for row in text.splitlines():
        if row.startswith("|") and row.endswith("|"):
            parts=row[1:-1].split("|")
            if parts[0] in baseline["current"] or re.fullmatch(r"\d{4}-\d{2}-\d{2}",parts[0]):
                if parts[0] in table:
                    differences.append(parts[0]+" 重复")
                table[parts[0]]=parts[1:]
    def compare(key,expected):
        try:
            actual=list(map(float,table.pop(key)))
        except (KeyError,ValueError):
            actual=[]
        if actual!=expected:
            differences.append(f"{key} 表内 {actual}，复算 {expected}")
    for k,n in baseline["current"].items():
        prev=baseline["previous"][k]
        compare(k,[n,prev,round(n-prev,1)])
    for day,m in baseline["daily"].items():
        compare(day,list(m.values())[:8])
    if baseline.get("version")==2:
        overview=text.partition("## 本期概览")[2].split("## ",1)[0]
        m=baseline["current"]
        facts=[("新增","收录"),("首次归档","下载"),("本人阅读","本人阅读篇数"),
               ("精读完成","完成精读篇数"),("共","有效计时与补录（分钟）"),("全文总结","全文总结"),
               ("深度分析新增或更新","深度分析"),("合并去重","分析覆盖篇数")]
        for label,key in facts:
            match=re.search(label+r"\s+([0-9.]+)\s+(?:篇|分钟)",overview)
            if not match or match[1]!=str(m[key]):
                differences.append(f"概览·{label} 应为 {m[key]}")
        body=text.partition("## 本期文献与活动明细")[2].split("## ",1)[0]
        if sorted(map(int,re.findall(r"(?m)^- \[(\d+)\] ",body)))!=baseline["papers"]:
            differences.append("本期文献明细编号与活动记录不一致")
    return differences+list(table)


def saved(db, rid):
    import analysis
    row=db.execute("select kind,path,params,at from outputs where id=?",(rid,)).fetchone()
    if not row or row["kind"] not in analysis.KINDS:
        raise ValueError("仅支持周期报告")
    params=json.loads(row["params"])
    base=params.pop("_verified",None)
    params.setdefault("end",row["at"][:10])
    file=study.secure(study.ROOT,row["path"])
    text=file.read_text("utf-8-sig")
    fresh=snapshot(db,params,text)
    ref=base or fresh
    return dict(hasBaseline=bool(base),changed=bool(base and base["file"]!=fresh["file"]),
                historyChanged=bool(base and base["events"]!=fresh["events"]),
                metadataChanged=bool(base and base["metadata"]!=fresh["metadata"]),
                differences=report_diff(text,ref),current=fresh["current"],original=ref["current"],
                start=ref["start"],end=ref["end"])


def check(db,a):
    if a.get("output"):
        return saved(db,int(a["output"]))
    records,events=scope_rows(db,a.get("ids"))
    lo,hi=a["start"],a["end"]
    summary=periods(events,lo,hi)
    sample={int(x) for x in a.get("sample",[])}
    issues=defaultdict(set)
    doi_groups=defaultdict(list)
    for r in records:
        rid=r["id"]
        if rid not in sample:
            continue
        for key in r.get("sourceDifferences", []):
            issues[key+"导入批次有差异"].add(rid)
        for key,values in r["facets"].items():
            if not values:
                issues["缺少"+key].add(rid)
        if r["doi"]:
            doi_groups[r["doi"].strip().casefold()].append(rid)
        else:
            issues["缺少 DOI"].add(rid)
        if r["status"]=="downloaded" and not Path(r["pdf_path"] or "").is_file():
            issues["已下载但文件缺失"].add(rid)
        if not r["title"]:
            issues["缺少题名"].add(rid)
    for group in doi_groups.values():
        if len(group)>1:
            issues["相同 DOI 多条记录"].update(group)
    selected={r["id"]:r for r in records if r["id"] in sample}
    source_notes=defaultdict(set)
    for rid,raw in db.execute("select rid,raw from intake where rid is not null and json_valid(raw)"):
        if rid not in selected:
            continue
        r=selected[rid]
        item=json.loads(raw)
        if not isinstance(item,dict):
            continue
        if item.get("DI") and r["doi"] and ledger.normalize_doi(item["DI"])!=ledger.normalize_doi(r["doi"]):
            issues["DOI 与导入来源不同"].add(rid)
            source_notes[rid].add(f"台账 {r['doi']} · WoS DI {item['DI']}" + (f" · 在线发表 {item['EA']}" if item.get("EA") else ""))
        if item.get("TI") and ledger.title_key(item["TI"])!=ledger.title_key(r["title"]):
            issues["题名与导入来源不同"].add(rid)
            source_notes[rid].add(f"台账 {r['title']} · WoS TI {item['TI']}" + (f" · 在线发表 {item['EA']}" if item.get("EA") else ""))
        if str(item.get("PY","")).isdigit() and str(item["PY"])!=str(r["year"]):
            issues["发表年份与导入来源不同"].add(rid)
            source_notes[rid].add(f"台账 {r['year']} · WoS PY {item['PY']}" + (f" · 在线发表 {item['EA']}" if item.get("EA") else ""))
    for rid,started in db.execute("select rid,started from running"):
        if rid in selected and started[:10]<=hi:
            issues["计时尚未结算"].add(rid)
    for doc, in db.execute("""select r.doc from audit_runs r where r.id in
        (select max(id) from audit_runs group by doc)
        and exists(select 1 from audit_items i where i.run=r.id and not exists
        (select 1 from audit_log l where l.run=i.run and l.line=i.line))"""):
        key,_,number=doc.partition(":")
        if key in ("note","summary","analysis") and number.isdigit() and int(number) in selected:
            issues["研究文档有待核读行"].add(int(number))
    days=defaultdict(list)
    seen=set()
    for e in events:
        day=e["at"][:10]
        if not lo<=day<=hi:
            continue
        rid=e["rid"]
        if e["seconds"]<0 or (e["kind"]!="阅读" and e["seconds"]):
            issues["异常计时"].add(rid)
        if e["kind"]=="阅读":
            key=(rid,e["at"],e["seconds"],e["detail"])
            if key in seen:
                issues["疑似重复计时"].add(rid)
            seen.add(key)
            days[day].append(e)
    for rows in days.values():
        if sum(x["seconds"] for x in rows)>86400:
            issues["单日累计超过 24 小时"].update(x["rid"] for x in rows)
    return dict(summary=summary,sourceNotes={k: sorted(v) for k,v in source_notes.items()},issues={k:sorted(v) for k,v in issues.items()},
                records=records,events=events)
