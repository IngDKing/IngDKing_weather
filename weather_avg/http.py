"""고정 버퍼 기반 HTTP 수신기.

* 수신 버퍼는 생성 시 1회 할당, 모든 요청에서 재사용.
* 응답은 청크 단위로 버퍼에 직접 기록(readinto) → 중간 bytes 복사 최소화.
* 상한 초과 / gzip 폭탄은 ResponseTooLarge.
* 연결은 with 블록으로 예외 시에도 닫힘.
"""
from __future__ import annotations

import http.client
import logging
import socket
import time
import urllib.error
import urllib.request
import zlib
from typing import Callable, NamedTuple

log = logging.getLogger(__name__)

DEFAULT_MAX_BYTES = 2 * 1024 * 1024
CHUNK = 64 * 1024
RETRY_STATUS = frozenset((429, 500, 502, 503, 504))
DEFAULT_UA = "weather-avg/1.0 (personal forecast averaging tool)"


class FetchError(Exception):
    """재시도 후에도 실패한 요청."""


class ResponseTooLarge(FetchError):
    """응답이 버퍼 상한을 초과."""


class Request(NamedTuple):
    url: str
    headers: dict | None = None
    body: bytes | None = None
    method: str = "GET"


class BoundedFetcher:
    def __init__(self, max_bytes: int = DEFAULT_MAX_BYTES, timeout: float = 15.0,
                 retries: int = 2, backoff: float = 1.0,
                 opener: urllib.request.OpenerDirector | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        if max_bytes < 1024:
            raise ValueError("max_bytes too small")
        self.max_bytes = max_bytes
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._sleep = sleep
        self._opener = opener or urllib.request.build_opener()
        self._buf: bytearray | None = bytearray(max_bytes)
        self._mv: memoryview | None = memoryview(self._buf)
        self._chunk: bytearray | None = bytearray(CHUNK)
        self._cmv: memoryview | None = memoryview(self._chunk)
        self.last_size = 0

    # ---- 수명 관리 ----
    def close(self) -> None:
        for name in ("_mv", "_cmv"):
            mv = getattr(self, name)
            if mv is not None:
                mv.release()
                setattr(self, name, None)
        self._buf = None
        self._chunk = None
        opener, self._opener = self._opener, None
        if opener is not None:
            opener.close()

    def __enter__(self) -> "BoundedFetcher":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- 요청 ----
    def fetch_text(self, req: Request) -> str:
        if self._mv is None:
            raise RuntimeError("fetcher closed")
        attempt = 0
        while True:
            try:
                return self._fetch_once(req)
            except ResponseTooLarge:
                raise
            except urllib.error.HTTPError as e:
                code = e.code
                e.close()                       # 오류 응답 본문 소켓도 해제
                if code in RETRY_STATUS and attempt < self.retries:
                    err = f"HTTP {code}"
                else:
                    raise FetchError(f"HTTP {code} {_short(req.url)}") from None
            except (urllib.error.URLError, socket.timeout, TimeoutError,
                    ConnectionError, http.client.HTTPException, zlib.error) as e:
                if attempt >= self.retries:
                    raise FetchError(f"{type(e).__name__}: {e} ({_short(req.url)})") from None
                err = f"{type(e).__name__}: {e}"
            attempt += 1
            delay = self.backoff * (2 ** (attempt - 1))
            log.warning("retry %d/%d in %.1fs after %s (%s)", attempt, self.retries, delay, err, _short(req.url))
            self._sleep(delay)

    def _fetch_once(self, req: Request) -> str:
        headers = {"User-Agent": DEFAULT_UA, "Accept-Encoding": "gzip"}
        if req.headers:
            headers.update(req.headers)
        r = urllib.request.Request(req.url, data=req.body, headers=headers, method=req.method)
        with self._opener.open(r, timeout=self.timeout) as resp:
            clen = resp.headers.get("Content-Length")
            enc = (resp.headers.get("Content-Encoding") or "").lower()
            if clen and clen.isdigit() and enc != "gzip" and int(clen) > self.max_bytes:
                raise ResponseTooLarge(f"Content-Length {clen} > {self.max_bytes}")
            n = self._read_gzip(resp) if enc == "gzip" else self._read_plain(resp)
            charset = resp.headers.get_content_charset() or "utf-8"
        self.last_size = n
        return str(self._mv[:n], charset, "replace")

    def _read_plain(self, resp) -> int:
        mv, cap, n = self._mv, self.max_bytes, 0
        while n < cap:
            k = resp.readinto(mv[n:])
            if not k:
                return n
            n += k
        if resp.read(1):
            raise ResponseTooLarge(f"body > {cap} bytes")
        return n

    def _read_gzip(self, resp) -> int:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        buf, cmv, cap, n = self._buf, self._cmv, self.max_bytes, 0

        def put(data: bytes) -> None:
            nonlocal n
            if n + len(data) > cap:
                raise ResponseTooLarge(f"decompressed body > {cap} bytes")
            buf[n:n + len(data)] = data
            n += len(data)

        while True:
            k = resp.readinto(cmv)
            if not k:
                break
            data = cmv[:k]
            while data:
                put(d.decompress(data, min(cap - n + 1, 4 * CHUNK)))
                data = d.unconsumed_tail
        put(d.flush())
        return n


def _short(url: str) -> str:
    """로그용 URL(쿼리스트링의 키 노출 방지)."""
    return url.split("?", 1)[0]
