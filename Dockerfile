# Reproducible image: base pinned by tag AND digest, hash-locked test deps, zero runtime deps.
FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONHASHSEED=0 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONPATH=/app/src
WORKDIR /app

COPY requirements-dev.lock .
RUN pip install --require-hashes -r requirements-dev.lock

COPY pyproject.toml ./
COPY src ./src
COPY tests ./tests

# The build fails if any unit / edge-case / invariant test fails.
RUN python -m pytest -q -p no:cacheprovider

RUN useradd --create-home --uid 10001 auditor && mkdir -p /app/out && chown auditor /app/out
USER auditor

# End-to-end: generate dev / holdout / adversarial data -> audit -> metrics -> bench
CMD ["python", "-m", "voiceguard", "demo", "--outdir", "/app/out", "--n", "5000"]
