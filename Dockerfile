# Grundriss: Weboberfläche, Kachelserver (Martin) und Importer in einem Image.
# Die Datenbank läuft in einem eigenen Container (siehe docker-compose.yml).

# --- Weboberfläche bauen (plattformunabhängige Ausgabe, deshalb auf der Build-Plattform) ---
FROM --platform=$BUILDPLATFORM node:24-trixie-slim AS web-build
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY web/ ./
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build

# --- Kachelserver ---
FROM ghcr.io/maplibre/martin:2.1.0 AS martin

# --- Laufzeit ---
FROM node:24-trixie-slim
ARG GRUNDRISS_VERSION=dev
ENV GRUNDRISS_VERSION=${GRUNDRISS_VERSION} \
    NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    PATH=/opt/venv/bin:$PATH

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 procps ca-certificates tini \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /usr/local/bin/uv
COPY --from=martin /usr/local/bin/martin /usr/local/bin/martin

WORKDIR /app

# Importer (Python) mit festen Versionen aus uv.lock
COPY importer/pyproject.toml importer/uv.lock importer/
RUN uv sync --frozen --no-dev --no-install-project --project importer --python python3
COPY importer/ importer/
RUN uv sync --frozen --no-dev --project importer --python python3
COPY db/ db/

# Weboberfläche: Abhängigkeiten für die Zielplattform, gebaute Ausgabe aus der ersten Stufe
COPY web/package.json web/package-lock.json web/
RUN cd web && npm ci --no-fund --no-audit && npm cache clean --force
COPY web/ web/
COPY --from=web-build /app/web/.next web/.next

COPY docker/martin.yaml /etc/grundriss/martin.yaml
COPY docker/defaults/ /etc/grundriss/defaults/
COPY docker/entrypoint.sh /usr/local/bin/grundriss-entrypoint
RUN chmod +x /usr/local/bin/grundriss-entrypoint \
 # Importer und Web finden secrets.env unter <Repo>/config, wie in der Entwicklung
 && ln -s /config /app/config

# Der Container läuft mit beliebiger UID: schreibbar sind nur /config, /data, /tmp und dieser Cache
RUN mkdir -p web/.next/cache && chmod 1777 web/.next/cache

ENV HOME=/tmp \
    GRUNDRISS_DATA_DIR=/data \
    GRUNDRISS_IMPORTER=grundriss \
    GRUNDRISS_HOST=0.0.0.0 \
    PORT=8380 \
    POSTGRES_HOST=db \
    POSTGRES_USER=grundriss \
    POSTGRES_DB=grundriss

EXPOSE 8380
VOLUME ["/config", "/data"]
ENTRYPOINT ["tini", "--", "grundriss-entrypoint"]
CMD ["start"]
