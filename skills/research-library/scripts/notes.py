"""本地文献台账 → 图表笔记。Python 3.10+，仅使用标准库。"""

import argparse
import json
import re
import sys
import unicodedata
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[3]


def key(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s or "").casefold())


def doi(s):
    return re.sub(
        r"^(?:doi\s*:\s*|https?://(?:dx\.)?doi\.org/)",
        "",
        unquote(s or "").strip().casefold(),
    ).rstrip(".。")


def lookup(db, query):
    rows = {
        r["id"]: dict(r)
        for r in db.execute(
            "SELECT id,title,year,doi,journal,doc_type,keywords,status,pdf_path,note_path FROM records"
        )
    }
    for r in rows.values():
        r["paths"] = [r["pdf_path"]] if r["pdf_path"] else []
    for path, rid in db.execute("SELECT path,matched_id FROM files"):
        if rid in rows and path and path not in rows[rid]["paths"]:
            rows[rid]["paths"].append(path)
    q = query.strip().strip('"')
    name = Path(q).name.casefold()
    stem = key(re.sub(r"(?i)\.pdf$", "", name))
    if re.fullmatch(r"(?i)P\d+",q):q="id:"+q[1:]
    d = doi(q)

    def rank(r):
        if re.fullmatch(r"(?i)id:\d+", q):
            return 1 if r["id"] == int(q[3:]) else 0
        if re.match(r"10\.\d{4,9}/", d):
            return 1 if d == doi(r["doi"]) else 0
        if any(Path(q) == Path(p) for p in r["paths"]):
            return 5
        if any(Path(p).name.casefold() == name for p in r["paths"]):
            return 4
        if not stem:
            return 0
        options = [key(r["title"]), *(key(Path(p).stem) for p in r["paths"])]
        if stem in options:
            return 3
        if q.lower().endswith(".pdf") and key(r["title"]) == key(
            re.sub(r"^\d{4}[-_ ]", "", name[:-4])
        ):
            return 2
        return int(any(stem in s for s in options))

    scores = {i: rank(r) for i, r in rows.items()}
    best = max(scores.values(), default=0)
    return [r for i, r in rows.items() if best and scores[i] == best]


def existing(root, r, ledger):
    matches = []
    linked = Path(r["note_path"]) / "note.md" if r["note_path"] else None
    for note in root.glob("*/note.md"):
        if note.parent.name.startswith(("_", ".")):
            continue
        meta = ledger._note_meta(note)
        a, b = doi(meta["doi"]), doi(r["doi"])
        same = key(meta["title"]) == key(r["title"]) and bool(key(r["title"]))
        if a and b and a == b or same and not (a and b):
            matches.append(note)
        elif note == linked or same:
            raise ValueError(f"已有笔记的题录冲突，请核对 {note}")
    if linked and linked.is_file() and linked not in matches:
        raise ValueError(f"已有其他关联，请核对 {linked}")
    if len(matches) > 1:
        raise ValueError(f"发现多份笔记，请核对 {matches}")
    return next(iter(matches), None)


def render(template, r, folder, short):
    title = " ".join((r["title"] or "").split())
    tags = list(
        dict.fromkeys(
            t.strip() for t in re.split("[,;；，]", r["keywords"] or "") if t.strip()
        )
    )
    if "distributed acoustic sensing" in title.lower() or re.search(r"\bDAS\b", title):
        if "das" not in {t.lower() for t in tags}:
            tags.insert(0, "DAS")
    fields = dict(
        title=title,
        year=int(r["year"]),
        doi=doi(r["doi"]),
        type=r["doc_type"] or "",
        tags=tags,
        status="quick-note",
    )
    header, body = template.split("\n---\n", 1)
    for k, v in fields.items():
        header, count = re.subn(
            "^" + k + ":.*$",
            lambda _: k + ": " + json.dumps(v, ensure_ascii=False),
            header,
            flags=re.M,
        )
        if count != 1:
            raise ValueError("模板缺少字段或字段重复 " + k)
    body = body.replace("{{简短标题}}", short or title).replace(
        "{{笔记文件夹}}", folder
    )
    return header + "\n---\n" + body


sys.path.insert(0, str(ROOT / "app"))


def run(args):
    import ledger, study

    full = getattr(args, "full_review", False)
    if full and args.action != "sync":
        raise ValueError("--full-review 只用于 sync")
    with closing(ledger.connect()) as db, db:
        hits = lookup(db, args.query)
        if len(hits) != 1:
            return dict(result="ambiguous" if hits else "not_found", candidates=hits)
        row = hits[0]
        if args.action == "create":
            study.create(db, row["id"], args.slug, args.short)
        row = db.execute("select * from records where id=?", (row["id"],)).fetchone()
        note = existing(ROOT / "notes", row, ledger)
        if args.action == "sync":
            if note:
                directory = note.parent
                ledger.link_note(db, row["id"], directory)
            elif row["note_folder"] and study.optional_note(study.folder(row)):
                directory = study.folder(row)
            else:
                raise ValueError("没有笔记")
            study.index_notes(db)
            import scholar
            docs = [f"{k}:{row['id']}" for k in ("summary","note","analysis")
                    if study.document_path(directory,k).exists()]
            if full:
                if len(docs) != 3 or not scholar.versions(db, [row["id"]]):
                    raise ValueError("全量三项复核需要三份正文和本地 PDF")
                for doc in docs:
                    scholar.scan(db, doc, incremental=False)
            audits = scholar.refresh(db, docs)
            if full and (len(audits) != 3 or any("error" in x for x in audits)):
                raise ValueError("未完整建立全量复核批次，已回滚")
            study.quality.run(db,"Codex 同步笔记")
        return dict(
            handoff=[dict(doc=x["doc"],run=x["run"]) for x in audits if x.get("pending")]
                    if args.action=="sync" else [],
            audits=audits if args.action=="sync" else [],
            result="existing" if note else "found",
            note=str(note) if note else None,
            record=hits[0],
            pdf=next((p for p in hits[0]["paths"] if Path(p).is_file()), None),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["find", "create", "sync"])
    parser.add_argument("query")
    parser.add_argument("--slug")
    parser.add_argument("--short")
    parser.add_argument("--full-review", action="store_true",
                        help="仅明确要求三项从头复核时使用，旧判断保留在历史批次")
    print(json.dumps(run(parser.parse_args()), ensure_ascii=False, indent=2))
