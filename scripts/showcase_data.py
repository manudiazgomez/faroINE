"""Embed a fresh copy of the "Datos reales" figures in web/index.html.

The page shows this copy at once, and asks the server's /api/showcase for newer figures
when the copy is older than today. Running this before each deploy keeps that first
paint current:

    .venv/bin/python scripts/showcase_data.py
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from faroine.ine import IneClient
from faroine.showcase import build_showcase

PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"
START = "<!-- SHOWCASE-DATA:START -->"
END = "<!-- SHOWCASE-DATA:END -->"


async def main() -> None:
    client = IneClient()
    try:
        data = await build_showcase(client)
    finally:
        await client.aclose()
    block = f'{START}\n  <script type="application/json" id="showcase-data">{json.dumps(data, ensure_ascii=False)}</script>\n  {END}'
    html = PAGE.read_text(encoding="utf-8")
    html, n = re.subn(re.escape(START) + r".*?" + re.escape(END), lambda _: block, html, flags=re.S)
    if n != 1:
        raise SystemExit(f"Expected one SHOWCASE-DATA block in {PAGE}, found {n}.")
    PAGE.write_text(html, encoding="utf-8")
    p = data["pyramid"]
    print(f"Updated {PAGE.name} ({data['fetched']}): {len(data['housing']['regions'])} regions, "
          f"{len(data['cpi']['points'])} CPI months, {len(data['unemployment']['series'])} jobless series, "
          f"pyramid {p['years'][0]}-{p['years'][-1]}, {len(data['provinces']['provinces'])} provinces.")


if __name__ == "__main__":
    asyncio.run(main())
