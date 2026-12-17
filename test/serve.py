"""Tiny static server with HTTP Range support and an optional demo directory.

python -m http.server lacks Range support, which makes <video> seeking fail.

Usage: python3 test/serve.py [root] [port] [--demo-dir DIR] [--host 127.0.0.1]
"""
import argparse
import mimetypes
import os
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MIME_TYPES = {
    ".html": "text/html",
    ".htm": "text/html",
    ".css": "text/css",
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".json": "application/json",
    ".vtt": "text/vtt",
    ".srt": "text/plain",
    ".txt": "text/plain",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".woff2": "font/woff2",
}


def make_handler(root, demo_dir=None):
    """Build a request handler serving `root` at / and `demo_dir` at /demo/*."""
    root_real = os.path.realpath(root)
    demo_real = os.path.realpath(demo_dir) if demo_dir else None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _resolve(self):
            raw_path = self.path.split("?", 1)[0].split("#", 1)[0]
            path = urllib.parse.unquote(raw_path)
            if "\x00" in path:
                return None
            if path == "/demo" or path.startswith("/demo/"):
                if not demo_real:
                    return None
                rel = path[len("/demo"):].lstrip("/")
                base = demo_real
            else:
                rel = path.lstrip("/")
                base = root_real
            if not rel:
                rel = "index.html"
            candidate = os.path.realpath(os.path.join(base, rel))
            try:
                if os.path.commonpath([base, candidate]) != base:
                    return None
            except ValueError:
                return None
            if not os.path.isfile(candidate):
                return None
            return candidate

        def _serve(self, head_only=False):
            path = self._resolve()
            if not path:
                self.send_error(404)
                return
            size = os.path.getsize(path)
            ext = os.path.splitext(path)[1].lower()
            ctype = MIME_TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            status = 200
            if rng:
                m = re.match(r"^bytes=(\d*)-(\d*)$", rng.strip())
                if m and (m.group(1) or m.group(2)):
                    if m.group(1) == "":
                        length_req = int(m.group(2))
                        start = max(0, size - length_req)
                        end = size - 1
                    else:
                        start = int(m.group(1))
                        end = int(m.group(2)) if m.group(2) else size - 1
                        end = min(end, size - 1)
                    if start >= size or start > end or end < 0:
                        self.send_response(416)
                        self.send_header("Content-Range", "bytes */%d" % size)
                        self.end_headers()
                        return
                    status = 206
            length = max(0, end - start + 1)
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            if status == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.end_headers()
            if head_only:
                return
            with open(path, "rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(262144, remaining))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        break
                    remaining -= len(chunk)

        def do_GET(self):
            self._serve(False)

        def do_HEAD(self):
            self._serve(True)

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(root, port=8899, demo_dir=None, host="127.0.0.1"):
    return _Server((host, port), make_handler(root, demo_dir))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Static server with HTTP Range support for the All Subs local player harness.")
    ap.add_argument("root", nargs="?", default=".", help="directory served at / (default: cwd)")
    ap.add_argument("port_pos", nargs="?", type=int, default=None, metavar="port",
                    help="port to listen on (default: 8899)")
    ap.add_argument("--port", dest="port_opt", type=int, default=None,
                    help="port to listen on (overrides positional port)")
    ap.add_argument("--demo-dir", default=None, help="directory served at /demo/*")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    args = ap.parse_args(argv)
    port = args.port_opt if args.port_opt is not None else (
        args.port_pos if args.port_pos is not None else 8899)
    httpd = make_server(args.root, port, args.demo_dir, args.host)
    host, actual_port = httpd.server_address[0], httpd.server_address[1]
    print("serving %s on http://%s:%d%s" % (
        os.path.abspath(args.root), host, actual_port,
        (" (/demo -> %s)" % os.path.abspath(args.demo_dir)) if args.demo_dir else ""), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()
