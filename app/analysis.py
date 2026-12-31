"""Reproducible period reports and evidence-first review drafts."""

import json, re
from datetime import date, datetime, timedelta
from collections import Counter, defaultdict
from bibliometrics import breakdown
from pathlib import Path
from study import ROOT, data, now, record, pdf_index

KINDS = {
    "日报": "daily",
    "周报": "weekly",
    "月报": "monthly",
    "年报": "yearly",
    "自定义": "custom",
}


def period(a):
    end = date.fromisoformat(a.get("end") or str(date.today()))
    kind = a.get("kind", "自定义")
    start = {
        "日报": end,
        "周报": end - timedelta(days=end.weekday()),
        "月报": end.replace(day=1),
        "年报": end.replace(month=1, day=1),
        "自定义": date.fromisoformat(a.get("start") or str(end)),
    }[kind]
    if start > end:
        raise ValueError("起始日期晚于结束日期")
    return start, end


def counts(events):
    events = [e for e in events if e["rid"] is not None]
    n = Counter(e["kind"] for e in events)
    metrics = {
        k: n[k]
        for k in "收录 下载 全文总结 仅摘要 图表整理 更新笔记 个人思考 证据".split()
    }
    for kind in ("收录", "下载", "全文总结", "深度分析", "仅摘要"):
        metrics[kind] = len({e["rid"] for e in events if e["kind"] == kind})
    metrics["分析覆盖篇数"] = len({e["rid"] for e in events if e["kind"] in ("全文总结","深度分析")})
    metrics["本人阅读篇数"] = len(
        {
            e["rid"]
            for e in events
            if e["kind"] in ("阅读", "开始阅读", "完成精读")
            or e["kind"] == "阅读状态"
            and e["detail"] in ["浏览", "粗读", "精读中"]
        }
    )
    metrics["完成精读篇数"] = len({e["rid"] for e in events if e["kind"] == "完成精读"})
    metrics["有效计时与补录（分钟）"] = (sum(e["seconds"] for e in events if e["kind"]=="阅读") + 3) // 6 / 10
    return metrics


def cell(x):
    return str(x or "—").replace("|", r"\|").replace("\n", " ").strip()


def ref(r, base, page=None):
    t = f"[{r['id']}] {r['title']}"
    if r["doi"]:
        t += f" · [DOI](https://doi.org/{r['doi']})"
    if r["pdf_path"] and Path(r["pdf_path"]).is_file():
        pdf = Path(r["pdf_path"])
        url = (
            pdf.relative_to(ROOT).as_posix()
            if pdf.is_relative_to(ROOT)
            else pdf.as_uri()
        )
        if pdf.is_relative_to(ROOT):
            url = "../" * len(base.relative_to(ROOT).parts) + url
        t += (
            " · [PDF"
            + (f" p.{page}" if page else "")
            + "](<"
            + url
            + (f"#page={page}" if page else "")
            + ">)"
        )
    if r["note_folder"] and (ROOT / "notes" / r["note_folder"] / "note.md").is_file():
        t += f" · [笔记]({'../' * len(base.relative_to(ROOT).parts)}notes/{r['note_folder']}/note.md)"
    return t


