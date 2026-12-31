# -*- coding: utf-8 -*-
"""本地台账服务：给浏览器插件和看板提供 HTTP API。

只监听 127.0.0.1，数据全部留在本机。
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import ledger, study, sqlite3

BASE_DIR = ledger.BASE_DIR
WEB_DIR = BASE_DIR / "web"
VERSION = "4.4.0"

CONN = ledger.connect()
DB_LOCK = threading.RLock()

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def api_error(handler: "Handler", code: int, message: str) -> None:
    handler.send_json({"ok": False, "error": message}, status=code)


class LedgerServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        # 浏览器关页面/取消请求时的正常断连，不刷堆栈
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server_version = f"WosLedger/{VERSION}"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ 基础响应
    def log_message(self, fmt: str, *args: Any) -> None:
        path = self.path or ""
        text = fmt % args if args else fmt
        if " 501 " in text or " 500 " in text:
            print(f"[error] {text}")
        # 状态同步类请求不打日志，避免刷屏
        if self.command == "GET" or "/api/match" in path or "/api/stats" in path:
            return
        print(f"[{time.strftime('%H:%M:%S')}] {self.address_string()} {text}")

    def _cors(self) -> None:
        origin = self.headers.get("Origin", "")
        if origin.startswith("chrome-extension://") or origin.startswith("moz-extension://") or origin == f"http://127.0.0.1:{self.server.server_port}":
            self.send_header("Access-Control-Allow-Origin", origin)

        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "86400")

    def send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def read_json(self) -> Any:
        raw = self.read_body()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            raise ValueError("请求体不是合法 JSON")

    # ------------------------------------------------------------ 路由
    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        try:
            self.route("GET")
        except Exception as exc:
            api_error(self, 500, f"{type(exc).__name__}: {exc}")

    def do_POST(self) -> None:
        try:
            self.route("POST")
        except Exception as exc:
            api_error(self, 500, f"{type(exc).__name__}: {exc}")

    def do_PATCH(self) -> None:
        try:
            self.route("PATCH")
        except Exception as exc:
            api_error(self, 500, f"{type(exc).__name__}: {exc}")

    def do_DELETE(self) -> None:
        try:
            self.route("DELETE")
        except Exception as exc:
            api_error(self, 500, f"{type(exc).__name__}: {exc}")

    def route(self, method: str) -> None:
        port = self.server.server_port
        origin = self.headers.get("Origin","")
        hosts = (f"localhost:{port}", f"127.0.0.1:{port}")
        if self.headers.get("Host") not in hosts or (origin and not origin.startswith(("chrome-extension://","moz-extension://")) and origin not in ["http://"+h for h in hosts]):
            return api_error(self,403,"仅允许本地看板和扩展访问")
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        get = lambda key, default="": (query.get(key) or [default])[0]

        if path.startswith("/api/"):
            return self.api(method, path, get)
        return self.static(path)

    # ------------------------------------------------------------ 静态文件
    def static(self, path: str) -> None:
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        if not target.is_relative_to(WEB_DIR.resolve()) or not target.is_file():
            self.send_error(404)
            return
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(target.suffix.lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------ API
    def api(self, method: str, path: str, get: Any) -> None:
        parts = [p for p in path.split("/") if p]
        resource = parts[1] if len(parts) > 1 else ""
        tail = parts[2] if len(parts) > 2 else ""

        if resource == "study":
            if method=="POST" and tail=="download-duplicates":
                from contextlib import closing
                from acquisition.duplicates import inspect
                self.read_json()
                with closing(sqlite3.connect(ledger.DB_PATH.as_uri()+"?mode=ro",uri=True)) as db:
                    db.row_factory=sqlite3.Row
                    return self.send_json(inspect(db))
            try:
                with DB_LOCK, CONN:
                    if method == "GET" and tail == "image":
                        image = study.image(CONN, int(get("id")))
                        data = image.read_bytes()
                        import mimetypes
                        self.send_response(200)
                        self.send_header("Content-Type",mimetypes.guess_type(str(image))[0])
                        self.send_header("Content-Length",str(len(data)))
                        self.end_headers()
                        return self.wfile.write(data)
                    if method == "POST" and tail == "stop":
                        if self.headers.get('X-Library')!='shutdown':return api_error(self,403,'本地停止命令')
                        threading.Thread(target=self.server.shutdown,daemon=True).start()
                        return self.send_json({"ok":True})
                    result = study.api(CONN,method,tail,self.read_json() if method=="POST" else {k:get(k) for k in ("id","q","file","page")})
                return self.send_json(result)
            except (ValueError, KeyError, OSError, TypeError, sqlite3.IntegrityError) as exc:
                return api_error(self,400,str(exc))

        if resource == "health" and method == "GET":
            with DB_LOCK:
                total = CONN.execute("SELECT COUNT(*) c FROM records").fetchone()["c"]
            return self.send_json({"ok": True, "version": VERSION, "db": str(ledger.DB_PATH), "records": total})

        if resource == "revision" and method == "GET":
            with DB_LOCK:
                count = CONN.execute("SELECT COUNT(*) c FROM records").fetchone()["c"]
                rev = f"{CONN.total_changes}:{count}"
            return self.send_json({"ok": True, "rev": rev})

        if resource == "stats" and method == "GET":
            with DB_LOCK:
                return self.send_json({"ok": True, "stats": ledger.stats(CONN)})

        if resource == "records":
            if method == "GET" and not tail:
                limit = int(get("limit", "50"))
                offset = int(get("offset", "0"))
                with DB_LOCK:
                    total, rows = ledger.list_records(
                        CONN,
                        status=get("status"),
                        query=get("q"),
                        year=get("year"),
                        journal=get("journal"),
                        limit=limit,
                        offset=offset,
                        order=get("order", "added_desc"),
                        has_note=get("note") == "1",
                    )
                return self.send_json({"ok": True, "total": total, "items": rows})
            if method == "GET" and tail.isdigit():
                with DB_LOCK:
                    row = CONN.execute("SELECT * FROM records WHERE id = ?", (int(tail),)).fetchone()
                if row is None:
                    return api_error(self, 404, "记录不存在")
                return self.send_json({"ok": True, "item": dict(row)})
            if method == "POST" and not tail:
                payload = self.read_json()
                items = payload if isinstance(payload, list) else payload.get("records", [payload])
                created = updated = 0
                ids = []
                with DB_LOCK:
                    for item in items:
                        if not isinstance(item, dict) or not (item.get("title") or item.get("doi")):
                            continue
                        overwrite = bool(item.pop("_overwrite", False))
                        rid, was_created = ledger.upsert_record(CONN, item, overwrite=overwrite)
                        ids.append(rid)
                        created += 1 if was_created else 0
                        updated += 0 if was_created else 1
                    ledger.log_event(CONN, "upsert", {"created": created, "updated": updated, "ids": ids[:50]})
                return self.send_json({"ok": True, "created": created, "updated": updated, "ids": ids})
            if method == "PATCH" and tail.isdigit():
                payload = self.read_json()
                try:
                    with DB_LOCK:
                        item = ledger.update_record(CONN, int(tail), payload if isinstance(payload, dict) else {})
                except ValueError as exc:
                    return api_error(self, 400, str(exc))
                if item is None:
                    return api_error(self, 404, "记录不存在")
                return self.send_json({"ok": True, "item": item})
            if method == "DELETE" and tail.isdigit():
                with DB_LOCK:
                    ok = ledger.delete_record(CONN, int(tail))
                return self.send_json({"ok": ok})

        if resource == "match" and method == "POST":
            payload = self.read_json()
            items = payload.get("items", []) if isinstance(payload, dict) else []
            with DB_LOCK:
                result = ledger.match_items(CONN, items[:300])
            return self.send_json({"ok": True, "items": result})

        if resource == "scan" and method == "POST":
            payload = self.read_json() if self.headers.get("Content-Length") else {}
            roots = payload.get("roots") if isinstance(payload, dict) else None
            with DB_LOCK:
                result = ledger.scan_pdfs(CONN, roots=roots)
            return self.send_json({"ok": True, "result": result})

        if resource == "unmatched" and method == "POST":
            payload = self.read_json()
            path = payload.get("path") if isinstance(payload, dict) else ""
            if not path:
                return api_error(self, 400, "缺少 path")
            with DB_LOCK:
                CONN.execute("DELETE FROM files WHERE path = ?", (path,))
                CONN.commit()
            return self.send_json({"ok": True})

        if resource == "unmatched" and method == "GET":
            with DB_LOCK:
                rows = CONN.execute(
                    "SELECT path, doi, title_hint, scanned_at FROM files WHERE matched_id IS NULL ORDER BY scanned_at DESC LIMIT 200"
                ).fetchall()
            return self.send_json({"ok": True, "items": [dict(r) for r in rows]})

        if resource == "import" and method == "POST":
            return self.handle_import()

        if resource == "export" and method == "GET":
            fmt = get("format", "csv")
            status = get("status", "")
            with DB_LOCK:
                if fmt == "ris":
                    text, ctype, ext = ledger.export_ris(CONN, status), "application/x-research-info-systems", "ris"
                elif fmt == "json":
                    text, ctype, ext = ledger.export_json(CONN), "application/json", "json"
                else:
                    text, ctype, ext = ledger.export_csv(CONN, status=status), "text/csv; charset=utf-8", "csv"
            body = text.encode("utf-8-sig") if fmt == "csv" else text.encode("utf-8")
            filename = f"literature-ledger-{time.strftime('%Y%m%d')}.{ext}"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            self.end_headers()
            self.wfile.write(body)
            return

        if resource == "missing" and method == "GET":
            with DB_LOCK:
                text = ledger.copy_missing(CONN)
            return self.send_json({"ok": True, "text": text})

        if resource == "link-pdf" and method == "POST":
            payload = self.read_json()
            path = payload.get("path") if isinstance(payload, dict) else ""
            if not path:
                return api_error(self, 400, "缺少 path")
            with DB_LOCK:
                result = ledger.link_pdf_file(CONN, path)
            if result.get("matched"):
                ledger.log_event(CONN, "link-pdf", {"id": result.get("id"), "path": path})
            return self.send_json({"ok": True, **result})

        if resource == "verify" and method == "POST":
            with DB_LOCK:
                result = ledger.verify_pdf_files(CONN)
            return self.send_json({"ok": True, "result": result})

        if resource == "pick-pdf" and method == "POST":
            return self.send_json({"ok": True, "path": pick_pdf_file()})

        if resource == "citations" and method == "POST":
            payload = self.read_json() if self.headers.get("Content-Length") else {}
            limit = int(payload.get("limit", 100)) if isinstance(payload, dict) else 100
            days = int(payload.get("days", 0)) if isinstance(payload, dict) else 0
            with DB_LOCK:
                result = ledger.refresh_citations(CONN, limit=limit, stale_days=days)
            return self.send_json({"ok": True, "result": result})

        if resource == "enrich" and method == "POST":
            payload = self.read_json() if self.headers.get("Content-Length") else {}
            limit = int(payload.get("limit", 15)) if isinstance(payload, dict) else 15
            only_missing = bool(payload.get("only_missing", True)) if isinstance(payload, dict) else True
            with DB_LOCK:
                result = ledger.enrich_records(CONN, limit=limit, only_missing_doi=only_missing)
            return self.send_json({"ok": True, "result": result})

        if resource == "pdf" and method == "GET" and tail.isdigit():
            with DB_LOCK:
                row = CONN.execute("SELECT pdf_path, title FROM records WHERE id = ?", (int(tail),)).fetchone()
            if not row or not row["pdf_path"] or not Path(row["pdf_path"]).is_file():
                return api_error(self, 404, "PDF 不存在")
            file_path = Path(row["pdf_path"])
            if file_path.suffix.lower() != ".pdf": return api_error(self,400,"仅限 PDF")
            data = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", "inline")
            self.end_headers()
            self.wfile.write(data)
            return

        if resource == "notes":
            if method == "GET":
                root = ledger.notes_root_path()
                linked = CONN.execute("SELECT COUNT(*) c FROM records WHERE note_path <> ''").fetchone()["c"]
                return self.send_json({
                    "ok": True,
                    "root": str(root or ""),
                    "exists": root is not None and root.is_dir(),
                    "linked": int(linked),
                })
            if method == "POST":
                payload = self.read_json()
                if not isinstance(payload, dict):
                    return api_error(self, 400, "参数错误")
                with DB_LOCK:
                    if payload.get("action") == "scan":
                        return self.send_json({"ok": True, "result": ledger.scan_notes(CONN)})
                    if payload.get("action") == "link":
                        record_id = int(payload.get("id") or 0)
                        path = payload.get("path") or ""
                        if not record_id or not path:
                            return api_error(self, 400, "缺少 id 或 path")
                        try:
                            return self.send_json({"ok": True, "note": ledger.link_note(CONN, record_id, path)})
                        except ValueError as exc:
                            return api_error(self, 400, str(exc))
                    if payload.get("action") == "create":
                        record_id = int(payload.get("id") or 0)
                        if not record_id:
                            return api_error(self, 400, "缺少 id")
                        try:
                            return self.send_json({"ok": True, "note": ledger.create_note(CONN, record_id)})
                        except ValueError as exc:
                            return api_error(self, 400, str(exc))
                    if payload.get("action") == "open":
                        record_id = int(payload.get("id") or 0)
                        try:
                            return self.send_json({"ok": True, "result": ledger.open_note(CONN, record_id)})
                        except ValueError as exc:
                            return api_error(self, 400, str(exc))
                return api_error(self, 400, "未知笔记操作")

        if resource == "pick-note" and method == "POST":
            path = pick_note_folder()
            return self.send_json({"ok": True, "path": path})

        if resource == "config":
            if method == "GET":
                cfg = ledger.load_config()
                cfg["db_path"] = str(ledger.DB_PATH)
                cfg["base_dir"] = str(BASE_DIR)
                return self.send_json({"ok": True, "config": cfg})
            if method == "POST":
                payload = self.read_json()
                cfg = ledger.load_config()
                if isinstance(payload, dict):
                    for key in ("pdf_roots", "scan_interval_sec", "enrich_crossref", "scan_on_start",
                                "rename_pdfs", "pdf_name_template", "notes_root", "notes_scan_on_start"):
                        if key in payload:
                            cfg[key] = payload[key]
                if ledger.notes_root_path(cfg)!=study.NOTES: return api_error(self,400,"笔记根目录固定为 ../notes")
                ledger.save_config(cfg)
                return self.send_json({"ok": True, "config": cfg})

        return api_error(self, 404, f"未知接口 {self.path}")

    # ------------------------------------------------------------ 导入
    def handle_import(self) -> None:
        ctype = self.headers.get("Content-Type", "")
        tmp_path: Path | None = None
        try:
            if ctype.startswith("multipart/form-data"):
                raw = self.read_body()
                match = re.search(r'boundary="?([^";]+)"?', ctype)
                if not match:
                    return api_error(self, 400, "缺少 multipart boundary")
                boundary = match.group(1).encode()
                filename = "import.csv"
                content = b""
                for part in raw.split(b"--" + boundary):
                    if b"filename=" not in part:
                        continue
                    header, _, body = part.partition(b"\r\n\r\n")
                    name_match = re.search(rb'filename="([^"]*)"', header)
                    if name_match:
                        filename = name_match.group(1).decode("utf-8", "replace")
                    content = body.rstrip(b"\r\n")
                    break
                suffix = Path(filename).suffix or ".csv"
                fd, tmp_name = tempfile.mkstemp(suffix=suffix)
                os.close(fd)
                tmp_path = Path(tmp_name)
                tmp_path.write_bytes(content)
            else:
                payload = self.read_json()
                source = payload.get("path") if isinstance(payload, dict) else None
                if not source or not Path(source).is_file():
                    return api_error(self, 400, "请上传文件或提供本地文件路径")
                tmp_path = Path(source)
            with DB_LOCK:
                result = ledger.import_file(CONN, tmp_path)
            return self.send_json({"ok": True, "result": result})
        finally:
            if tmp_path and tmp_path.parent == Path(tempfile.gettempdir()):
                tmp_path.unlink(missing_ok=True)


def pick_pdf_file() -> str:
    """在服务器所在机器上弹一个文件选择框，返回绝对路径。"""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(
            title="选择这篇文献的 PDF",
            filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")],
        )
        root.destroy()
        return path or ""
    except Exception as exc:
        print(f"[选择 PDF] {exc}")
        return ""


def pick_note_folder() -> str:
    """选择一篇笔记的文件夹（里面应有 note.md）。"""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        initial = ledger.notes_root_path()
        path = filedialog.askdirectory(
            title="选择这篇文献的笔记文件夹（包含 note.md）",
            initialdir=str(initial) if initial and initial.is_dir() else None,
            mustexist=True,
        )
        root.destroy()
        return path or ""
    except Exception as exc:
        print(f"[选择笔记] {exc}")
        return ""


def start_auto_scan() -> None:
    cfg = ledger.load_config()
    if not cfg.get("scan_on_start"):
        return

    def worker() -> None:
        time.sleep(1.5)
        try:
            with DB_LOCK:
                result = ledger.scan_pdfs(CONN)
            if result["matched"]:
                print(f"[扫描] 自动识别 {len(result['matched'])} 个已下载 PDF")
        except Exception as exc:
            print(f"[扫描] 失败: {exc}")
        interval = int(cfg.get("scan_interval_sec") or 0)
        while interval > 0:
            time.sleep(interval)
            try:
                with DB_LOCK:
                    ledger.scan_pdfs(CONN)
            except Exception:
                pass

    threading.Thread(target=worker, daemon=True).start()


def start_notes_scan() -> None:
    cfg = ledger.load_config()
    if not cfg.get("notes_scan_on_start"):
        return

    def worker() -> None:
        time.sleep(2.5)
        try:
            with DB_LOCK:
                result = ledger.scan_notes(CONN)
            if result["matched"]:
                print(f"[笔记] 自动关联 {len(result['matched'])} 篇")
        except Exception as exc:
            print(f"[笔记] 扫描失败: {exc}")
        interval = int(cfg.get("notes_scan_interval_sec") or 300)
        while interval > 0:
            time.sleep(interval)
            try:
                with DB_LOCK:
                    ledger.scan_notes(CONN)
            except Exception:
                pass

    threading.Thread(target=worker, daemon=True).start()


def start_citation_refresh() -> None:
    cfg = ledger.load_config()
    if not cfg.get("citations_auto_refresh"):
        return

    def worker() -> None:
        time.sleep(4)
        try:
            with DB_LOCK:
                result = ledger.refresh_citations(
                    CONN, limit=200, stale_days=int(cfg.get("citations_stale_days") or 7)
                )
            if result["updated"]:
                print(f"[引用] 已更新 {result['updated']} 条（检查 {result['checked']} 条）")
        except Exception as exc:
            print(f"[引用] 更新失败: {exc}")

    threading.Thread(target=worker, daemon=True).start()


def pick_port(preferred: int) -> int:
    for port in [preferred] + [preferred + i for i in range(1, 6)]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit("8876-8881 端口都被占用，请关闭占用程序后重试")


def health_ok(port: int, timeout: float = 0.7) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as resp:
            return resp.status == 200 and json.load(resp).get("db")==str(ledger.DB_PATH)
    except Exception:
        return False


def setup_hidden_logging() -> None:
    """pythonw 没有控制台：把输出写到 data/server.log，超过 2MB 轮转一次。"""
    if sys.stdout is not None:
        return
    ledger.DATA_DIR.mkdir(parents=True, exist_ok=True)
    log_path = ledger.DATA_DIR / "server.log"
    try:
        if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
            log_path.replace(log_path.with_suffix(".log.1"))
    except OSError:
        pass
    stream = open(log_path, "a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream


def research_stamp(db):
    """A cheap idle check. Full content hashes still gate every audit."""
    paths = set()
    for row in db.execute("select note_path,pdf_path from records where note_folder<>'' or pdf_path<>''"):
        if row[0]:
            paths.update(Path(row[0]) / f for f in ("note.md","summary.md","summery.md","analysis.md"))
        if row[1]:
            paths.add(Path(row[1]))
    for row in db.execute("select path from outputs where kind='专题综述'"):
        paths.add(study.ROOT / row[0])
    state = {}
    for path in paths:
        try:
            stat = path.stat()
            state[path] = (stat.st_mtime_ns,stat.st_size)
        except OSError:
            state[path] = None
    return state


def start_research_worker():
    """Process new PDFs and completed local periods while the service runs."""
    def worker():
        import subprocess
        last_day=None
        previous=None
        check_at=0
        retry={}
        while True:
            time.sleep(30)
            try:
                with DB_LOCK:
                    todo=study.rows(CONN,"select id from records join profiles on id=rid where status='downloaded' and fingerprint=''")
                for item in todo:
                    if retry.get(item["id"],0)>time.monotonic():
                        continue
                    try:
                        with DB_LOCK,CONN:
                            study.pdf_index(CONN,study.record(CONN,item['id']))
                        retry.pop(item["id"],None)
                    except Exception as exc:
                        retry[item["id"]]=time.monotonic()+600
                        print("索引失败",item["id"],exc)
                with DB_LOCK,CONN:
                    import scholar
                    current=research_stamp(CONN)
                    if current!=previous or time.monotonic()>=check_at:
                        results=scholar.refresh(CONN)
                        previous=current
                        check_at=time.monotonic()+(120 if any("error" in x for x in results) else 900)
                if datetime.date.today()!=last_day and ledger.load_config().get('period_reports',False):
                    subprocess.run([sys.executable,'-B','-X','utf8',str(BASE_DIR/'cli.py'),'schedule'],check=True,stdout=subprocess.DEVNULL)
                    last_day=datetime.date.today()
            except Exception as exc:print("后台任务失败",exc)
    import datetime
    threading.Thread(target=worker,daemon=True).start()


def main() -> None:
    import argparse

    setup_hidden_logging()
    parser = argparse.ArgumentParser(description="科研文献与知识库本地服务")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--open", action="store_true", help="启动后自动打开看板")
    parser.add_argument("--no-scan", action="store_true")
    args = parser.parse_args()
    cfg = ledger.load_config()
    base_port = args.port or int(cfg.get("port") or 8876)
    if args.port == 0 and health_ok(base_port):
        url = f"http://127.0.0.1:{base_port}/"
        print(f"科研文献与知识库已启动：{url}")
        if args.open:
            webbrowser.open(url)
        return
    port = pick_port(base_port)
    if port != base_port: raise SystemExit("端口已占用，未启动")
    if not args.no_scan:
        start_auto_scan()
        start_notes_scan()
        start_research_worker()
        import workers
        workers.start()
    with DB_LOCK:
        verified = ledger.verify_pdf_files(CONN)
    if verified["moved"]:
        print(f"[校验] {verified['moved']} 条记录的 PDF 不在原路径，已标为「已移动」")
    start_citation_refresh()
    httpd = LedgerServer(("127.0.0.1", port), Handler)
    pid_path = ledger.DATA_DIR / "server.pid"
    try:
        pid_path.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    url = f"http://127.0.0.1:{port}/"
    print("=" * 56)
    print(f"  科研文献与知识库已启动: {url}")
    print(f"  数据库: {ledger.DB_PATH}")
    print("  按 Ctrl+C 停止（关闭窗口即可）")
    print("=" * 56)
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
        try:
            pid_path.unlink(missing_ok=True)
        except OSError:
            pass


if __name__ == "__main__":
    main()
