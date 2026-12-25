FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY hold_the_line ./hold_the_line
RUN uv sync --frozen --no-dev
RUN useradd -m app
USER app
ENV HOST=0.0.0.0
EXPOSE 8080
CMD [".venv/bin/hold-the-line"]
