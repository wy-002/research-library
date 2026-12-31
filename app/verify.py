"""Structural and cross-document checks, without speculative content judgements."""

import re, json
from pathlib import Path
from datetime import datetime, timedelta
from urllib.parse import urlsplit, unquote
import study


def key(x):
    raw = [x.get(k) for k in ("rid", "area", "text", "file", "line")]
    return study.hashtext(json.dumps(raw, ensure_ascii=False))[:24]


def compare(db, result):
    mode = result["mode"]
    prev = db.execute(
        "select id,payload from checks where json_extract(payload,'$.mode')=? order by id desc limit 1",
        (mode,),
    ).fetchone()
    previous = (
        {key(x): x for x in json.loads(prev["payload"])["issues"]} if prev else {}
    )
    for item in result["issues"]:
        item["key"] = key(item)
        item["change"] = (
            "持续" if previous.pop(item["key"], None) else ("新增" if prev else "首次")
        )
    result["previous"] = prev["id"] if prev else None
    result["cleared"] = [
        {k: x.get(k) for k in ("rid", "area", "text", "file", "line")}
        for x in previous.values()
    ]


def summary_state(raw):
    header = re.match(r"\A---\n(.*?)\n---(?:\n|$)", raw, re.S)
    state = (
        re.search(r"(?m)^status:\s*['\"]?([^'\"\n]+)", header[1]) if header else None
    )
    return state[1].strip() if state else ""


def label_issues(raw):
    """Check optional summary labels without invalidating legacy documents."""
    seen = set()
    for i, line in enumerate(re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), raw, flags=re.S).splitlines(), 1):
        match = re.match(r"^(研究标签|方法标签)[：:](.*)$", line.replace("**", "").strip())
        if not match:
            continue
        key, values = match.groups()
        labels = [v.strip() for v in re.split(r"[,，、；;]", values)]
        if key in seen:
            yield i, key + "重复，请合并为一行"
        if not 2 <= len(labels) <= 4 or any(not x or len(x)>45 for x in labels) or len(set(labels)) != len(labels):
            yield i, key + "建议填写 2–4 个不重复短词，依据不足可省略"
        seen.add(key)


def prose(raw):
    raw = re.sub(r"\A---\n.*?\n---\n|<!--.*?-->", "", raw, flags=re.S)
    return re.sub(
        r"(?m)^(?:#{1,6} .*|> 台账对应：.*|\[.*?\]\(.*?\).*|\|.*|---)\s*$", "", raw
    ).strip()


def pages(db, r, flag, deep):
    import pymupdf

    rid = r["id"]
    p = Path(r["pdf_path"] or "")
    if not p.is_file():
        return 0
    n, first, last = db.execute(
        "select count(*),min(num),max(num) from pages where rid=?", (rid,)
    ).fetchone()
    if not n or first != 1 or n != last:
        flag(rid, "索引", "原文索引为空或页码不连续，请更新索引", "待核对")
    if not deep:
        return n
    try:
        with pymupdf.open(p) as doc:
            if not doc.is_pdf or doc.needs_pass or not len(doc):
                raise ValueError()
            if len(doc) != n:
                flag(rid, "索引", f"PDF 共 {len(doc)} 页，页索引有 {n} 页")
            cached = dict(db.execute("select num,text from pages where rid=?", (rid,)))
            mismatch = []
            norm = lambda s: re.sub(r"\s+", "", s or "")
            for page in doc:
                number = page.number + 1
                if number in cached and norm(page.get_text()) != norm(cached[number]):
                    mismatch.append(number)
            if mismatch:
                flag(
                    rid,
                    "索引",
                    f"有 {len(mismatch)} 页文本与原文不符，首个差异在第 {mismatch[0]} 页，请重建索引",
                )
            return len(doc)
    except Exception:
        flag(rid, "PDF", "不能完整读取 PDF，请检查加密、文件损坏或格式")
        return 0


