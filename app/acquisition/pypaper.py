"""Guarded adapter for PyPaperRetriever's Crossref discovery.

The adapter is credential-free. Sci-Hub is never enabled. The project's own
transport remains responsible for HTTPS policy, rate limits, daily quota,
blocks, size limits and temporary files; archived files still pass the
existing DOI/title identity verification.
"""

from __future__ import annotations

import ipaddress
import re
import sys
import tempfile
import warnings
from urllib.parse import unquote, urljoin, urlsplit

import requests

from . import sources as s

META_LIMIT = 4 * 1024 * 1024
USER_AGENT = "LocalResearchLibrary/4.4 PyPaperRetriever/1.0"
PREPRINT_HOSTS = {
    "arxiv.org",
    "biorxiv.org",
    "medrxiv.org",
    "chemrxiv.org",
    "researchsquare.com",
    "ssrn.com",
    "preprints.org",
    "osf.io",
    "psyarxiv.com",
    "edarxiv.org",
    "socarxiv.org",
    "eartharxiv.org",
}
ATTACHMENT = re.compile(r"(?:supp|moesm|supporting|slides|poster)", re.I)


def user_agent():
    return USER_AGENT


def public_https(url):
    """Allow only public HTTPS URLs without credentials or custom ports."""
    try:
        x = urlsplit(url)
        if (
            x.scheme != "https"
            or not x.hostname
            or x.username is not None
            or x.password is not None
            or x.port not in (None, 443)
        ):
            return False
        host = x.hostname.rstrip(".").lower()
        if host == "localhost" or host.endswith(
            (".localhost", ".local", ".internal")
        ):
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return True
    except ValueError:
        return False


def is_preprint(url):
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    return any(host == item or host.endswith("." + item) for item in PREPRINT_HOSTS)


class GuardedClient:
    """Minimal HttpClient-compatible transport used by PyPaperRetriever."""

    def __init__(self, gate, block):
        self.gate = gate
        self.block = block
        self.user_agent = user_agent()
        self.hosts = set()

    def get(self, url, **kwargs):
        headers = dict(kwargs.get("headers") or {})
        headers.setdefault("User-Agent", self.user_agent)
        timeout = kwargs.get("timeout") or 25
        for _ in range(5):
            if not public_https(url):
                raise ValueError("PyPaperRetriever 仅支持公开 HTTPS 地址")
            host = urlsplit(url).hostname
            self.gate(host)
            try:
                res = requests.get(
                    url,
                    headers=headers,
                    timeout=timeout,
                    stream=True,
                    allow_redirects=False,
                )
            except requests.RequestException as exc:
                raise s.Retry("网络连接失败") from exc
            if res.status_code in (301, 302, 303, 307, 308):
                target = urljoin(url, res.headers.get("Location") or "")
                res.close()
                url = target
                continue
            break
        else:
            raise ValueError("重定向过多")
        host = urlsplit(url).hostname
        self.hosts.add(host)
        if res.status_code == 429:
            wait = s.retry_at(res.headers.get("Retry-After"))
            self.block(host, wait, "HTTP 429")
            res.close()
            raise s.Retry("来源暂停 " + host)
        if res.status_code >= 500:
            res.close()
            raise s.Retry("远端暂时不可用")
        data = bytearray()
        try:
            for chunk in res.iter_content(65536):
                if not chunk:
                    continue
                data.extend(chunk)
                if len(data) > META_LIMIT:
                    raise ValueError("元数据响应超过 4 MiB")
        except requests.RequestException as exc:
            raise s.Retry("网络连接失败") from exc
        finally:
            res.close()
        res._content = bytes(data)
        res._content_consumed = True
        res.url = url
        return res


