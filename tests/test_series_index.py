"""The series index: tables FaroINE assembles from INE series for operations without tables."""

import datetime as dt
import json

import httpx
import pytest
import respx
from mcp import Client

from faroine import server
from faroine.ine import BASE_URL, IneClient, IneError
from faroine.series_index import (SeriesIndex, build, content_hash, group_series, is_series_table,
                                  needs_labels, series_variables, stored_hash, write)

VARIABLE_NAMES = {3: "Tipo de dato", 18: "Sexo", 70: "Comunidades y Ciudades Autónomas",
                  349: "Total Nacional", 823: "Indicador (últimos datos)"}
PERIODICITY = {12: "Anual", 1: "Mensual"}
ENSE = {"Id": 233, "Codigo": "ENSE", "Nombre": "Encuesta Nacional de Salud (ENSE)"}


def val(var, vid, name, code=None):
    return {"FK_Variable": var, "Id": vid, "Nombre": name, "Codigo": code}


def ense_series():
    """Shaped like INE's: indicator x region series, national ones tagged 'Total Nacional', two flat ones."""
    out = []
    for code, region in (("DCS1", val(349, 16473, "Total Nacional", "00")), ("DCS2", val(70, 8997, "Andalucía", "01")),
                         ("DCS3", val(70, 9010, "Murcia, Región de", "14"))):
        for k, ind in enumerate(("Obesidad entre 2 y 17 años", "Personas fumadoras")):
            vals = [region, val(823, 500 + k, ind), val(3, 72, "Dato base")]
            out.append({"code": f"{code}{k}", "name": f"{region['Nombre']}. {ind}. Dato base", "periodicity_id": 12,
                        "variables": series_variables("", vals, VARIABLE_NAMES)})
    for code, name in (("DCS90", "Valor absoluto - Personas que han visitado al médico"),
                       ("DCS91", "Valor relativo - Personas con salud buena o muy buena")):
        out.append({"code": code, "name": name, "periodicity_id": 12,
                    "variables": series_variables(name, [], VARIABLE_NAMES)})
    return out


def test_territory_merged_and_flat_series_become_indicators():
    tables = group_series(ENSE, ense_series(), PERIODICITY)
    assert [t["table_id"] for t in tables] == ["S233-1", "S233-2"]
    big, flat = tables
    assert big["variables"] == ["Indicador (últimos datos)", "Territorio"]  # 'Tipo de dato' has one value: dropped
    assert big["name"] == "Encuesta Nacional de Salud (ENSE): Indicador (últimos datos) × Territorio (anual)"
    assert len(big["series"]) == 6
    assert flat["variables"] == ["Indicador"]
    assert flat["series"][0]["variables"]["Indicador"][0] == "Valor absoluto - Personas que han visitado al médico"


def test_same_named_series_are_told_apart_by_unit_and_years():
    def same(*codes):
        return [{"code": c, "name": "Gastos internos en I+D. Valor", "periodicity_id": 12,
                 "variables": {"Indicador": ["Gastos internos en I+D. Valor", None, None]}} for c in codes]

    assert needs_labels(same("DCC18", "DCC367")) == ["DCC18", "DCC367"]
    (t,) = group_series(ENSE, same("DCC18", "DCC367"),
                        PERIODICITY, {"DCC18": "Euros · 2018–2020", "DCC367": "Euros · 2023–2025"})
    assert t["variables"] == ["Unidad y periodo"]  # 'Indicador' has one value: dropped
    assert [s["variables"]["Unidad y periodo"][0] for s in t["series"]] == ["Euros · 2018–2020", "Euros · 2023–2025"]
    (t,) = group_series(ENSE, same("A1", "A2", "A3"), PERIODICITY,
                        {"A1": "Euros · 2025", "A2": "Euros · 2025", "A3": "Euros · 2021–2025"})
    assert [s["variables"]["Unidad y periodo"][0] for s in t["series"]] == [
        "Euros · 2025 (A1)", "Euros · 2025 (A2)", "Euros · 2021–2025"]  # only the clashing ones get the code
    assert needs_labels(ense_series()) == []


def test_one_off_series_with_constant_variables_become_an_indicator():
    many = [{"FK_Variable": 900 + i, "Id": i, "Nombre": "Total"} for i in range(5)]
    (t,) = group_series(ENSE, [{"code": "ODS1", "name": "ODS - 3.4.1 Mortalidad", "periodicity_id": 12,
                                "variables": series_variables("", many, {})}], PERIODICITY)
    assert t["variables"] == ["Indicador"] and t["series"][0]["variables"] == {"Indicador": ["ODS - 3.4.1 Mortalidad", None, None]}