def report(ds, a):
    start, end = period(a)
    kind = a.get("kind", "自定义")
    base = ROOT / "reports" / KINDS[kind]
    title = f"{kind} · {start} 至 {end}"
    prev = start - (end - start) - timedelta(days=1)

    def window(s, t):
        return [e for e in ds["events"] if str(s) <= e["at"][:10] <= str(t)]

    events = window(start, end)
    cur = counts(events)
    before = counts(window(prev, start - timedelta(days=1)))
    lines = [
        f"# {title}",
        f"> 对照等长区间 {prev} 至 {start - timedelta(days=1)}。按本地日期统计，阅读按文献去重，暂停后计入用时。仅统计已记录的活动。",
        "",
        "## 活动对比",
        "",
        "| 指标 | 本期 | 对照期 | 变化 |",
        "|---|---:|---:|---:|",
    ]
    lines.extend(f"|{k}|{v}|{before[k]}|{v - before[k]:+g}|" for k, v in cur.items())
    touched = {e["rid"] for e in events}
    papers = [r for r in ds["records"] if r["id"] in touched]
    by_day, by_paper = defaultdict(list), defaultdict(list)
    for e in events:
        if e["rid"] is not None:
            by_day[e["at"][:10]].append(e)
            by_paper[e["rid"]].append(e)
    lines[2:2] = [
        "", "## 本期概览", "",
        f"新增 {cur['收录']} 篇，首次归档 {cur['下载']} 篇。本人阅读 {cur['本人阅读篇数']} 篇，精读完成 {cur['完成精读篇数']} 篇，共 {cur['有效计时与补录（分钟）']} 分钟。",
        f"全文总结 {cur['全文总结']} 篇，深度分析新增或更新 {cur['深度分析']} 篇，合并去重 {cur['分析覆盖篇数']} 篇。",
        "", "收录、下载、阅读与分析按篇去重，其余操作按次。仅打开 PDF 不计阅读。分析按同步日统计，首次建立深度分析基线不补记旧稿。"
    ]
    lines += ["", "## 每日进展", "", "仅列活动日，空白日无记录。跨日重复阅读在整期合并去重。", "",
              "|日期|新增|下载|本人阅读|精读完成|分钟|全文总结|深度分析|分析去重|", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for day, items in sorted(by_day.items()):
        values = counts(items)
        lines.append("|"+day+"|"+"|".join(str(values[k]) for k in
                     ("收录","下载","本人阅读篇数","完成精读篇数","有效计时与补录（分钟）","全文总结","深度分析","分析覆盖篇数"))+"|")
    if not by_day:
        lines.append("该时段无活动记录。")
    lines += breakdown(papers)
    lines += [
        "",
        "## 本期新增证据与思考",
        "",
    ]
    lines += [
        f"- {e['at'][:10]} · [{e['rid']}] {e['detail']}"
        for e in events
        if e["kind"] in ["证据", "个人思考"]
    ] or ["暂无记录。"]
    lines += [
        "",
        "## 当前待读建议",
        "",
        "按个人星级优先列出有原文但尚未完成精读的文献。迁移项的阅读进度需本人确认。",
        "",
    ]
    lines += [
        f"- {ref(r, base)} · {r['stage']} {r['task']}"
        for r in ds["records"]
        if r["status"] == "downloaded" and r["stage"] not in ("已精读", "放弃", "暂缓")
    ][:5] or ["暂无。"]
    lines += ["", "## 本期文献与活动明细", ""]
    for r in papers:
        events_here = by_paper[r["id"]]
        lines += [
            "- "
            + ref(r, base)
            + " · "
            + "，".join(
                f"{k} × {n}" for k, n in Counter(e["kind"] for e in events_here).items()
            )
        ]
        lines += ["  - " + e["detail"] for e in events_here if e["kind"] == "图表整理"]
    if not papers:
        lines.append("本期未记录文献活动。")
    return title, base, lines


def review(db, ds, a):
    topic = a.get("topic", "").strip()
    if not topic or not ds["records"]:
        raise ValueError("请输入主题并选择文献")
    base = ROOT / "reviews"
    lines = [
        "# " + topic,
        "",
        "> 本地证据工作稿。题录只用于筛选，页码为 PDF 文件页。原文摘录匹配仅验证文字位置，结论和可比性仍需核对。",
        "",
        "## 方法与结果对照",
        "",
        "|文献与页码|方法|条件与样本|结果与单位|限制|",
        "|---|---|---|---|---|",
    ]
    detail = []
    verified = set()
    selected_ids = {r["id"] for r in ds["records"]}
    for e in ds["rks"]["proofs"]:
        if e["rid"] not in selected_ids or e["stale"]:
            continue
        verified.add(e["rid"])
        detail.append(
            f"- E{e['id']:06} · [{e['rid']}] PDF p.{e['page']} · {cell(e['marker'])} · {cell(e['audit'].get('verdict','待核对'))} · {cell(e['claim'])}"
        )
    for r in ds["records"]:
        rid = r["id"]
        es = [e for e in ds["evidence"] if e["rid"] == rid]
        if not es:
            continue
        try:
            fp = pdf_index(db, record(db, rid))
        except Exception:
            fp = None
        for e in es:
            if not fp or e["fingerprint"] != fp:
                detail.append(f"- [{rid}] PDF 缺失或已变化，旧证据待复核。")
                continue
            verified.add(rid)
            lines.append(
                "|"
                + f"[{rid}] p.{e['page']}|"
                + "|".join(
                    cell(e[k]) for k in ["method", "conditions", "result", "limits"]
                )
                + "|"
            )
            detail += [
                "- " + e["claim"] + " — " + ref(r, base, e["page"]),
                "  - "
                + (
                    "摘录：" + cell(e["source"])
                    if e["source"]
                    else "未提供文字摘录，需目视核验该页。"
                ),
            ]
    lines += ["", "## 论点与证据", ""] + (
        detail or ["尚无页级证据。请先在文献详情中添加证据或由 Codex 核读原文。"]
    )
    lines += [
        "",
        "## 候选文献与覆盖范围",
        "",
        f"共 {len(ds['records'])} 篇，其中 {len(verified)} 篇有当前版本的页级证据。",
        "",
    ]
    for r in ds["records"]:
        lines.append("- " + ref(r, base) + f" · {r['stage']} · {r['ai']}")
    lines += [
        "",
        "## 需要继续核对的问题",
        "",
        "- 哪些研究使用了相同的样本、指标定义和实验条件？",
        "- 哪些结论仅在特定情境下成立？哪些研究给出了相反证据？",
    ]
    return topic, base, lines


def generate(db, action, a):
    ds = data(db)
    if "ids" in a:
        ids = set(map(int, a["ids"]))
        ds["records"] = [r for r in ds["records"] if r["id"] in ids]
        ds["events"] = [e for e in ds["events"] if e["rid"] in ids]
    title, base, lines = review(db, ds, a) if action == "review" else report(ds, a)
    kind = "专题综述" if action == "review" else a.get("kind", "自定义")
    if "ids" in a:
        lines.insert(1, f"\n筛选范围为 {len(ds['records'])} 篇文献。")
    pool = {r["id"] for r in ds["records"]}
    w = ds["rks"]
    if action == "review":
        refs = {e["id"]: e for e in w["proofs"] if e["rid"] in pool and not e["stale"]}
        attached = {
            x["uid"] for x in w["edges"] if x["rid"] in pool or x["pid"] in refs
        }
        if attached:
            lines += ["", "## 关联知识与证据（候选需人工确认）", ""]
            for u in w["units"]:
                if u["id"] in attached:
                    lines.append(
                        f"- {u['kind']}{u['id']:06} · {u['state']} · {u['origin']} · {u['body']} · {u['conditions']}"
                    )
                    for x in w["edges"]:
                        if x["uid"] == u["id"] and x["pid"] in refs:
                            e = refs[x["pid"]]
                            lines.append(
                                f"  - {x['relation']} E{e['id']:06} · P{e['rid']:06} PDF p.{e['page']} {e['marker']}"
                            )
    else:
        lo, hi = map(str, period(a))
        within = lambda v: lo <= v["at"][:10] <= hi
        proofs = {e["id"] for e in w["proofs"] if e["rid"] in pool}
        units = {x["uid"] for x in w["edges"] if x["rid"] in pool or x["pid"] in proofs}
        lines += [
            "",
            "## 知识与核验（关联文献范围）",
            "",
            f"- 新增知识 {sum(within(u) for u in w['units'] if u['id'] in units)} 条，原文依据 {sum(within(e) for e in w['proofs'] if e['id'] in proofs)} 条。",
        ]
    base.mkdir(exist_ok=True, parents=True)
    path = base / (
        datetime.now().strftime("%Y%m%d-%H%M%S-%f-")
        + re.sub(r"[^\w.-]+", "-", title)[:48]
        + ".md"
    )
    text = "\n".join(lines) + "\n"
    if action == "report":
        import reliability
        a=dict(a, end=str(period(a)[1]))
        a["_verified"]=reliability.snapshot(db,a,text)
        errors=reliability.report_diff(text,a["_verified"])
        if errors:
            raise ValueError("报告关键指标与活动记录不一致："+"；".join(errors[:3]))
    with path.open("x", encoding="utf8") as f:
        f.write(text)
    rid = db.execute(
        "insert into outputs(kind,title,path,at,params) values(?,?,?,?,?)",
        (
            kind,
            title,
            path.relative_to(ROOT).as_posix(),
            now(),
            json.dumps(a, ensure_ascii=False),
        ),
    ).lastrowid
    return dict(id=rid, path=str(path), text=text)
