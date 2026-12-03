"""HTTP 取得。robots.txt を毎回確認して、禁止パスには行かへん。"""
from __future__ import annotations

import time
import urllib.robotparser
from urllib.parse import urlparse

import requests


class PoliteFetcher:
    def __init__(self, user_agent: str, timeout: int = 20, interval: float = 3.0):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": user_agent, "Accept-Language": "ja,en;q=0.5"})
        self.ua = user_agent
        self.timeout = timeout
        self.interval = interval
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._last = 0.0

    def allowed(self, url: str) -> bool:
        host = urlparse(url)
        key = f"{host.scheme}://{host.netloc}"
        rp = self._robots.get(key)
        if rp is None:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.s.get(key + "/robots.txt", timeout=self.timeout)
                rp.parse(r.text.splitlines() if r.ok else [])
            except requests.RequestException:
                rp.parse([])
            self._robots[key] = rp
        return rp.can_fetch(self.ua, url)

    def get(self, url: str) -> str | None:
        if not self.allowed(url):
            print(f"[skip robots] {url}")
            return None
        wait = self.interval - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        try:
            r = self.s.get(url, timeout=self.timeout)
        except requests.RequestException as e:
            print(f"[error] {url}: {e}")
            return None
        if r.status_code != 200:
            print(f"[http {r.status_code}] {url}")
            return None
        r.encoding = r.apparent_encoding or r.encoding
        return r.text
