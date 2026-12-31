"""PDF caption inventory, independent of the AI summary and personal reading history."""

from pathlib import Path
import hashlib, json, re, unicodedata, collections
import study

VERSION = 1
CAP = re.compile(
    r"^(Fig(?:ure)?\.?|Table|图|表)\s*([1-9]\d{0,3}|[IVXLCDM]+)(?![a-z0-9])", re.I
)
BODY = re.compile(
    r"^(?:shows?|illustrates?|describes?|gives?|presents?|displays?|lists|provides?|reports?|contains?|depicts?|demonstrates?|summari[sz]es?|compares?|is|are|also|can|and|in|was|has|from|to|for|as|of|visualizes?|corroborates?)\b|^(?:显示|给出|所示|表明|展示|中|为|是|和|的|可见|列出)",
    re.I,
)
CONT = re.compile(r"^\(?\s*(?:continued|cont[.’\x27]?d?|续表?|接上页)\b", re.I)


def label(kind, num):
    if not num.isdecimal():
        if not re.fullmatch("X{0,3}(IX|IV|V?I{0,3})", num.upper()):
            return None
        nums = [dict(I=1, V=5, X=10)[k] for k in num.upper()] + [0]
        num = sum(-v if v < nums[i + 1] else v for i, v in enumerate(nums[:-1]))
    return ("表" if kind.lower() in ("table", "表") else "图") + str(int(num))


def clean(s):
    return " ".join(unicodedata.normalize("NFKC", s).replace("\xad", "").split())


def extract(pdf):
    import pymupdf

    found = {}
    warnings = []
    mentions = set()
    unreadable = []
    with pymupdf.open(pdf) as doc:
        if doc.needs_pass:
            raise ValueError("PDF 已加密，需要可读原文")
        total = len(doc)
        for n, p in enumerate(doc, 1):
            blocks = p.get_text("dict", flags=0)["blocks"]
            sizes = collections.Counter()
            for block in blocks:
                for l in block.get("lines", []):
                    for sp in l["spans"]:
                        sizes[round(sp["size"], 1)] += len(sp["text"])
            if not sizes or sum(sizes.values()) < 24:
                unreadable.append(n)
            body = sizes.most_common(1)[0][0] if sizes else 0
            for bi, b in enumerate(blocks):
                lines = b.get("lines", [])
                text = [clean("".join(sp["text"] for sp in l["spans"])) for l in lines]
                for i, s in enumerate(text):
                    if not s:
                        continue
                    first = not any(text[:i])
                    for ref in re.finditer(
                        r"(?<![a-zA-Z])(Fig(?:ure)?\.?|Table|图|表)\s*([1-9]\d{0,2})(?!\d)",
                        s,
                        re.I,
                    ):
                        mentions.add(label(*ref.groups()))
                    m = CAP.match(s)
                    if not m:
                        continue
                    key = label(*m.groups())
                    if not key:
                        continue
                    sp = lines[i]["spans"][0]
                    bold = bool(sp["flags"] & 16) or "bold" in sp["font"].lower()
                    small = sp["size"] < body - 0.25
                    tail = s[m.end() :].strip()
                    punct = tail.startswith((".", ":", "：", "|", "—", "–"))
                    title = tail.lstrip(" .:：|—–、")
                    cont = bool(CONT.match(title))
                    if not cont and (
                        BODY.match(title)
                        or re.match(
                            r"^[（(][a-zA-Z][)）]\s*(shows?|illustrates?|[.,;]|and\b)",
                            title,
                            re.I,
                        )
                    ):
                        continue
                    standalone = first and title[:1].isupper() and bool(tail)
                    if (
                        not cont
                        and not standalone
                        and not bold
                        and not small
                        and (not first or (not punct and m[1] not in ("图", "表")))
                    ):
                        continue
                    if not cont and not first and not bold and not punct:
                        continue
                    if re.match(r"^[,;，；\[]", title):
                        continue
                    for more in text[i + 1 : i + 4]:
                        if len(title) > 110 or CAP.match(more) or not more:
                            break
                        title += (" " if title else "") + more
                    if not title and bi + 1 < len(blocks) and key.startswith("表"):
                        following = blocks[bi + 1].get("lines", [])
                        if following:
                            line = clean(
                                "".join(sp["text"] for sp in following[0]["spans"])
                            )
                            if (
                                line[:12].isupper()
                                and len(line) > 10
                                and not CAP.match(line)
                            ):
                                title = line
                    title = re.split(r"(?<=[.。])\s+(?=\([a-zA-Z]\)|[A-Z])", title)[0]
                    title = title[:150].strip() or "图题或表题待核对"
                    old = found.get(key)
                    if cont:
                        if old and n <= old["end"] + 1:
                            old["end"] = max(n, old["end"])
                        else:
                            warnings.append(
                                f"{key} 第 {n} 页仅发现续页标记，请核对起始页"
                            )
                        continue
                    if old:
                        if old["start"] != n:
                            warnings.append(
                                f'{key} 在第 {old["start"]}、{n} 页重复出现，请核对'
                            )
                        continue
                    found[key] = dict(label=key, start=n, end=n, title=title)
                    if title == "图题或表题待核对":
                        warnings.append(f"{key} 第 {n} 页未读到标题")
    if unreadable:
        warnings.append(
            "文字层不足，可能漏识别，检查 PDF 第 "
            + "、".join(map(str, unreadable[:25]))
            + " 页"
        )
    if not found:
        warnings.append("未提取到可靠图表标题，请查看原文或手动补录")
    return dict(
        version=VERSION,
        pages=total,
        warnings=warnings,
        mentions=sorted(mentions),
        items=[
            dict(
                label=x["label"],
                page=(
                    str(x["start"])
                    if x["start"] == x["end"]
                    else f'{x["start"]}–{x["end"]}'
                ),
                title=x["title"],
            )
            for x in found.values()
        ],
    )


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def saved(db, rid):
    row = db.execute("select * from figure_catalog where rid=?", (rid,)).fetchone()
    return json.loads(row["payload"]) if row else {}


