"""Offline tests: INE's API is replaced by respx fixtures shaped like its real answers."""

import json

import httpx
import pytest
import respx
from mcp import Client

from faroine import server
from faroine.ine import BASE_URL, IneClient, IneError, normalize

OPERATIONS = [
    {"Id": 293, "Cod_IOE": "30308", "Codigo": "EPA", "Nombre": "Encuesta de Población Activa (EPA)",
     "Descripcion": "Datos trimestrales sobre el mercado laboral: ocupados, parados."},
    {"Id": 25, "Cod_IOE": "30138", "Codigo": "IPC", "Nombre": "Índice de Precios de Consumo (IPC)",
     "Descripcion": "Evolución de los precios de consumo."},
    # listed by INE, but no tables in the API yet
    {"Id": 233, "Cod_IOE": "54009", "Codigo": "ENSE", "Nombre": "Encuesta Nacional de Salud (ENSE)",
     "Descripcion": "Estado de salud de la población."},
    {"Id": 49, "Cod_IOE": "", "Codigo": "APEL", "Nombre": "Distribución de Apellidos", "Descripcion": ""},
    # same subject, with tables
    {"Id": 300, "Cod_IOE": "30417", "Codigo": "ECM", "Nombre": "Defunciones según la Causa de Muerte",
     "Descripcion": "Mortalidad y salud de la población."},
]
GROUPS = [{"Id": 1, "Nombre": "Sexo"}, {"Id": 2, "Nombre": "Comunidades y Ciudades Autónomas"}]
VALUES = {
    1: [{"Id": 10, "FK_Variable": 18, "Nombre": "Ambos sexos", "Codigo": ""},
        {"Id": 11, "FK_Variable": 18, "Nombre": "Hombres", "Codigo": "1"},
        {"Id": 12, "FK_Variable": 18, "Nombre": "Mujeres", "Codigo": "6"}],
    2: [{"Id": 16473, "FK_Variable": 349, "Nombre": "Total Nacional", "Codigo": "00"},
        {"Id": 8997, "FK_Variable": 70, "Nombre": "Andalucía", "Codigo": "01"},
        {"Id": 9005, "FK_Variable": 70, "Nombre": "Castilla y León", "Codigo": "07"},
        {"Id": 9006, "FK_Variable": 70, "Nombre": "Castilla - La Mancha", "Codigo": "08"},
        {"Id": 9010, "FK_Variable": 70, "Nombre": "Murcia, Región de", "Codigo": "14"}],
}


def series(code, name, values):
    return {
        "COD": code, "Nombre": name + ". ", "T3_Unidad": "Tasas", "T3_Escala": " ",
        "Data": [{"Fecha": f"{y}-{m:02d}-01T00:00:00.000+01:00", "T3_TipoDato": "Definitivo",
                  "T3_Periodo": f"T{(m - 1) // 3 + 1}", "Anyo": y, "Valor": v} for y, m, v in values],
    }