def check_links(p, raw, rid, flag, sizes):
    from quality import md

    for token in md.parse(
        re.sub("<!--.*?-->", lambda m: "\n" * m[0].count("\n"), raw, flags=re.S)
    ):
        for t in token.children or []:
            if t.type not in ("image", "link_open"):
                continue
            url = t.attrGet("href") or t.attrGet("src") or ""
            line = token.map[0] + 1 if token.map else 0
            area = "报告" if rid is None else "链接"

            def bad(s):
                flag(rid, area, s, "错误", p.name, line)

            try:
                u = urlsplit(url)
                if u.scheme in ["http", "https", "mailto"]:
                    continue
                if not u.path:
                    continue
                rel = unquote(u.path)
                if u.scheme or u.netloc or Path(rel).is_absolute():
                    bad("引用超出当前文献库")
                    continue
                path = (p.parent / rel).resolve()
                base = p.parent if rid and t.type == "image" else study.ROOT
                if not path.is_relative_to(base):
                    bad("引用越出允许的目录")
                    continue
                if path.name == "summary.md" and not path.exists():
                    path = study.document_path(path.parent, "summary")
                if not path.is_file():
                    bad("本地文件不存在：" + rel)
                    continue
                if path.suffix.lower() == ".pdf" and u.fragment.startswith("page="):
                    n = sizes.get(path)
                    if (
                        not u.fragment[5:].isdigit()
                        or int(u.fragment[5:]) < 1
                        or (n and int(u.fragment[5:]) > n)
                    ):
                        bad("引用 PDF 页码越界：" + u.fragment)
                if path.suffix == ".md" and re.fullmatch(
                    r"(fig|table)\d+[a-z]?", u.fragment
                ):
                    label = u.fragment.replace("fig", "图").replace("table", "表")
                    if label not in {
                        x[0] for x in study.cards(path.read_text("utf-8-sig"))
                    }:
                        bad("目标笔记缺少 " + label)
            except (OSError, ValueError, RuntimeError):
                bad("无法解析本地引用")


def documents(db, r, d, text, n, flag, counts, sizes):
    rid = r["id"]

    def note(msg, level="待核对", line=None):
        flag(rid, "笔记", msg, level, "note.md", line)

    cards = []
    if not study.optional_note(d):
        if not text.startswith("---\n"):
            note("缺少题录头部")
        year = study.ledger._note_meta(d / "note.md").get("year")
        if year and r["year"] and str(year) != str(r["year"]):
            note("年份和台账不一致")
        cards = [x[0] for x in study.cards(text)]
        if not cards and not prose(text):
            note("仅有框架，尚未填写正文；不影响本人阅读状态", "提示")
        check_links(d / "note.md", text, rid, flag, sizes)
    if (d / "summary.md").exists() and (d / "summery.md").exists():
        note("存在两份不同拼写的总结文件，请确认保留版本")
    try:
        p = study.document_path(d, "summary")
        if not p.is_file():
            if r["ai"] in ("全文总结", "仅摘要"):
                note("已登记 AI 总结但文件不存在", "错误")
            return
        counts["AI 总结"] += 1
        raw = p.read_text("utf-8-sig")
    except (OSError, ValueError):
        note("总结文件路径异常或不可读", "错误")
        return

    def summary(msg, level="待核对", line=None):
        flag(rid, "AI 总结", msg, level, p.name, line)

    check_links(p, raw, rid, flag, sizes)
    for line, msg in label_issues(raw):
        summary(msg, "待核对", line)
    state = summary_state(raw)
    if state not in ("待整理", "全文已核对", "摘要已核对"):
        summary("状态缺失或不识别，请核对文件头 status")
    if state in ("全文已核对", "摘要已核对") and not prose(raw):
        summary("标记为已核对，实际没有总结正文", "错误")
    if state == "全文已核对" and not re.search(
        r"(?i)(?:PDF|第\s*\d+\s*页|p\.\s*\d+|#page=)", raw
    ):
        summary("全文总结缺少可追溯的原文页码")
    if not prose(raw) and state == "待整理":
        summary("总结模板尚未填写", "提示")
    idx = []
    for line, s in enumerate(raw.splitlines(), 1):
        if re.search(r"\{\{.+?\}\}", s):
            summary("存在未替换的模板字段", "待核对", line)
        m = re.match(r"^\|\s*([图表])\s*(\d+[a-z]?)\s*\|([^|]*)\|", s)
        if m:
            label = m[1] + m[2]
            if label in idx:
                summary(label + " 索引重复", "错误", line)
            idx.append(label)
            if "已整理" in s and label not in cards:
                summary(label + " 标记已整理但没有对应卡片", "错误", line)
            if n and any(int(v) < 1 or int(v) > n for v in re.findall(r"\d+", m[3])):
                summary(label + " 的 PDF 页码超出范围", "错误", line)
        for v in re.findall(r"(?i)PDF\s*(?:第|p\.?)?\s*(\d+)", s):
            if n and not 1 <= int(v) <= n:
                summary(f"引用第 {v} 页，但 PDF 总共 {n} 页", "错误", line)
    if state == "全文已核对":
        if (
            not idx
            and not db.execute(
                "select 1 from figure_catalog where rid=?", (rid,)
            ).fetchone()
        ):
            summary("未找到全文图表索引，请确认原文是否有图表")
        elif idx and any(k not in idx for k in cards):
            summary("已有笔记卡片未收录在全文索引")
    seq = [idx.index(k) for k in cards if k in idx]
    if seq != sorted(seq):
        summary("精读卡片顺序与全文索引不一致")


