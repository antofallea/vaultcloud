FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VAULTCLOUD_BASE_DIR=/app \
    VAULTCLOUD_DATA_DIR=/app/data \
    VAULTCLOUD_CONFIG_PATH=/app/config/config.json

WORKDIR /app/server

RUN apt-get update && apt-get install -y --no-install-recommends \
    util-linux \
    iproute2 \
    && rm -rf /var/lib/apt/lists/*

COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server/app ./app
COPY server/web ./web

RUN mkdir -p /app/data /app/config /app/storage /app/vpn

EXPOSE 8443

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8443", "--proxy-headers"]
