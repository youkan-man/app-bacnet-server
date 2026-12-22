FROM python:3.13-slim AS native
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /native
COPY native ./
RUN sh ./build.sh /opt/mstp

FROM python:3.13-slim AS build
WORKDIR /build
COPY pyproject.toml README.md ./
COPY workbench ./workbench
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir .

FROM python:3.13-slim
RUN groupadd --gid 10001 workbench \
    && useradd --uid 10001 --gid 10001 --no-create-home workbench \
    && mkdir -p /var/lib/bacnet && chown 10001:10001 /var/lib/bacnet
COPY --from=build /opt/venv /opt/venv
COPY --from=native /opt/mstp /usr/local
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    WORKBENCH_STATE_DIR=/var/lib/bacnet \
    WORKBENCH_HOST=127.0.0.1 WORKBENCH_PORT=8080
USER 10001:10001
EXPOSE 8080/tcp 47808/udp
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('WORKBENCH_PORT','8080')+'/health',timeout=2)"
CMD ["bacnet-server"]
