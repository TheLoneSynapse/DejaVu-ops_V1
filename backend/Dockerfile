# Build from repository root:
#   docker build -f backend/Dockerfile -t dejavu-ops-backend:local .
# NOTE: Pin base image by @sha256:<digest> from your trusted registry during release builds.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp \
    DEJAVU_STATE_DIR=/var/lib/dejavu \
    DEJAVU_RULE_DIR=/var/lib/dejavu/rules \
    DEJAVU_DRAFT_DIR=/var/lib/dejavu/drafts \
    PYTHONPATH=/repo

RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid appgroup --no-create-home --shell /usr/sbin/nologin appuser

WORKDIR /repo/backend

COPY backend/requirements/base.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm -f /tmp/requirements.txt

# Copy only runtime source, rules, fixtures, and CLI (no .env, .venv, tests, or pitch media).
COPY --chown=appuser:appgroup backend/app /repo/backend/app
COPY --chown=appuser:appgroup dejavu_ops /repo/dejavu_ops
COPY --chown=appuser:appgroup tools /repo/tools
COPY --chown=appuser:appgroup .dejavu /repo/.dejavu
COPY --chown=appuser:appgroup deploy /repo/deploy
COPY --chown=appuser:appgroup demo /repo/demo

RUN install -d -o 10001 -g 10001 -m 0700 /var/lib/dejavu /var/lib/dejavu/rules /var/lib/dejavu/drafts \
    && cp -R /repo/.dejavu/rules/. /var/lib/dejavu/rules/ \
    && chown -R 10001:10001 /var/lib/dejavu

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).read()"]

# Exec form for proper SIGTERM graceful shutdown.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--timeout-graceful-shutdown", "15"]
