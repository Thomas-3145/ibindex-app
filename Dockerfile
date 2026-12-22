FROM python:3.13-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.11.3 /uv /usr/local/bin/uv

# Dependencies change less often than the source, so they get their own layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --frozen --no-install-project

COPY .streamlit/ .streamlit/
COPY shared/ shared/
COPY app/ app/
COPY scraper/ scraper/
COPY db/ db/
RUN uv sync --no-dev --frozen

# yfinance keeps a cache in the home directory.
RUN useradd --uid 10001 --create-home app
# Numeric, so that Kubernetes can verify runAsNonRoot.
USER 10001:10001

EXPOSE 8501

CMD [".venv/bin/streamlit", "run", "app/main.py", "--server.port=8501", "--server.address=0.0.0.0"]