def cross(db, docs, total, flag, deep):
    sizes = {}
    bypath = {}
    registered = set()
    for r in docs:
        rid = r["id"]
        if r["downloaded_at"] and r["added_at"] and r["downloaded_at"] < r["added_at"]:
            flag(rid, "时间", "下载早于收录，请确认是否为历史补录", "待核对")
        if r["pdf_path"]:
            p = Path(r["pdf_path"])
            if p in bypath:
                flag(rid, "PDF", f"与 #{bypath[p]} 共用同一 PDF，请核对题录", "待核对")
            bypath[p] = rid
            sizes[p] = pages(db, r, flag, deep)
        if r["note_folder"]:
            registered.add(r["note_folder"].lower())
    total["AI 总结"] = 0
    for r in docs:
        if not r["note_folder"]:
            continue
        try:
            d = study.folder(r)
            text = "" if study.optional_note(d) else study.secure(d, "note.md").read_text("utf-8-sig")
            documents(
                db, r, d, text, sizes.get(Path(r["pdf_path"] or "")), flag, total, sizes
            )
        except (OSError, ValueError):
            flag(r["id"], "笔记", "无法读取或解析 Markdown，请检查 UTF-8 与目录")
    for p in study.NOTES.glob("*/note.md"):
        if (
            not p.parent.name.startswith((".", "_"))
            and p.parent.name.lower() not in registered
        ):
            flag(None, "笔记", "未关联的笔记目录：" + p.parent.name, "待核对")
    for o in study.rows(db, "select * from outputs"):
        try:
            p = study.secure(study.ROOT, o["path"])
            if not p.is_file():
                continue
            raw = p.read_text("utf-8-sig")
            if not raw.strip():
                flag(None, "报告", "报告为空：" + p.name)
            check_links(p, raw, None, flag, sizes)
            params = json.loads(o["params"])
            missing = set(params.get("ids", [])) - {r["id"] for r in docs}
            if missing:
                flag(None, "报告", p.name + " 引用了已不存在的题录", "待核对")
        except (OSError, ValueError, TypeError):
            flag(None, "报告", "报告或生成参数不可读：" + o["path"])
    for row in db.execute(
        "select rid from history where seconds<0 or seconds>86400 or datetime(at) is null"
    ):
        flag(row[0], "时间", "阅读时长或活动时间异常")
    for row in db.execute("select rid,started from running"):
        try:
            if abs(datetime.now() - datetime.fromisoformat(row[1])) > timedelta(
                hours=8
            ):
                flag(
                    row[0],
                    "时间",
                    "计时已持续超过 8 小时，请确认是否忘记暂停",
                    "待核对",
                )
        except ValueError:
            flag(row[0], "时间", "计时起点不可读")