def _make_retriever(doi):
    import pymupdf

    sys.modules.setdefault("fitz", pymupdf)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        from pypaperretriever import PaperRetriever

    return PaperRetriever(
        email="",
        doi=doi,
        allow_scihub=False,
        download_directory=tempfile.gettempdir(),
        override_previous_attempt=True,
        respect_robots_txt=False,
        suppress_on_403=False,
        polite_mode=False,
    )


def discover(doi, gate, block):
    """Return Crossref-discovered PDF candidates without a contact email."""
    r = _make_retriever(doi)
    client = GuardedClient(lambda host: gate(host, meter=False), block)
    r._http_client = client
    origins = {}
    errors = []
    retry = False

    def call(name, *args):
        nonlocal retry
        before = len(r.pdf_urls)
        try:
            getattr(r, name)(*args)
        except s.Halt:
            raise
        except s.Retry as exc:
            retry = True
            errors.append(str(exc)[:90])
        except Exception as exc:
            errors.append(f"{name} {type(exc).__name__}: {exc}"[:90])
        for url in r.pdf_urls[before:]:
            if isinstance(url, str) and url not in origins:
                origins[url] = name

    call("check_crossref_access", doi)
    items = []
    for url, origin in origins.items():
        if not public_https(url):
            continue
        if origin == "check_crossref_access":
            host = urlsplit(url).hostname
            if ATTACHMENT.search(urlsplit(url).path):
                continue
            if (
                host not in s.PDF
                and host not in client.hosts
                and doi.lower() not in unquote(url).lower()
            ):
                continue
        items.append((url, origin))

    def priority(item):
        url, origin = item
        path = urlsplit(url).path.lower()
        rank = 3
        if origin == "check_crossref_access":
            if urlsplit(url).hostname in s.PDF:
                rank -= 1
            if doi.lower() in unquote(url).lower():
                rank -= 1
        if ATTACHMENT.search(path):
            rank += 4
        return rank

    return {
        "items": sorted(items, key=priority),
        "errors": errors,
        "retry": retry,
    }


def fetch(url, gate, block, output):
    """Download one discovered PDF through the project's guarded transport."""
    headers = {"User-Agent": user_agent(), "Accept": "application/pdf"}
    for _ in range(5):
        if not public_https(url):
            raise ValueError("仅支持公开 HTTPS 地址")
        host = urlsplit(url).hostname
        gate(host, meter=True)
        try:
            res = requests.get(
                url,
                headers=headers,
                timeout=25,
                stream=True,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise s.Retry("网络连接失败") from exc
        if res.status_code in (301, 302, 303, 307, 308):
            target = urljoin(url, res.headers.get("Location") or "")
            res.close()
            url = target
            continue
        host = urlsplit(url).hostname
        if res.status_code == 429:
            wait = s.retry_at(res.headers.get("Retry-After"))
            block(host, wait, "HTTP 429")
            res.close()
            raise s.Retry("来源暂停 " + host)
        if res.status_code in (401, 402, 403):
            res.close()
            raise ValueError("HTTP " + str(res.status_code))
        if res.status_code >= 500:
            res.close()
            raise s.Retry("远端暂时不可用")
        if res.status_code != 200:
            res.close()
            raise ValueError("HTTP " + str(res.status_code))
        if "html" in (res.headers.get("Content-Type") or "").lower():
            res.close()
            raise ValueError("返回网页，拒绝该候选")
        n = 0
        try:
            with output.open("wb") as f:
                for chunk in res.iter_content(65536):
                    if not chunk:
                        continue
                    n += len(chunk)
                    if n > s.MAX:
                        raise ValueError("超过 100 MiB")
                    f.write(chunk)
        except requests.RequestException as exc:
            raise s.Retry("网络连接失败") from exc
        finally:
            res.close()
        expected = res.headers.get("Content-Length")
        if expected and n != int(expected):
            raise s.Retry("传输不完整")
        with output.open("rb") as f:
            if f.read(5) != b"%PDF-":
                raise ValueError("不是 PDF 文件")
        return host
    raise ValueError("重定向过多")
