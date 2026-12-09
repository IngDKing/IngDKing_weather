import threading
import unittest

from weather_avg.http import BoundedFetcher, FetchError, Request, ResponseTooLarge
from tests.localserver import LocalServer, direct_opener, fd_count


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = LocalServer().__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.srv.__exit__()

    def f(self, **kw):
        kw.setdefault("max_bytes", 64 * 1024)
        kw.setdefault("sleep", lambda s: None)
        return BoundedFetcher(opener=direct_opener(), timeout=kw.pop("timeout", 5), **kw)

    def get(self, f, path):
        return f.fetch_text(Request(self.srv.base + path))

    def test_plain_and_exact_cap(self):
        with self.f() as f:
            self.assertEqual(len(self.get(f, "/plain?size=1000")), 1000)
            self.assertEqual(len(self.get(f, f"/plain?size={64 * 1024}")), 64 * 1024)
            self.assertEqual(len(self.get(f, "/nolength?size=5000")), 5000)

    def test_too_large(self):
        with self.f() as f:
            with self.assertRaises(ResponseTooLarge):
                self.get(f, f"/plain?size={64 * 1024 + 1}")          # Content-Length로 조기 거부
            with self.assertRaises(ResponseTooLarge):
                self.get(f, f"/nolength?size={200 * 1024}")          # 길이 미상, 스트리밍 중 거부
            self.assertEqual(self.get(f, "/plain?size=10"), "a" * 10)  # 이후 정상 재사용

    def test_gzip_and_bomb(self):
        with self.f() as f:
            self.assertIn("한글", self.get(f, "/gzip"))
            with self.assertRaises(ResponseTooLarge):
                self.get(f, "/bomb")

    def test_retry_then_success(self):
        with self.f(retries=2) as f:
            self.assertEqual(self.get(f, "/flaky?id=a"), "ok")
        with self.f(retries=1) as f:
            with self.assertRaises(FetchError):
                self.get(f, "/flaky?id=b")

    def test_404_no_retry(self):
        calls = []
        with self.f(sleep=calls.append) as f:
            with self.assertRaises(FetchError):
                self.get(f, "/missing")
        self.assertEqual(calls, [])

    def test_timeout(self):
        with self.f(timeout=0.3, retries=0) as f:
            with self.assertRaises(FetchError):
                self.get(f, "/slow")

    def test_closed_fetcher(self):
        f = self.f()
        f.close()
        f.close()                                    # 중복 close 안전
        with self.assertRaises(RuntimeError):
            self.get(f, "/plain")

    def test_no_fd_or_thread_leak(self):
        with self.f(retries=0) as f:
            for _ in range(20):
                self.get(f, "/plain?size=100")
            fd0, th0 = fd_count(), threading.active_count()
            for i in range(300):
                self.get(f, "/gzip")
                try:
                    self.get(f, "/missing")
                except FetchError:
                    pass
                try:
                    self.get(f, "/bomb" if i % 30 == 0 else f"/plain?size={70 * 1024}")
                except ResponseTooLarge:
                    pass
        self.assertLessEqual(fd_count() - fd0, 2)
        self.assertLessEqual(threading.active_count() - th0, 2)


if __name__ == "__main__":
    unittest.main()
