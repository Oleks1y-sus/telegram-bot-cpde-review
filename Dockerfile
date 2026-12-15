FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Для PostgreSQL на AWS; для SQLite цей рядок не потрібен
RUN pip install "psycopg[binary]"

COPY app ./app

RUN useradd --create-home --shell /bin/bash bot && \
    mkdir -p /app/data/uploads && chown -R bot:bot /app
USER bot

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3).status==200 else 1)"

CMD ["python", "-m", "app.main"]
