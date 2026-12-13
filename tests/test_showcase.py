"""The daily showcase cache and the HTTP routes that serve the home page and its figures."""

import httpx
import pytest

from faroine import server
from faroine.showcase import RETRY_AFTER_FAILURE, ShowcaseCache


class Clock:
    def __init__(self):
        self.day, self.t = "2026-12-13", 0.0


def make_cache(clock, fail=lambda: False):
    calls = []

    async def build():
        calls.append(clock.day)
        if fail():
            raise RuntimeError("INE down")
        return {"fetched": clock.day}

    return ShowcaseCache(build, today=lambda: clock.day, clock=lambda: clock.t), calls


async def settle(cache):
    if cache._task:
        await cache._task


async def test_first_build_waits_then_once_per_day_in_background():
    clock = Clock()
    cache, calls = make_cache(clock)
    assert (await cache.get())["fetched"] == "2026-12-13"  # first build: the caller waits
    await cache.get()
    assert calls == ["2026-12-13"]
    clock.day = "2026-12-14"
    assert (await cache.get())["fetched"] == "2026-12-13"  # stale copy at once...
    await settle(cache)
    assert (await cache.get())["fetched"] == "2026-12-14"  # ...fresh one after the background refresh
    assert calls == ["2026-12-13", "2026-12-14"]


async def test_keeps_last_good_copy_and_waits_before_retrying():
    clock, down = Clock(), {"v": False}
    cache, calls = make_cache(clock, fail=lambda: down["v"])
    await cache.get()
    clock.day, down["v"] = "2026-12-14", True
    await cache.get(); await settle(cache)
    assert (await cache.get())["fetched"] == "2026-12-13"  # failed refresh: last good copy
    await settle(cache)
    assert len(calls) == 2  # no new attempt during the pause
    clock.t += RETRY_AFTER_FAILURE + 1
    down["v"] = False
    await cache.get(); await settle(cache)
    assert (await cache.get())["fetched"] == "2026-12-14"


async def test_nothing_yet_returns_none():
    clock = Clock()
    cache, _ = make_cache(clock, fail=lambda: True)
    assert await cache.get() is None


@pytest.fixture
def http(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<!DOCTYPE html><title>FaroINE</title>")
    (tmp_path / "lab.js").write_text("console.log(1)")
    (tmp_path / "ads.txt").write_text("google.com, pub-1, DIRECT, f08c47fec0942fa0\n")
    (tmp_path / "privacidad.html").write_text("<!DOCTYPE html><title>Privacidad</title>")
    monkeypatch.setattr(server, "WEB_DIR", str(tmp_path))
    app = server.mcp.streamable_http_app(stateless_http=True)
    return lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_home_and_assets(http):
    async with http() as c:
        home = await c.get("/")
        assert home.status_code == 200 and "FaroINE" in home.text
        assert home.headers["cache-control"] == "no-cache"
        js = await c.get("/lab.js")
        assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
        assert js.headers["cache-control"] == "no-cache"  # never stale after a deploy
        assert (await c.get("/logo.png")).status_code == 404  # until the logo exists


async def test_showcase_endpoint(http, monkeypatch):
    clock = Clock()
    cache, _ = make_cache(clock)
    monkeypatch.setattr(server, "_showcase", cache)
    async with http() as c:
        r = await c.get("/api/showcase")
        assert r.status_code == 200 and r.json() == {"fetched": "2026-12-13"}
        assert r.headers["access-control-allow-origin"] == "*"
    down, _ = make_cache(clock, fail=lambda: True)
    monkeypatch.setattr(server, "_showcase", down)
    async with http() as c:
        r = await c.get("/api/showcase")
        assert r.status_code == 503


async def test_robots_and_sitemap(http):
    async with http() as c:
        robots = await c.get("/robots.txt")
        assert robots.status_code == 200 and robots.headers["content-type"].startswith("text/plain")
        assert "Disallow: /mcp" in robots.text and "Sitemap: https://faroine.es/sitemap.xml" in robots.text
        sm = await c.get("/sitemap.xml")
        assert sm.status_code == 200 and sm.headers["content-type"].startswith("application/xml")
        assert "<loc>https://faroine.es/</loc>" in sm.text and "<lastmod>" in sm.text
        assert "<loc>https://faroine.es/privacidad</loc>" in sm.text


async def test_ads_txt_and_privacy_page(http):
    async with http() as c:
        ads = await c.get("/ads.txt")
        assert ads.status_code == 200 and ads.text.startswith("google.com, pub-")
        assert ads.headers["content-type"].startswith("text/plain")
        for path in ("/privacidad", "/privacy"):
            page = await c.get(path)
            assert page.status_code == 200 and "Privacidad" in page.text
