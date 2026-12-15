FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DWNSHELF_DATA_DIR=/data \
    DWNSHELF_LIBRARY_DIR=/library

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# Cache runtime dependencies across UI and documentation changes.
COPY pyproject.toml ./
RUN python -m pip install --upgrade "pip>=26.2.1" \
    && python -c 'import tomllib; print(*tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"], sep="\n")' > /tmp/requirements.txt \
    && python -m pip install -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY dwnshelf ./dwnshelf
RUN python -m pip install --no-deps . && python -m pip check \
    && mkdir -p /data /library /imports \
    && chown 1000:1000 /data /library /imports
USER 1000:1000

EXPOSE 8080
VOLUME ["/data", "/library"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "dwnshelf.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