def write(db, rid, obj):
    db.execute(
        "insert or replace into figure_catalog(rid,payload) values(?,?)",
        (rid, json.dumps(obj, ensure_ascii=False)),
    )


def scan(r):
    pdf = Path(r["pdf_path"] or "")
    if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
        raise ValueError("尚无本地 PDF，请关联原文后更新索引")
    fp = sha(pdf)
    try:
        data = extract(pdf)
    except Exception as e:
        raise ValueError("PDF 无法提取图表，请检查文件或密码") from e
    if sha(pdf) != fp:
        raise ValueError("提取中原文已变化，请重试")
    return dict(data, hash=fp, at=study.now())


def ensure(db, r):
    """Best effort only. A missing PDF should never prevent template creation."""
    if saved(db, r["id"]):
        return
    try:
        write(db, r["id"], scan(r))
    except (OSError, ValueError):
        pass


def start(page):
    m = re.search(r"\d+", page)
    return int(m[0]) if m else 10**7


def info(db, r, probe=None):
    rid = r["id"]
    if not r["note_folder"]:
        return dict(items=[], warnings=["请先建立笔记模板"], token="", stale=False)
    d = study.folder(r)
    note = "" if study.optional_note(d) else study.document_path(d, "note").read_text("utf-8-sig")
    summary = study.document_path(d, "summary")
    text = summary.read_text("utf-8-sig") if summary.is_file() else ""
    curated = study.figure_index(text, note)
    done = {x[0] for x in study.cards(note)}
    old = saved(db, rid)
    p = Path(r["pdf_path"] or "")
    fp = sha(p) if p.is_file() else ""
    raw = probe if probe is not None else old
    stale = bool(raw and fp != raw["hash"])
    warnings = []
    if not fp:
        warnings.append("未关联可读的本地 PDF")
    elif not raw:
        warnings.append("尚未提取 PDF 图表，请校验并更新")
    elif stale:
        warnings.append("PDF 已更换，原自动索引已停用，请校验并更新")
    if raw and not stale:
        warnings.extend(raw["warnings"])
    detected = {x["label"]: x for x in raw.get("items", []) if not stale}
    merged = dict(detected)
    for x in curated:
        key = x["label"]
        if key in detected:
            if start(x["page"]) != start(detected[key]["page"]):
                warnings.append(
                    f'{key} 总结页码 {x["page"]} 与 PDF 提取页码 {detected[key]["page"]} 不一致'
                )
        elif detected:
            warnings.append(f"{key} 仅见于总结，请核对原文")
        merged[key] = dict(x, source="总结")
    if curated and (extra := detected.keys() - {x["label"] for x in curated}):
        warnings.append(
            "总结未列出 PDF 候选项：" + "、".join(k for k in detected if k in extra)
        )
    patches = old.get("patches", {})
    if patches and (stale or raw.get("hash") != old.get("hash")):
        warnings.append("原文版本变化，旧人工校订将在更新时归档，请重新核对")
        patches = {}
    for key, x in patches.items():
        if x is None:
            merged.pop(key, None)
        else:
            merged[key] = dict(x, source="人工校订")
    items = [
        dict(x, done=x["label"] in done, source=x.get("source", "PDF 提取"))
        for x in merged.values()
    ]
    items.sort(key=lambda x: start(x["page"]))
    pages = raw.get("pages", 0)
    for x in items:
        if pages and (
            not re.fullmatch(r"\d+(?:[–—-]\d+)?", x["page"])
            or any(not 1 <= int(n) <= pages for n in re.findall(r"\d+", x["page"]))
        ):
            warnings.append(x["label"] + " 页码异常")
    missing = set()
    for k in ["图", "表"]:
        nums = {int(v[1:]) for v in merged if v.startswith(k) and v[1:].isdigit()}
        if nums:
            missing.update(
                k + str(j) for j in range(1, min(1000, max(nums))) if j not in nums
            )
    if not stale:
        missing.update(set(raw.get("mentions", [])) - merged.keys())
    missing -= patches.keys()
    if missing:
        warnings.append(
            "编号跳跃或正文提及但未提取："
            + "、".join(sorted(missing, key=lambda k: (k[0], int(k[1:])))[:30])
        )
    if done - merged.keys():
        warnings.append(
            "已有笔记未列入索引：" + "、".join(sorted(done - merged.keys()))
        )
    token = study.hashtext(json.dumps([fp, old, curated, sorted(done)], sort_keys=True))
    return dict(
        items=items,
        warnings=warnings,
        stale=stale,
        token=token,
        pages=pages,
        at=old.get("at", ""),
        manual=list(patches),
        available=bool(fp),
    )


