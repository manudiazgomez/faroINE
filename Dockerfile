FROM python:3.12-slim

WORKDIR /app

# CA certificates for HTTPS requests to INE's API; tzdata for the Europe/Madrid day boundary
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY web/ ./web/

RUN pip install --no-cache-dir .

# One process serves the home page (/), the MCP server (/mcp) and the page's live figures
# (/api/showcase). Railway sets PORT; 8000 is the local default.
ENV FAROINE_TRANSPORT="streamable-http"
ENV FAROINE_HOST="0.0.0.0"
ENV FAROINE_WEB_DIR="/app/web"
ENV PORT="8000"

EXPOSE 8000

CMD ["faroine"]
