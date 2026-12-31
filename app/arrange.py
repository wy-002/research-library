"""Insert whole Markdown cards without rewriting surrounding text or user comments."""

import re, os, tempfile
import study


def atomic(p, text):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf8", dir=p.parent, delete=False
    ) as f:
        f.write(text)
    os.replace(f.name, p)


def insert(db, a):
    r = study.record(db, int(a["id"]))
    d = study.folder(r)
    p = d / "note.md"
    text = p.read_text("utf-8-sig")
    s = study.document_path(d, "summary")
    summary = s.read_text("utf-8-sig") if s.exists() else ""
    card = a["card"].strip()
    if (
        not re.match(r"^###\s*(图|表)\s*\d+", card)
        or len(study.CARD.findall(card)) != 1
        or re.search(r"(?m)^#{1,2} ", card)
    ):
        raise ValueError("只接受单张 ### 图 N：标题 或表格卡片")
    labels = [c[0] for c in study.cards(card)]
    if len(labels) != 1:
        raise ValueError("请按索引逐项插入单张图表")
    label = labels[0]
    if label in {x[0] for x in study.cards(text)}:
        return {"result": "preserved"}
    import figindex

    catalog = figindex.info(db, r)
    if catalog["stale"]:
        raise ValueError("PDF 已变更，请先校验并更新图表索引")
    indexed = [row["label"] for row in catalog["items"]]
    if indexed and label not in indexed:
        raise ValueError(f"{label} 不在本篇图表索引中，请先核对原文和索引")
    for image in re.findall(r"!\[.*?\]\(([^)]+)\)", card):
        if not image.startswith("assets/") or not study.secure(d, image).is_file():
            raise ValueError("缺少本地图片 " + image)
    order = indexed or a.get("order") or []

    def key(k):
        m = re.match(r"([图表])(\d+)(.*)", k)
        return (order.index(k) if k in order else len(order), int(m[2]), m[3], m[1])

    start = text.index("## 重点图表")
    next_section = re.search(r"(?m)^## ", text[start + 1 :])
    pos = (start + 1 + next_section.start()) if next_section else len(text)
    for m in study.CARD.finditer(text, start, pos):
        k = m[1] + re.split("[–—-]", m[2])[0]
        if k[0] != label[0] and (k not in order or label not in order):
            raise ValueError("混排请先提供完整的原文 order，或完善 summary.md 的索引")
        if (
            key(k) > key(label)
            if (k in order) == (label in order)
            else key(k)[1:] > key(label)[1:]
        ):
            pos = m.start()
            break
    anchor = "fig" if label.startswith("图") else "table"
    anchor += label[1:]
    card = (
        card.split("\n", 1)[0]
        + "\n\n"
        + "\n".join(card.split("\n")[1:])
    )
    if (s.read_text("utf-8-sig") if s.exists() else "") != summary:
        raise ValueError("图表索引已变化，请重新读取")
    if p.read_text("utf-8-sig") != text:
        raise ValueError("笔记已被外部修改")
    atomic(p, text[:pos].rstrip() + "\n\n" + card.rstrip() + "\n\n" + text[pos:])
    if summary and summary == s.read_text("utf-8-sig"):
        updated = re.sub(
            r"(?m)^(\|\s*"
            + label[0]
            + r"\s*"
            + re.escape(label[1:])
            + r"\s*\|[^|\n]*\|[^|\n]*\|)[^|\n]*\|[ \t]*$",
            lambda m: m[1] + "[已整理](note.md#" + anchor + ")|",
            summary,
        )
        if updated != summary:
            atomic(s, updated)
    study.index_notes(db)
    import scholar

    audits = scholar.refresh(
        db,
        [
            f"{k}:{int(a['id'])}"
            for k in ("note", "summary")
            if study.document_path(d, k).exists()
        ],
    )
    study.quality.run(db, "插入图表")
    return {"result": "inserted", "audits": audits, "note": str(p)}