def manage(db, r, a):
    if not r["note_folder"]:
        raise ValueError("请先建立笔记")
    if not db.in_transaction:
        db.execute("begin immediate")
    rid = r["id"]
    old = saved(db, rid)
    current = info(db, r)
    if a.get("token") is not None and a["token"] != current["token"]:
        raise ValueError("索引或原文已变，请刷新后重试")
    action = a.get("operation", "check")
    if action in ("check", "update"):
        raw = scan(r)
        if old.get("hash") == raw["hash"]:
            raw["patches"] = old.get("patches", {})
        if action == "check":
            diff = []
            prev = {x["label"]: x for x in old.get("items", [])}
            new = {x["label"]: x for x in raw["items"]}
            for k in dict.fromkeys([*prev, *new]):
                if prev.get(k) != new.get(k):
                    diff.append(
                        (
                            "新增 "
                            if k not in prev
                            else "移除 " if k not in new else "变化 "
                        )
                        + k
                    )
            return dict(info(db, r, raw), changes=diff)
        if old and not raw["items"] and old["items"] and old["hash"] == raw["hash"]:
            raise ValueError("本次未识别到图表，保留旧记录，请检查 PDF")
    else:
        if action not in ("edit", "exclude", "reset") or not old or current["stale"]:
            raise ValueError("请先更新 PDF 图表索引")
        if not a.get("token"):
            raise ValueError("请刷新索引")
        raw = dict(old, patches=dict(old.get("patches", {})))
        k = a["label"].strip()
        if not re.fullmatch(r"[图表][1-9]\d{0,3}[a-zA-Z]?", k):
            raise ValueError("编号示例：图3 或 表2")
        if action == "reset":
            raw["patches"].pop(k, None)
        elif action == "exclude":
            if any(x["label"] == k and x["done"] for x in current["items"]):
                raise ValueError("已整理的卡片不能排除")
            raw["patches"][k] = None
        else:
            page = str(a["page"]).strip().replace("-", "–")
            title = a["title"].strip()
            if (
                not re.fullmatch(r"\d{1,5}(?:–\d{1,5})?", page)
                or not title
                or len(title) > 300
            ):
                raise ValueError("请填写标题及 PDF 页码，如 3 或 5–6")
            ns = list(map(int, page.split("–")))
            if not 1 <= ns[0] <= ns[-1] <= raw["pages"]:
                raise ValueError("页码超出范围或起止颠倒")
            raw["patches"][k] = dict(label=k, page=page, title=title)
    if info(db, r)["token"] != current["token"]:
        raise ValueError("原文或笔记已变化，请刷新后重试")
    if old:
        db.execute(
            "insert into figure_catalog_history(rid,at,payload) values(?,?,?)",
            (rid, study.now(), json.dumps(old, ensure_ascii=False)),
        )
    write(db, rid, raw)
    return info(db, r)
