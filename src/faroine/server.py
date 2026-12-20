"""FaroINE server: INE statistics for AI assistants, in fewer steps.

Independent project, not affiliated with INE. Data source: INE (www.ine.es).
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import functools
import os
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response

from faroine.ine import IneClient, IneError
from faroine.showcase import ShowcaseCache, build_showcase

INSTRUCTIONS = """\
FaroINE answers questions with official statistics from Spain's INE (Instituto Nacional
de Estadística). It is an independent project, not affiliated with INE.

Usual path, often three calls:
1. find_operations: find the statistical operation (EPA, IPC, PIB, padrón…).
2. list_tables: pick a table of that operation.
3. get_table_data with filters written as plain names, e.g.
   {"Comunidades y Ciudades Autónomas": ["Madrid", "Cataluña"], "Sexo": ["Hombres"]}.
   If a name does not match, the error lists the valid ones; describe_table shows them all.
If you already know a series code (e.g. IPC251852), call get_series directly.
INE lists some operations before it publishes their tables: find_operations marks them with
has_tables: false. For many of them FaroINE assembles tables from INE's official series
(series_tables: n, table ids like 'S233-1'); they work the same way in describe_table and
get_table_data, fetch each series live from INE, and should be cited as INE series. For the
rest, list_tables explains why and suggests related operations that have data.

Labels are in Spanish, as INE publishes them. Cite INE as the source and give the table
or series URL included in every result.
"""

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True, idempotentHint=True)

mcp = MCPServer(
    name="FaroINE",
    title="FaroINE: ilumina los datos del INE",
    instructions=INSTRUCTIONS,
    version="0.1.0",
)

_client: IneClient | None = None


def client() -> IneClient:
    global _client
    if _client is None:
        _client = IneClient()
    return _client


def _tool_errors(fn):
    """Show IneError to the model as a tool error it can act on."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except IneError as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


Last = Annotated[
    int | None,
    Field(description="Number of most recent periods to return (1-1000). Ignored if a date is given.", ge=1, le=1000),
]
DateFrom = Annotated[str | None, Field(description="Start date: YYYY, YYYY-MM or YYYY-MM-DD.")]
DateTo = Annotated[str | None, Field(description="End date: YYYY, YYYY-MM or YYYY-MM-DD.")]


@mcp.tool(annotations=READ_ONLY)
@_tool_errors
async def find_operations(
    query: Annotated[str, Field(description="Words to search, in Spanish or an INE code: 'paro', 'precios vivienda', 'EPA'.")],
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> dict[str, Any]:
    """Search INE's catalogue of statistical operations (surveys, indices, censuses) by name, code or description.

    Each result says has_tables: operations with has_tables false are listed by INE but have no tables yet."""
    found = await client().find_operations(query, limit)
    return {"query": query, "operations": found}


@mcp.tool(annotations=READ_ONLY)
@_tool_errors
async def list_tables(
    operation: Annotated[str, Field(description="Operation id or code from find_operations, e.g. 25 or 'IPC'.")],
    query: Annotated[str | None, Field(description="Optional words that must appear in the table name.")] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 30,
) -> dict[str, Any]:
    """List the data tables of an INE operation, optionally filtered by words in their names.

    For an operation INE has no tables for yet, lists tables FaroINE assembled from INE's series
    (ids like 'S233-1'), or explains why there are none and suggests related operations."""
    return await client().tables(operation, query, limit)


@mcp.tool(annotations=READ_ONLY)
@_tool_errors
async def describe_table(
    table_id: Annotated[int | str, Field(description="Table id from list_tables: a number, or like 'S233-1'.")],
    value_query: Annotated[str | None, Field(description="Optional words to filter the values shown, e.g. 'Murcia'.")] = None,
    values_limit: Annotated[int, Field(ge=1, le=500)] = 60,
) -> dict[str, Any]:
    """Show a table's variables and their values in one call, to build filters for get_table_data."""
    return await client().describe_table(table_id, value_query, values_limit)


@mcp.tool(annotations=READ_ONLY)
@_tool_errors
async def get_table_data(
    table_id: Annotated[int | str, Field(description="Table id from list_tables: a number, or like 'S233-1'.")],
    filters: Annotated[
        dict[str, list[str | int]] | None,
        Field(
            description=(
                "Map of variable name to the values wanted, by name, id or code. "
                'Example: {"Sexo": ["Hombres", "Mujeres"], "Comunidades y Ciudades Autónomas": ["Murcia"]}. '
                "Variables left out return all their values."
            )
        ),
    ] = None,
    last: Last = 12,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    max_series: Annotated[int, Field(ge=1, le=500)] = 150,
) -> dict[str, Any]:
    """Get the figures of an INE table, filtered by plain variable and value names, with the table's URL as source."""
    return await client().table_data(table_id, filters, last, date_from, date_to, max_series)


@mcp.tool(annotations=READ_ONLY)
@_tool_errors
async def get_series(
    code: Annotated[str, Field(description="INE series code, e.g. 'IPC251852' or 'EPA815'.")],
    last: Last = 12,
    date_from: DateFrom = None,
    date_to: DateTo = None,
) -> dict[str, Any]:
    """Get one INE time series by its code, with its unit and URL."""
    return await client().series_data(code, last, date_from, date_to)


# ---------- home page and its live figures (served by the same process, as in TogaMCP) ----------

_REPO_WEB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "web"))
WEB_DIR = os.environ.get("FAROINE_WEB_DIR") or (
    _REPO_WEB_DIR if os.path.isdir(_REPO_WEB_DIR) else os.path.abspath("web"))
