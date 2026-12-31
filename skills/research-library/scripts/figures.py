"""按原文图号取高清图；失败后可用核实过的 PDF 裁框截图。"""

import argparse
import io
import ipaddress
import json
import re
import socket
from pathlib import Path
from urllib.parse import urljoin, urlsplit, quote

import requests
from bs4 import BeautifulSoup
from PIL import Image

from notes import run

LIMIT = 40 * 1024 * 1024
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def fetch(url):
    for _ in range(8):
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or not u.hostname
            or u.username
            or u.port not in (443, None)
        ):
            raise ValueError("仅支持公开 HTTPS 地址")
        if any(
            not ipaddress.ip_address(x[4][0]).is_global
            for x in socket.getaddrinfo(u.hostname, 443)
        ):
            raise ValueError("非公开地址")
        with requests.get(
            url, allow_redirects=False, timeout=(6, 18), stream=True
        ) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            data = bytearray()
            for part in response.iter_content(65536):
                data.extend(part)
                if len(data) > LIMIT:
                    raise ValueError("文件超过 40 MB，请人工核对")
            return url, bytes(data)
    raise ValueError("重定向过多")


def links(scope, base):
    for a in scope.select("a[href]"):
        label = " ".join(
            [a.get_text(" ", strip=True), a.get("title", ""), a.get("aria-label", "")]
        )
        if re.search(
            r"full[- ]?(size|resolution)|high[- ]?res|download (the )?image|高清|原图",
            label,
            re.I,
        ):
            yield urljoin(base, a["href"])
    for img in scope.select("img, source"):
        for attr in (
            "data-large",
            "data-full",
            "data-high-res-src",
            "data-original",
            "data-src",
            "src",
        ):
            if img.get(attr):
                yield urljoin(base, img[attr])
        for item in img.get("srcset", "").split(","):
            if item.strip():
                yield urljoin(base, item.split()[0])


def candidates(url, html, number, doi):
    soup = BeautifulSoup(html, "html.parser")
    meta = soup.select_one('meta[name="citation_doi" i]')
    if meta and meta.get("content", "").strip().casefold() != doi.casefold():
        raise ValueError("原文 DOI 不符")
    label = re.compile(r"^(?:fig(?:ure)?\.?|图)\s*0*" + str(number) + r"(?!\w)", re.I)
    for fig in soup.select("figure, div.fig, div.figure"):
        caption = fig.select_one("figcaption, .caption, .fig-caption, .figure-caption")
        if label.match((caption or fig).get_text(" ", strip=True)):
            yield from links(fig, url)
    for a in soup.select("a[href]"):
        if re.search(r"/figures/0*" + str(number) + r"/?$", urlsplit(a["href"]).path):
            yield urljoin(url, a["href"])


def download(doi, number, direct):
    if direct:
        queue = [direct]
    else:
        if not doi:
            raise ValueError("台账缺 DOI")
        try:
            base, html = fetch("https://doi.org/" + quote(doi, safe="/"))
        except requests.HTTPError as exc:
            if doi.startswith("10.1186/") and exc.response.status_code >= 500:
                base, html = fetch(
                    "https://link.springer.com/article/" + quote(doi, safe="/")
                )
            else:
                raise
        queue = list(dict.fromkeys(candidates(base, html, number, doi)))
    seen, best, errors = set(), None, []
    while queue and len(seen) < 16:
        target = queue.pop(0)
        if target in seen:
            continue
        seen.add(target)
        try:
            url, data = fetch(target)
            if data.lstrip().startswith(b"<"):
                if re.search(r"/figures/0*" + str(number) + r"/?$", urlsplit(url).path):
                    page = BeautifulSoup(data, "html.parser")
                    for fig in page.select("figure"):
                        queue.extend(links(fig, url))
                continue
            with Image.open(io.BytesIO(data)) as im:
                if (
                    im.format not in FORMATS
                    or max(im.size) < 1200
                    or min(im.size) < 160
                ):
                    continue
                area = im.width * im.height
                im.verify()
            with Image.open(io.BytesIO(data)) as im:
                im.load()
                if not best or area > best[0]:
                    best = (area, data, FORMATS[im.format], url)
        except (
            requests.RequestException,
            OSError,
            ValueError,
            SyntaxError,
            Image.DecompressionBombError,
        ) as exc:
            errors.append(str(exc))
    if not best:
        raise ValueError("未获取可验证的高清图。" + " ".join(errors[:2]))
    return best[1:]


def screenshot(pdf, page, box):
    import pymupdf

    with pymupdf.open(pdf) as doc:
        if not 1 <= page <= len(doc):
            raise ValueError("页码超出范围")
        p = doc[page - 1]
        rect = pymupdf.Rect(box)
        if rect.is_empty or not p.rect.contains(rect):
            raise ValueError("截图范围无效")
        return p.get_pixmap(dpi=400, clip=rect, alpha=False).tobytes("png")


def acquire(info, args):
    if not info["note"]:
        raise ValueError("请先建立笔记")
    folder = Path(info["note"]).parent / "assets"
    stem = f"fig{args.number}-{args.slug}"
    existing = [p for p in folder.glob(stem + ".*") if p.is_file()]
    if existing:
        return {"result": "preserved", "files": [str(p) for p in existing]}
    try:
        data, ext, source = download(info["record"]["doi"], args.number, args.url)
        result = "publisher"
    except (ValueError, OSError, requests.RequestException) as exc:
        if not (args.page and args.box and info["pdf"]):
            return {"result": "needs_review", "reason": str(exc), "pdf": info["pdf"]}
        data = screenshot(info["pdf"], args.page, args.box)
        ext, result = "png", "screenshot"
        source = f"PDF p.{args.page} / 400 dpi（原图获取失败：{exc}）"
    with Image.open(io.BytesIO(data)) as im:
        size = im.size
    folder.mkdir(exist_ok=True)
    path = folder / (stem + "." + ext)
    with path.open("xb") as f:
        f.write(data)
    return {
        "result": result,
        "file": str(path),
        "size": size,
        "source": source,
        "markdown": f"![图 {args.number}](assets/{path.name})",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("number", type=int)
    parser.add_argument("slug")
    parser.add_argument("--url", help="从原文核对的高清图直链")
    parser.add_argument("--page", type=int)
    parser.add_argument(
        "--box", nargs=4, type=float, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM")
    )
    args = parser.parse_args()
    if args.number < 1 or not re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", args.slug):
        parser.error("图号为正整数，描述使用小写英文、数字和连字符")
    args.action = "find"
    info = run(args)
    output = acquire(info, args) if "record" in info else info
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if output["result"] not in ("publisher", "screenshot", "preserved"):
        raise SystemExit(2)
