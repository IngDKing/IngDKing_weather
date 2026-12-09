"""테스트용 로컬 HTTP 서버(127.0.0.1, 외부 통신 없음)."""
import gzip
import threading
import time
import zlib
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

def _make_bomb(total=50 * 1024 * 1024, chunk=1 << 20):
    """50MB 0바이트를 1MB씩 스트리밍 압축(테스트 자체도 50MB를 메모리에 올리지 않음)."""
    c = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    zero = bytes(chunk)
    parts = [c.compress(zero) for _ in range(total // chunk)]
    parts.append(c.flush())
    return b"".join(parts)


BOMB = _make_bomb()     # 압축 약 50KB → 해제 50MB


class _H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    counters: dict = {}
    routes: dict = {}          # path -> bytes (JSON 픽스처 제공용)

    def log_message(self, *a):
        pass

    def _send(self, code, body, gz=False, length=True):
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        if length:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        size = int(q.get("size", ["10"])[0])
        p = u.path
        if p in self.routes:
            return self._send(200, gzip.compress(self.routes[p]), gz=True)
        if p == "/plain":
            return self._send(200, b"a" * size)
        if p == "/nolength":
            return self._send(200, b"b" * size, length=False)
        if p == "/gzip":
            return self._send(200, gzip.compress('{"k": "한글"}'.encode()), gz=True)
        if p == "/bomb":
            return self._send(200, BOMB, gz=True)
        if p == "/flaky":
            key = q.get("id", ["x"])[0]
            c = self.counters[key] = self.counters.get(key, 0) + 1
            return self._send(500 if c <= 2 else 200, b"ok")
        if p == "/slow":
            time.sleep(2)
            return self._send(200, b"late")
        return self._send(404, b"nope")


class LocalServer:
    def __init__(self, routes=None):
        _H.routes = routes or {}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        self.httpd.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.t.start()
        return self

    def __exit__(self, *e):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.t.join(5)


def direct_opener():
    """로컬 서버용: 환경 프록시 우회."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fd_count():
    import os
    return len(os.listdir("/proc/self/fd"))
