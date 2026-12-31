"""Offline fixtures, temp tree only. All HTTP traffic in the downloader is mocked."""

from contextlib import closing
from pathlib import Path
import json
import sys
import shutil
import tempfile
import subprocess
import time
import socket
import os
from unittest.mock import patch
from urllib.request import urlopen
import pymupdf
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    dst = Path(tmp).resolve()
    for name in ("app", "templates", "skills"):
        shutil.copytree(root / name, dst / name)
    for name in ("papers", "notes", "inbox/pdf", "data", "reports", "reviews"):
        (dst / name).mkdir(parents=True)
    sys.path.insert(0, str(dst / "app"))
    from scripts.install_skills import install

    if os.getenv("RKS_TEST_NO_JUNCTION") == "1":
        print("SKIP Windows junction registration (sandbox)")
    else:
        install(dst, dst / "codex")
        install(dst, dst / "codex")
        assert (
            dst / "codex/skills/paper-download"
        ).resolve() == dst / "skills/paper-download"
    import ledger
    import study
    import intake
    import acquisition as dl
    from acquisition import sources as s
    from acquisition import pypaper

    assert study.ROOT == dst
    title = "Distributed acoustic sensing in optical fiber"
    doi = "10.3390/s123456"
    url = "https://www.mdpi.com/1424-8220/20/2/123/pdf"

    def make_pdf(title_text, d):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((50, 50), title_text + "\nDOI: " + d)
            return doc.tobytes()

    def pdf(d):
        return make_pdf(title, d)

    def pdf_no_doi(title_text, metadata_title=""):
        with pymupdf.open() as doc:
            if metadata_title:
                doc.set_metadata({"title": metadata_title})
            doc.new_page().insert_text((50, 50), title_text)
            return doc.tobytes()

    def pdf_wrapped_doi(title_text, d, metadata_title):
        left, right = d.rsplit("-", 1)
        with pymupdf.open() as doc:
            doc.set_metadata({"title": metadata_title})
            doc.new_page().insert_text(
                (50, 50),
                "HAL cover\nTo cite this version:\n"
                + title_text
                + "\nScientific Reports, In press, <"
                + left
                + "-\n"
                + right
                + " >.",
            )
            return doc.tobytes()

    assert [
        ledger.normalize_doi(x)
        for x in ledger.iter_dois("doi:10.1234/abc-\n1234-\n5678.")
    ] == ["10.1234/abc-1234-5678"]
    assert list(ledger.iter_dois("doi:10.1234/abc.\nIntroduction")) == [
        "10.1234/abc."
    ]

    class Response:
        def __init__(self, data, status=200, headers=None):
            from io import BytesIO

            self.read = BytesIO(data).read
            self.status = status
            self.getheader = (headers or {}).get

    def meta(d):
        return Response(
            json.dumps(
                {
                    "doi": d,
                    "locations": [
                        {"is_oa": True, "version": "publishedVersion", "pdf_url": url}
                    ],
                }
            ).encode()
        )

    import pypaperretriever

    made = []

    class FakeRetriever:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.pdf_urls = []
            made.append(self)

        def check_crossref_access(self, doi):
            self.pdf_urls.append("https://publisher.example/10.1234/demo.pdf")

    with patch.object(pypaperretriever, "PaperRetriever", FakeRetriever):
        found = pypaper.discover(
            "10.1234/demo",
            lambda host, meter=False: None,
            lambda *args: None,
        )
    assert made[0].kwargs["allow_scihub"] is False
    assert [url for url, _ in found["items"]] == [
        "https://publisher.example/10.1234/demo.pdf",
    ]
    assert [origin for _, origin in found["items"]] == [
        "check_crossref_access",
    ]
    assert not found["retry"] and not found["errors"]
    assert not pypaper.public_https("http://example.org/a.pdf")
    assert not pypaper.public_https("https://127.0.0.1/a.pdf")
    assert pypaper.public_https("https://publisher.example/a.pdf")

    class FakePDFResponse:
        def __init__(self, body, headers=None, status=200):
            self.body = body
            self.headers = headers or {}
            self.status_code = status

        def iter_content(self, size):
            for i in range(0, len(self.body), size):
                yield self.body[i : i + size]

        def close(self):
            pass

    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "ppr.pdf"
        data = pdf("10.1234/ppr")
        gates = []
        with patch.object(
            pypaper.requests,
            "get",
            return_value=FakePDFResponse(
                data,
                {"Content-Type": "application/pdf", "Content-Length": str(len(data))},
            ),
        ):
            host = pypaper.fetch(
                "https://publisher.example/a.pdf",
                lambda name, meter=None: gates.append((name, meter)),
                lambda *args: None,
                out,
            )
        assert host == "publisher.example" and out.read_bytes() == data
        assert gates == [("publisher.example", True)]
        blocked = []
        with patch.object(
            pypaper.requests,
            "get",
            return_value=FakePDFResponse(b"<html>", {"Content-Type": "text/html"}),
        ):
            try:
                pypaper.fetch(
                    "https://publisher.example/page.html",
                    lambda *args, **kwargs: None,
                    lambda *args: blocked.append(args),
                    out,
                )
            except ValueError as exc:
                assert "网页" in str(exc)
            else:
                raise AssertionError("HTML must not be treated as PDF")
        assert not blocked

    with closing(ledger.connect()) as db:

        def cmd(action, **args):
            with db:
                return study.api(db, "POST", "download-" + action, args)

        def task(id):
            return cmd("status", rid=id)["items"][0]

        def new(i):
            return ledger.upsert_record(
                db, dict(title="Test article " + str(i), doi=doi + str(i), year=2020)
            )[0]

        with db:
            db.execute("drop trigger download_new")
            old = new(1)
        study.init(db)
        with db:
            db.execute("create table download_single(rid integer primary key)")
            db.execute("create table download_fallback(rid integer primary key)")
            dl.put(db, "fallback", "1")
        study.init(db)
        assert not db.execute(
            "select 1 from sqlite_master where name in ('download_single','download_fallback')"
        ).fetchone()
        assert not db.execute("select 1 from meta where key='dl_fallback'").fetchone()
        assert cmd("plan")["pending"] == 1 and not dl.claim(db)
        try:
            cmd("history")
        except ValueError:
            pass
        else:
            raise AssertionError()
        try:
            cmd("settings", fallback=True)
        except ValueError:
            pass
        else:
            raise AssertionError("removed fallback setting must be rejected")
        assert cmd("history", confirm=True)["added"] == 1
        assert "fallback" not in cmd("status") and "fallbackPending" not in cmd("status")
        assert cmd("history", confirm=True)["added"] == 0
        assert cmd("skip", id=old)["changed"] == 1
        with db:
            b = intake.batch(
                db, "test", "sample", [dict(TI=title, DI=doi, PY=2024, SO="Sensors")]
            )
            rid = db.execute(
                "select id from records where doi_key=?", (doi,)
            ).fetchone()[0]
            intake.batch(db, "dup", "sample2", [dict(TI=title, DI=doi, PY=2024)])
        assert task(rid)["state"] == "queued" and cmd("status")["count"] == 2
        cmd("settings", pause=True)
        assert not dl.tick(db)
        cmd("settings", pause=False)
        empty_ppr = {"items": [], "errors": [], "retry": False}
        with patch.object(s.http.client, "HTTPSConnection") as http, patch.object(
            dl.time, "sleep"
        ), patch.object(pypaper, "discover", return_value=empty_ppr) as ppr, patch.object(
            pypaper, "fetch"
        ) as ppr_fetch:
            req = http.return_value
            req.getresponse.side_effect = [meta(doi), Response(pdf(doi))]
            assert dl.tick(db)
            assert task(rid)["state"] == "done", cmd("log", id=rid)
            assert req.request.call_count == 2 and "api_key" not in str(
                req.request.call_args_list
            )
            path = Path(task(rid)["pdf_path"])
            assert path.is_relative_to(dst / "papers") and path.exists()
            assert not dl.tick(db)
            assert cmd("retry", id=rid)["changed"] == 0
            assert db.execute("select count(*) from download_files").fetchone()[0] == 1
            assert not db.execute(
                "select 1 from profiles where rid=? and stage<>'未读'", (rid,)
            ).fetchone()
            assert cmd("verify", id=rid)["state"] == "verified"
            assert cmd("resolve", filename=path.name)["id"] == rid
            assert cmd("resolve", filename=title + ".pdf")["id"] == rid
            assert (
                dl.one(db, dict(filename=doi.replace("/", "_") + ".pdf"))[
                    "verification"
                ]["state"]
                == "verified"
            )
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            assert "指纹" in cmd("verify", id=rid)["reason"]
            path.write_bytes(original[:-12])
            assert cmd("verify", id=rid)["state"] == "review"
            path.write_bytes(original)
            for f in ["../x.pdf", "unknown.pdf", "x.txt"]:
                try:
                    cmd("resolve", filename=f)
                except ValueError:
                    continue
                raise AssertionError("unexpected filename match")
            bad = new(2)
            req.getresponse.side_effect = [
                meta(doi + "2"),
                Response(pdf("10.1234/wrong")),
            ]
            dl.tick(db)
            assert task(bad)["state"] == "review" and not task(bad)["pdf_path"], (
                task(bad),
                cmd("log", id=bad),
            )
            other = new(3)
            req.getresponse.side_effect = [
                meta(doi + "3"),
                Response(b"", 302, {"Location": "https://127.0.0.1/private"}),
            ]
            dl.tick(db)
            assert task(other)["state"] == "institution"
            assert req.request.call_count == 6
            ppr_target = new(64)
            ppr_doi = doi + "64"
            with db:
                db.execute(
                    "update records set title=?,title_key=? where id=?",
                    (title, ledger.title_key(title), ppr_target),
                )
            req.getresponse.side_effect = [
                Response(json.dumps(dict(doi=ppr_doi, locations=[])).encode())
            ]
            ppr.return_value = {
                "items": [
                    ("https://publisher.example/open.pdf", "check_crossref_access")
                ],
                "errors": [],
                "retry": False,
            }

            def ppr_download(url, gate, block, output):
                gate("publisher.example", meter=True)
                output.write_bytes(pdf(ppr_doi))
                return "publisher.example"

            ppr_fetch.side_effect = ppr_download
            day_key = "used_" + dl.date.today().isoformat()
            before_used = int(dl.setting(db, day_key, "0"))
            assert dl.tick(db, only=ppr_target)
            assert task(ppr_target)["state"] == "done", cmd("log", id=ppr_target)
            assert task(ppr_target)["version"] == "unknown"
            assert int(dl.setting(db, day_key, "0")) == before_used + 1
            assert (
                db.execute(
                    "select count(*) from download_files where rid=?", (ppr_target,)
                ).fetchone()[0]
                == 1
            )
            pre = new(65)
            pre_doi = doi + "65"
            with db:
                db.execute(
                    "update records set title=?,title_key=? where id=?",
                    (title, ledger.title_key(title), pre),
                )
            req.getresponse.side_effect = [
                Response(json.dumps(dict(doi=pre_doi, locations=[])).encode())
            ]
            ppr.return_value = {
                "items": [
                    ("https://arxiv.org/pdf/2401.00001", "check_crossref_access")
                ],
                "errors": [],
                "retry": False,
            }
            ppr_fetch.reset_mock()
            assert dl.tick(db, only=pre)
            assert task(pre)["state"] == "institution"
            assert ppr_fetch.call_count == 0
            ppr.return_value = empty_ppr
            ppr_fetch.side_effect = None
            (dst / "inbox/pdf/manual-pre.pdf").write_bytes(pdf(pre_doi))
            with db:
                intake.scan(db, manual=True)
            assert task(pre)["state"] == "done"
            assert not (dst / "inbox/pdf/manual-pre.pdf").exists()
            orphan = new(67)
            orphan_doi = doi + "67"
            with db:
                db.execute(
                    "update records set title=?,title_key=?,authors=? where id=?",
                    (title, ledger.title_key(title), "Doe, J", orphan),
                )
            orphan_bytes = pdf(orphan_doi)
            orphan_dest = dst / f"papers/2020/P{orphan:06d}_2020_Doe.pdf"
            orphan_dest.parent.mkdir(parents=True, exist_ok=True)
            orphan_dest.write_bytes(orphan_bytes)
            (dst / "inbox/pdf/orphan-same.pdf").write_bytes(orphan_bytes)
            with db:
                intake.scan(db, manual=True)
            assert task(orphan)["state"] == "done"
            assert (
                Path(task(orphan)["pdf_path"]).resolve() == orphan_dest.resolve()
            ), (task(orphan)["pdf_path"], str(orphan_dest))
            assert not (dst / "inbox/pdf/orphan-same.pdf").exists()
            assert (
                db.execute(
                    "select count(*) from download_files where rid=?", (orphan,)
                ).fetchone()[0]
                == 1
            )
            by_name = new(68)
            unique = "Unique filename assisted title for missing doi"
            with db:
                db.execute(
                    "update records set title=?,title_key=? where id=?",
                    (unique, ledger.title_key(unique), by_name),
                )
            (dst / "inbox/pdf" / f"P{by_name:06d}.pdf").write_bytes(
                pdf_no_doi(title)
            )
            ambiguous = dst / "inbox/pdf" / f"P{by_name:06d}.pdf"
            assert intake.pdf(db, ambiguous).startswith("待确认")
            ambiguous.write_bytes(
                pdf_no_doi(unique)
            )
            with db:
                intake.scan(db, manual=True)
            assert task(by_name)["state"] == "done", cmd("log", id=by_name)
            assert cmd("verify", id=by_name)["state"] == "verified"
            by_meta = new(69)
            meta_title = "Unique metadata title for no doi intake fallback"
            with db:
                db.execute(
                    "update records set title=?,title_key=? where id=?",
                    (meta_title, ledger.title_key(meta_title), by_meta),
                )
            (dst / "inbox/pdf/random-name.pdf").write_bytes(
                pdf_no_doi(meta_title, meta_title)
            )
            with db:
                intake.scan(db, manual=True)
            assert task(by_meta)["state"] == "done", cmd("log", id=by_meta)
            assert cmd("verify", id=by_meta)["state"] == "verified"
            wrapped = new(70)
            wrapped_title = "HAL cover page with a line wrapped DOI in the first page"
            wrapped_doi = "10.3390/s123456-7890"
            with db:
                db.execute(
                    "update records set title=?,title_key=?,doi=?,doi_key=? where id=?",
                    (
                        wrapped_title,
                        ledger.title_key(wrapped_title),
                        wrapped_doi,
                        wrapped_doi,
                        wrapped,
                    ),
                )
            wrapped_file = dst / "inbox/pdf/hal-wrapped.pdf"
            wrapped_file.write_bytes(
                pdf_wrapped_doi(wrapped_title, wrapped_doi, wrapped_title)
            )
            assert ledger.extract_pdf_doi(wrapped_file)[0] == wrapped_doi
            with db:
                intake.scan(db, manual=True)
            assert task(wrapped)["state"] == "done", cmd("log", id=wrapped)
            assert cmd("verify", id=wrapped)["state"] == "verified"
            assert not wrapped_file.exists()
            try:
                cmd("resolve", filename=title + ".pdf")
            except ValueError:
                pass
            else:
                raise AssertionError("ambiguous")
            limited = new(4)
            req.getresponse.side_effect = [Response(b"", 429, {"Retry-After": "1200"})]
            dl.tick(db)
            assert cmd("status")["blocks"][0]["until_at"] >= dl.now() + 1198
            assert task(limited)["state"] == "institution"
            assert task(limited)["due"] == 0
            assert "限流" in task(limited)["reason"]
            assert not dl.tick(db)
            cmd("settings", limit=1)
            last = new(5)
            assert not dl.claim(db)
            cmd("settings", limit=100)
            r = dl.claim(db)
            assert r["id"] == last and not dl.claim(db)
            with db:
                db.execute("update download_tasks set due=0 where rid=?", (last,))
            assert dl.claim(db)["token"] != r["token"]
            with db:
                db.execute(
                    "update records set pdf_path='manual.pdf' where id=?", (last,)
                )
            dl.finish(db, r, "failed", "stale")
            assert task(last)["state"] == "done"
            with db:
                db.execute(
                    "update records set doi_key='10.1234/corrected' where id=?", (bad,)
                )
            assert task(bad)["state"] == "queued"
            cmd("settings", auto=False)
            assert not dl.claim(db)
            for payload in (
                dict(paid=True),
                dict(limit=1001),
                dict(unblock="api.openalex.org"),
            ):
                try:
                    cmd("settings", **payload)
                except ValueError:
                    continue
                assert payload.get("unblock") and cmd("status")["blocks"]
        assert s.allowed(url + "?version=1577017467")
        assert task(rid)["batch"] == f"导入 B{b}"
        cmd("batch", name=task(bad)["batch"], op="pause")
        assert task(bad)["state"] == "held"
        cmd("batch", name=task(bad)["batch"], op="resume")
        assert task(bad)["state"] == "queued"
        cap_batch = "retry-cap-test"
        cap_ids = [new(80 + i) for i in range(8)]
        with db:
            db.execute(
                "update download_tasks set batch=?,state='failed',tries=0,due=0,reason='test' where rid in ("
                + ",".join("?" * len(cap_ids))
                + ")",
                (cap_batch, *cap_ids),
            )
        assert cmd("batch", name=cap_batch, op="retry")["changed"] == dl.RETRY_BATCH
        assert (
            db.execute(
                "select count(*) from download_tasks where batch=? and state='queued'",
                (cap_batch,),
            ).fetchone()[0]
            == dl.RETRY_BATCH
        )
        with db:
            db.execute(
                "update download_tasks set state='failed',reason='test cleanup' where batch=?",
                (cap_batch,),
            )
        assert dl.one(db, dict(id=rid))["state"] == "existing"
        cmd("settings", pause=True)
        raw = dict(
            DI="10.1234/example", TI="Fresh Record For Single Target Download", PY=2025
        )
        with patch("workers.cross", return_value=raw):
            single = dl.one(db, dict(doi=raw["DI"]))
            assert single["state"] == "queued" and single["priority"] == 0
        cmd("settings", pause=False)
        assert task(bad)["priority"] == 2
        assert not s.allowed("https://www.mdpi.com.evil.org/1424-8220/20/2/123/pdf")
        assert not s.allowed(url + "?api_key=key")
        assert not list(
            s.candidates(
                {"doi": doi, "locations": [dict(is_oa=False, pdf_url=url)]}, doi
            )
        )
        from acquisition.discovery import inputs, retest
        from acquisition.identity import verify

        assert not inputs(db, dict(ids=[rid]))
        assert not retest(db, dict(ids=[rid]))["processed"]
        pmc = dict(
            is_oa=True,
            version="publishedVersion",
            license="cc-by",
            landing_page_url="https://pmc.ncbi.nlm.nih.gov/articles/PMC123/",
        )
        aws = list(s.candidates(dict(doi=doi, locations=[pmc]), doi))[0][0]
        assert s.allowed(aws) and not s.allowed(
            aws.replace("PMC123.1.pdf", "PMC12.1.pdf")
        )
        page = "https://authors.library.caltech.edu/112711/"
        tags = f'<meta name="citation_doi" content="{doi}"><meta name="citation_pdf_url" content="/records/abc/files/test.pdf">'
        assert s.landing(
            "https://authors.library.caltech.edu/records/p53as-a2578/latest"
        )
        assert s.allowed("https://eprints.soton.ac.uk/id/eprint/511192/1/example.pdf")
        assert s.allowed(
            "https://ebuah.uah.es/dspace/bitstream/handle/10017/26528/test.pdf?sequence=4"
        )
        assert s.page_pdf(tags, page, doi) and not s.page_pdf(tags, page, doi + "0")
        assert not s.page_pdf(
            tags.replace("/records/", "https://evil.org/records/"), page, doi
        )
        assert cmd("candidates", id=rid)
        for action in (
            "GoTo",
            "URI",
            "GoToR",
            "JavaScript",
            "GoTo /Next << /S /URI >>",
        ):
            with pymupdf.open(stream=pdf(doi), filetype="pdf") as doc:
                doc.xref_set_key(
                    doc.pdf_catalog(), "OpenAction", f"<< /S /{action} /D [0 /Fit] >>"
                )
                local = dst / "action.pdf"
                local.write_bytes(doc.tobytes())
            try:
                verify(local, dict(doi_key=doi, title_key=ledger.title_key(title)))
            except ValueError as exc:
                assert (
                    action != "GoTo"
                    and "动作" in str(exc)
                    or action == "JavaScript"
                    and "主动" in str(exc)
                ), str(exc)
            else:
                assert action == "GoTo"
        # The daily cap survives a restart; new tasks use open-access discovery.
        cmd("settings", auto=True, limit=300)
        auto_id = new(76)
        auto_doi = doi + "76"
        with db:
            db.execute(
                "update records set title=?,title_key=? where id=?",
                (title, ledger.title_key(title), auto_id),
            )
            dl.put(db, "used_" + dl.date.today().isoformat(), 300)
            db.execute("delete from download_sources")
        assert not dl.claim(db, only=auto_id)

        def auto_download(url, gate, block, output):
            gate("publisher.example", meter=True)
            output.write_bytes(pdf(auto_doi))
            return "publisher.example"

        with patch.object(dl, "date") as next_day, patch.object(
            s.http.client, "HTTPSConnection"
        ) as http, patch.object(dl.time, "sleep"), patch.object(
            pypaper,
            "discover",
            return_value={
                "items": [
                    ("https://publisher.example/auto.pdf", "check_crossref_access")
                ],
                "errors": [],
                "retry": False,
            },
        ), patch.object(pypaper, "fetch", side_effect=auto_download):
            from datetime import date

            next_day.today.return_value = date(2099, 1, 1)
            http.return_value.getresponse.side_effect = [
                Response(json.dumps(dict(doi=auto_doi, locations=[])).encode())
            ]
            assert dl.tick(db, only=auto_id)
            assert task(auto_id)["state"] == "done" and cmd("status")["used"] == 1
            assert [call.args[0] for call in http.call_args_list] == ["api.openalex.org"]
        with db:
            dl.put(db, "used_" + dl.date.today().isoformat(), 0)
        cmd("settings", auto=False, limit=100)
        # Original inbox file plus archive is normal. Copies in one root and
        # conflicting analyses stay intact and must be reported separately.
        inbox = dst / "inbox/pdf/copy.pdf"
        shutil.copy(path, inbox)
        assert intake.pdf(db, inbox).startswith("相同副本")
        assert cmd("duplicates")["retained"] == 1
        mirror = path.with_name("another.pdf")
        shutil.copy(path, mirror)
        changed = path.with_name("other-edition.pdf")
        changed.write_bytes(original + b" ")
        for name in ["first", "second"]:
            folder = dst / "notes" / name
            folder.mkdir()
            (folder / "summary.md").write_text(
                "---\ndoi: " + doi + "\n---\nText", "utf8"
            )
        (folder / "analysis.md").write_text("My analysis", "utf8")
        (folder / "analysis (1).md").write_text("Other analysis", "utf8")
        (folder / "note.md").write_text("My notes", "utf8")
        shutil.copy(folder / "note.md", folder / "note - 副本.md")
        report = cmd("duplicates")
        assert {
            "相同 PDF",
            "PDF 版本待核对",
            "重复笔记目录",
            "笔记差异待核对",
            "相同笔记副本",
        } <= {i["kind"] for i in report["issues"]}, report
        assert (
            mirror.read_bytes() == original
            and (folder / "analysis.md").read_text() == "My analysis"
        )
        print(
            "PASS PyPaperRetriever open access, next-day rollover, duplicate files and document conflicts"
        )
        assert db.execute("pragma integrity_check").fetchone()[0] == "ok"
        print(
            "PASS history, WoS, dedup, lifecycle, mocked HTTPS, PDF identity, quota, redirect, pause, restart"
        )
    result = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "app/cli.py",
                "download-one",
                json.dumps({"id": rid}),
            ],
            cwd=dst,
        )
    )
    assert result["state"] == "existing"
    # Enough queue tasks for 10/20/50/100-row pages, with score/citation observations.
    with closing(ledger.connect()) as db, db:
        stamp = dl.now()
        for i in range(115):
            title_text = "Paged download task " + str(i)
            paged_rid = db.execute(
                "insert into records(title,title_key,doi,doi_key,year,source,added_at,updated_at)"
                " values(?,?,?,?,?,'WoS',datetime('now','localtime'),datetime('now','localtime'))",
                (title_text, ledger.title_key(title_text), doi + str(1000 + i), doi + str(1000 + i), 2024),
            ).lastrowid
            db.execute(
                "update download_tasks set batch='分页测试',state='queued',priority=9,updated=? where rid=?",
                (stamp + i, paged_rid),
            )
            if i == 114:
                pass
            elif i == 113:
                db.execute(
                    "update records set jcr_quartile='无分区' where id=?", (paged_rid,)
                )
            else:
                db.execute(
                    "update records set jcr_quartile='Q1' where id=?", (paged_rid,)
                )
            db.execute(
                "insert or ignore into metrics values(?,?,?,?,?)",
                (paged_rid, "WoS", "2026-12-31 10:00:00", 75, "分页测试"),
            )
        query = (
            "数据库：Web of Science Core Collection；检索日期：2026-12-31；"
            "检索式：Distributed Acoustic Sensing（WoS Smart Search）；"
            "筛选条件：无；查询结果：3 条；导出格式：Plain text file / Full Record"
        )
        intake.batch(
            db,
            "wos导出/WoS_DAS_20261231_test_a.txt",
            "tracking-fixture-a",
            [
                dict(TI="Tracking fixture article one", DI=doi + "9101", UT="WOS:TEST9101", PY=2024, TC=1),
                dict(TI="Tracking fixture article two", DI=doi + "9102", UT="WOS:TEST9102", PY=2024, TC=1),
            ],
            query=query,
        )
        intake.batch(
            db,
            "wos导出/WoS_DAS_20261231_test_b.txt",
            "tracking-fixture-b",
            [
                dict(TI="Tracking fixture article two", DI=doi + "9102", UT="WOS:TEST9102", PY=2024, TC=2),
                dict(TI="Tracking fixture article three", DI=doi + "9103", UT="WOS:TEST9103", PY=2024, TC=1),
            ],
            query=query,
        )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    (dst / "config.json").write_text(
        json.dumps(dict(port=port, citations_auto_refresh=False)), "utf8"
    )
    base = f"http://127.0.0.1:{port}/"
    p = subprocess.Popen(
        [sys.executable, "-B", "-X", "utf8", "app/server.py", "--no-scan"],
        cwd=dst,
        stdout=subprocess.DEVNULL,
    )
    try:
        for _ in range(80):
            try:
                with urlopen(base + "api/health", timeout=1):
                    break
            except OSError:
                time.sleep(0.15)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(base + "#12")
            page.locator("#autoImport strong").wait_for()
            assert "仅排队" in page.locator("#autoImport").inner_text()
            page.locator("#doiList").fill("10.1234/test")
            assert page.locator("#doiCount").inner_text() == "1 / 500"
            for tab in ["待确认", "任务记录", "引用更新", "AI 任务", "导入历史"]:
                page.locator(".flowTabs button").filter(has_text=tab).first.click()
            assert page.locator("#doiList").input_value() == "10.1234/test"
            page.locator("[data-import-batch] button").first.click()
            page.locator(".flowBatch progress").wait_for()
            assert page.locator("#dlBatch").input_value().startswith("导入 B")
            page.get_by_text("重置", exact=True).click()
            page.locator(".flowBatch progress").wait_for(state="detached")
            for tab in [12, 16, 15]:
                page.set_viewport_size(dict(width=390, height=844))
                page.evaluate("go(" + str(tab) + ")")
                page.locator(
                    {12: "#autoImport strong", 15: "#dlQ", 16: ".trackingHome"}[tab]
                ).wait_for()
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.set_viewport_size(dict(width=1360, height=870))
            page.get_by_text("零付费", exact=True).wait_for()
            assert page.locator(".flowTask").count() == 50
            assert page.locator(".flowPaper .paperMetrics .listScore").count() > 0
            assert page.locator(".flowPaper .citeBadge.wos").count() > 0
            assert page.locator(".flowPaper .jcrBadge.q1").count() > 0
            assert page.locator(".flowPaper .jcrBadge.unknown").first.inner_text() == "JCR 未录入"
            assert page.locator(".flowPaper .jcrBadge.none").first.inner_text() == "JCR 无分区"
            assert page.locator(".flowPager [aria-current='page']").inner_text() == "1"
            assert page.locator(".flowPager select").input_value() == "50"
            page.locator(".flowPager select").select_option("10")
            page.wait_for_function(
                "document.querySelectorAll('.flowTask').length===10 && dlFilter.offset===0"
            )
            page.locator(".flowPager select").select_option("100")
            page.wait_for_function(
                "document.querySelectorAll('.flowTask').length===100 && dlFilter.offset===0"
            )
            page.locator(".flowPager button[aria-label='第 2 页']").click()
            page.wait_for_function(
                "document.querySelector('.flowPager [aria-current=page]')?.textContent==='2' && document.querySelectorAll('.flowTask').length<100"
            )
            page.locator(".flowPager select").select_option("20")
            page.wait_for_function(
                "document.querySelectorAll('.flowTask').length===20 && dlFilter.offset===0"
            )
            page.reload()
            page.wait_for_function(
                "document.querySelectorAll('.flowTask').length===20 && dlFilter.offset===0"
            )
            assert page.locator(".flowPager select").input_value() == "20"
            page.locator(".flowPager select").select_option("50")
            page.wait_for_function(
                "document.querySelectorAll('.flowTask').length===50 && dlFilter.offset===0"
            )
            page.locator(".flowPager button[aria-label='第 2 页']").click()
            page.wait_for_function("dlFilter.offset===50")
            page.wait_for_function(
                "document.querySelector('.flowPager [aria-current=page]')?.textContent==='2'"
            )
            assert 0 < page.locator(".flowTask").count() <= 50
            page.locator(".flowPager input").fill("1")
            page.locator(".flowPager input").press("Enter")
            page.wait_for_function("dlFilter.offset===0")
            page.wait_for_function(
                "document.querySelector('.flowPager [aria-current=page]')?.textContent==='1'"
            )
            assert page.locator(".flowPager [aria-current='page']").inner_text() == "1"
            page.locator("#dlQ").fill("no such title for paging")
            page.get_by_text("筛选", exact=True).click()
            page.get_by_text("没有符合条件的任务", exact=True).wait_for()
            assert page.locator(".flowPager").count() == 0
            page.get_by_text("重置", exact=True).click()
            page.locator(".flowPager").wait_for()
            page.locator("#dlQ").fill(f"P{rid:06d}")
            page.get_by_text("筛选", exact=True).click()
            page.wait_for_function(
                "document.querySelectorAll('.flowTask').length===1"
            )
            page.get_by_text("核验 PDF", exact=True).first.click()
            page.locator("#panel").get_by_text("核验通过", exact=False).first.wait_for()
            page.keyboard.press("Escape")
            page.get_by_text("重复文件检查", exact=True).click()
            page.locator("#duplicateResult").get_by_text(
                "笔记差异待核对", exact=True
            ).wait_for()
            page.keyboard.press("Escape")
            page.get_by_text("来源与策略", exact=True).click()
            page.locator("#dlLimit").fill("8")
            page.locator("#panel").get_by_text("保存", exact=True).click()
            page.get_by_text("暂停全部", exact=True).click()
            page.get_by_text("继续队列", exact=True).wait_for()
            page.get_by_placeholder("题名、P 编号或 DOI").fill(doi)
            page.get_by_text("筛选", exact=True).click()
            page.evaluate("go(16)")
            page.locator(".trackingHome").wait_for()
            assert page.locator(".trackingHome .flowStat").count() == 4
            assert page.locator("#nav a").filter(has_text="文献追踪").count() == 1
            assert page.locator(".trackSearchCard").count() == 1
            assert page.locator(".trackSearchCard .trackBatchRow").count() >= 2
            assert page.locator(".trackBatchGroup .pager select option").count() == 4
            assert page.locator("#trackingOthers .pager select option").count() == 4
            pager = page.locator(".trackSearchCard .trackBatchCounts").first
            assert "原始" in pager.inner_text()
            page.wait_for_function(
                "document.querySelector('.trackSearchStat strong') && !document.querySelector('.trackSearchStat strong').textContent.includes('读取中')"
            )
            page.locator(".trackCurrentBatch button", has_text="查看本批文献").click()
            page.locator("#panel[open] #trackModalBody .trackingPaper").first.wait_for()
            assert page.locator("#panel[open] #trackModalBody .listScore").count() > 0
            assert page.locator("#panel[open] #trackModalBody .citeBadge").count() > 0
            page.keyboard.press("Escape")
            page.wait_for_function("!document.querySelector('#panel[open]')")
            assert page.evaluate(
                "trackingSearchPrompt(0)"
            ).startswith("$research-library")
            assert "不要把各个导入文件批次拆成多次任务" in page.evaluate(
                "trackingSearchPrompt(0)"
            )
            page.locator("#trackSearch").fill("no such search xyz")
            page.locator("#trackSearch").press("Enter")
            page.wait_for_function("document.querySelectorAll('.trackSearchCard').length===0")
            page.locator(".trackFilters button", has_text="重置").click()
            page.locator(".trackSearchCard").first.wait_for()
            assert not errors, errors
            browser.close()
            print("PASS browser dashboard and settings")
    finally:
        p.terminate()
        p.wait()
