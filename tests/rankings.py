"""Ranking snapshot import, identity limits, conflict handling and badge checks.

The real public CSVs are imported into an in-memory database; no production
records or ranking data are modified by this test.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import ledger  # noqa: E402
import rankings  # noqa: E402
import jim  # noqa: E402
from jim import service as rankings_service  # noqa: E402


def fresh():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(ledger.SCHEMA)
    db.executescript((ROOT / "app/schema.sql").read_text("utf8"))
    return db


def label(html: str, system: str) -> str:
    if system == "jcr":
        pattern = r'<span class="jcrBadge [^"]*"[^>]*>([^<]+)</span>'
    else:
        pattern = r'<span class="rankBadge ' + system + r' [^"]*"[^>]*>([^<]+)</span>'
    match = re.search(pattern, html)
    assert match, html
    return match.group(1)


db = fresh()
snapshot_names = ("JCR2025-UTF8.csv", "FQBJCR2025-UTF8.csv", "XR2026-UTF8.csv")
files = next(
    (
        folder
        for folder in sorted((ROOT / "imports/journal-rankings").glob("*"), reverse=True)
        if all((folder / name).exists() for name in snapshot_names)
    ),
    None,
)
if files is None:
    print("SKIP journal ranking regression: public JCR/CAS/XR snapshots are not present")
    raise SystemExit(0)
for name in snapshot_names:
    outcome = rankings.import_path(db, files / name)
    assert outcome["system"] in {"JCR", "CAS", "XR"}
    assert outcome["skipped"] == 0

assert db.execute("select count(*) from journals").fetchone()[0] == 23061
counts = {
    row[0]: (row[1], row[2])
    for row in db.execute(
        "select system,count(*),count(distinct journal_key) from journal_rankings group by system"
    )
}
assert counts == {"JCR": (32215, 22643), "CAS": (52436, 21772), "XR": (53949, 22299)}, counts
before = db.execute("select count(*) from journal_rankings").fetchone()[0]
rankings.import_path(db, files / "XR2026-UTF8.csv")
assert db.execute("select count(*) from journal_rankings").fetchone()[0] == before
assert (
    db.execute(
        "select rows from journal_rank_sources where system='XR' and edition='2026'"
    ).fetchone()[0]
    == 22299
)

# One ISSN resolves to one journal; a known journal gets all three systems.
nature_key = db.execute(
    "select journal_key from journals where issn='0028-0836'"
).fetchone()[0]
nature = {
    "id": 1,
    "journal": "NATURE",
    "issn": "0028-0836",
    "jcr_quartile": "Q4",
    "cas_zone": "",
}
rankings.enrich(db, [nature])
assert nature["jcr_quartile"] == "Q1" and nature["jcr_status"] == "confirmed"
assert nature["cas_zone"] == "1区" and nature["cas_top"] is True
assert nature["xr_zone"] == "1区" and nature["xr_top"] is True
assert nature["jcr_details"][0]["category"] == "MULTIDISCIPLINARY SCIENCES"
assert len(nature["cas_details"]) >= 2 and len(nature["xr_details"]) >= 2
assert nature["rank_identity"] == "matched"

# Only an explicit source value is "no partition"; a missing local match is not.
aperture = {"id": 2, "journal": "APERTURE", "issn": "0003-6420"}
missing = {"id": 3, "journal": "NOT A JOURNAL IN THE SNAPSHOT", "issn": ""}
rankings.enrich(db, [aperture, missing])
assert aperture["jcr_quartile"] == "无分区" and aperture["jcr_status"] == "none"
assert missing["jcr_status"] == missing["cas_status"] == missing["xr_status"] == "missing"
assert missing["jcr_quartile"] == "" and missing["xr_zone"] == ""

# Existing old fields remain a last-resort display, without inventing new facts.
legacy = {
    "id": 4,
    "journal": "LEGACY EXTERNAL TITLE",
    "issn": "",
    "jcr_quartile": "Q4",
    "cas_zone": "无分区",
    "new_rising_zone": "2区",
}
rankings.enrich(db, [legacy])
assert (legacy["jcr_quartile"], legacy["jcr_status"]) == ("Q4", "confirmed")
assert (legacy["cas_zone"], legacy["cas_status"]) == ("无分区", "none")
assert (legacy["xr_zone"], legacy["xr_status"]) == ("2区", "confirmed")
assert all(d["source"] == "旧题录字段" for d in legacy["jcr_details"])

db.execute(
    "insert into records(title,journal,issn) values(?,?,?)",
    ("A real ranking fixture", "NATURE", "0028-0836"),
)
jim.rebuild_models(db)
link = db.execute("select * from record_journal_links").fetchone()
assert link["status"] == "matched" and link["journal_key"] == nature_key
assert link["method"] == "ISSN/eISSN"
assert db.execute(
    "select count(*) from journal_identifiers where journal_key=?", (nature_key,)
).fetchone()[0] >= 3
archive = jim.journal_catalog(db, q="nature", sort="name", limit=100)
assert archive["total"] >= 1 and archive["items"][0]["journal_key"]
profile = jim.journal_detail(db, nature_key)
assert profile["current"]["jcr_quartile"] == "Q1"
assert profile["current"]["cas_zone"] == "1区" and profile["current"]["xr_zone"] == "1区"
assert profile["current"]["jcr_details"] and profile["current"]["cas_details"]
assert len(profile["papers"]) == 1 and len(profile["history"]) == 3

# A second observation on the same key is preserved for audit but never selected.
db.execute("savepoint conflict_case")
db.execute(
    "insert into journal_rankings(journal_key,system,edition,category_type,category,zone,top,warning,source,imported_at)"
    " values(?,?,?,?,?,?,?,?,?,?)",
    (
        nature_key,
        "JCR",
        "2025",
        "jcr",
        "MULTIDISCIPLINARY SCIENCES",
        "Q4",
        0,
        "",
        "Test second source",
        rankings.now(),
    ),
)
conflicted = [
    dict(row)
    for row in db.execute("select id,journal,issn from records")
]
rankings.enrich(db, conflicted)
assert conflicted[0]["jcr_quartile"] == "待核验"
assert conflicted[0]["jcr_status"] == "pending"
assert len(conflicted[0]["jcr_details"]) == 2
checks = rankings.issues(db)
assert any(
    issue["kind"] == "conflict" and "MULTIDISCIPLINARY SCIENCES" in issue["subject"]
    for issue in checks
)
coverage = rankings.overview(db)["coverage"]
assert {item["system"]: item["pending"] for item in coverage}["JCR"] == 1

# The browser badge must show one primary conclusion, with conflict evidence only in the tooltip.
node = shutil.which("node")
if not node:
    print("SKIP journal ranking UI regression: Node.js is not available")
    raise SystemExit(0)
script = (
    "const fs=require('fs'),vm=require('vm');"
    "const data=JSON.parse(fs.readFileSync(0,'utf8'));"
    "const ctx={h:s=>String(s??'')};vm.createContext(ctx);"
    "vm.runInContext(fs.readFileSync('app/web/screening.js','utf8'),ctx);"
    "vm.runInContext(fs.readFileSync('app/web/journal-order.js','utf8'),ctx);"
    "process.stdout.write(JSON.stringify({badges:ctx.citationBadges(data),details:ctx.rankingDetails(data)}));"
)
output = subprocess.run(
    [node, "-e", script],
    cwd=ROOT,
    input=json.dumps(conflicted[0], ensure_ascii=False),
    text=True,
    capture_output=True,
    encoding="utf-8",
    check=True,
)
rendered = json.loads(output.stdout)
assert label(rendered["badges"], "jcr") == "JCR 待核验"
assert "Q1" in rendered["details"] and "Q4" in rendered["details"]
assert "冲突" in rendered["details"]

db.execute("rollback to conflict_case")
db.execute("release conflict_case")

# An invalid zone is rejected as a usable conclusion without deleting evidence.
db.execute("savepoint invalid_case")
db.execute(
    "update journal_rankings set zone='Q9' where journal_key=? and system='JCR' and edition='2025'",
    (nature_key,),
)
check = {"id": 1, "journal": "NATURE", "issn": "0028-0836"}
rankings.enrich(db, [check])
assert check["jcr_quartile"] == "待核验" and check["jcr_status"] == "pending"
assert any(issue["kind"] == "invalid-zone" for issue in rankings.issues(db))
db.execute("rollback to invalid_case")
db.execute("release invalid_case")

rankings.enrich(db, [aperture, missing, legacy])
assert missing["id"] == 3 and missing["jcr_quartile"] == "", missing
missing_output = subprocess.run(
    [node, "-e", script],
    cwd=ROOT,
    input=json.dumps(missing, ensure_ascii=False),
    text=True,
    capture_output=True,
    encoding="utf-8",
    check=True,
)
missing_rendered = json.loads(missing_output.stdout)
assert label(missing_rendered["badges"], "jcr") == "JCR 未录入", missing_rendered["badges"]
assert label(missing_rendered["badges"], "cas") == "中科院 未录入"
assert label(missing_rendered["badges"], "xr") == "新锐 未录入"
assert label(
    json.loads(
        subprocess.run(
            [node, "-e", script],
            cwd=ROOT,
            input=json.dumps(legacy, ensure_ascii=False),
            text=True,
            capture_output=True,
            encoding="utf-8",
            check=True,
        ).stdout
    )["badges"],
    "jcr",
) == "JCR Q4"

# Q1 is the best value, even though its number is the smallest. Missing and
# pending states stay in a separate tail group and never masquerade as Q5.
order_script = (
    "const fs=require('fs'),vm=require('vm');const ctx={h:s=>String(s??'')};vm.createContext(ctx);"
    "vm.runInContext(fs.readFileSync('app/web/screening.js','utf8'),ctx);"
    "vm.runInContext(fs.readFileSync('app/web/journal-order.js','utf8'),ctx);"
    "const rows=[{id:'q4',jcr_status:'confirmed',jcr_quartile:'Q4'},"
    "{id:'q1',jcr_status:'confirmed',jcr_quartile:'Q1'},"
    "{id:'q3',jcr_status:'confirmed',jcr_quartile:'Q3'},"
    "{id:'none',jcr_status:'none',jcr_quartile:'无分区'},"
    "{id:'pending',jcr_status:'pending',jcr_quartile:'待核验'},"
    "{id:'missing',jcr_status:'missing',jcr_quartile:''},"
    "{id:'q2',jcr_status:'confirmed',jcr_quartile:'Q2'}];"
    "const desc=rows.slice().sort((a,b)=>ctx.compareJournalRanking(a,b,'jcr_quartile',true)).map(x=>x.id);"
    "const asc=rows.slice().sort((a,b)=>ctx.compareJournalRanking(a,b,'jcr_quartile',false)).map(x=>x.id);"
    "ctx.setRankFilter('jcr:Q1');"
    "process.stdout.write(JSON.stringify({desc,asc,label:ctx.journalSortDirection('jcr_quartile',true),"
    "reverse:ctx.journalSortDirection('jcr_quartile',false),filtered:rows.filter(x=>ctx.journalRankFilterMatch(x)).map(x=>x.id),"
    "control:ctx.journalRankFilterControl()}));"
)
ordered = json.loads(
    subprocess.run(
        [node, "-e", order_script],
        cwd=ROOT,
        text=True,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout
)
assert ordered["desc"] == ["q1", "q2", "q3", "q4", "none", "pending", "missing"]
assert ordered["asc"] == ["q4", "q3", "q2", "q1", "none", "pending", "missing"]
assert ordered["label"] == "最优 → 最差" and ordered["reverse"] == "最差 → 最优"
assert ordered["filtered"] == ["q1"]
assert 'value="jcr:Q1"' in ordered["control"] and 'value="cas:1区"' in ordered["control"]

# A failed public update must not replace an imported snapshot.
sample_catalogue = [
    {
        "name": "JCR2025-UTF8.csv",
        "download_url": "https://raw.githubusercontent.com/hitfyd/ShowJCR/master/中文/JCR2025-UTF8.csv",
    }
]
with patch.object(
    rankings_service, "_fetch", return_value=json.dumps(sample_catalogue).encode("utf8")
):
    targets, errors = rankings_service._remote_targets()
assert not errors and "%E4%B8%AD%E6%96%87" in targets[0]["url"]

sources_before = db.execute(
    "select system,edition,rows,sha256 from journal_rank_sources order by system"
).fetchall()
with patch.object(
    rankings_service,
    "_remote_targets",
    return_value=(
        [
            {
                "system": "JCR",
                "edition": "2025",
                "filename": "JCR2025-UTF8.csv",
                "url": "https://raw.githubusercontent.com/hitfyd/ShowJCR/master/example/JCR2025-UTF8.csv",
            }
        ],
        [],
    ),
):
    with patch.object(rankings_service, "_fetch", return_value=b"<html>not a csv</html>"):
        result = rankings.refresh(db)
assert result["errors"] and result["updated"] == 0
assert any(run["kind"] == "public-refresh" and run["status"] == "失败" for run in jim.recent_runs(db))
assert db.execute(
    "select system,edition,rows,sha256 from journal_rank_sources order by system"
).fetchall() == sources_before

print("PASS journal ranking import, identity, three-state badges, conflicts, verification and safe update")
