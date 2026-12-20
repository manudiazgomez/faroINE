# FaroINE

**FaroINE: ilumina los datos del INE. Proyecto independiente.**

FaroINE is an independent [MCP](https://modelcontextprotocol.io) server for the public
statistics of Spain's INE (Instituto Nacional de Estadística). It is **not affiliated
with, endorsed by or connected to INE**. All data comes from INE's public JSON API;
each result names INE as the source and links to the INE table or series.

## How it differs from INE's own server

- **Fewer calls.** No fixed five-step order: three calls usually answer a question,
  one if you know the series code.
- **Filters by name.** Write `{"Sexo": ["Mujeres"], "Comunidades y Ciudades Autónomas": ["Murcia"]}`
  instead of internal `variable:value` ids. Misspelt names return the valid options.
- **Several values at once.** Ask for several regions in one call; FaroINE makes the
  requests INE's API needs and merges them.
- **Date ranges or last N periods**, sorted oldest to newest.
- **Tables for operations INE has no tables for yet.** Many operations INE lists as
  "coming soon" already publish their data as individual series. FaroINE indexes those
  series and groups them into tables (ids like `S233-1`), so they work with
  `describe_table` and `get_table_data` like any other. The figures are fetched live from
  INE and cited as INE series; once INE publishes its own tables, FaroINE uses those.

## Series index

`src/faroine/data/series_index.sqlite` holds the codes, names and variables of those
series, never their figures. A GitHub Action ([series-index.yml](.github/workflows/series-index.yml))
rebuilds it on the 1st of every month and commits it only if INE's series changed, which
redeploys the server. To rebuild it by hand (about 10 minutes):

```bash
.venv/bin/python scripts/build_series_index.py
```

It indexes operations without tables whose series have figures from the last 10 years,
and leaves out operations with 10,000 series or more (first names and surnames).

## Tools

| Tool | What it does |
| --- | --- |
| `find_operations` | Search operations (EPA, IPC, PIB…) by name, code or description. |
| `list_tables` | List an operation's tables, optionally filtered by words. |
| `describe_table` | A table's variables and values, in one call. |
| `get_table_data` | Figures from a table, filtered by plain names. |
| `get_series` | One series by its INE code. |

All tools are read-only.

## Run locally

Requires Python 3.11+.

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
```

```bash
claude mcp add faroine -- /absolute/path/to/faroine-mcp/.venv/bin/faroine
```

Streamable HTTP (for hosting):

```bash
.venv/bin/faroine --transport streamable-http --host 0.0.0.0 --port 8000
```

## Tests

```bash
.venv/bin/pip install pytest pytest-asyncio respx && .venv/bin/pytest
```

`.venv/bin/pytest -m live` also runs the tests that call INE's real API.

## Home page

The public page lives in [web/](web/): `index.html` (TogaMCP's design system) and
`lab.js`, the "Datos reales" showcase (a WebGL2 lighthouse beam over SVG charts).

The page carries a copy of real INE figures, so it draws at once. When that copy is older
than today (Madrid time), it asks the server's `/api/showcase` for newer figures and redraws
(INE's API sends no CORS headers, so the browser cannot ask INE itself). The server builds
them from INE once a day: the first build takes about 15 s and starts when the server boots;
after that a stale copy is answered at once and refreshed in the background. If INE is down,
the last good copy is served; if the server cannot answer, the page keeps its own copy.

Refresh the embedded copy before a deploy, so first paint is current:

```bash
.venv/bin/python scripts/showcase_data.py
```

Preview the page alone with `python3 -m http.server 8411 --directory web`, or with the
whole server (page, `/mcp` and `/api/showcase`) with
`FAROINE_TRANSPORT=streamable-http PORT=8412 .venv/bin/faroine`.
Add `?motion` to the URL to see the animation when the system has "reduce motion" on.

## Deploy on Railway

The [Dockerfile](Dockerfile) runs one process that serves `/` (home page), `/mcp` (MCP over
Streamable HTTP) and `/api/showcase`. Railway builds it as it is and sets `PORT`.

1. New project from this repository; Railway detects the Dockerfile.
2. Settings → Networking: generate a domain, then add `faroine.es` as a custom domain and
   create the DNS records Railway shows.
3. Optional health check path: `/` (it also starts the day's figures if they are missing).

| Variable | Default in the image | What it does |
| --- | --- | --- |
| `PORT` | set by Railway | Port to listen on |
| `FAROINE_TRANSPORT` | `streamable-http` | `stdio` for local clients |
| `FAROINE_HOST` | `0.0.0.0` | Interface to bind |
| `FAROINE_WEB_DIR` | `/app/web` | Folder with the home page |
| `FAROINE_PUBLIC_URL` | `https://faroine.es` | Address used in `sitemap.xml` and `robots.txt` |

## Data source

Source: INE, Instituto Nacional de Estadística (https://www.ine.es).
