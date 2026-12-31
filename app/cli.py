"""Local commands for the dashboard, Codex and Task Scheduler."""

import json, argparse, sqlite3, zipfile, tempfile
from pathlib import Path
from contextlib import closing
import ledger, study
from study import ROOT, rows
from datetime import date, datetime, timedelta


def backup(db):
    dest = ROOT / "backups" / datetime.now().strftime("library-%Y%m%d-%H%M%S.zip")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "library.db"
        with closing(sqlite3.connect(copy)) as d:
            db.backup(d)
            assert d.execute("pragma integrity_check").fetchone()[0] == "ok"
        with zipfile.ZipFile(dest, "x", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
            z.write(copy, "data/library.db")
            z.write(ROOT / "config.json", "config.json")
            for part in [
                "papers",
                "notes",
                "reports",
                "reviews",
                "projects","docs","wos导出","inbox","imports","knowledge",
                "templates",
                "skills",
                ".codex/agents",
                "app",
                "tests",
                "backups/revisions",
            ]:
                for p in (ROOT / part).rglob("*"):
                    if p.is_file() and "__pycache__" not in p.parts:
                        z.write(p, p.relative_to(ROOT))
            for p in ROOT.glob("*"):
                if p.is_file() and p.name != "config.json":
                    z.write(p, p.name)
        with zipfile.ZipFile(dest) as z:
            assert z.testzip() is None
    return str(dest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action")
    parser.add_argument("params", nargs="?", default="{}", help="JSON or @file")
    args = parser.parse_args()
    a = json.loads(
        Path(args.params[1:]).read_text("utf-8-sig")
        if args.params.startswith("@")
        else args.params
    )
    if args.action in ("peer-brief","peer-packet"):
        import peer
        with closing(sqlite3.connect(ledger.DB_PATH.as_uri()+"?mode=ro",uri=True)) as db:
            db.row_factory=sqlite3.Row
            db.execute("begin")
            return peer.packet(db,a,brief=args.action=="peer-brief")
    with closing(ledger.connect()) as db:
        action = args.action
        if action=="download-retest":
            from acquisition.discovery import retest
            return retest(db,a)
        if action=="download-discover":
            from acquisition.discovery import discover
            return discover(db,a)
        if action == "download-one":
            import acquisition
            return acquisition.one(db, a)
        if action=="peer-submit":
            import peer
            with db:
                db.execute("begin immediate")
                return peer.submit(db,a)
        if action == "audit-pending":
            import scholar

            with db:
                if "run" in a:
                    db.execute("begin")
                    run = scholar.read(db, int(a["run"]))
                    scholar.require_current(db, run, a["doc"])
                else:
                    run = scholar.automatic(db, a["doc"])
                if not run:
                    return dict(doc=a["doc"], items=[], pending=0)
                items = [i for i in run["items"] if not i["records"]]
                return dict(
                    run=run["id"],
                    doc=run["doc"],
                    sources={key: dict(value, path=study.record(db, int(key))["pdf_path"])
                             for key,value in run["sources"].items()},
                    pending=len(items),
                    items=items[: max(1, min(100, int(a.get("limit", 12))))],
                )
        if action == "audit-export":
            import scholar

            return scholar.export_md(db, a["run"])
        if action == "audit-submit":
            import scholar

            with db:
                return scholar.submit(db, a, "AI")
        if action == "backup":
            return backup(db)
        if action == "index-all":
            done = []
            for r in rows(db, "select id from records where status='downloaded'"):
                try:
                    with db:
                        study.pdf_index(db, study.record(db, r["id"]))
                except Exception as e:
                    done.append([r["id"], str(e)])
            return dict(
                errors=done,
                index=rows(
                    db, "select count(*) pages,count(distinct rid) papers from pages"
                ),
            )
        if action == "schedule":
            yesterday = date.today() - timedelta(days=1)
            row = db.execute("select value from meta where key='report_through'").fetchone()
            # First run covers yesterday. Catch up on missed activity days and period ends.
            start = min(yesterday, date.fromisoformat(row[0]) + timedelta(days=1)) if row else yesterday
            start = max(start, yesterday - timedelta(days=30))
            out = []
            for offset in range((yesterday-start).days+1):
                day = start + timedelta(days=offset)
                active = db.execute("select 1 from history where at>=? and at<? limit 1",
                                    (str(day), str(day+timedelta(days=1)))).fetchone()
                kinds = (
                    (["日报"] if active or day == yesterday else [])
                    + (["周报"] if day.weekday() == 6 else [])
                    + (["月报"] if (day+timedelta(days=1)).day == 1 else [])
                    + (["年报"] if day.strftime("%m%d") == "1231" else [])
                )
                for k in kinds:
                    with db:
                        db.execute("begin immediate")
                        if not db.execute(
                            "select 1 from outputs where kind=? and json_extract(params,'$.ids') is null and json_extract(params,'$.end')=? and substr(at,1,10)>?",
                            (k, str(day), str(day)),
                        ).fetchone():
                            out.append(study.api(db, "POST", "report", dict(kind=k, end=str(day))))
                with db:
                    db.execute("insert or replace into meta values('report_through',?)", (str(day),))
            return out
        if action in ("card-context", "revise-card"):
            import arrange

            with db:
                return arrange.revise(db, a, preview=action == "card-context")
        if action == "insert":
            import arrange

            with db:
                return arrange.insert(db, a)
        with db:
            if action == "read":
                return study.record(db, int(a["id"]))
            return study.api(
                db,
                (
                    "GET"
                    if action
                    in [
                        "data",
                        "search",
                        "page",
                        "note",
                        "output",
                        "figure-index",
                        "figure-catalog",
                    ]
                    else "POST"
                ),
                action,
                a,
            )


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=2))
