# syntax=docker/dockerfile:1
#
# Adapte de khara-tools/leboncoin-mcp (MIT).
#
# Serveur MCP en stdio : le client le lance avec `docker run -i --rm ...`.
#   docker build -t leboncoin-mcp .      image finale
#   docker build --target test .         lance les tests (echoue si rouge)

ARG PYTHON_VERSION=3.13

# --- Dependances et paquet, installes dans /app/.venv ----------------------
FROM python:${PYTHON_VERSION}-slim AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN python -m venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install .

# --- Tests, sur les memes versions que l'image finale -----------------------
FROM build AS test
RUN pip install ".[dev]"
COPY tests ./tests
COPY scripts ./scripts
# Les tests ne joignent ni Leboncoin ni geo.api.gouv.fr : tout le reseau est simule.
RUN python -m pytest -q

# --- Image finale : Python et le venv, sans les sources --------------------
FROM python:${PYTHON_VERSION}-slim AS runtime
# /data : exports CSV/JSON (dossier de l'hote). /state : recherches suivies
# (volume nomme : un volume neuf herite du proprietaire lbc du dossier).
RUN useradd --create-home --uid 1000 lbc \
    && mkdir /data /state && chown lbc:lbc /data /state
COPY --from=build --chown=lbc:lbc /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    LBC_EXPORT_DIR=/data \
    LBC_STATE_DIR=/state
USER lbc
WORKDIR /home/lbc
VOLUME ["/data", "/state"]
ENTRYPOINT ["leboncoin-mcp"]
