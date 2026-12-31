"""Durable, DOI-scoped acquisition. One service worker, no network inside transactions."""

from .identity import check, filename_id, fingerprint, verify
import tempfile
import threading
import time
import uuid
import shutil
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
import ledger
import study
from . import sources as s

ROOT = study.ROOT
MAX_REQUESTS = 1000
RETRY_BATCH = 5


def now():
    return int(time.time())


def setting(db, name, default=""):
    row = db.execute("select value from meta where key=?", ("dl_" + name,)).fetchone()
    return row[0] if row else default


def put(db, name, value):
    db.execute(
        "insert or replace into meta(key,value) values(?,?)", ("dl_" + name, str(value))
    )


def plan(db):
    return dict(db.execute("""select count(*) total,
        count(case when pdf_path>'' then 1 end) linked,
        count(case when coalesce(pdf_path,'')='' and doi_key>'' and t.rid is null then 1 end) pending,
        count(case when coalesce(pdf_path,'')='' and coalesce(doi_key,'')='' then 1 end) missing
        from records r left join download_tasks t on t.rid=r.id""").fetchone())


def status(db, a):
    where = ["1"]
    args = []
    for key in ("state", "batch", "rid"):
        if a.get(key):
            where.append("t." + key + "=?")
            args.append(a[key])
    if a.get("q"):
        where.append("(r.title like ? or t.doi like ? or printf('P%06d',r.id) like ?)")
        args += ["%" + a["q"] + "%"] * 3
    cond = " from download_tasks t join records r on r.id=t.rid where " + " and ".join(
        where
    )
    items = study.rows(
        db,
        "select t.*,r.title,r.pdf_path,(select version from download_files f where f.rid=r.id and f.doi=t.doi and f.path=r.pdf_path) version"
        + cond
        + " order by updated desc,rid desc limit 50 offset ?",
        *args,
        max(0, int(a.get("offset", 0))),
    )
    return dict(
        **plan(db),
        items=items,
        count=db.execute("select count(*)" + cond, args).fetchone()[0],
        states=dict(
            db.execute("select state,count(*) from download_tasks group by state")
        ),
        batches=study.rows(
            db,
            "select batch,count(*) n,sum(state='done') done from download_tasks group by batch order by max(updated) desc",
        ),
        initialized=setting(db, "history"),
        paused=setting(db, "pause") == "1",
        auto=setting(db, "auto", "1") == "1",
        maxLimit=MAX_REQUESTS,
        retryBatch=RETRY_BATCH,
        recheck=setting(db, "recheck", "1") == "1",
        limit=int(setting(db, "limit", "100")),
        used=int(setting(db, "used_" + date.today().isoformat(), "0")),
        rules=s.RULES,
        hosts=sorted(s.PDF),
        blocks=study.rows(
            db, "select * from download_sources where until_at=0 or until_at>?", now()
        ),
        stats=study.rows(
            db,
            "select source,count(*) n,sum(result='已归档') ok from download_attempts group by source",
        ),
    )


