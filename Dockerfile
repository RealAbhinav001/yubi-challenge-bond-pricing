# syntax=docker/dockerfile:1.7
# ---------------------------------------------------------------------------
# Meridian bond pricing engine
#   docker build -t meridian .                 -> runtime image (demo + dashboard)
#   docker build --target test -t meridian:t . -> runs the full test suite at build
# ---------------------------------------------------------------------------

FROM python:3.10.15-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src \
    MERIDIAN_DATA_DIR=/app/data
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-deps -r requirements.lock

# ---- test stage: fails the build if any invariant breaks -------------------
FROM base AS test
COPY pyproject.toml ./
COPY src ./src
COPY data ./data
COPY tests ./tests
RUN python -m pytest

# ---- runtime ----------------------------------------------------------------
FROM base AS runtime
RUN useradd --create-home --uid 10001 meridian
COPY --chown=meridian:meridian src ./src
COPY --chown=meridian:meridian data ./data
RUN mkdir -p /app/out && chown meridian:meridian /app/out
USER meridian
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health').status==200 else 1)"
# 1) price the sample book end to end (writes /app/out/results.json), 2) serve the dashboard.
CMD ["sh", "-c", "python -m bondengine demo --out /app/out && exec python -m bondengine serve --host 0.0.0.0 --port 8000"]
