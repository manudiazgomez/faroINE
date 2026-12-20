"""Client for INE's public JSON API (servicios.ine.es/wstempus).

Written from scratch for FaroINE. Only GET requests; no authentication.
"""

from __future__ import annotations

import asyncio
import itertools
import re
import time
import unicodedata
from urllib.parse import quote_plus
from dataclasses import dataclass
from typing import Any

import httpx

from faroine.series_index import NOTE as SERIES_NOTE, SeriesIndex, is_series_table

BASE_URL = "https://servicios.ine.es/wstempus/js/ES"
TABLE_URL = "https://www.ine.es/jaxiT3/Tabla.htm?t={table_id}"
SERIES_URL = "https://www.ine.es/consul/serie.do?s={code}"
# A search waits this long for operations' table lists (EPA's takes ~20 s at INE); slower ones are
# reported without has_tables and keep loading in the background for the next call
MARK_TABLES_WAIT = 4.0
# INE has no stable page per operation; its site search by name finds the operation's INEbase page
SEARCH_URL = "https://www.ine.es/buscar/searchResults.do?searchString={query}"
# words too common in operation names to say what an operation is about
_GENERIC = {"encuesta", "estadistica", "estadisticas", "indice", "indices", "cuenta", "cuentas", "sobre",
            "base", "espana", "nacional", "anual", "trimestral", "trimestrales", "anuales", "sector",
            "sectores", "resultados", "provisionales", "principales", "agregados", "publicacion"}

METADATA_TTL = 6 * 3600  # catalogue, tables, groups and values change rarely
MAX_COMBINATIONS = 24  # requests made to cover several values of one variable
MAX_SERIES_REQUESTS = 48  # series fetched one by one for a table built from the series index
SERIES_CONCURRENCY = 8


class IneError(Exception):
    """An error to show to the model, phrased so it can correct its call."""


