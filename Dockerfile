# syntax=docker/dockerfile:1
FROM python:3.12.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/app/data \
    CREDENTIALS_DIR=/app/credentials \
    PORT=8080

WORKDIR /app

# Unicode (incl. Cyrillic) TrueType font for PDF reports; git + ssh for *Pull from data repository* and *Sync*
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-dejavu-core git openssh-client \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY mygentree ./mygentree

RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home /app --shell /usr/sbin/nologin app \
 && mkdir -p /app/data /app/credentials && chmod 700 /app/credentials && chown -R app:app /app

USER app
VOLUME ["/app/data", "/app/credentials"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8080'), timeout=4).status == 200 else 1)"

CMD ["python", "-m", "mygentree"]
