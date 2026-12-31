"""Credential-free public endpoints. No browser, proxies, billing keys or publisher sessions."""

import json
import ssl
import re
import time
import http.client
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urlsplit, urljoin, parse_qs
import ledger

RULES = json.loads(Path(__file__).with_name("rules.json").read_text("utf8"))
PMC = "pmc-oa-opendata.s3.amazonaws.com"
PDF = {
    PMC: r"/(PMC\d+\.1)/\1\.pdf",
    "authors.library.caltech.edu": r"/records/[\w-]+/files/[\w.-]+\.pdf",
    "eprints.soton.ac.uk": r"/(?:id/eprint/)?\d+/\d+/[\w.-]+\.pdf",
    "lirias.kuleuven.be": r"/retrieve/[a-f0-9-]{36}",
    "ebuah.uah.es": r"/dspace/bitstream/(?:handle/\d+/\d+|\d+/\d+/\d+)/[\w.-]+\.pdf",
    "www.mdpi.com": r"/[\dXx-]+/\d+/\d+/\d+/pdf",
    "mdpi-res.com": r"/d_attachment/[\w./-]+\.pdf",
    "www.frontiersin.org": r"/(?:journals/[\w-]+/)?articles/10\.3389/[\w.-]+/pdf",
    "journals.plos.org": r"/plos\w+/article/file",
    "arxiv.org": r"/pdf/[\w./-]+",
    "hal.science": r"/[\w.-]+/(?:document|file/[\w.-]+\.pdf)",
    "zenodo.org": r"/records?/\d+/files/[\w.-]+\.pdf",
    "europepmc.org": r"/articles/PMC\d+(?:/bin/[\w.-]+\.pdf)?/?",
    "pmc.ncbi.nlm.nih.gov": r"/articles/PMC\d+/pdf/[\w.-]+\.pdf",
    "www.nature.com": r"/articles/[\w.-]+\.pdf",
    "link.springer.com": r"/content/pdf/10\.\d+/[\w.-]+\.pdf",
}
INDEX = {"api.openalex.org"}
MAX = 100 * 1024 * 1024


def allowed(url):
    x = urlsplit(url)
    if (
        x.scheme != "https"
        or x.netloc not in PDF
        or ".." in x.path
        or not re.fullmatch(PDF[x.netloc], x.path)
    ):
        return False
    if x.netloc in ("www.mdpi.com", "mdpi-res.com") and re.fullmatch(
        r"version=\d{1,16}", x.query
    ):
        return True
    if x.netloc == "ebuah.uah.es" and re.fullmatch(r"sequence=\d{1,4}", x.query):
        return True
    if x.netloc == "journals.plos.org":
        q = parse_qs(x.query)
        return (
            set(q) == {"id", "type"}
            and q["type"] == ["printable"]
            and bool(re.fullmatch(r"10\.1371/journal\.[\w.-]+", q["id"][0]))
        )
    return x.query in (
        "",
        "download=1",
        "pdf=render",
        "download",
        "pdf=render&download=1",
    )


def direct(doi):
    if re.fullmatch(r"10\.1371/journal\.[a-z]+\.\d+", doi):
        code = doi.split(".")[-2]
        journal = dict(
            pone="plosone",
            pbio="plosbiology",
            pmed="plosmedicine",
            pcbi="ploscompbiol",
            pgen="plosgenetics",
            ppat="plospathogens",
            pntd="plosntds",
        ).get(code)
        if journal:
            return f"https://journals.plos.org/{journal}/article/file?id={doi}&type=printable"
    if re.fullmatch(r"10\.3389/[\w.-]+", doi):
        return "https://www.frontiersin.org/articles/" + doi + "/pdf"
    if re.fullmatch(r"10\.48550/arxiv\.\d{4}\.\d{4,5}", doi):
        return "https://arxiv.org/pdf/" + doi.split(".", 2)[2]


def indexes(doi):
    yield "https://api.openalex.org/works/https://doi.org/" + quote(
        doi, safe="/"
    ) + "?select=doi,locations"


def candidates(obj, doi, remember=None, resolve=None):
    if ledger.normalize_doi(obj.get("doi")) != doi:
        raise ValueError("索引 DOI 不符")
    for loc in obj.get("locations") or obj.get("oa_locations") or []:
        if ("locations" in obj or "is_oa" in loc) and loc.get("is_oa") is not True:
            continue
        url = loc.get("pdf_url") or loc.get("url_for_pdf")
        page = loc.get("landing_page_url") or loc.get("url_for_landing_page")
        version = loc.get("version") or "unknown"
        license_id = loc.get("license") or ""
        for link in (url, page):
            m = re.fullmatch(
                r"https://pmc\.ncbi\.nlm\.nih\.gov/articles/(PMC\d+)(?:/pdf)?/?",
                link or "",
            )
            if (
                m
                and version == "publishedVersion"
                and license_id in ("cc-by", "cc0", "cc-by-sa")
            ):
                key = m[1] + ".1"
                url = f"https://{PMC}/{key}/{key}.pdf"
                break
        if (
            not url
            and resolve
            and version in ("acceptedVersion", "publishedVersion")
            and landing(page)
        ):
            url = resolve(page)
        if not url or not allowed(url):
            if remember and (url or page):
                remember(
                    url or page,
                    version,
                    license_id,
                    "路径未开放自动访问" if url else "仅有落地页",
                )
            continue
        host = urlsplit(url).netloc
        if host in ("www.nature.com", "link.springer.com") and not re.fullmatch(
            "cc-by(?:-sa)?|cc0", loc.get("license") or ""
        ):
            continue
        if remember:
            remember(
                url,
                version,
                license_id,
                (
                    "预印本，仅作线索"
                    if version == "submittedVersion" or host == "arxiv.org"
                    else (
                        "可尝试核验"
                        if version in ("publishedVersion", "acceptedVersion")
                        else "未知版本"
                    )
                ),
            )
        if host == "arxiv.org" or version == "submittedVersion":
            version = "preprint"
        yield url, version or "unknown"


