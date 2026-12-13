"""Calls INE's real API. Run with: pytest -m live"""

import pytest

from faroine.ine import IneClient

pytestmark = pytest.mark.live


async def test_unemployment_men_murcia():
    c = IneClient()
    try:
        ops = await c.find_operations("EPA")
        assert ops[0]["code"] == "EPA"
        res = await c.table_data(14506, {"Sexo": ["Hombres"], "Comunidades": ["Murcia"], "Edad": ["Total"]}, last=4)
        assert res["series_count"] == 1
        data = res["series"][0]["data"]
        assert len(data) == 4 and all(isinstance(p["value"], float) for p in data)
    finally:
        await c.aclose()
