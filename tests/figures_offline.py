"""离线测试原图优先、错误页拒绝、手动替换保护、截图回退。"""

import io
import sys
import tempfile
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills/research-library/scripts")
)
import figures


def image(width):
    data = io.BytesIO()
    Image.new("RGB", (width, 500), "white").save(data, "PNG")
    return data.getvalue()


def fetch(url):
    if "doi.org" in url:
        return (
            "https://example.org/article",
            b"""
        <figure><figcaption>Figure 40</figcaption><img src="/other"></figure>
        <figure><figcaption>Fig. 4: example</figcaption><img src="/small">
        <a href="/figures/4">Full size image</a></figure>""",
        )
    if url.endswith("/figures/4"):
        return url, b'<figure><img srcset="/medium 1250w, /full 2000w"></figure>'
    return url, image(
        {"small": 500, "medium": 1250, "full": 2000, "other": 3000}[url.split("/")[-1]]
    )


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    pdf = root / "test.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 50), "test")
        doc.save(pdf)
    info = dict(
        record={"doi": "10.1234/test"}, note=str(root / "note.md"), pdf=str(pdf)
    )
    args = Namespace(number=4, slug="example", url=None, page=1, box=[20, 20, 150, 80])
    with patch.object(figures, "fetch", fetch):
        out = figures.acquire(info, args)
        assert out["result"] == "publisher" and out["size"] == (2000, 500)
        target = Path(out["file"])
        replacement = image(1555)
        target.write_bytes(replacement)
        assert figures.acquire(info, args)["result"] == "preserved"
        assert target.read_bytes() == replacement
    with patch.object(
        figures, "fetch", return_value=("https://example.org", b"<html>blocked</html>")
    ):
        args.number = 5
        assert figures.acquire(info, args)["result"] == "screenshot"
        args.page = None
        args.number = 6
        assert figures.acquire(info, args)["result"] == "needs_review"
    print("PASS")