def prefs(r):
    pub = RULES["publishers"].get(r["doi_key"].split("/")[0], "")
    known = any(
        k in (r["issn"] or "").upper()
        or name.casefold() == (r["journal"] or "").casefold()
        for k, name in RULES["journals"].items()
    )
    return RULES["preferred"].get(pub, []), known


def rank(r, item, scores):
    hosts, known = prefs(r)
    url, version = item
    host = urlsplit(url).netloc
    return (
        {"publishedVersion": 0, "acceptedVersion": 1}.get(version, 2),
        host != PMC,
        0 if known and host in hosts else 1,
        -scores.get(host, 0),
        host not in hosts,
    )


class Halt(Exception):
    pass


class Retry(Exception):
    pass


def retry_at(value):
    now = int(time.time())
    try:
        return now + max(60, int(value))
    except (TypeError, ValueError):
        try:
            return max(now + 60, int(parsedate_to_datetime(value).timestamp()))
        except Exception:
            return now + 3600


def landing(url):
    return bool(
        re.fullmatch(
            r"https://authors\.library\.caltech\.edu/(?:\d+|records/[\w-]+(?:/latest)?)/?",
            url or "",
        )
    )


def page_pdf(html, url, doi):
    from html.parser import HTMLParser

    ids, files = set(), set()

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag != "meta":
                return
            a = dict(attrs)
            name = (a.get("name") or "").lower()
            v = a.get("content") or ""
            if name == "citation_doi":
                ids.add(ledger.normalize_doi(v))
            if name == "citation_pdf_url":
                files.add(urljoin(url, v))

    Tags().feed(html)
    if ids == {doi} and len(files) == 1:
        f = files.pop()
        if allowed(f) and urlsplit(f).netloc == urlsplit(url).netloc:
            return f


def fetch(url, gate, block, output=None, *, page_doi=None):
    """Only the index constructors supply metadata URLs. Validate each file hop."""
    for _ in range(4):
        x = urlsplit(url)
        host = x.netloc
        if page_doi:
            if not landing(url):
                raise ValueError("非受支持的机构库页面")
        elif output is None:
            if host not in INDEX or x.scheme != "https":
                raise ValueError("非公开索引")
        elif not allowed(url):
            raise ValueError("仅支持已审核的开放路径")
        gate(host)
        conn = http.client.HTTPSConnection(host, timeout=25)
        try:
            conn.request(
                "GET",
                x.path + ("?" + x.query if x.query else ""),
                headers={
                    "User-Agent": "LocalResearchLibrary/4.4",
                    "Accept": (
                        "text/html"
                        if page_doi
                        else "application/pdf" if output else "application/json"
                    ),
                },
            )
            res = conn.getresponse()
            if res.status in (401, 402, 403, 429):
                wait = (
                    retry_at(res.getheader("Retry-After")) if res.status == 429 else 0
                )
                block(host, wait, "HTTP " + str(res.status))
                raise Retry("来源暂停 " + host)
            if (output or page_doi) and res.status in (301, 302, 303, 307, 308):
                target = urljoin(url, res.getheader("Location") or "")
                if urlsplit(target).netloc != host and (
                    host,
                    urlsplit(target).netloc,
                ) != ("www.mdpi.com", "mdpi-res.com"):
                    raise ValueError("跨站跳转已拦截")
                if host == "ebuah.uah.es":
                    target = re.sub(r";jsessionid=[A-Fa-f0-9]{32}(?=\?|$)", "", target)
                url = target
                continue
            if res.status >= 500:
                raise Retry("远端暂时不可用")
            if res.status != 200:
                raise ValueError("HTTP " + str(res.status))
            if page_doi:
                html = res.read(1024 * 1024).decode("utf8", "replace")
                if re.search(
                    r"captcha|cf-chl-|verify you are human|type=['\"]password",
                    html,
                    re.I,
                ):
                    block(host, 0, "验证页面")
                    raise ValueError("遇到验证页，已暂停")
                return page_pdf(html, url, page_doi)
            if not output:
                data = json.loads(res.read(4 * 1024 * 1024))
                if not isinstance(data, dict):
                    raise ValueError("索引格式异常")
                return data
            if "html" in (res.getheader("Content-Type") or "").lower():
                block(host, 0, "网页或验证页")
                raise ValueError("返回网页，来源已暂停")
            n = 0
            with output.open("wb") as f:
                while chunk := res.read(65536):
                    n += len(chunk)
                    if n > MAX:
                        raise ValueError("超过 100 MiB")
                    f.write(chunk)
            if res.getheader("Content-Length") and n != int(
                res.getheader("Content-Length")
            ):
                raise Retry("传输不完整")
            return host
        except ssl.SSLCertVerificationError as e:
            raise ValueError("TLS 证书核验失败") from e
        except (OSError, http.client.HTTPException) as e:
            raise Retry("网络连接失败") from e
        finally:
            conn.close()
    raise ValueError("重定向过多")