def revise(db, a, preview=False):
    """CLI-only, versioned replacement of a single explanatory line, never an entire card."""
    from datetime import datetime
    import hashlib
    import figindex, scholar

    if not preview and not db.in_transaction:
        db.execute("begin immediate")
    rid = int(a["id"])
    label = a["label"]
    if not re.fullmatch(r"[图表][1-9]\d*[a-zA-Z]?", label):
        raise ValueError("每次只重新整理一个图表编号")
    r = study.record(db, rid)
    catalog = figindex.info(db, r)
    if not catalog.get("available") or catalog["stale"]:
        raise ValueError("请先检查 PDF 和图表索引")
    if not any(i["label"] == label and i["done"] for i in catalog["items"]):
        raise ValueError("未找到索引中的已整理卡片")
    p = study.document_path(study.folder(r), "note")
    raw = p.read_bytes()
    text = raw.decode("utf-8-sig")
    version = hashlib.sha256(raw).hexdigest()
    visible = re.sub(r"<!--.*?-->", lambda m: " " * len(m[0]), text, flags=re.S)
    hits = []
    for m in study.CARD.finditer(visible):
        labels = [m[1] + n for n in re.split("[–—-]", m[2])]
        if label in labels:
            hits.append((m, labels))
    if len(hits) != 1:
        raise ValueError("图表标题不唯一，未写入")
    m, labels = hits[0]
    at = m.end()
    end = re.search(r"(?m)^#{1,3}[ \t]", visible[at:])
    stop = at + end.start() if end else len(text)
    body = text[at:stop]
    shown = visible[at:stop]
    field = "简要解释" if len(labels) == 1 else f"补充解读（{label}）"
    prefix = f"- **{field}**："
    lines = list(re.finditer(r"(?m)^" + re.escape(prefix) + r"[^\r\n]*", shown))
    if len(lines) > 1:
        raise ValueError("同一卡片存在多条同名解读，请先核对")
    old = ""
    if lines:
        lo, hi = lines[0].span()
        old = body[lo:hi]
        if old != shown[lo:hi] or re.search(
            r"!\[|我的想法|个人批注|个人思考|<img", old, re.I
        ):
            raise ValueError("解读行含受保护内容，未写入")
    else:
        mark = re.search(r"(?m)^[ \t]*(?:[-*] )?\**(?:我的|个人)", shown)
        lo = hi = len(body[: mark.start() if mark else len(body)].rstrip())
    if preview:
        return dict(
            id=rid,
            label=label,
            version=version,
            token=catalog["token"],
            shared=labels,
            field=field,
            previous=old,
            card=text[m.start() : stop],
        )
    if a.get("version") != version or a.get("token") != catalog["token"]:
        raise ValueError("笔记、原文或索引已变化，请重新读取 card-context")
    value = a["explanation"].strip()
    if (
        not value
        or len(value.splitlines()) != 1
        or re.search(r"!\[|<!--|<img|我的想法|个人批注|个人思考", value, re.I)
    ):
        raise ValueError("只提交核读后的单行解读，不得包含图片或个人批注")
    line = prefix + value
    if old == line:
        return dict(result="unchanged")
    nl = "\r\n" if "\r\n" in text else "\n"
    content = text[: at + lo] + ("" if old else nl + nl) + line + text[at + hi :]
    backup = (
        study.ROOT
        / "backups"
        / "revisions"
        / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        / p.relative_to(study.ROOT)
    )
    backup.parent.mkdir(parents=True, exist_ok=False)
    backup.write_bytes(raw)
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as tmp:
        tmp.write(
            content.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf8")
        )
    from pathlib import Path

    stage = Path(tmp.name)
    try:
        if p.read_bytes() != raw or figindex.info(db, r)["token"] != a["token"]:
            raise ValueError("文件已变化，请重新读取")
        os.replace(stage, p)
    finally:
        stage.unlink(missing_ok=True)
    study.index_notes(db)
    audits = scholar.refresh(db, [f"note:{rid}"])
    study.quality.run(db, "重新整理图表")
    return dict(
        result="revised", label=label, field=field, backup=str(backup), audits=audits
    )
