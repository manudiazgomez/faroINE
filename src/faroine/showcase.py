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
