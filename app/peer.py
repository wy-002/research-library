"""Blind handoff and a separate, non-overwriting second opinion, CLI only."""
import re
import scholar
import study

VERDICTS = set(scholar.AI_VERDICTS)


def current(db, a):
    doc = a["doc"]
    last = db.execute("select max(id) from audit_runs where doc=?", (doc,)).fetchone()[0]
    if not last or int(a.get("run", last)) != last:
        raise ValueError("请先同步并使用最新批次")
    run = scholar.read(db, last)
    if run["stale"] or not run["sources"]:
        raise ValueError("文档或原文已变更，或缺少原文")
    return run


def eligible(item):
    return bool(item["records"] and item["records"][-1]["actor"] == "AI" and not item.get("peer"))


def key_claim(item):
    content=re.sub(r"(?:PDF\s*)?第\s*[\d、,–—\s-]+页|(?:图|表)\s*\d+|\[\d+\]","",item["text"])
    return bool(item.get("label") or item.get("checks") or
                re.search(r"\d|比较|显著|创新|提升|导致|冲突|结论|局限|假设|因果|证据|不足",content))


def packet(db,a,brief=False):
    run=current(db,a)
    result=dict(doc=run["doc"], run=run["id"], version=run["version"],
                sources={k:dict(v,path=study.record(db,int(k))["pdf_path"]) for k,v in run["sources"].items()})
    if brief:
        return result
    scope=a.get("scope","key")
    if scope not in ("key","all"):
        raise ValueError("scope 应为 key 或 all")
    lines=[x for x in run["items"] if eligible(x) and (scope=="all" or key_claim(x))]
    limit=max(1,min(100,int(a.get("limit",12))))
    return result | dict(scope=scope, remaining=len(lines),
                         items=[{k:x.get(k) for k in ("line","text","header","label")} for x in lines[:limit]])


def submit(db,a):
    run=current(db,a)
    if a.get("run")!=run["id"] or a.get("version")!=run["version"]:
        raise ValueError("复核批次或文件版本不匹配")
    who=str(a.get("reviewer") or "").strip()
    context=a.get("context")
    if not who or context not in ("新会话","独立子代理") or a.get("blind") is not True:
        raise ValueError("须记录独立核验者和未查看初审的声明，普通自查用 audit-submit")
    if not a.get("items"):
        raise ValueError("缺少核验意见")
    pool={i["line"]:i for i in run["items"] if eligible(i)}
    cache={}
    conflicts=[]
    for entry in a["items"]:
        n=int(entry["line"])
        item=pool.pop(n,None)
        if not item or entry.get("expected")!=item["text"]:
            raise ValueError("行已核验、未初审、文本不一致或已有人工判断")
        verdict=entry.get("verdict")
        reason=entry.get("reason","").strip()
        if verdict not in VERDICTS or not reason:
            raise ValueError("请核对判断与理由")
        refs=scholar.validated_refs(db,run,entry,cache)
        if not refs and verdict!="证据不足":
            raise ValueError("须给出原文依据")
        if any(not r["quote"] and not r["marker"].strip() for r in refs):
            raise ValueError("须给出可定位的页内依据")
        different=verdict!=item["records"][-1]["verdict"]
        if different:
            conflicts.append(n)
        payload=dict(context=context,blind=True,first=item["records"][-1]["id"],
                     verdict=verdict,reason=reason,refs=refs,disputed=different,
                     suggestion=str(entry.get("suggestion") or "").strip())
        db.execute("insert into audit_peer(run,line,reviewer,at,payload) values(?,?,?,?,?)",
                   (run["id"],n,who,study.now(),scholar.dumps(payload)))
    if scholar.open_run(db,run["id"])["stale"]:
        raise ValueError("提交时文件变化，已取消")
    return dict(run=run["id"],saved=len(a["items"]),conflicts=conflicts)
