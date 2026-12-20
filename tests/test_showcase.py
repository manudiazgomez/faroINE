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


def test_trips_keeps_provinces_and_regions_named_like_them():
    from faroine.showcase import _trips

    def serie(o, d, *vals):
        return {"name": f"Turistas. {o}. {d}. Dato base",
                "data": [{"period": f"2026M0{i + 1}", "value": v} for i, v in enumerate(vals)]}

    res = {"table_id": 53267, "url": "u", "series": [
        serie("Madrid", "Cádiz", 10, 30),
        serie("Sevilla", "Cádiz", 20, 40),
        serie("Madrid", "Cantabria", 5, 5),     # a region that is also a province: kept
        serie("Madrid", "Andalucía", 99, 99),   # a region: left out
        serie("Total Nacional", "Cádiz", 99, 99),
        serie("Cádiz", "Cádiz", 99, 99),        # within one province: not a trip between provinces
    ]}
    t = _trips(res)
    assert t["months"] == ["2026M01", "2026M02"]
    assert t["provinces"] == ["Cantabria", "Cádiz", "Madrid", "Sevilla"]
    assert t["total"] == [35, 75]
    cadiz = t["provinces"].index("Cádiz")
    assert t["inbound"][cadiz] == [30, 70]
    assert t["from"][cadiz][1] == [[t["provinces"].index("Sevilla"), 40], [t["provinces"].index("Madrid"), 30]]
    assert t["flows"][0] == {"o": t["provinces"].index("Sevilla"), "d": cadiz, "v": [20, 40]}


def test_tourist_homes_ranks_towns_with_their_province():
    from faroine.showcase import _tourist_homes

    def res(pairs):
        return {"table_id": 39366, "url": "u", "series": [
            {"name": f"{n}. Dato base", "data": [{"period": "2026M05", "value": v}]} for n, v in pairs]}

    places = [{"name": "Total Nacional", "code": "00"}, {"name": "Canarias", "code": "05"},
              {"name": "Palmas, Las", "code": "35"}, {"name": "Oliva, La", "code": "35014"},
              {"name": "Illes Balears", "code": "04"}, {"name": "Balears, Illes", "code": "07"},
              {"name": "Pollença", "code": "07042"}, {"name": "Tiny", "code": "07099"}]
    share = res([("Total Nacional", 1.28), ("Oliva, La", 23.55), ("Pollença", 17.02), ("Tiny", 40.0)])
    homes = res([("Total Nacional", 341001), ("Oliva, La", 3979), ("Pollença", 2344), ("Tiny", 30)])
    nat = {"series": [{"data": [{"period": "2025M11", "date": "2025-11-01", "value": 1.24},
                                {"period": "2026M05", "date": "2026-05-01", "value": 1.28}]}]}
    h = _tourist_homes(share, homes, places, nat)
    assert h["spain"] == {"pct": 1.28, "homes": 341001}
    assert [(r["name"], r["province"]) for r in h["top"]] == [("La Oliva", "Las Palmas"), ("Pollença", "Illes Balears")]
    assert h["period"] == "2026M05"


def test_water_by_region_from_series_table():
    import pytest
    from faroine.showcase import _water

    def s(place, indicator, value, unit):
        return {"name": f"{place}. {indicator}. Dato base", "unit": unit, "url": f"https://www.ine.es/consul/serie.do?s={place[:3]}",
                "data": [{"period": "2024-01-01", "date": "2024-01-01", "value": value}]}

    places = [("Total Nacional", 128, 2.02), ("Cantabria", 186, 1.53), ("País Vasco", 79, 2.32), ("Balears, Illes", 136, 2.8)]
    places += [(f"Región {i}", 100 + i, 1.5) for i in range(8)]
    res = {"table_id": "S285-1", "series": [x for p, l, c in places for x in (
        s(p, "Consumo de agua de los hogares", l, "Litros habitante y día"), s(p, "Coste unitario del agua", c, "Euros por metro cúbico"))]}
    w = _water(res)
    assert w["table"] == "S285-1" and w["period"] == "2024"
    assert w["spain"] == {"name": "Total Nacional", "litres": 128, "price": 2.02}
    assert w["url"] == "https://www.ine.es/consul/serie.do?s=Tot"
    assert [r["name"] for r in w["regions"][:2]] == ["Cantabria", "Balears, Illes"]  # most litres first
    assert w["regions"][-1] == {"name": "País Vasco", "litres": 79, "price": 2.32}
    with pytest.raises(ValueError):
        _water({"table_id": "S285-1", "series": res["series"][:6]})
