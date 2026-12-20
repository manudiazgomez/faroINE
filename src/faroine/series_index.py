"""An index of INE series for operations that have no tables yet.

INE lists some operations before it publishes their tables, but most of them already publish
their data as individual series. This module builds an index of those series (codes, names
and variables, never the figures) and groups them into tables that FaroINE serves next to
INE's own: ids like 'S233-1'. The figures are always fetched live from INE.

The index is rebuilt by scripts/build_series_index.py (monthly, from a GitHub Action) and
stored in src/faroine/data/series_index.sqlite. Once INE publishes tables for an operation,
FaroINE shows those instead, because it checks INE's table list first.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:
    from faroine.ine import IneClient

DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "data", "series_index.sqlite")
TABLE_ID = re.compile(r"S(\d+)-(\d+)", re.IGNORECASE)

# Operations whose first page of series is full are too large to index (first names and surnames
# have over 600,000 series each): INE's page size is 10,000.
MAX_SERIES = 9_999
# An operation is indexed only if its series have figures from these many recent years.
RECENT_YEARS = 10
# How many series per operation are checked for recent figures.
RECENCY_SAMPLE = 12
# National, regional and provincial series of one survey belong in one table, as in INE's tables.
GEOGRAPHY = {349, 70, 115}  # Total Nacional, Comunidades y Ciudades Autónomas, Provincias
TERRITORY = "Territorio"
INDICATOR = "Indicador"
VERSION = "Unidad y periodo"
NOTE = ("El INE no ofrece tablas oficiales para esta operación, así que FaroINE las ha montado a partir de "
        "series del INE. Las cifras se piden al INE en el momento; cita el INE como fuente y la URL de cada serie.")


def is_series_table(table_id: Any) -> bool:
    return isinstance(table_id, str) and TABLE_ID.fullmatch(table_id.strip()) is not None


# -- grouping (pure: easy to test) --------------------------------------------------------


def series_variables(name: str, values: list[dict[str, Any]], variable_names: dict[int, str]) -> dict[str, list]:
    """One series' variables as {variable: [value name, value id, value code]}.

    Series without variables (many indicator lists) get one: Indicador = the series name."""
    out: dict[str, list] = {}
    for v in values:
        var = TERRITORY if v.get("FK_Variable") in GEOGRAPHY else variable_names.get(
            v.get("FK_Variable"), f"Variable {v.get('FK_Variable')}")
        key, n = var, 2
        while key in out:  # a variable used twice in one series
            key, n = f"{var} ({n})", n + 1
        out[key] = [(v.get("Nombre") or "").strip(), v.get("Id"), v.get("Codigo") or None]
    if not out:
        out[INDICATOR] = [_clean_name(name), None, None]
    return out


def group_series(op: dict[str, Any], series: list[dict[str, Any]], periodicity: dict[int, str],
                 labels: dict[str, str] | None = None) -> list[dict]:
    """Group an operation's series into tables: one per set of variables and frequency.

    Each series is {code, name, periodicity_id, variables}. Series that the variables cannot tell
    apart (INE reuses names for a new methodology or another unit) get a 'Unidad y periodo'
    variable from `labels` (see needs_labels). Variables with one value in a table are dropped.
    Returns tables, largest first: {table_id, op_id, name, periodicity, variables, series}."""
    labels = labels or {}
    tables = []
    for k, ((per_id, var_names), members) in enumerate(_groups(series), start=1):
        variables = _variable_order(var_names)
        if _collides(members, variables):
            variables = [*variables, VERSION]
            for s in members:
                s["variables"][VERSION] = [labels.get(s["code"]) or s["code"], None, None]
            if _collides(members, variables):  # same unit and years too: the code tells those apart
                count: dict[tuple, int] = {}
                for s in members:
                    count[_key(s, variables)] = count.get(_key(s, variables), 0) + 1
                for s in [s for s in members if count[_key(s, variables)] > 1]:
                    s["variables"][VERSION][0] += f" ({s['code']})"
        # a variable with one value in the whole table filters nothing
        constant = {v for v in variables if len({s["variables"][v][0] for s in members}) == 1}
        if len(members) > 1 or len(variables) > 1:
            variables = [v for v in variables if v not in constant]
        if not variables:
            variables = [INDICATOR]
            for s in members:
                s["variables"][INDICATOR] = [_clean_name(s["name"]), None, None]
        for s in members:
            s["variables"] = {v: s["variables"][v] for v in variables}
        per = periodicity.get(per_id) or "Periodicidad sin indicar"
        shown = [v for v in variables if v not in ("Tipo de dato", VERSION)] or variables
        tables.append({
            "table_id": f"S{op['Id']}-{k}",
            "op_id": op["Id"],
            "name": f"{op['Nombre'].strip()}: {' × '.join(shown)} ({per.lower()})",
            "periodicity": per,
            "variables": variables,
            "series": sorted(members, key=lambda s: s["code"]),
        })
    return tables


def needs_labels(series: list[dict[str, Any]]) -> list[str]:
    """Codes of the series whose variables do not tell them apart from another series."""
    return [s["code"] for _, members in _groups(series)
            if _collides(members, _variable_order(members[0]["variables"])) for s in members]


def _groups(series: list[dict[str, Any]]) -> list[tuple[tuple, list[dict]]]:
    groups: dict[tuple, list[dict]] = {}
    for s in series:
        groups.setdefault((s["periodicity_id"], tuple(sorted(s["variables"]))), []).append(s)
    return sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0][0] or 0, kv[0][1]))


def _collides(members: list[dict], variables: list[str]) -> bool:
    return len({_key(s, variables) for s in members}) < len(members)


def _key(s: dict, variables: list[str]) -> tuple:
    return tuple(s["variables"][v][0] for v in variables)


def _variable_order(names: Iterable[str]) -> list[str]:
    """Indicator first, territory next, 'Tipo de dato' last: the order people read a table in."""
    rank = {INDICATOR: 0, "Indicador (últimos datos)": 0, TERRITORY: 1, "Tipo de dato": 9}
    return sorted(names, key=lambda n: (rank.get(n, 5), n))


def _clean_name(name: str) -> str:
    return " ".join((name or "").split()).strip(" .")


# -- building from INE's API ----------------------------------------------------------------


@dataclass
class BuildReport:
    included: dict[int, str] = field(default_factory=dict)  # op id -> name
    skipped: dict[int, str] = field(default_factory=dict)  # op id -> reason
    tables: int = 0
    series: int = 0


async def build(client: IneClient, concurrency: int = 6, today: dt.date | None = None,
                log=print) -> tuple[list[dict], BuildReport]:
    """Read INE's API and return the index's tables, with a report of what was left out."""
    today = today or dt.date.today()
    report = BuildReport()
    sem = asyncio.Semaphore(concurrency)

    async def get(path: str, params: list[tuple[str, str]] | None = None) -> Any:
        async with sem:
            for attempt in range(4):
                try:
                    return await client._get(path, params)
                except Exception:
                    if attempt == 3:
                        raise
                    await asyncio.sleep(2 * (attempt + 1))

    ops = await get("OPERACIONES_DISPONIBLES") or []
    variable_names = {v["Id"]: v["Nombre"].strip() for v in await get("VARIABLES") or []}
    periodicity = {p["Id"]: p["Nombre"].strip() for p in await get("PERIODICIDADES") or []}
    counts = await asyncio.gather(*(get(f"TABLAS_OPERACION/{op['Id']}") for op in ops))
    without = [op for op, rows in zip(ops, counts) if not rows]
    log(f"{len(without)} of {len(ops)} operations have no tables at INE.")

    tables: list[dict] = []
    for op in sorted(without, key=lambda o: o["Id"]):
        listed = await get(f"SERIES_OPERACION/{op['Id']}", [("page", "1")]) or []
        if not listed:
            report.skipped[op["Id"]] = "no series"
            continue
        if len(listed) > MAX_SERIES:
            report.skipped[op["Id"]] = "too many series to index (10,000 or more)"
            continue
        step = max(1, len(listed) // RECENCY_SAMPLE)
        latest = await asyncio.gather(*(get(f"DATOS_SERIE/{s['COD']}", [("nult", "1")])
                                        for s in listed[::step][:RECENCY_SAMPLE]))
        years = [p.get("Anyo") for d in latest for p in (d or {}).get("Data") or [] if p.get("Anyo")]
        if not years or max(years) < today.year - RECENT_YEARS:
            report.skipped[op["Id"]] = f"no figures since {max(years)}" if years else "series without figures"
            continue
        values = await asyncio.gather(*(get(f"VALORES_SERIE/{s['COD']}") for s in listed))
        series = [
            {"code": s["COD"], "name": _clean_name(s.get("Nombre") or ""),
             "periodicity_id": s.get("FK_Periodicidad"),
             "variables": series_variables(s.get("Nombre") or "", vals or [], variable_names)}
            for s, vals in zip(listed, values)
        ]
        labels = dict(zip(*await _version_labels(get, needs_labels(series))))
        op_tables = group_series(op, series, periodicity, labels)
        tables += op_tables
        report.included[op["Id"]] = op["Nombre"].strip()
        report.tables += len(op_tables)
        report.series += len(series)
        log(f"  {op['Id']:>4} {op.get('Codigo') or '':<10} {len(series):>5} series -> {len(op_tables)} tables")
    return tables, report


async def _version_labels(get, codes: list[str]) -> tuple[list[str], list[str]]:
    """'Porcentaje · 2023–2025': the unit and years that tell same-named series apart."""
    async def one(code: str) -> str:
        d = await get(f"DATOS_SERIE/{code}", [("tip", "A"), ("nult", "1000")]) or {}
        years = sorted({p["Anyo"] for p in d.get("Data") or [] if p.get("Anyo")})
        span = "sin datos" if not years else str(years[0]) if len(years) == 1 else f"{years[0]}–{years[-1]}"
        unit = (d.get("T3_Unidad") or "").strip()
        return f"{unit} · {span}" if unit else span
    return codes, list(await asyncio.gather(*(one(c) for c in codes)))


# -- storage -------------------------------------------------------------------------------


def content_hash(tables: list[dict]) -> str:
    canon = json.dumps([{k: t[k] for k in ("table_id", "op_id", "name", "periodicity", "variables")}
                        | {"series": [[s["code"], s["name"], s["variables"]] for s in t["series"]]}
                        for t in tables], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canon.encode()).hexdigest()


def stored_hash(path: str) -> str | None:
    if not os.path.exists(path):
        return None
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        row = db.execute("SELECT value FROM meta WHERE key = 'content_hash'").fetchone()
    return row[0] if row else None


def write(tables: list[dict], path: str, built_at: str) -> None:
    """Write the index to a new SQLite file, replacing the old one in one step."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    db = sqlite3.connect(tmp)
    try:
        db.executescript("""
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE tables (table_id TEXT PRIMARY KEY, op_id INTEGER NOT NULL, name TEXT NOT NULL,
                                 periodicity TEXT NOT NULL, variables TEXT NOT NULL);
            CREATE TABLE series (code TEXT PRIMARY KEY, table_id TEXT NOT NULL REFERENCES tables,
                                 name TEXT NOT NULL, variables TEXT NOT NULL);
            CREATE INDEX series_table ON series (table_id);
            CREATE INDEX tables_op ON tables (op_id);
        """)
        db.executemany("INSERT INTO meta VALUES (?, ?)",
                       [("content_hash", content_hash(tables)), ("built_at", built_at), ("format", "1")])
        db.executemany("INSERT INTO tables VALUES (?, ?, ?, ?, ?)",
                       [(t["table_id"], t["op_id"], t["name"], t["periodicity"],
                         json.dumps(t["variables"], ensure_ascii=False)) for t in tables])
        db.executemany("INSERT OR REPLACE INTO series VALUES (?, ?, ?, ?)",
                       [(s["code"], t["table_id"], s["name"], json.dumps(s["variables"], ensure_ascii=False))
                        for t in tables for s in t["series"]])
        db.commit()
        db.execute("VACUUM")
    finally:
        db.close()
    os.replace(tmp, path)


