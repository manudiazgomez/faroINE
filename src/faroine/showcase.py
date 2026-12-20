"""Real INE figures for the home page's "Datos reales" section.

`build_showcase` fetches them with FaroINE's own client. `ShowcaseCache` keeps one copy
per day (Madrid time) for the server's /api/showcase endpoint, and serves the last good copy
while INE is down. scripts/showcase_data.py uses `build_showcase` to embed a copy in the page.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from zoneinfo import ZoneInfo

from faroine.ine import IneClient

log = logging.getLogger(__name__)

MADRID = ZoneInfo("Europe/Madrid")
OPEN_AGE = 85  # single ages 0-84 plus '85 y más': the only age split INE has since 1976
RETRY_AFTER_FAILURE = 15 * 60  # seconds before asking INE again after a failed refresh

REGIONS = [
    "Andalucía", "Aragón", "Asturias, Principado de", "Balears, Illes", "Canarias", "Cantabria",
    "Castilla y León", "Castilla - La Mancha", "Cataluña", "Comunitat Valenciana", "Extremadura",
    "Galicia", "Madrid, Comunidad de", "Murcia, Región de", "Navarra, Comunidad Foral de",
    "País Vasco", "Rioja, La", "Ceuta", "Melilla",
]


def today_madrid() -> str:
    return dt.datetime.now(MADRID).date().isoformat()


def _points(series: dict) -> list[dict]:
    return [{"p": d["period"], "d": d["date"], "v": d["value"], **({"s": d["status"]} if "status" in d else {})}
            for d in series["data"] if d["value"] is not None]


def _region_of(name: str) -> str:
    return name.split(".")[0].strip()


def _pyramid(res: dict) -> dict:
    """{years, ages, men[year][age], women[year][age]} from 1 January figures."""
    by: dict[str, dict[int, dict[str, float]]] = {"Hombres": {}, "Mujeres": {}}
    for s in res["series"]:
        parts = [x.strip() for x in s["name"].split(".")]
        sex = next((p for p in parts if p in by), None)
        age_txt = next((p for p in parts if re.match(r"^\d+ (año|años|y más)", p)), None)
        if not sex or not age_txt:
            continue  # 'Todas las edades' and totals
        age = int(re.match(r"\d+", age_txt).group())
        if age > OPEN_AGE or (age == OPEN_AGE and "y más" not in age_txt) or ("y más" in age_txt and age != OPEN_AGE):
            continue
        for d in s["data"]:
            if d["date"] and d["date"].endswith("-01-01") and d["value"] is not None:
                by[sex].setdefault(age, {})[d["date"][:4]] = d["value"]
    ages = sorted(set(by["Hombres"]) & set(by["Mujeres"]))
    years = sorted(set.intersection(*(set(by[s][a]) for s in by for a in ages)))
    return {
        "table": res["table_id"], "url": res["url"], "years": [int(y) for y in years],
        "ages": ages, "top_label": f"{OPEN_AGE} y más",
        "men": [[round(by["Hombres"][a][y]) for a in ages] for y in years],
        "women": [[round(by["Mujeres"][a][y]) for a in ages] for y in years],
    }


def _province_change(res: dict) -> dict:
    rows, first, last = [], None, None
    for s in res["series"]:
        parts = [x.strip() for x in s["name"].split(".")]
        if "Total Nacional" in parts:
            continue
        # 'Total. Todas las edades. Soria. Población. Número': the province is the part that is not boilerplate
        name = next((x for x in parts if x and x not in {"Total", "Todas las edades", "Población", "Número"}), None)
        pts = [d for d in s["data"] if d["value"] is not None and d["date"]]
        if not pts or not name:
            continue
        a, b = pts[0], pts[-1]
        first, last = a["date"], b["date"]
        rows.append({"name": name, "from": round(a["value"]), "to": round(b["value"]),
                     "change": round((b["value"] / a["value"] - 1) * 100, 1)})
    return {"table": res["table_id"], "url": res["url"], "from": first, "to": last, "provinces": rows}


# regions whose name is also a province's (Cantabria, La Rioja…) count as provinces; INE repeats their series
_ONE_PROVINCE = {"Ceuta", "Melilla", "Cantabria", "Balears, Illes", "Rioja, La"}
_NOT_PROVINCES = {"Total Nacional", *(r for r in REGIONS if r not in _ONE_PROVINCE)}
FLOWS_SHOWN = 60  # province-to-province routes drawn on the map
MIN_TOURIST_HOMES = 500  # leaves out villages where a handful of homes make a huge percentage


def _trips(res: dict) -> dict:
    """Monthly tourist trips between provinces, measured with mobile phones (table 53267)."""
    pairs: dict[tuple[str, str], dict[str, float]] = {}
    months: set[str] = set()
    for s in res["series"]:
        parts = [x.strip() for x in s["name"].split(". ")]
        if len(parts) < 3:
            continue
        o, d = parts[1], parts[2]
        if o in _NOT_PROVINCES or d in _NOT_PROVINCES or o == d:
            continue
        vals = {x["period"]: x["value"] for x in s["data"] if x["value"] is not None}
        pairs[(o, d)] = vals
        months |= set(vals)
    M = sorted(months)
    provinces = sorted({p for pair in pairs for p in pair})
    idx = {p: i for i, p in enumerate(provinces)}
    series = {k: [round(v.get(m, 0)) for m in M] for k, v in pairs.items()}
    inbound = {p: [0] * len(M) for p in provinces}
    origins: dict[str, list[list[tuple[int, int]]]] = {p: [[] for _ in M] for p in provinces}
    for (o, d), vals in series.items():
        for i, v in enumerate(vals):
            inbound[d][i] += v
            origins[d][i].append((v, idx[o]))
    top = sorted(series.items(), key=lambda kv: -sum(kv[1]))[:FLOWS_SHOWN]
    return {
        "table": res["table_id"], "url": res["url"], "months": M, "provinces": provinces,
        "total": [sum(inbound[p][i] for p in provinces) for i in range(len(M))],
        "inbound": [inbound[p] for p in provinces],
        # the three provinces each destination receives most tourists from, per month: [origin index, trips]
        "from": [[[[o, v] for v, o in sorted(origins[p][i], reverse=True)[:3]] for i in range(len(M))] for p in provinces],
        "flows": [{"o": idx[o], "d": idx[d], "v": v} for (o, d), v in top],
    }


def _flip_article(name: str) -> str:
    """'Oliva, La' -> 'La Oliva', as people write it."""
    m = re.fullmatch(r"(.+), (La|El|Los|Las|Les|Els|Es|Sa|Ses|O|A|Os|As|Illes)", name)
    return f"{m.group(2)} {m.group(1)}" if m else name


def _tourist_homes(share: dict, homes: dict, places: list[dict], provinces: dict) -> dict:
    """Municipalities where tourist homes are the largest share of all homes (tables 39366 and 39363)."""
    # INE lists each region, then each of its provinces followed by its municipalities (5-digit codes).
    # Region and province codes overlap (07 is both Castilla y León and Illes Balears), so a
    # municipality's province is the last 2-digit entry before it, not a code lookup.
    by_name: dict[str, list[dict]] = {}
    province = ""
    for v in places:
        code = v.get("code") or ""
        if len(code) == 2:
            province = v["name"]
        elif len(code) == 5:
            by_name.setdefault(v["name"], []).append({**v, "province": province})

    def latest(res: dict) -> dict[str, list[tuple[float, str]]]:
        out: dict[str, list[tuple[float, str]]] = {}
        for s in res["series"]:
            pts = [x for x in s["data"] if x["value"] is not None]
            if pts:
                out.setdefault(s["name"].split(". ")[0], []).append((pts[-1]["value"], pts[-1]["period"]))
        return out

    pct, count = latest(share), latest(homes)
    rows = []
    for name, places_named in by_name.items():
        if len(places_named) != 1 or name not in pct or name not in count:
            continue  # homonyms cannot be told apart in INE's series names: leave them out
        (p, period), (n, _) = pct[name][0], count[name][-1]
        if n >= MIN_TOURIST_HOMES:
            rows.append({"name": _flip_article(name), "province": _flip_article(places_named[0]["province"]),
                         "pct": p, "homes": round(n), "period": period})
    rows.sort(key=lambda r: -r["pct"])
    nat = provinces["series"][0] if provinces["series"] else {"data": []}
    nat_pts = [x for x in nat["data"] if x["value"] is not None]
    return {
        "table": share["table_id"], "url": share["url"], "period": rows[0]["period"] if rows else None,
        "spain": {"pct": nat_pts[-1]["value"] if nat_pts else None, "homes": round(count["Total Nacional"][0][0])
                  if "Total Nacional" in count else None},
        "trend": [{"p": x["period"], "d": x["date"], "v": x["value"]} for x in nat_pts],
        "top": rows[:12],
        "min_homes": MIN_TOURIST_HOMES,
    }


WATER_TABLE = "S285-1"  # built by FaroINE from INE's water supply series (INE publishes no table)
WATER_USE, WATER_PRICE = "Consumo de agua de los hogares", "Coste unitario del agua"


def _water(res: dict) -> dict:
    """Household water use (litres per person and day) and its price (€/m³), by region."""
    rows: dict[str, dict[str, Any]] = {}
    period = None
    for s in res["series"]:
        if not s["data"]:
            continue
        place, indicator = [x.strip() for x in s["name"].split(". ")[:2]]
        key = "litres" if indicator == WATER_USE else "price" if indicator == WATER_PRICE else None
        if key:
            rows.setdefault(place, {"name": place})[key] = s["data"][-1]["value"]
            period = max(period or "", s["data"][-1]["period"])
            if place == "Total Nacional" and key == "litres":
                url = s["url"]
    spain = rows.pop("Total Nacional", None)
    regions = sorted((r for r in rows.values() if "litres" in r and "price" in r), key=lambda r: -r["litres"])
    if not spain or len(regions) < 10:
        raise ValueError(f"water table {res.get('table_id')} came back incomplete")
    return {"table": res["table_id"], "url": url, "period": (period or "")[:4],
            "spain": spain, "regions": regions}


async def _water_or_none(client: IneClient) -> dict | None:
    """The water story is optional: if its series fail, the rest of the showcase still updates."""
    try:
        return _water(await client.table_data(WATER_TABLE, {"Indicador": [WATER_USE, WATER_PRICE]}, last=1))
    except Exception as exc:  # noqa: BLE001 - any failure just hides the story
        log.warning("Water story skipped: %s", exc)
        return None


async def build_showcase(client: IneClient) -> dict[str, Any]:
    """Fetch every figure the showcase draws. Raises IneError if INE fails."""
    housing, cpi, jobless, ages, provinces = await asyncio.gather(
        client.table_data(80270, {"Comunidades": ["Nacional", *REGIONS], "General, vivienda": ["General"],
                                  "Índices y tasas": ["Variación anual"]}, last=1),
        client.table_data(76134, {"Tipo de dato": ["Variación anual"]}, last=None, date_from="2021-01"),
        client.table_data(14506, {"Sexo": ["Mujeres"], "Comunidades": ["Nacional", "Madrid", "Murcia"],
                                  "Edad": ["Total"]}, last=16),
        # population by single year of age and sex, every 1 January since 1976
        client.table_data(56934, {"Sexo": ["Hombres", "Mujeres"]}, last=None, date_from="1976", max_series=500),
        # population of each province, 2002 to today
        client.table_data(56945, {"Edad simple": ["Todas las edades"], "Sexo": ["Total"]},
                          last=None, date_from="2002", max_series=100),
    )
    trips, share, homes, homes_prov, places, water = await asyncio.gather(
        # tourist trips between provinces, from mobile phone positions: the last 12 months
        client.table_data(53267, None, last=12, max_series=5000),
        # tourist homes: share of all homes and number, by municipality, latest period
        client.table_data(39366, None, last=1, max_series=10000),
        client.table_data(39363, {"Viviendas y plazas": ["Viviendas turísticas"]}, last=1, max_series=10000),
        client.table_data(39365, {"Comunidades Autónomas y Provincias": ["Total Nacional"]}, last=None),
        client.describe_table(39366, values_limit=10000),
        # water at home, by region: from FaroINE's tables built from INE series
        _water_or_none(client),
    )
    return {
        "fetched": today_madrid(),
        "housing": {
            "table": housing["table_id"], "url": housing["url"],
            "period": housing["series"][0]["data"][-1]["period"],
            "regions": sorted(
                ({"name": _region_of(s["name"]), "v": s["data"][-1]["value"]} for s in housing["series"]),
                key=lambda r: -r["v"],
            ),
        },
        "cpi": {"table": cpi["table_id"], "url": cpi["url"], "points": _points(cpi["series"][0])},
        "unemployment": {
            "table": jobless["table_id"], "url": jobless["url"],
            "series": [{"name": _region_of(s["name"].split(". ", 2)[-1]), "points": _points(s)}
                       for s in jobless["series"]],
        },
        "pyramid": _pyramid(ages),
        "provinces": _province_change(provinces),
        "trips": _trips(trips),
        "homes": _tourist_homes(share, homes, places["variables"][0]["values"], homes_prov),
        **({"water": water} if water else {}),
    }


class ShowcaseCache:
    """One showcase per day (Madrid time), built from INE.

    Only the very first build makes a caller wait. After that a stale copy is returned at once
    and refreshed in the background, at most one refresh at a time, with a pause after a failure.
    """

    def __init__(self, builder: Callable[[], Awaitable[dict[str, Any]]],
                 today: Callable[[], str] = today_madrid, clock: Callable[[], float] = time.monotonic):
        self._build = builder
        self._today = today
        self._clock = clock
        self._data: dict[str, Any] | None = None
        self._failed_at: float | None = None
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None

    def _fresh(self) -> bool:
        return self._data is not None and self._data["fetched"] >= self._today()

    def _cooling_down(self) -> bool:
        return self._failed_at is not None and self._clock() - self._failed_at < RETRY_AFTER_FAILURE

    async def refresh(self) -> None:
        """Rebuild unless today's copy exists, another refresh runs, or the last one just failed."""
        async with self._lock:
            if self._fresh() or self._cooling_down():
                return
            try:
                self._data = await self._build()
                self._failed_at = None
            except Exception:  # INE down or changed: keep serving what we have
                log.warning("Showcase refresh failed; serving the last good copy.", exc_info=True)
                self._failed_at = self._clock()

    def refresh_in_background(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self.refresh())

    async def get(self) -> dict[str, Any] | None:
        """Today's figures, or the last good ones while a refresh runs; None if there have never been any."""
        if self._data is None:
            await self.refresh()
        elif not self._fresh() and not self._cooling_down():
            self.refresh_in_background()
        return self._data
