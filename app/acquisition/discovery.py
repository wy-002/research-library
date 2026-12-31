"""Scoped anonymous OpenAlex metadata for a pilot."""

import json
import time
from urllib.parse import urlsplit, urlencode
import ledger
from . import sources as s
from . import ROOT, now, setting, put


def inputs(db, a):
    ids = a.get("ids") or []
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 100
        or len(set(ids)) != len(ids)
        or not all(type(i) is int for i in ids)
    ):
        raise ValueError("仅支持 1–100 个不同的文献编号")
    fields = "r.id,r.doi_key,r.pdf_path,t.doi,t.state"
    rows = list(
        db.execute(
            f"select {fields} from records r join download_tasks t on t.rid=r.id where r.id in ("
            + ",".join("?" * len(ids))
            + ") order by r.id",
            ids,
        )
    )
    if len(rows) != len(ids) or any(
        not r[1] or r[1] != r[3] or not ledger.DOI_RE.fullmatch(r[1]) for r in rows
    ):
        raise ValueError("任务未登记或题录标识不一致")
    return [
        dict(r)
        for r in rows
        if not r[2] and r[4] in ("institution", "review", "failed")
    ]


def cachepath(i):
    return ROOT / "data" / "discovery" / f"P{i:06d}.json"


def read(i, doi):
    path = cachepath(i)
    if not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text("utf8"))
        if obj["doi"] == doi and 0 <= now() - obj["at"] < 86400:
            return obj["results"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def discover(db, a):
    scope = inputs(db, a)
    work = {r["doi_key"]: r["id"] for r in scope}
    results = {d: read(i, d) for d, i in work.items()}

    def gate(host):
        if host not in s.INDEX or setting(db, "pause") == "1":
            raise ValueError("索引暂停")
        row = db.execute(
            "select until_at from download_sources where host=?", (host,)
        ).fetchone()
        if row and (not row[0] or row[0] > now()):
            raise s.Retry("索引暂停")
        time.sleep(max(0, min(4, int(setting(db, "next", "0")) - now())))
        if setting(db, "pause") == "1":
            raise ValueError("索引暂停")
        with db:
            put(db, "next", now() + 4)

    def block(host, until, reason):
        with db:
            db.execute(
                "insert or replace into download_sources values(?,?,?)",
                (host, until, reason),
            )

    def save(d, host, x):
        if ledger.normalize_doi(x.get("doi")) != d:
            return
        key = "locations" if host == "api.openalex.org" else "oa_locations"
        fields = [
            "is_oa",
            "version",
            "license",
            "pdf_url",
            "url_for_pdf",
            "landing_page_url",
            "url_for_landing_page",
            "host_type",
        ]
        locations = []
        for entry in x.get(key) or []:
            if entry.get("is_oa") is False:
                continue
            safe = {k: entry[k] for k in fields if k in entry}
            for k, v in list(safe.items()):
                if isinstance(v, str) and (
                    "@" in v
                    or "%40" in v.lower()
                    or any(
                        z in v.lower()
                        for z in ("token=", "signature=", "api_key=", "email=")
                    )
                ):
                    safe.pop(k)
            locations.append(safe)
        results[d][host] = {"doi": d, key: locations}
        p = cachepath(work[d])
        p.parent.mkdir(exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(dict(doi=d, at=now(), results=results[d]), ensure_ascii=False),
            "utf8",
        )
        tmp.replace(p)

    missing = [d for d in work if "api.openalex.org" not in results[d]]
    for j in range(0, len(missing), 25):
        chunk = missing[j : j + 25]
        url = "https://api.openalex.org/works?" + urlencode(
            dict(
                filter="doi:" + "|".join(chunk),
                select="doi,locations",
                **{"per-page": 25},
            )
        )
        try:
            for x in s.fetch(url, gate, block)["results"]:
                d = ledger.normalize_doi(x["doi"])
                if d in chunk:
                    save(d, "api.openalex.org", x)
        except (s.Retry, ValueError):
            break
    for d, i in work.items():
        if db.execute("select pdf_path from records where id=?", (i,)).fetchone()[0]:
            continue
        for url in s.indexes(d):
            host = urlsplit(url).netloc
            if host in results[d]:
                continue
            try:
                save(d, host, s.fetch(url, gate, block))
            except (s.Retry, ValueError):
                continue
    return dict(
        eligible=len(scope),
        cached={h: sum(h in data for data in results.values()) for h in s.INDEX},
    )


def retest(db, a):
    from . import api, tick
    from datetime import date

    scope = inputs(db, a)
    processed = []
    for r in scope:
        rid = r["id"]
        with db:
            db.execute("begin immediate")
            if setting(db, "pause") == "1" or int(
                setting(db, "used_" + date.today().isoformat(), "0")
            ) >= int(setting(db, "limit", "100")):
                break
            if db.execute(
                "select 1 from download_tasks where state='running'"
            ).fetchone():
                raise ValueError("复测要求无并行下载")
            if inputs(db, {"ids": [rid]}) != [r]:
                continue
            if not api(db, "retry", dict(id=rid))["changed"]:
                continue
        if not tick(db, only=rid):
            break
        processed.append(rid)
    return dict(eligible=len(scope), processed=processed)