# -- serving --------------------------------------------------------------------------------


class SeriesIndex:
    """The index, read once into memory (it is a few MB)."""

    def __init__(self, tables: list[dict] | None = None, built_at: str | None = None):
        self.built_at = built_at
        self._tables = {t["table_id"].upper(): t for t in tables or []}
        self._by_op: dict[int, list[dict]] = {}
        for t in tables or []:
            self._by_op.setdefault(t["op_id"], []).append(t)

    @classmethod
    def load(cls, path: str | None = None) -> SeriesIndex:
        path = path or os.environ.get("FAROINE_SERIES_INDEX") or DEFAULT_PATH
        if not os.path.exists(path):
            return cls()
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
            meta = dict(db.execute("SELECT key, value FROM meta"))
            tables = {tid: {"table_id": tid, "op_id": op, "name": name, "periodicity": per,
                            "variables": json.loads(var), "series": []}
                      for tid, op, name, per, var in db.execute("SELECT * FROM tables ORDER BY rowid")}
            for code, tid, name, var in db.execute("SELECT * FROM series ORDER BY code"):
                tables[tid]["series"].append({"code": code, "name": name, "variables": json.loads(var)})
        return cls(list(tables.values()), meta.get("built_at"))

    def __bool__(self) -> bool:
        return bool(self._tables)

    def tables_for(self, op_id: int) -> list[dict]:
        return self._by_op.get(op_id, [])

    def table(self, table_id: str) -> dict:
        from faroine.ine import IneError

        t = self._tables.get(table_id.strip().upper())
        if not t:
            raise IneError(f"No table '{table_id}'. Use list_tables to see an operation's tables.")
        return t

    def summary(self, t: dict) -> dict[str, Any]:
        return {"table_id": t["table_id"], "name": t["name"], "periodicity": t["periodicity"],
                "series_count": len(t["series"]), "source": "series_index"}

    def variable_values(self, t: dict) -> list[tuple[str, list[dict[str, Any]]]]:
        """Each variable with its distinct values, shaped like INE's (Id, Nombre, Codigo)."""
        out = []
        for i, var in enumerate(t["variables"]):
            seen: dict[str, dict] = {}
            for s in t["series"]:
                name, vid, code = s["variables"][var]
                seen.setdefault(name, {"Id": vid if vid is not None else name, "Nombre": name,
                                       "Codigo": code, "FK_Variable": i})
            out.append((var, list(seen.values())))
        return out

    def describe(self, table_id: str, value_query: str | None, values_limit: int) -> dict[str, Any]:
        from faroine.ine import normalize

        t = self.table(table_id)
        words = normalize(value_query).split() if value_query else []
        variables = []
        for var, vals in self.variable_values(t):
            shown = [v for v in vals if all(w in normalize(v["Nombre"]) for w in words)]
            variables.append({
                "variable": var,
                "total_values": len(vals),
                "values": [{"id": v["Id"], "name": v["Nombre"], "code": v["Codigo"]} for v in shown[:values_limit]],
                **({"more": len(shown) - values_limit} if len(shown) > values_limit else {}),
            })
        return {"table_id": t["table_id"], "name": t["name"], "periodicity": t["periodicity"],
                "series_count": len(t["series"]), "source": "series_index", "note": NOTE, "variables": variables}

    def select(self, table_id: str, filters: dict[str, list[str | int]]) -> tuple[dict, list[dict], dict]:
        """The series of a table that match {variable: [values]}, and the filters as applied."""
        from faroine.ine import _match_group, _match_value

        t = self.table(table_id)
        per_var = dict(self.variable_values(t))
        groups = [{"Id": i, "Nombre": var} for i, var in enumerate(t["variables"])]
        wanted_by_var: dict[str, set[str]] = {}
        applied: dict[str, list[str]] = {}
        for key, wanted in filters.items():
            var = _match_group(groups, key)["Nombre"]
            for w in [wanted] if isinstance(wanted, (str, int)) else wanted:
                v = _match_value(per_var[var], w, var)
                wanted_by_var.setdefault(var, set()).add(v["Nombre"])
                applied.setdefault(var, []).append(v["Nombre"])
        chosen = [s for s in t["series"]
                  if all(s["variables"][var][0] in names for var, names in wanted_by_var.items())]
        return t, chosen, applied