def api(db, action, a):
    if action == "verify":
        return check(db, study.record(db, int(a["id"])))
    if action == "resolve":
        r = study.record(db, filename_id(db, a["filename"]))
        return dict(id=r["id"], title=r["title"], doi=r["doi_key"])
    if action == "duplicates":
        from .duplicates import inspect

        return inspect(db)
    if action == "status":
        return status(db, a)
    if action == "plan":
        return plan(db)
    if action == "candidates":
        return study.rows(
            db,
            "select c.* from download_candidates c join records r on r.id=c.rid and r.doi_key=c.doi where c.rid=? order by c.at desc limit 60",
            int(a["id"]),
        )
    if action == "log":
        return study.rows(
            db,
            "select * from download_attempts where rid=? order by id desc limit 60",
            int(a["id"]),
        )
    if not db.in_transaction:
        db.execute("begin immediate")
    if action == "history":
        if a.get("confirm") is not True:
            raise ValueError("先预览，再明确确认历史补齐")
        if setting(db, "history"):
            return dict(added=0)
        n = db.execute(
            """insert or ignore into download_tasks(rid,doi,batch,state,priority,updated)
            select id,coalesce(doi_key,''),'历史初始化',case when doi_key>'' then 'queued' else 'no_doi' end,4,unixepoch()
            from records where coalesce(pdf_path,'')=''"""
        ).rowcount
        put(db, "history", date.today())
        return dict(added=n)
    if action == "settings":
        if set(a) - {"limit", "pause", "auto", "recheck", "unblock"}:
            raise ValueError("设置不支持")
        for key, v in a.items():
            if key == "unblock":
                db.execute(
                    "delete from download_sources where host=? and until_at=0", (v,)
                )
            elif key == "limit" and type(v) is int and 1 <= v <= MAX_REQUESTS:
                put(db, key, v)
            elif key != "limit" and type(v) is bool:
                put(db, key, int(v))
            else:
                raise ValueError("每日上限 1–1000，开关需布尔值")
        return {"ok": True}
    if action == "batch":
        batch = a.get("name")
        if not batch or a.get("op") not in ("pause", "resume", "retry"):
            raise ValueError("请指定下载批次及操作")
        op = a["op"]
        if op == "pause":
            n = db.execute(
                "update download_tasks set state='held',token='',due=case when state='running' then 0 else due end where batch=? and state in ('queued','running')",
                (batch,),
            ).rowcount
        elif op == "resume":
            n = db.execute(
                "update download_tasks set state='queued' where batch=? and state='held'",
                (batch,),
            ).rowcount
        else:
            rids = [
                row[0]
                for row in db.execute(
                    "select rid from download_tasks where batch=? and state='failed' order by priority,updated,rid limit ?",
                    (batch, RETRY_BATCH),
                )
            ]
            n = 0
            for rid in rids:
                n += db.execute(
                    "update download_tasks set state='queued',tries=0,due=0,reason='' where rid=? and state='failed'",
                    (rid,),
                ).rowcount
        return dict(changed=n)
    if action not in ("queue", "retry", "skip", "defer", "institution", "cancel"):
        raise ValueError("未知下载操作")
    ids = a.get("ids") or ([a["id"]] if a.get("id") else [])
    if a.get("doi"):
        ids = [
            r[0]
            for r in db.execute(
                "select id from records where doi_key=?",
                (ledger.normalize_doi(a["doi"]),),
            )
        ]
    if a.get("batch"):
        ids = [
            r[0]
            for r in db.execute(
                "select rid from intake where batch=? and rid is not null",
                (int(a["batch"]),),
            )
        ]
    if not ids:
        raise ValueError("未找到文献，请先通过导入中心录入 DOI")
    n = 0
    for rid in set(map(int, ids)):
        r = db.execute(
            "select doi_key,pdf_path from records where id=?", (rid,)
        ).fetchone()
        if not r or r[1] or not r[0]:
            continue
        state = {
            "skip": "skipped",
            "defer": "waiting",
            "institution": "institution",
            "cancel": "cancelled",
        }.get(action, "queued")
        due = now() + 30 * 86400 if action == "defer" else 0
        n += db.execute(
            """insert into download_tasks(rid,doi,batch,state,priority,due,updated)
        values(?,?,'指定文献',?,0,?,unixepoch()) on conflict(rid) do update set
        state=excluded.state,priority=0,due=excluded.due,updated=unixepoch(),reason='',tries=0,token=''
        where (?<>'queue' or state='queued') and (? not in ('queue','retry') or state<>'running')""",
            (rid, r[0], state, due, action, action),
        ).rowcount
    return dict(changed=n)


def claim(db, only=None):
    with db:
        db.execute("begin immediate")
        if setting(db, "pause") == "1" or int(
            setting(db, "used_" + date.today().isoformat(), "0")
        ) >= int(setting(db, "limit", "100")):
            return
        db.execute(
            "update download_tasks set state='queued',token='' where state='running' and due<=?",
            (now(),),
        )
        if db.execute("select 1 from download_tasks where state='running'").fetchone():
            return
        r = db.execute(
            """select r.*,t.tries,t.priority from download_tasks t join records r on r.id=t.rid
            where (t.state='queued' or (t.state in ('waiting','institution') and t.due>0 and ?='1'))
            and t.due<=? and (?='1' or t.priority<>2) and coalesce(r.pdf_path,'')='' and t.doi=r.doi_key and (? is null or t.rid=?)
            order by t.priority,t.updated,t.rid limit 1""",
            (setting(db, "recheck", "1"), now(), setting(db, "auto", "1"), only, only),
        ).fetchone()
        if not r:
            return
        token = uuid.uuid4().hex
        db.execute(
            "update download_tasks set token=?,state='running',due=?,updated=?,reason='' where rid=?",
            (token, now() + 900, now(), r["id"]),
        )
        return dict(r, token=token)


