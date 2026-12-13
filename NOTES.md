# FaroINE: research notes

Checked on 13 December 2026, continuing the handoff in `~/Downloads/faroine.md`.

## INE's official server (es-ine/mcp)

- Repository: https://github.com/es-ine/mcp. Licence EUPL-1.2, about 305 stars.
  Only two commits (26 and 27 Nov 2026); nothing pushed since.
- **The hosted endpoint is not live yet.** The README still says "Available soon"
  for the remote server, and press reports from 30 Nov say the same.
- Transports: stdio (default) and Streamable HTTP. No authentication. Read-only.
- Catalogue: 166 operations, 110 with tables today.
- Five tools that must be called in order; the server returns `BLOCKED` for a
  skipped step or an identifier it never returned:
  1. `ine_select_operation`
  2. `ine_select_multiple_tables`
  3. `ine_select_multiple_table_groups`
  4. `ine_select_multiple_values`
  5. `ine_select_multiple_table_data` (filters by `tv` pairs and period)
- Each result carries the operation, the table, its public URL and the filters.
- Gaps we could fill: no hosted server, at least five round trips per question,
  no series-code shortcut, no charts, no comparisons between regions, no inflation
  adjustment, no other data sources.

## Other INE MCP packages

| Package | Licence | Approach |
| --- | --- | --- |
| `mcp-ine` 0.3.0 (Sofias-ai/mcp-ine) | MIT | 33 tools mirroring the INE API: operations, tables, series, variables, latest data, Censo 2021. Broad but leaves tool choice to the model. |
| `ine-mcp` 0.1.3 | not stated | Smaller wrapper with economic and demographic queries, run with `uvx ine_mcp`. |
| manalejandro/mcp-ine | not checked | Node.js, JSON-RPC over HTTP and SSE (listed on LobeHub). |

None of them offers a public hosted endpoint, charts or cross-source analysis, as far
as their READMEs say.

## EUPL-1.2: what reusing INE's code would mean

- Copyleft: a derivative work must stay under EUPL-1.2 or one of the licences in its
  appendix (GPL-2.0/3.0, AGPL-3.0, MPL-2.0, LGPL, EPL, CeCILL, OSL 3.0, CC BY-SA 3.0,
  among others), and keep INE's copyright notices.
- Online use counts: the EUPL treats making the work available over a network as
  "communication", so running a modified copy as a hosted server obliges us to
  publish its source code.
- Options: (a) write FaroINE from scratch against INE's public JSON API (the API's
  data terms apply, but no copyleft); or (b) fork and publish FaroINE under EUPL-1.2.
  Reading their code for ideas is fine; copying it ties us to (b).
- MIT code from `mcp-ine` can be reused with its notice kept.
- **Decided (13 Dec 2026): option (a).** FaroINE is written from scratch against INE's
  public JSON API. Do not copy code from es-ine/mcp.

## Domain and trademark

- **Decided (13 Dec 2026):** the brand name is FaroINE (earlier FaroMCP, then FaroineMCP)
  and the server address is https://faroine.es/mcp. Python package and command: `faroine`.
- `faroine.es`: no DNS records (no NS, no SOA, no A) on 13 Dec 2026, so it is probably
  unregistered. The .es whois could not confirm it from here; check at
  https://www.dominios.es before buying. (`faromcp.es`, the earlier choice, had none either.)
- Trademarks at the OEPM: not checked. It needs a manual search in the OEPM's Localizador
  de marcas (https://consultas2.oepm.es/LocalizadorWeb/), classes 9, 35, 38 and 42, for
  "Faroine" and "FaroINE". "Faro" alone is a common word and likely registered by others.

## Sources

- https://github.com/es-ine/mcp
- https://www.que.es/2026/11/30/ine-servidor-mcp-agentes-ia/
- https://wwwhatsnew.com/2026/11/30/ine-conector-mcp-oficial-agentes-ia-estadisticas/
- https://pypi.org/project/mcp-ine/
- https://pypi.org/project/ine-mcp/