@pytest.fixture
def ine():
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as mock:
        mock.get("/OPERACIONES_DISPONIBLES").respond(json=OPERATIONS)
        mock.get("/TABLAS_OPERACION/293").respond(json=[
            {"Id": 14506, "Nombre": "Tasas de paro por sexo y comunidad autónoma", "Anyo_Periodo_ini": "2002"},
            {"Id": 4247, "Nombre": "Ocupados por sexo", "Anyo_Periodo_ini": "2002"},
        ])
        mock.get("/TABLAS_OPERACION/25").respond(json=[{"Id": 50902, "Nombre": "Índices nacionales"}])
        mock.get("/TABLAS_OPERACION/233").respond(json=[])
        mock.get("/TABLAS_OPERACION/49").respond(json=[])
        mock.get("/TABLAS_OPERACION/300").respond(json=[{"Id": 7947, "Nombre": "Defunciones por causas"}])
        mock.get("/GRUPOS_TABLA/14506").respond(json=GROUPS)
        mock.get("/GRUPOS_TABLA/1").respond(text=" <html>404</html>")
        for gid, vals in VALUES.items():
            mock.get(f"/VALORES_GRUPOSTABLA/14506/{gid}").respond(json=vals)

        def data(request):
            tvs = request.url.params.get_list("tv")
            region = {"70:9010": "Murcia, Región de", "70:8997": "Andalucía"}.get(
                next((t for t in tvs if t.startswith("70:")), ""), "Total Nacional")
            sex = {"18:11": "Hombres", "18:12": "Mujeres"}.get(next((t for t in tvs if t.startswith("18:")), ""), "Ambos sexos")
            code = f"EPA{abs(hash((region, sex))) % 1000}"
            # INE returns newest first
            return httpx.Response(200, json=[series(code, f"Tasa de paro. {sex}. {region}",
                                                    [(2026, 7, 9.58), (2026, 4, 9.49)])])

        mock.get("/DATOS_TABLA/14506").mock(side_effect=data)
        mock.get("/DATOS_SERIE/IPC251852").respond(json=series("IPC251852", "Nacional. Índice general", [(2025, 12, 119.9)]))
        yield mock


@pytest.fixture
async def client(ine):
    c = IneClient()
    yield c
    await c.aclose()


def test_normalize():
    assert normalize("  Índice  de PRECIOS ") == "indice de precios"


async def test_find_operations_ranks_code_first(client):
    found = await client.find_operations("ipc precios")
    assert found[0]["code"] == "IPC"
    assert [o["code"] for o in await client.find_operations("parados")] == ["EPA"]
    with pytest.raises(IneError):
        await client.find_operations("a")


async def test_search_marks_operations_without_tables(client):
    found = {o["code"]: o["has_tables"] for o in await client.find_operations("salud")}
    assert found == {"ENSE": False, "ECM": True}


async def test_empty_operation_is_explained_with_related_ones(client):
    res = await client.tables("ENSE")
    assert res["total"] == 0 and res["tables"] == []
    assert "does not publish its tables" in res["note"]
    assert res["search_url"].endswith("searchString=Encuesta+Nacional+de+Salud+%28ENSE%29")
    assert [o["code"] for o in res["related_operations"]] == ["ECM"]
    # nothing related with tables: an empty list, not an error
    assert (await client.tables("APEL"))["related_operations"] == []


async def test_list_tables_by_code_and_filter(client):
    res = await client.tables("epa", query="paro comunidad")
    assert res["total"] == 1 and res["tables"][0]["table_id"] == 14506
    with pytest.raises(IneError, match="find_operations"):
        await client.tables("NOPE")


async def test_describe_table_filters_values(client):
    res = await client.describe_table(14506, value_query="castilla")
    regions = res["variables"][1]
    assert regions["total_values"] == 5
    assert [v["name"] for v in regions["values"]] == ["Castilla y León", "Castilla - La Mancha"]


async def test_filters_by_name_partial_code_and_id(client):
    combos, applied = await client.resolve_filters(14506, {"sexo": ["hombre"], "Comunidades": ["14", 8997]})
    assert combos == [["18:11", "70:9010"], ["18:11", "70:8997"]]
    assert applied == {"Sexo": ["Hombres"], "Comunidades y Ciudades Autónomas": ["Murcia, Región de", "Andalucía"]}


async def test_ambiguous_and_unknown_names_list_options(client):
    with pytest.raises(IneError, match="several values.*Castilla y León"):
        await client.resolve_filters(14506, {"Comunidades": ["Castilla"]})
    with pytest.raises(IneError, match="No variable 'Edad'.*'Sexo'"):
        await client.resolve_filters(14506, {"Edad": ["Total"]})
    with pytest.raises(IneError, match="No value 'Lugo'"):
        await client.resolve_filters(14506, {"Comunidades": ["Lugo"]})


