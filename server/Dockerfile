# À construire depuis la racine du projet : docker build -f server/Dockerfile .
FROM python:3.13-slim AS construction
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /construction
COPY . .
RUN UV_PROJECT_ENVIRONMENT=/opt/transivar \
    uv sync --frozen --no-dev --no-editable --package transivar-server

FROM python:3.13-slim AS serveur
RUN useradd --system --uid 10001 --no-create-home transivar
COPY --from=construction /opt/transivar /opt/transivar
ENV PATH="/opt/transivar/bin:$PATH" PYTHONUNBUFFERED=1 TRANSIVAR_TESSDATA_DOSSIER=/opt/tessdata
WORKDIR /opt/transivar
# Langues de l'OCR, à version et empreinte fixes.
ADD --chmod=644 --checksum=sha256:ced037562e8c80c13122dece28dd477d399af80911a28791a66a63ac1e3445ca \
    https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/fra.traineddata /opt/tessdata/
ADD --chmod=644 --checksum=sha256:e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729 \
    https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/ara.traineddata /opt/tessdata/
ADD --chmod=644 --checksum=sha256:7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2 \
    https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/eng.traineddata /opt/tessdata/
# Un volume neuf reprend le propriétaire de ce dossier.
RUN mkdir /documents && chown transivar /documents
USER transivar
EXPOSE 8010
CMD ["uvicorn", "--factory", "transivar_server.application:creer_application", \
     "--host", "0.0.0.0", "--port", "8010", "--no-access-log", "--no-server-header"]

# Service de sauvegarde : le même code, avec PostgreSQL 18 pour copier et essayer de restaurer.
FROM serveur AS sauvegardes
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates postgresql-common \
    && sed -i 's/^#\?create_main_cluster.*/create_main_cluster = false/' \
        /etc/postgresql-common/createcluster.conf \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install -y --no-install-recommends postgresql-18 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir /sauvegardes /travail && chown transivar /sauvegardes /travail
ENV TRANSIVAR_PG_BIN=/usr/lib/postgresql/18/bin
USER transivar
CMD ["transivar-sauvegardes", "service"]