def test_write_and_load(tmp_path):
    path = str(tmp_path / "index.sqlite")
    tables = group_series(ENSE, ense_series(), PERIODICITY)
    write(tables, path, "2026-12-20T00:00:00+00:00")
    assert stored_hash(path) == content_hash(tables)
    index = SeriesIndex.load(path)
    assert index.built_at == "2026-12-20T00:00:00+00:00"
    assert [t["table_id"] for t in index.tables_for(233)] == ["S233-1", "S233-2"]
    assert content_hash(list(index._tables.values())) == content_hash(tables)  # same content after a round trip
    assert not SeriesIndex.load(str(tmp_path / "missing.sqlite"))
    assert is_series_table("s233-1") and not is_series_table(14506) and not is_series_table("14506")


# -- serving through the client and the tools ----------------------------------------------


def ine_series(code, name, year, value):
    return {"COD": code, "Nombre": name, "T3_Unidad": "Porcentaje", "T3_Escala": " ",
            "Data": [{"Fecha": f"{year}-01-01T00:00:00.000+01:00", "T3_TipoDato": "Definitivo",
                      "T3_Periodo": "A", "Anyo": year, "Valor": value}]}


OPERATIONS = [{"Id": 233, "Cod_IOE": "54009", "Codigo": "ENSE", "Nombre": "Encuesta Nacional de Salud (ENSE)",
               "Descripcion": "Estado de salud de la población."},
              {"Id": 300, "Cod_IOE": "30417", "Codigo": "ECM", "Nombre": "Defunciones según la Causa de Muerte",
               "Descripcion": "Mortalidad y salud de la población."}]


@pytest.fixture
def index(tmp_path):
    tables = group_series(ENSE, ense_series(), PERIODICITY)
    # an index entry for an operation that does have INE tables: INE's must win
    tables += group_series({"Id": 300, "Nombre": "ECM"}, [{"code": "X1", "name": "x", "periodicity_id": 12,
                                                           "variables": {"Indicador": ["x", None, None]}}], PERIODICITY)
    path = str(tmp_path / "index.sqlite")
    write(tables, path, "2026-12-20T00:00:00+00:00")
    return SeriesIndex.load(path)


@pytest.fixture
def ine():
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as mock:
        mock.get("/OPERACIONES_DISPONIBLES").respond(json=OPERATIONS)
        mock.get("/TABLAS_OPERACION/233").respond(json=[])
        mock.get("/TABLAS_OPERACION/300").respond(json=[{"Id": 7947, "Nombre": "Defunciones por causas"}])
        mock.get(url__regex=r".*/DATOS_SERIE/(?P<code>\w+).*").mock(
            side_effect=lambda request, code: httpx.Response(200, json=ine_series(code, f"Serie {code}", 2025, 12.5)))
        yield mock


@pytest.fixture
async def client(ine, index):
    c = IneClient(series_index=index)
    yield c
    await c.aclose()


async def test_operations_without_tables_offer_series_tables(client):
    found = {o["code"]: o for o in await client.find_operations("salud")}
    assert found["ENSE"]["has_tables"] is False and found["ENSE"]["series_tables"] == 2
    assert "series_tables" not in found["ECM"]
    listed = await client.tables("ENSE")
    assert listed["source"] == "series_index" and "FaroINE" in listed["note"]
    assert [t["table_id"] for t in listed["tables"]] == ["S233-1", "S233-2"]
    assert [t["table_id"] for t in (await client.tables("ENSE", query="territorio"))["tables"]] == ["S233-1"]
    # INE's own tables win as soon as they exist
    assert [t["table_id"] for t in (await client.tables("ECM"))["tables"]] == [7947]