async def test_table_data_merges_requests_and_sorts_oldest_first(client, ine):
    res = await client.table_data(14506, {"Sexo": ["Mujeres"], "Comunidades": ["Murcia", "Andalucía"]}, last=2)
    calls = [c.request.url for c in ine.calls if "DATOS_TABLA" in c.request.url.path]
    assert len(calls) == 2
    assert all(u.params["nult"] == "2" and u.params["tip"] == "A" for u in calls)
    assert res["series_count"] == 2
    s = res["series"][0]
    assert [p["period"] for p in s["data"]] == ["2026T2", "2026T3"]
    assert s["unit"] == "Tasas" and s["name"].endswith("Murcia, Región de")
    assert res["url"].endswith("t=14506")


async def test_too_many_combinations_refused(client):
    combos, _ = await client.resolve_filters(14506, {"Sexo": [10, 11, 12], "Comunidades": [16473, 8997, 9005, 9006, 9010]})
    assert len(combos) == 15
    from faroine import ine as ine_mod
    old, ine_mod.MAX_COMBINATIONS = ine_mod.MAX_COMBINATIONS, 4
    try:
        with pytest.raises(IneError, match="15 requests"):
            await client.resolve_filters(14506, {"Sexo": [10, 11, 12], "Comunidades": [16473, 8997, 9005, 9006, 9010]})
    finally:
        ine_mod.MAX_COMBINATIONS = old


async def test_series_dates(client, ine):
    res = await client.series_data("ipc251852", last=None, date_from="2025", date_to="2025-12")
    assert ine.calls.last.request.url.params["date"] == "20250101:20251201"
    assert res["series_code"] == "IPC251852"
    with pytest.raises(IneError, match="YYYY"):
        await client.series_data("IPC251852", date_from="dec 2025")


async def test_html_404_becomes_clear_error(client):
    with pytest.raises(IneError, match="no variables|nothing at"):
        await client.describe_table(1)


async def test_tools_over_mcp(ine, monkeypatch):
    monkeypatch.setattr(server, "_client", IneClient())
    async with Client(server.mcp) as c:
        names = {t.name for t in (await c.list_tools()).tools}
        assert names == {"find_operations", "list_tables", "describe_table", "get_table_data", "get_series"}
        ok = await c.call_tool("get_table_data", {"table_id": 14506, "filters": {"Sexo": ["Hombres"]}, "last": 2})
        assert not ok.is_error
        assert json.loads(ok.content[0].text)["filters"] == {"Sexo": ["Hombres"]}
        bad = await c.call_tool("list_tables", {"operation": "NOPE"})
        assert bad.is_error and "find_operations" in bad.content[0].text


def test_period_labels():
    from faroine.ine import _period_label
    assert _period_label({"Anyo": 2026, "T3_Periodo": "M11"}, "2026-11-01T00:00") == "2026M11"
    assert _period_label({"Anyo": 2026, "T3_Periodo": "T3"}, "2026-07-01T00:00") == "2026T3"
    assert _period_label({"Anyo": 2025, "T3_Periodo": ""}, "2025-01-01T00:00") == "2025"
    assert _period_label({"Anyo": 2002, "T3_Periodo": "1 de enero de"}, "2002-01-01T00:00") == "2002-01-01"


async def test_slow_table_list_does_not_hold_up_search(client, monkeypatch):
    import asyncio
    from faroine import ine

    monkeypatch.setattr(ine, "MARK_TABLES_WAIT", 0.05)
    real = client._table_count
    slow_once = {293}  # EPA's list takes ~20 s at INE the first time; then it is cached

    async def slow(op_id):
        if op_id in slow_once:
            slow_once.discard(op_id)
            await asyncio.sleep(0.3)
        return await real(op_id)

    monkeypatch.setattr(client, "_table_count", slow)
    first = await client.find_operations("parados")
    assert first[0]["code"] == "EPA" and "has_tables" not in first[0]  # not known yet: left out, not guessed
    await asyncio.sleep(0.4)  # the list kept loading in the background
    assert (await client.find_operations("parados"))[0]["has_tables"] is True


async def test_warm_tables_counts_empty_operations(client):
    assert await client.warm_tables() == 2  # ENSE and APEL
