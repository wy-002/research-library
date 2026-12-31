"""Network jobs use independent connections, never the server's request lock."""

import threading, time, json, urllib.parse, urllib.request
from datetime import datetime, timedelta
from contextlib import closing
import ledger, intake, study
from study import now, rows

gate = threading.Lock()


def remote(url):
    req = urllib.request.Request(url, headers={"User-Agent": "LocalResearchLibrary/4"})
    with urllib.request.urlopen(req, timeout=18) as res:
        return json.load(res)


def cross(doi):
    x = remote("https://api.crossref.org/works/" + urllib.parse.quote(doi, safe=""))[
        "message"
    ]
    if ledger.normalize_doi(x.get("DOI")) != doi:
        raise ValueError("返回 DOI 不符")
    return dict(
        DI=doi,
        TI=x["title"][0],
        PY=x.get("published", {}).get("date-parts", [[None]])[0][0],
        AU="; ".join(
            (i.get("family", "") + ", " + i.get("given", "")).strip(", ")
            for i in x.get("author", [])
        ),
        SO=(x.get("container-title") or [""])[0],
        DT=x.get("type"),
        PU=x.get("publisher"),
        VL=x.get("volume"),
        IS=x.get("issue"),
        pages=x.get("page"),
    )


def execute(db, kind, a):
    errors = []
    count = 0
    if kind == "DOI":
        vals = list(
            dict.fromkeys(ledger.normalize_doi(s) for s in a["text"].split() if s)
        )
        if not vals or len(vals) > 500:
            raise ValueError("请每批提交 1–500 个 DOI")
        data = []
        for doi in vals:
            try:
                if not doi.startswith("10."):
                    raise ValueError("非法 DOI")
                data.append(cross(doi))
            except Exception as e:
                errors.append([doi, str(e)])
            time.sleep(0.3)
        if data:
            with db:
                intake.batch(db, "Crossref", study.hashtext(intake.dump(data)), data)
            count = len(data)
    else:
        selected = set(map(int, a.get("ids", [])))
        todo = {}
        for r in rows(
            db,
            """select id,doi_key,stars,(select max(at) from metrics where rid=records.id and source='OpenAlex') last from records join profiles on rid=id where doi_key>'' order by last""",
        ):
            if selected and r["id"] not in selected:
                continue
            if (
                a.get("due")
                and r["last"]
                and datetime.fromisoformat(r["last"])
                > datetime.now() - timedelta(days=3 if r["stars"] >= 4 else 7)
            ):
                continue
            todo[r["doi_key"]] = r["id"]
            if a.get("due") and len(todo) >= 200:
                break
        for n in range(0, len(todo), 35):
            block = list(todo)[n : n + 35]
            try:
                query = urllib.parse.urlencode(
                    {
                        "filter": "doi:" + "|".join(block),
                        "per-page": 40,
                        "select": "doi,cited_by_count",
                    }
                )
                works = remote("https://api.openalex.org/works?" + query)["results"]
                found = set()
                with db:
                    for x in works:
                        doi = ledger.normalize_doi(x.get("doi"))
                        if doi in block and doi not in found:
                            found.add(doi)
                            db.execute(
                                "insert or ignore into metrics values(?,?,?,?,?)",
                                (
                                    todo[doi],
                                    "OpenAlex",
                                    now(),
                                    int(x["cited_by_count"]),
                                    now(),
                                ),
                            )
                            count += 1
                errors.extend([d, "未返回"] for d in block if d not in found)
            except Exception as e:
                errors.extend([d, str(e)] for d in block)
                if n == 0 and not count:
                    break
            time.sleep(0.5)
    return dict(received=count, errors=errors)


def submit(a):
    kind = a.get("kind")
    if kind not in ["DOI", "OpenAlex"]:
        raise ValueError("未知更新")
    if not gate.acquire(False):
        raise ValueError("后台正在更新")

    def worker():
        try:
            with closing(ledger.connect()) as db:
                with db:
                    j = db.execute(
                        "insert into jobs(kind,at,state)values(?,?,'执行中')",
                        (kind, now()),
                    ).lastrowid
                try:
                    result = execute(db, kind, a)
                    state = "需检查" if result["errors"] else "完成"
                except Exception as exc:
                    state = "失败"
                    result = str(exc)
                with db:
                    db.execute(
                        "update jobs set state=?,details=? where id=?",
                        (state, intake.dump(result), j),
                    )
        finally:
            gate.release()

    threading.Thread(target=worker, daemon=True).start()
    return True


def start():
    import acquisition
    acquisition.start()
    def loop():
        with closing(ledger.connect()) as db:
            while True:
                try:
                    with db:
                        intake.scan(db)
                    if (
                        db.execute(
                            "select 1 from meta where key='online' and value='1'"
                        ).fetchone()
                        and not db.execute(
                            "select 1 from jobs where kind='OpenAlex' and at>datetime('now','localtime','-6 hours')"
                        ).fetchone()
                    ):
                        submit(dict(kind="OpenAlex", due=True))
                except Exception as e:
                    print("收件任务", e)
                time.sleep(5)

    threading.Thread(target=loop, daemon=True).start()