def valid(db, r):
    if (
        setting(db, "pause") == "1"
        or not db.execute(
            "select 1 from download_tasks t join records r on r.id=t.rid where t.rid=? and t.token=? and t.doi=r.doi_key and r.title_key=? and coalesce(r.pdf_path,'')=''",
            (r["id"], r["token"], r["title_key"]),
        ).fetchone()
    ):
        raise s.Halt()


def finish(db, r, state, reason, delay=0):
    with db:
        db.execute(
            """update download_tasks set state=?,reason=?,due=?,updated=?,token='',tries=case when ?='queued' then tries+1 else 0 end
        where rid=? and token=?""",
            (
                state,
                reason,
                now() + delay if delay else 0,
                now(),
                state,
                r["id"],
                r["token"],
            ),
        )


def log(db, r, host, result):
    db.execute(
        "insert into download_attempts(rid,doi,source,at,result,prefix) values(?,?,?,?,?,?)",
        (r["id"], r["doi_key"], host, now(), result, r["doi_key"].split("/")[0]),
    )


def archive(db, r, p, host, version):
    digest = verify(p, r, db=db)
    with db:
        db.execute("begin immediate")
        valid(db, r)
        if db.execute("select 1 from download_files where sha=?", (digest,)).fetchone():
            raise ValueError("文件指纹已存在")
        dest = ledger.archive_pdf(p, r["year"], r)
        if fingerprint(dest) != digest:
            raise ValueError("写入后文件指纹不一致")
        stat = dest.stat()
        db.execute(
            "insert into download_files values(?,?,?,?,?,?,?)",
            (digest, r["id"], r["doi_key"], host, version, str(dest), now()),
        )
        db.execute(
            "update records set pdf_path=?,pdf_size=?,pdf_mtime=?,status='downloaded',downloaded_at=? where id=?",
            (str(dest), stat.st_size, stat.st_mtime, study.now(), r["id"]),
        )
        ledger.mark_file_matched(db, r["id"], dest, commit=False)
        db.execute(
            "update download_tasks set reason=? where rid=?",
            (host + " · DOI、题名、结构及写入指纹通过", r["id"]),
        )
        log(db, r, host, "已归档")