async def test_describe_and_get_series_table(client, ine):
    desc = await client.describe_table("S233-1", value_query="murcia")
    terr = next(v for v in desc["variables"] if v["variable"] == "Territorio")
    assert terr["total_values"] == 3 and [v["name"] for v in terr["values"]] == ["Murcia, Región de"]

    got = await client.table_data("s233-1", {"Indicador": ["Obesidad"], "Territorio": ["Murcia", "Total Nacional"]},
                                  last=1)
    assert got["filters"] == {"Indicador (últimos datos)": ["Obesidad entre 2 y 17 años"],
                              "Territorio": ["Murcia, Región de", "Total Nacional"]}
    assert sorted(s["series_code"] for s in got["series"]) == ["DCS10", "DCS30"]
    assert got["series"][0]["url"].startswith("https://www.ine.es/consul/serie.do?s=")
    assert all(dict(r.request.url.params).get("nult") == "1" for r in ine.calls if "DATOS_SERIE" in str(r.request.url))

    with pytest.raises(IneError, match="Its variables are"):
        await client.table_data("S233-1", {"Provincia": ["Murcia"]})
    with pytest.raises(IneError, match="No table 'S233-9'"):
        await client.describe_table("S233-9")
    with pytest.raises(IneError, match="Table ids are numbers"):
        await client.describe_table("abc")


async def test_too_many_series_asks_for_filters(client, monkeypatch):
    monkeypatch.setattr("faroine.ine.MAX_SERIES_REQUESTS", 4)
    with pytest.raises(IneError, match="select 6 series.*'Territorio' \\(3 values\\)"):
        await client.table_data("S233-1")


async def test_series_table_over_mcp(ine, index, monkeypatch):
    monkeypatch.setattr(server, "_client", IneClient(series_index=index))
    async with Client(server.mcp) as c:
        ok = await c.call_tool("get_table_data", {"table_id": "S233-2", "last": 1})
        assert not ok.is_error
        assert json.loads(ok.content[0].text)["series_count"] == 2
        assert not (await c.call_tool("describe_table", {"table_id": "S233-1"})).is_error


# -- building from INE's API ----------------------------------------------------------------


async def test_build_keeps_operations_with_recent_figures():
    ops = [{"Id": 233, "Codigo": "ENSE", "Nombre": "Encuesta Nacional de Salud"},
           {"Id": 20, "Codigo": "CNTR2000", "Nombre": "Contabilidad Nacional Trimestral. Base 2000"},
           {"Id": 16, "Codigo": "TNOM", "Nombre": "Distribución de Nombres"},
           {"Id": 25, "Codigo": "IPC", "Nombre": "Índice de Precios de Consumo"}]
    listed = {233: [{"COD": "DCS1", "Nombre": "Andalucía. Obesidad. Dato base", "FK_Periodicidad": 12},
                    {"COD": "DCS9", "Nombre": "Personas fumadoras", "FK_Periodicidad": 12}],
              20: [{"COD": "CNTR1", "Nombre": "PIB", "FK_Periodicidad": 3}],
              16: [{"COD": f"TNOM{i}", "Nombre": "n", "FK_Periodicidad": 12} for i in range(10_000)]}
    year = {"DCS1": 2025, "DCS9": 2024, "CNTR1": 2011}
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as mock:
        mock.get("/OPERACIONES_DISPONIBLES").respond(json=ops)
        mock.get("/VARIABLES").respond(json=[{"Id": k, "Nombre": v} for k, v in VARIABLE_NAMES.items()])
        mock.get("/PERIODICIDADES").respond(json=[{"Id": 12, "Nombre": "Anual"}, {"Id": 3, "Nombre": "Trimestral"}])
        mock.get(url__regex=r".*/TABLAS_OPERACION/(?P<op>\d+)$").mock(
            side_effect=lambda request, op: httpx.Response(200, json=[{"Id": 1}] if op == "25" else []))
        mock.get(url__regex=r".*/SERIES_OPERACION/(?P<op>\d+).*").mock(
            side_effect=lambda request, op: httpx.Response(200, json=listed.get(int(op), [])))
        mock.get(url__regex=r".*/DATOS_SERIE/(?P<code>\w+).*").mock(
            side_effect=lambda request, code: httpx.Response(200, json=ine_series(code, code, year[code], 1)))
        mock.get("/VALORES_SERIE/DCS1").respond(json=[val(70, 8997, "Andalucía"), val(823, 1, "Obesidad"),
                                                      val(3, 72, "Dato base")])
        mock.get("/VALORES_SERIE/DCS9").respond(json=[])
        c = IneClient()
        try:
            tables, report = await build(c, today=dt.date(2026, 12, 20), log=lambda *a: None)
        finally:
            await c.aclose()
    assert report.included == {233: "Encuesta Nacional de Salud"}
    assert report.skipped == {16: "too many series to index (10,000 or more)", 20: "no figures since 2011"}
    assert [t["table_id"] for t in tables] == ["S233-1", "S233-2"]
    assert report.series == 2
