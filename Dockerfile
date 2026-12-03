FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends python3 python3-venv openjdk-21-jre-headless ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY setup_engine.py setup_ssis.py ./
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca PIP_CERT=/run/secrets/build_ca; fi; \
    python3 setup_engine.py && python3 setup_ssis.py
COPY *.py ./
COPY static ./static
COPY ci_templates ./ci_templates
COPY samples ./samples
RUN chmod -R a+rX /app && useradd --uid 10001 --create-home crosslake && mkdir /data && chown crosslake:crosslake /data
USER 10001:10001
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 MIGRATION_DB_PATH=/data/migration.sqlite3
EXPOSE 8765
CMD ["python3", "server.py", "--host", "0.0.0.0", "--port", "8765"]
