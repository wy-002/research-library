"""Read-only handoff check. This does not validate scientific truth."""
import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "app"))
import ledger, study, scholar, figindex


def inspect(db, rid, modules):
    r = study.record(db, rid)
    result = {"paper": f"P{rid:06}", "stage": r["stage"], "documents": {}, "blockers": []}
    problems = result["blockers"]
    if not r["note_folder"]:
        problems.append("未建档")
        return result
    directory = study.folder(r)
    if not scholar.versions(db, [rid]):
        problems.append("缺少原文")
    for module in modules:
        doc = f"{module}:{rid}"
        path = study.document_path(directory, module)
        row = db.execute("select max(id) from audit_runs where doc=?", (doc,)).fetchone()
        if not path.is_file() or not row[0]:
            problems.append(doc + (" 缺文件" if not path.is_file() else " 无复核批次"))
            continue
        run = scholar.read(db, row[0])
        entries = run["items"]
        pending = [v["line"] for v in entries if not v["records"]]
        latest = [(i["line"], i["records"][-1]) for i in entries if i["records"]]
        attention = [item["line"] for item in entries if scholar.attention(item)]
        verified = [i for i in entries if any(v.get("reviewer") == "source_verifier"
                    and v["actor"] == "AI" for v in i["records"])]
        second = [item for item in entries if item.get("peer")]
        disputes = [i["line"] for i in second if i["peer"]["disputed"] and i["records"][-1]["actor"]!="人工"]
        if run["stale"] or pending or not entries:
            problems.append(doc + (" 版本变化" if run["stale"] else " 有待核读行" if pending else " 空框架或无论述"))
        result["documents"][doc] = dict(run=row[0], total=len(entries),
            reused=sum(bool(v.get("fromRun")) for v in entries), stale=run["stale"],
            verifier_new=sum(not i.get("fromRun") for i in verified),
            verifier_reused=sum(bool(i.get("fromRun")) for i in verified),
            evidence_refs=sum(len(v["refs"]) for i in entries for v in i["records"] if v["actor"]=="AI"),
            pending=pending, attention=attention, second=len(second), disputes=disputes,
            verdicts=dict(Counter(v["verdict"] for _, v in latest)))
    if "note" in modules:
        catalog = figindex.info(db, r)
        labels = [x["label"] for x in catalog["items"]]
        raw = study.document_path(directory, "note")
        cards = list(study.cards(raw.read_text("utf-8-sig"))) if raw.exists() else []
        done = [c[0] for c in cards]
        expected = [label for label in labels if label in done]
        if done != expected or catalog["stale"]:
            problems.append("图表编号、顺序或索引版本需要核查")
        for src in re.findall(r"!\[[^\]]*\]\((assets/[^)]+)\)",raw.read_text("utf-8-sig") if raw.exists() else ""):
            if not study.secure(directory,src).is_file():
                problems.append("图片缺失 "+src)
        result["figures"] = dict(indexed=len(labels), cards=len(done),
            remaining=[x for x in labels if x not in done], warnings=catalog["warnings"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="只读检查文献分析交付状态，不进行人工确认")
    parser.add_argument("paper")
    parser.add_argument("--modules", nargs="+", choices=["summary","note","analysis"],
                        default=["summary","note","analysis"])
    a = parser.parse_args()
    match = re.fullmatch(r"(?:P|id:)?(\d+)", a.paper, re.I)
    if not match:
        parser.error("请输入 P 编号或 id:数字")
    with closing(sqlite3.connect(ledger.DB_PATH.as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute("begin")
        result=inspect(db,int(match[1]),a.modules)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    sys.exit(1 if result["blockers"] else 0)
