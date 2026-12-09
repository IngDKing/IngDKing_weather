"""오프라인 실행 하네스: 합성 픽스처로 엔진을 돌린다."""
import os

from weather_avg.engine import Engine
from weather_avg.http import Request
from weather_avg.sources import Source, default_sources
from tests import fixtures as fx

KEYS = {"ACCUWEATHER_API_KEY": "k", "WEATHERCOM_API_KEY": "k", "WINDY_API_KEY": "k"}


def fixture_map():
    return {
        ("yr.no", 0): fx.yr_json(), ("BBC", 0): fx.bbc_json(),
        ("AccuWeather", 0): fx.accu_hourly_json(), ("AccuWeather", 1): fx.accu_daily_json(),
        ("weather.com", 0): fx.wcom_hourly_json(), ("weather.com", 1): fx.wcom_daily_json(),
        ("Windy", 0): fx.windy_json(),
        ("tenki.jp", 0): fx.tenki_html(), ("Naver", 0): fx.naver_html(),
    }


class Routed(Source):
    """실제 어댑터를 감싸 요청 URL만 로컬/가짜로 바꾼다(파서는 실제 코드)."""

    def __init__(self, inner, base):
        self.inner, self.base, self.name, self.site = inner, base, inner.name, inner.site

    def requests(self):
        for i, r in enumerate(self.inner.requests()):     # 키 확인 등 원래 로직 유지
            yield Request(f"{self.base}/{self.name}/{i}", r.headers, r.body, r.method)

    def parse(self, idx, text, g):
        self.inner.parse(idx, text, g)


class FakeFetcher:
    def __init__(self, texts):
        self.texts = texts

    def fetch_text(self, req):
        _, name, idx = req.url.rsplit("/", 2)
        return self.texts[(name, int(idx))]


def make_engine(fetcher, base="fake://x"):
    os.environ.update(KEYS)
    return Engine(fetcher, [Routed(s, base) for s in default_sources()])