def process(db, r):
    doi = r["doi_key"]
    if not ledger.DOI_RE.fullmatch(doi):
        return finish(db, r, "review", "DOI 格式待核对")
    local = {}
    # Reuse only verified, project-local candidates already indexed by the ledger.
    for (name,) in db.execute(
        "select path from files where doi=? and matched_id is null", (doi,)
    ):
        p = Path(name).resolve()
        if not any(
            p.is_relative_to((ROOT / d).resolve()) for d in ("papers", "inbox/pdf")
        ):
            continue
        if not p.is_file() or p.suffix.lower() != ".pdf" or p.stat().st_size > s.MAX:
            continue
        try:
            local[verify(p, r, db=db)] = p
            if len(local) > 1:
                return finish(db, r, "review", "同一 DOI 有多份不同的本地候选，请比对版本")
        except (ValueError, RuntimeError) as exc:
            with db:
                log(db, r, "本地文件", str(exc)[:90])
    if local:
        try:
            archive(db, r, next(iter(local.values())), "本地文件", "unknown")
            return
        except (ValueError, RuntimeError) as exc:
            return finish(db, r, "review", str(exc)[:90])
    failures = []
    cooldowns = []
    source_hold = False
    seen = set()

    def gate(host, meter=None):
        nonlocal source_hold
        if meter is None:
            meter = host in s.PDF
        valid(db, r)
        row = db.execute(
            "select until_at from download_sources where host=?", (host,)
        ).fetchone()
        if row and (not row[0] or row[0] > now()):
            source_hold = True
            if row[0]:
                cooldowns.append(row[0])
            raise s.Retry("来源暂停")
        key = "used_" + date.today().isoformat()
        if meter and int(setting(db, key, "0")) >= int(
            setting(db, "limit", "100")
        ):
            raise s.Halt()
        delay = int(setting(db, "next", "0")) - now()
        if delay > 0:
            time.sleep(min(5, delay))
        valid(db, r)
        with db:
            db.execute("begin immediate")
            valid(db, r)
            key = "used_" + date.today().isoformat()
            if meter and int(setting(db, key, "0")) >= int(
                setting(db, "limit", "100")
            ):
                raise s.Halt()
            put(db, "next", now() + 4)
            if meter:
                put(db, key, int(setting(db, key, "0")) + 1)
            db.execute(
                "update download_tasks set due=? where token=?",
                (now() + 900, r["token"]),
            )

    def block(host, until, reason):
        nonlocal source_hold
        source_hold = True
        if until:
            cooldowns.append(until)
        with db:
            db.execute(
                "insert or replace into download_sources values(?,?,?)",
                (host, until, reason),
            )

    from .discovery import read

    cached = read(r["id"], doi)
    pages = {}

    def resolve(page):
        if page not in pages:
            try:
                pages[page] = s.fetch(page, gate, block, page_doi=doi)
            except (s.Retry, ValueError) as e:
                pages[page] = None
                with db:
                    log(db, r, urlsplit(page).netloc, str(e)[:90])
        return pages[page]

    def remember(url, version, license_id, reason):
        if url.startswith("http://hdl.handle.net/"):
            url = "https" + url[4:]
        x = urlsplit(url)
        if (
            x.scheme != "https"
            or not x.hostname
            or x.netloc != x.hostname
            or len(url) > 1500
            or "@" in url
            or "%40" in url.lower()
            or (x.query and not s.allowed(url))
        ):
            return
        with db:
            valid(db, r)
            db.execute(
                "insert or replace into download_candidates values(?,?,?,?,?,?,?)",
                (r["id"], doi, url.split("#")[0], version, license_id, reason, now()),
            )

    def attempt(url, version=None, fetch=s.fetch):
        host = urlsplit(url).netloc
        try:
            if not version:
                obj = cached.get(host) or s.fetch(url, gate, block)
                found = list(dict.fromkeys(s.candidates(obj, doi, remember, resolve)))
                with db:
                    log(db, r, host, f"合规候选 {len(found)}")
                return found
            if url in seen or len(seen) >= 6:
                return
            seen.add(url)
            if shutil.disk_usage(ROOT).free < 300 * 1024 * 1024:
                raise OSError("空间不足")
            with tempfile.TemporaryDirectory(dir=ROOT / "data") as tmp:
                p = Path(tmp) / "full.pdf"
                actual = fetch(url, gate, block, p)
                try:
                    archive(db, r, p, actual, version)
                except (ValueError, RuntimeError) as e:
                    failures.append("review")
                    reason = str(e) if isinstance(e, ValueError) else "PDF 无法解析"
                    with db:
                        log(db, r, host, reason[:90])
                    return
                return True
        except (s.Retry, ValueError) as e:
            if isinstance(e, s.Retry):
                failures.append("retry")
            with db:
                log(
                    db,
                    r,
                    host,
                    str(e)[:90] if type(e) in (ValueError, s.Retry) else "格式异常",
                )

    direct = s.direct(doi)
    if direct and attempt(
        direct, "preprint" if doi.startswith("10.48550/") else "publishedVersion"
    ):
        return
    scores = dict(
        db.execute(
            """select source,(sum(result='已归档')+1.0)/(count(*)+2) from download_attempts where prefix=? group by source""",
            (doi.split("/")[0],),
        )
    )
    other = []
    indexed = []
    for endpoint in s.indexes(doi):
        for item in sorted(attempt(endpoint) or [], key=lambda i: s.rank(r, i, scores)):
            indexed.append(item)
            if item[1] == "publishedVersion":
                if attempt(*item):
                    return
            else:
                other.append(item)
    for item in sorted(dict.fromkeys(other), key=lambda i: s.rank(r, i, scores)):
        if item[1] == "acceptedVersion":
            if attempt(*item):
                return
        else:
            failures.append("review")
            with db:
                log(db, r, urlsplit(item[0]).netloc, "仅预印本或版本未知，未替代正式版")
    try:
        from . import pypaper

        found = pypaper.discover(doi, gate, block)
    except s.Halt:
        raise
    except Exception as exc:
        with db:
            log(db, r, "PyPaperRetriever", "发现失败 " + type(exc).__name__)
        found = {"items": [], "errors": [], "retry": False}
    else:
        with db:
            if found["items"]:
                log(db, r, "PyPaperRetriever", f"开放线索 {len(found['items'])}")
            for message in found["errors"]:
                log(db, r, "PyPaperRetriever", message[:90])
        if found["retry"]:
            failures.append("retry")
        known = dict(indexed)
        for url, origin in found["items"]:
            if url in seen or len(seen) >= 6:
                continue
            version = known.get(url)
            if version is None:
                row = db.execute(
                    "select version from download_candidates where rid=? and doi=? and url=?",
                    (r["id"], doi, url),
                ).fetchone()
                version = row[0] if row else None
            if version in ("submittedVersion", "preprint") or (
                version is None and pypaper.is_preprint(url)
            ):
                with db:
                    log(
                        db,
                        r,
                        urlsplit(url).netloc,
                        f"{origin} 仅预印本，未自动归档",
                    )
                continue
            if version not in ("publishedVersion", "acceptedVersion"):
                version = "unknown"
            if attempt(url, version, fetch=pypaper.fetch):
                return
    if "review" in failures:
        return finish(db, r, "review", "版本或文件待核对，请查看记录")
    if "retry" in failures:
        if cooldowns or source_hold:
            return finish(
                db,
                r,
                "institution",
                "来源限流或暂停，已停止自动排队；请稍后重新获取",
            )
        return finish(
            db,
            r,
            "failed",
            "网络或来源不可用，已停止自动排队；请稍后重新获取",
        )
    age = date.today().year - (r["year"] or date.today().year)
    days = 30 if age <= 0 else 90 if age <= 3 else 180 if age <= 5 else 365
    finish(db, r, "institution", "未取得可自动归档的全文", days * 86400)