ASSETS = {  # path -> (file in web/, media type); logo and icons are served once they exist
    "/lab.js": ("lab.js", "text/javascript; charset=utf-8"),
    "/logo.png": ("logo.png", "image/png"),
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/favicon.png": ("favicon.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/apple-touch-icon.png": ("icon-192.png", "image/png"),
}

_showcase = ShowcaseCache(lambda: build_showcase(client()))


@mcp.custom_route("/", methods=["GET"])
async def home(request: Request) -> Response:
    path = os.path.join(WEB_DIR, "index.html")
    if os.path.exists(path):
        return FileResponse(path, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
    return HTMLResponse("<h1>FaroINE</h1><p>Servidor MCP en <code>/mcp</code></p>")


async def _asset(request: Request) -> Response:
    name, media = ASSETS[request.url.path]
    path = os.path.join(WEB_DIR, name)
    if not os.path.exists(path):
        return Response(status_code=404)
    # code changes with each deploy: browsers check it every visit (a 304 when unchanged); images keep an hour
    cache = "no-cache" if name.endswith(".js") else "public, max-age=3600"
    return FileResponse(path, media_type=media, headers={"Cache-Control": cache})


for _path in ASSETS:
    mcp.custom_route(_path, methods=["GET"])(_asset)


# ---------- search engines ----------

PUBLIC_URL = os.environ.get("FAROINE_PUBLIC_URL", "https://faroine.es").rstrip("/")


@mcp.custom_route("/ads.txt", methods=["GET"])
async def ads_txt(request: Request) -> Response:
    """Google AdSense's list of sellers authorised to show ads here."""
    path = os.path.join(WEB_DIR, "ads.txt")
    if not os.path.exists(path):
        return Response(status_code=404)
    return FileResponse(path, media_type="text/plain; charset=utf-8", headers={"Cache-Control": "public, max-age=86400"})


@mcp.custom_route("/privacidad", methods=["GET"])
@mcp.custom_route("/privacy", methods=["GET"])
async def privacy(request: Request) -> Response:
    path = os.path.join(WEB_DIR, "privacidad.html")
    if not os.path.exists(path):
        return Response(status_code=404)
    return FileResponse(path, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@mcp.custom_route("/robots.txt", methods=["GET"])
async def robots(request: Request) -> Response:
    """Crawl the page; skip the MCP endpoint and the page's data feed, which are not pages."""
    return PlainTextResponse(
        "User-agent: *\nAllow: /\nDisallow: /mcp\nDisallow: /api/\n\n"
        f"Sitemap: {PUBLIC_URL}/sitemap.xml\n",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@mcp.custom_route("/sitemap.xml", methods=["GET"])
async def sitemap(request: Request) -> Response:
    """One page. lastmod is when index.html last changed (the deploy that changed it)."""
    path = os.path.join(WEB_DIR, "index.html")
    stamp = os.path.getmtime(path) if os.path.exists(path) else None
    lastmod = (f"<lastmod>{dt.datetime.fromtimestamp(stamp, dt.timezone.utc).date().isoformat()}</lastmod>"
               if stamp else "")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
           f"  <url><loc>{PUBLIC_URL}/</loc>{lastmod}</url>\n"
           f"  <url><loc>{PUBLIC_URL}/privacidad</loc></url>\n"
           "</urlset>\n")
    return Response(xml, media_type="application/xml", headers={"Cache-Control": "public, max-age=86400"})


@mcp.custom_route("/api/showcase", methods=["GET"])
async def showcase(request: Request) -> Response:
    """Today's figures for the home page. The page calls this when its own copy is older than today."""
    data = await _showcase.get()
    if data is None:
        return JSONResponse({"error": "INE no responde; inténtalo más tarde."}, status_code=503,
                            headers={"Retry-After": "900"})
    return JSONResponse(data, headers={
        "Cache-Control": "public, max-age=900",
        "Access-Control-Allow-Origin": "*",  # public data; lets a copy of the page hosted elsewhere use it
    })


async def _keep_tables_warm() -> None:
    """Keep every operation's table list cached (they expire after 6 h), refreshing a little earlier."""
    while True:
        try:
            empty = await client().warm_tables()
            print(f"FaroINE: table lists cached; {empty} operations have no tables yet.", flush=True)
        except Exception as exc:  # INE down: try again later
            print(f"FaroINE: could not cache table lists ({exc}); retrying later.", flush=True)
        await asyncio.sleep(5.5 * 3600)


def main() -> None:
    parser = argparse.ArgumentParser(prog="faroine", description="FaroINE: ilumina los datos del INE.")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"],
                        default=os.environ.get("FAROINE_TRANSPORT", "stdio"))
    parser.add_argument("--host", default=os.environ.get("FAROINE_HOST", "127.0.0.1"))
    # Railway (like most hosts) gives the port in PORT
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", os.environ.get("FAROINE_PORT", "8000"))))
    args = parser.parse_args()
    if args.transport == "stdio":
        mcp.run("stdio")
    else:
        async def serve() -> None:
            _showcase.refresh_in_background()  # warm the page's figures while the server starts
            asyncio.get_running_loop().create_task(_keep_tables_warm())
            await mcp.run_streamable_http_async(host=args.host, port=args.port, stateless_http=True)

        asyncio.run(serve())


if __name__ == "__main__":
    main()
