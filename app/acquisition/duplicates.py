"""On-demand, read-only inventory. No implicit repairs or file changes."""

from collections import defaultdict
from pathlib import Path
import re
import pymupdf
import ledger
import study
from .identity import fingerprint


def inspect(db):
    root = study.ROOT.resolve()

    def paths(part, pattern):
        base = root / part
        if not base.resolve().is_relative_to(root):
            return
        for p in sorted(base.rglob(pattern)):
            if p.is_file() and p.resolve().is_relative_to(base.resolve()):
                yield p

    def rel(p):
        return p.relative_to(root).as_posix()

    found = []

    def issue(kind, reason, files):
        found.append(
            dict(kind=kind, reason=reason, paths=sorted({rel(f) for f in files}))
        )

    records = list(db.execute("select id,doi_key,pdf_path,note_path from records"))
    bound = {Path(r["pdf_path"]): r["doi_key"] for r in records if r["pdf_path"]}
    folders = {Path(r["note_path"]): r["doi_key"] for r in records if r["note_path"]}
    hashes = defaultdict(list)
    by_doi = defaultdict(dict)
    pdf_count = doc_count = unidentified = 0
    for base in ("papers", "inbox/pdf"):
        for p in paths(base, "*.pdf"):
            pdf_count += 1
            try:
                sha = fingerprint(p)
                hashes[sha].append(p)
                with pymupdf.open(p) as pdf:
                    first = re.split(
                        r"(?im)^\s*(?:references|bibliography)\s*$", pdf[0].get_text()
                    )[0][:5500]
                ids = {
                    ledger.normalize_doi(x)
                    for x in ledger.iter_dois(first)
                }
                known = bound.get(p)
                if known and ids and known not in ids:
                    issue("身份冲突", "首页 DOI 和现有关联不一致", [p])
                doi = known or (next(iter(ids)) if len(ids) == 1 else None)
                if doi:
                    by_doi[doi][p] = sha
                else:
                    unidentified += 1
            except (OSError, RuntimeError, ValueError, IndexError):
                issue("无法读取", "请检查 PDF 文件", [p])
    originals = 0
    for files in hashes.values():
        archive = [p for p in files if p.is_relative_to(root / "papers")]
        incoming = [p for p in files if p not in archive]
        if archive and incoming:
            originals += 1
        for group in (archive, incoming):
            if len(group) > 1:
                issue("相同 PDF", "SHA-256 一致，保留原始文件与当前关联", group)
    for doi, items in by_doi.items():
        if len(set(items.values())) > 1:
            issue(
                "PDF 版本待核对", doi + " · 文件内容不同，可能是其他版本或附件", items
            )
    by_folder = defaultdict(list)
    by_role = defaultdict(list)
    for p in paths("notes", "*.md"):
        if any(
            x.startswith((".", "_"))
            or x.lower() in {"assets", "backups", "revisions", "history", "images"}
            for x in p.relative_to(root / "notes").parts[:-1]
        ):
            continue
        match = re.fullmatch(
            r"(index|summary|note|analysis)(?:[\s._(（-].*|副本.*)?", p.stem, re.I
        )
        if not match:
            continue
        doc_count += 1
        try:
            with p.open(encoding="utf-8-sig", errors="replace") as f:
                head = f.read(12000)
            front = re.match(r"\A---\s*\n(.*?)\n---", head, re.S)
            m = (
                re.search(r"""(?im)^doi\s*:\s*["']?([^"'\s]+)""", front[1])
                if front
                else None
            )
            doi = ledger.normalize_doi(m[1]) if m else ""
            by_folder[p.parent].append((p, doi))
            by_role[(p.parent, match[1].lower())].append(p)
        except OSError:
            issue("无法读取", "请检查笔记文件", [p])
    groups = defaultdict(set)
    for folder, docs in by_folder.items():
        keys = {d for _, d in docs if d}
        if folders.get(folder):
            keys.add(folders[folder])
        if len(keys) > 1:
            issue("笔记身份冲突", "同目录文档或台账的 DOI 不一致", [p for p, _ in docs])
        for d in keys:
            groups[d].add(folder)
    for d, dirs in groups.items():
        if len(dirs) > 1:
            issue("重复笔记目录", d + " · 同一 DOI 对应多个目录", dirs)
    for (folder, role), files in by_role.items():
        if len(files) > 1:
            try:
                identical = len({fingerprint(p) for p in files}) == 1
                issue(
                    "相同笔记副本" if identical else "笔记差异待核对",
                    role
                    + ".md · "
                    + ("内容一致" if identical else "内容不同，保留各份修改"),
                    files,
                )
            except OSError:
                issue("无法读取", "无法比较文件指纹", files)
    return dict(
        pdfs=pdf_count,
        documents=doc_count,
        folders=len(by_folder),
        unidentified=unidentified,
        retained=originals,
        issues=found,
    )