def normalize(text: str) -> str:
    """Lower case, no accents, single spaces: for matching user words to INE labels."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


@dataclass
class _Cached:
    expires: float
    value: Any


class IneClient:
    def __init__(self, http: httpx.AsyncClient | None = None, base_url: str = BASE_URL,
                 series_index: SeriesIndex | None = None):
        self._http = http or httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"User-Agent": "FaroINE/0.1"},
            follow_redirects=True,
        )
        self._base = base_url.rstrip("/")
        self._cache: dict[str, _Cached] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        # tables FaroINE assembles from INE series, for operations INE has no tables for yet
        self.series_index = series_index if series_index is not None else SeriesIndex.load()

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- low level ---------------------------------------------------------

    async def _get(self, path: str, params: list[tuple[str, str]] | None = None) -> Any:
        url = f"{self._base}/{path}"
        try:
            resp = await self._http.get(url, params=params)
        except httpx.HTTPError as exc:
            raise IneError(f"INE's API did not answer ({type(exc).__name__}). Try again shortly.") from exc
        if resp.status_code == 404:
            raise IneError(f"INE's API has nothing at {path}. Check the identifier.")
        if resp.status_code >= 400:
            raise IneError(f"INE's API answered HTTP {resp.status_code} for {path}.")
        text = resp.text.strip()
        if not text:
            return None
        if text.startswith("<"):
            raise IneError(f"INE's API has nothing at {path}. Check the identifier.")
        try:
            return resp.json()
        except ValueError as exc:
            raise IneError(f"INE's API returned something that is not JSON for {path}.") from exc

    async def _cached_get(self, path: str, params: list[tuple[str, str]] | None = None) -> Any:
        key = path + "?" + "&".join(f"{k}={v}" for k, v in params or [])
        hit = self._cache.get(key)
        if hit and hit.expires > time.monotonic():
            return hit.value
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            hit = self._cache.get(key)
            if hit and hit.expires > time.monotonic():
                return hit.value
            value = await self._get(path, params)
            self._cache[key] = _Cached(time.monotonic() + METADATA_TTL, value)
            return value

    # -- catalogue ---------------------------------------------------------

    async def operations(self) -> list[dict[str, Any]]:
        return await self._cached_get("OPERACIONES_DISPONIBLES") or []

    async def find_operations(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        words = [w for w in normalize(query).split() if len(w) > 1]
        if not words:
            raise IneError("Give at least one search word, for example 'paro' or 'IPC'.")
        scored = []
        for op in await self.operations():
            code = normalize(op.get("Codigo") or "")
            name = _word_set(op.get("Nombre") or "")
            desc = _word_set(op.get("Descripcion") or "")
            score = 0
            for w in words:
                if w == code:
                    score += 10
                if any(t.startswith(w) for t in name):
                    score += 3
                if any(t.startswith(w) for t in desc):
                    score += 1
            if score:
                scored.append((score, op))
        scored.sort(key=lambda s: -s[0])
        found = [_operation_summary(op) for _, op in scored[:limit]]
        await self._mark_tables(found)
        return found

    async def _table_count(self, operation_id: int) -> int | None:
        try:
            return len(await self._cached_get(f"TABLAS_OPERACION/{operation_id}") or [])
        except IneError:
            return None

    async def _mark_tables(self, ops: list[dict[str, Any]]) -> None:
        """Add has_tables: INE lists some operations before it publishes their tables in the API."""
        tasks = {asyncio.ensure_future(self._table_count(o["operation_id"])): o for o in ops}
        if not tasks:
            return
        done, _ = await asyncio.wait(tasks, timeout=MARK_TABLES_WAIT)  # the rest keep filling the cache
        for task in done:
            n = task.result()
            if n is not None:
                tasks[task]["has_tables"] = n > 0
                built = self.series_index.tables_for(tasks[task]["operation_id"]) if not n else []
                if built:
                    tasks[task]["series_tables"] = len(built)

    async def warm_tables(self, concurrency: int = 4) -> int:
        """Fetch every operation's table list into the cache, so searches never wait for INE.

        Returns how many operations have no tables yet."""
        sem = asyncio.Semaphore(concurrency)

        async def one(op_id: int) -> int | None:
            async with sem:
                return await self._table_count(op_id)

        counts = await asyncio.gather(*(one(op["Id"]) for op in await self.operations()))
        return sum(1 for n in counts if n == 0)

    async def _related_with_tables(self, op: dict[str, Any], limit: int = 5) -> list[dict[str, Any]]:
        """Operations on the same subject that do publish tables, for an operation that has none."""
        words = [w for w in normalize(re.sub(r"\(.*?\)", " ", op.get("Nombre") or "")).split()
                 if len(w) > 3 and w not in _GENERIC]
        if not words:
            return []
        found = await self.find_operations(" ".join(words), limit=limit + 5)
        return [o for o in found if o.get("has_tables") and o["operation_id"] != op["Id"]][:limit]

    async def tables(self, operation: str, query: str | None = None, limit: int = 30) -> dict[str, Any]:
        op = await self._resolve_operation(operation)
        rows = await self._cached_get(f"TABLAS_OPERACION/{op['Id']}") or []
        built = self.series_index.tables_for(op["Id"]) if not rows else []
        if built:
            if query:
                words = normalize(query).split()
                built = [t for t in built if all(w in normalize(t["name"]) for w in words)]
            return {
                "operation": _operation_summary(op),
                "total": len(built),
                "source": "series_index",
                "note": SERIES_NOTE,
                "tables": [self.series_index.summary(t) for t in built[:limit]],
            }
        if not rows:
            return {
                "operation": _operation_summary(op),
                "total": 0,
                "tables": [],
                "note": ("INE lists this operation in its catalogue but does not publish its tables through "
                         "the API yet. They will appear here once INE publishes them. Meanwhile, look for the "
                         "figures on INE's website (search_url), or use a related operation that has tables."),
                "search_url": SEARCH_URL.format(query=quote_plus(op.get("Nombre") or op.get("Codigo") or "")),
                "related_operations": await self._related_with_tables(op),
            }
        if query:
            words = normalize(query).split()
            rows = [t for t in rows if all(w in normalize(t.get("Nombre") or "") for w in words)]
        return {
            "operation": _operation_summary(op),
            "total": len(rows),
            "tables": [
                {
                    "table_id": t["Id"],
                    "name": (t.get("Nombre") or "").strip(),
                    "first_year": t.get("Anyo_Periodo_ini"),
                    "last_updated": t.get("Ultima_Modificacion"),
                    "url": TABLE_URL.format(table_id=t["Id"]),
                }
                for t in rows[:limit]
            ],
        }

    async def _resolve_operation(self, operation: str) -> dict[str, Any]:
        key = normalize(str(operation))
        for op in await self.operations():
            if key in (str(op.get("Id")), normalize(op.get("Codigo") or ""), normalize(op.get("Cod_IOE") or "")):
                return op
        raise IneError(
            f"No operation with id or code '{operation}'. Use find_operations to look it up."
        )

    # -- table structure ---------------------------------------------------

    async def groups(self, table_id: int) -> list[dict[str, Any]]:
        return await self._cached_get(f"GRUPOS_TABLA/{table_id}") or []

    async def values(self, table_id: int, group_id: int) -> list[dict[str, Any]]:
        return await self._cached_get(f"VALORES_GRUPOSTABLA/{table_id}/{group_id}") or []

    async def describe_table(
        self, table_id: int | str, value_query: str | None = None, values_limit: int = 60
    ) -> dict[str, Any]:
        if is_series_table(table_id):
            return self.series_index.describe(str(table_id), value_query, values_limit)
        table_id = _ine_table_id(table_id)
        groups = await self.groups(table_id)
        if not groups:
            raise IneError(f"Table {table_id} has no variables, or does not exist.")
        all_values = await asyncio.gather(*(self.values(table_id, g["Id"]) for g in groups))
        words = normalize(value_query).split() if value_query else []
        variables = []
        for g, vals in zip(groups, all_values):
            shown = [v for v in vals if all(w in normalize(v.get("Nombre") or "") for w in words)]
            variables.append(
                {
                    "variable": g["Nombre"],
                    "total_values": len(vals),
                    "values": [
                        {"id": v["Id"], "name": v["Nombre"], "code": v.get("Codigo") or None}
                        for v in shown[:values_limit]
                    ],
                    **({"more": len(shown) - values_limit} if len(shown) > values_limit else {}),
                }
            )
        return {"table_id": table_id, "url": TABLE_URL.format(table_id=table_id), "variables": variables}

    async def resolve_filters(
        self, table_id: int, filters: dict[str, list[str | int]]
    ) -> tuple[list[list[str]], dict[str, list[str]]]:
        """Turn {variable: [values]} into lists of `tv` parameters, one list per request.

        INE's API applies only one value per variable in a request, so several values of
        one variable become several requests (their cartesian product).
        """
        groups = await self.groups(table_id)
        if not groups:
            raise IneError(f"Table {table_id} has no variables, or does not exist.")
        per_variable: list[list[str]] = []
        applied: dict[str, list[str]] = {}
        for var_key, wanted in filters.items():
            group = _match_group(groups, var_key)
            vals = await self.values(table_id, group["Id"])
            if isinstance(wanted, (str, int)):
                wanted = [wanted]
            tvs = []
            for w in wanted:
                v = _match_value(vals, w, group["Nombre"])
                tvs.append(f"{v['FK_Variable']}:{v['Id']}")
                applied.setdefault(group["Nombre"], []).append(v["Nombre"])
            per_variable.append(list(dict.fromkeys(tvs)))
        combos = [list(c) for c in itertools.product(*per_variable)] if per_variable else [[]]
        if len(combos) > MAX_COMBINATIONS:
            raise IneError(
                f"That filter needs {len(combos)} requests to INE (at most {MAX_COMBINATIONS}). "
                "Ask for fewer values, or leave a variable unfiltered."
            )
        return combos, applied

    # -- data --------------------------------------------------------------

    async def table_data(
        self,
        table_id: int,
        filters: dict[str, list[str | int]] | None = None,
        last: int | None = 12,
        date_from: str | None = None,
        date_to: str | None = None,
        max_series: int = 150,
    ) -> dict[str, Any]:
        if is_series_table(table_id):
            return await self._series_table_data(str(table_id), filters or {}, last, date_from, date_to)
        table_id = _ine_table_id(table_id)
        combos, applied = await self.resolve_filters(table_id, filters or {})
        period = _period_params(last, date_from, date_to)
        results = await asyncio.gather(
            *(self._get(f"DATOS_TABLA/{table_id}", [("tip", "A"), *period, *(("tv", tv) for tv in combo)])
              for combo in combos)
        )
        series: dict[str, dict[str, Any]] = {}
        for rows in results:
            for s in rows or []:
                series.setdefault(s["COD"], _series_summary(s))
        out = list(series.values())
        result: dict[str, Any] = {
            "source": "INE (Instituto Nacional de Estadística)",
            "table_id": table_id,
            "url": TABLE_URL.format(table_id=table_id),
            "filters": applied,
            "series_count": len(out),
            "series": out[:max_series],
        }
        if len(out) > max_series:
            result["truncated"] = (
                f"Showing {max_series} of {len(out)} series. Add filters (see describe_table) to narrow it."
            )
        return result

    async def _series_table_data(
        self, table_id: str, filters: dict[str, list[str | int]], last: int | None,
        date_from: str | None, date_to: str | None,
    ) -> dict[str, Any]:
        """Figures of a table built from the series index: each series is fetched live from INE."""
        table, chosen, applied = self.series_index.select(table_id, filters)
        if not chosen:
            raise IneError("No series match those filters. Use describe_table to see the values.")
        if len(chosen) > MAX_SERIES_REQUESTS:
            counts = ", ".join(f"'{var}' ({len(vals)} values)"
                               for var, vals in self.series_index.variable_values(table) if len(vals) > 1)
            raise IneError(
                f"Those filters select {len(chosen)} series, each fetched separately from INE "
                f"(at most {MAX_SERIES_REQUESTS}). Filter by more variables: {counts}."
            )
        period = _period_params(last, date_from, date_to)
        sem = asyncio.Semaphore(SERIES_CONCURRENCY)

        async def one(code: str) -> Any:
            async with sem:
                return await self._get(f"DATOS_SERIE/{code}", [("tip", "A"), *period])

        results = await asyncio.gather(*(one(s["code"]) for s in chosen))
        return {
            "source": "INE (Instituto Nacional de Estadística), series assembled into a table by FaroINE",
            "table_id": table["table_id"],
            "name": table["name"],
            "note": SERIES_NOTE,
            "filters": applied,
            "series_count": len(chosen),
            "series": [_series_summary(s) for s in results if s],
        }

    async def series_data(
        self, code: str, last: int | None = 12, date_from: str | None = None, date_to: str | None = None
    ) -> dict[str, Any]:
        code = code.strip().upper()
        period = _period_params(last, date_from, date_to)
        s = await self._get(f"DATOS_SERIE/{code}", [("tip", "A"), *period])
        if not s:
            raise IneError(f"No series with code '{code}'.")
        return {"source": "INE (Instituto Nacional de Estadística)", **_series_summary(s)}


# -- helpers ---------------------------------------------------------------


def _word_set(text: str) -> set[str]:
    return set(re.findall(r"\w+", normalize(text)))


def _operation_summary(op: dict[str, Any]) -> dict[str, Any]:
    desc = (op.get("Descripcion") or "").strip()
    return {
        "operation_id": op["Id"],
        "code": op.get("Codigo"),
        "name": op.get("Nombre"),
        "description": desc[:300] + ("…" if len(desc) > 300 else ""),
    }


def _ine_table_id(table_id: int | str) -> int:
    try:
        return int(str(table_id).strip())
    except ValueError:
        raise IneError(f"No table '{table_id}'. Table ids are numbers, or like 'S233-1' for tables "
                       "built from series; list_tables gives them.") from None


def _match_group(groups: list[dict[str, Any]], key: str | int) -> dict[str, Any]:
    k = normalize(str(key))
    for g in groups:
        if k in (str(g["Id"]), normalize(g["Nombre"])):
            return g
    partial = [g for g in groups if k in normalize(g["Nombre"])]
    if len(partial) == 1:
        return partial[0]
    names = ", ".join(f"'{g['Nombre']}'" for g in groups)
    raise IneError(f"No variable '{key}' in this table. Its variables are: {names}.")


def _match_value(vals: list[dict[str, Any]], wanted: str | int, variable: str) -> dict[str, Any]:
    w = normalize(str(wanted))
    for v in vals:
        if w == str(v["Id"]) or w == normalize(v["Nombre"]):
            return v
    by_code = [v for v in vals if w == normalize(v.get("Codigo") or "")]
    if len(by_code) == 1:
        return by_code[0]
    partial = [v for v in vals if w in normalize(v["Nombre"])]
    if len(partial) == 1:
        return partial[0]
    if partial:
        options = ", ".join(f"'{v['Nombre']}' (id {v['Id']})" for v in partial[:10])
        raise IneError(f"'{wanted}' matches several values of '{variable}': {options}. Pick one.")
    sample = ", ".join(f"'{v['Nombre']}'" for v in vals[:15])
    raise IneError(
        f"No value '{wanted}' in '{variable}'. Some of its values: {sample}"
        + (" …" if len(vals) > 15 else "")
        + ". Use describe_table with value_query to search them."
    )


def _period_params(last: int | None, date_from: str | None, date_to: str | None) -> list[tuple[str, str]]:
    if date_from or date_to:
        start = _compact_date(date_from) if date_from else ""
        end = _compact_date(date_to) if date_to else ""
        return [("date", f"{start}:{end}")]
    if last is not None:
        if not 1 <= last <= 1000:
            raise IneError("last must be between 1 and 1000 periods.")
        return [("nult", str(last))]
    return []


def _compact_date(value: str) -> str:
    digits = value.replace("-", "").strip()
    if len(digits) == 4:
        digits += "0101"
    elif len(digits) == 6:
        digits += "01"
    if len(digits) != 8 or not digits.isdigit():
        raise IneError(f"Dates go as YYYY, YYYY-MM or YYYY-MM-DD, not '{value}'.")
    return digits


def _period_label(d: dict[str, Any], fecha: Any) -> str:
    """'2026M11', '2026T3' or '2026' when INE gives a period code; else the date ('2026-01-01')."""
    code = (d.get("T3_Periodo") or "").strip()
    if not code or code == "A":
        return str(d.get("Anyo"))
    if re.fullmatch(r"[MTSQ]\d{1,2}", code):
        return f"{d.get('Anyo')}{code}"
    return fecha[:10] if isinstance(fecha, str) else f"{d.get('Anyo')} {code}"


def _series_summary(s: dict[str, Any]) -> dict[str, Any]:
    points = []
    for d in s.get("Data") or []:
        fecha = d.get("Fecha")
        points.append(
            {
                "period": _period_label(d, fecha),
                "date": fecha[:10] if isinstance(fecha, str) else None,
                "value": d.get("Valor"),
                **({"status": d["T3_TipoDato"]} if d.get("T3_TipoDato") not in (None, "Definitivo") else {}),
            }
        )
    points.sort(key=lambda p: p["date"] or p["period"])
    return {
        "series_code": s["COD"],
        "name": (s.get("Nombre") or "").strip().rstrip("."),
        "unit": (s.get("T3_Unidad") or "").strip() or None,
        "scale": (s.get("T3_Escala") or "").strip() or None,
        "url": SERIES_URL.format(code=s["COD"]),
        "data": points,
    }
