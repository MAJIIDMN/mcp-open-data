# Streamable HTTP server image. Desktop hosts should use `uvx mcp-open-data` (stdio) instead.
FROM python:3.13-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.13-slim-bookworm
LABEL io.modelcontextprotocol.server.name="io.github.majiidmn/mcp-open-data"
RUN useradd --create-home app
COPY --from=build --chown=app:app /app /app
USER app
ENV PATH="/app/.venv/bin:$PATH" MCPKIT_CACHE_DIR=/home/app/.cache/mcpkit
EXPOSE 8000
# 0.0.0.0 is only reachable through the published port; the Host allowlist keeps DNS-rebinding protection on.
CMD ["mcp-open-data", "--transport", "http", "--host", "0.0.0.0", "--port", "8000", \
     "--allowed-host", "localhost:*", "--allowed-host", "127.0.0.1:*"]