def tick(db, only=None):
    r = claim(db, only)
    if not r:
        return False
    try:
        process(db, r)
    except s.Halt:
        with db:
            db.execute(
                "update download_tasks set state='queued',due=0,token='',updated=?,reason='已暂停或达到今日额度，保留进度' where rid=? and token=?",
                (now(), r["id"], r["token"]),
            )
    except Exception as e:
        db.rollback()
        finish(db, r, "failed", "处理失败 " + type(e).__name__)
    return True


def start():
    def loop():
        with closing(ledger.connect()) as db:
            while True:
                try:
                    time.sleep(1 if tick(db) else 10)
                except Exception as e:
                    db.rollback()
                    print("下载队列", type(e).__name__)
                    time.sleep(15)

    threading.Thread(target=loop, daemon=True, name="open-fulltext").start()


def one(db, a):
    """CLI single-target execution, including when the dashboard is offline."""
    if a.get("supplement"):
        raise ValueError("旧单篇补充已移除")
    if a.get("filename"):
        if a.get("id") or a.get("doi"):
            raise ValueError("文件名与其他标识不能同时传入")
        a = dict(a, id=filename_id(db, a["filename"]))
    if bool(a.get("doi")) == bool(a.get("id")):
        raise ValueError("请指定一个 DOI 或 id")
    if a.get("doi"):
        doi = ledger.normalize_doi(a["doi"])
        if not ledger.DOI_RE.fullmatch(doi):
            raise ValueError("无效 DOI")
        row = db.execute("select id from records where doi_key=?", (doi,)).fetchone()
        if not row:
            import intake
            import workers

            raw = workers.cross(doi)
            with db:
                intake.batch(db, "Crossref", study.hashtext(intake.dump([raw])), [raw])
            row = db.execute(
                "select id from records where doi_key=?", (doi,)
            ).fetchone()
        if not row:
            raise ValueError("题录冲突，请在导入中心确认")
        rid = row[0]
    else:
        rid = int(a["id"])
    r = study.record(db, rid)
    if r["pdf_path"]:
        return dict(
            id=rid,
            state="existing" if Path(r["pdf_path"]).is_file() else "missing_file",
            verification=check(db, r),
            path=r["pdf_path"],
        )
    with db:
        api(db, "retry" if a.get("retry") is True else "queue", dict(id=rid))
    tick(db, only=rid)
    items = status(db, dict(rid=rid))["items"]
    return (
        items[0]
        if items
        else dict(id=rid, state="no_doi" if not r["doi_key"] else "review")
    )
