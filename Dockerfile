# Books Online — образ для тех, кто не хочет ставить Python в систему.
#   docker build -t books-online .
#   docker run -d --name books-online -p 8095:8095 \
#     -v booksvc-data:/data \
#     -v /путь/к/библиотеке:/library:ro \
#     -e BOOKSVC_LIBRARY=/library \
#     -e BOOKSVC_PASSWORD='смените-меня' \
#     books-online
FROM python:3.12-slim

LABEL org.opencontainers.image.title="Books Online" \
      org.opencontainers.image.source="https://github.com/agaruppa/booksvc" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONUNBUFFERED=1 \
    BOOKSVC_CONFIG=/data/config.toml \
    BOOKSVC_STATE=/data

# шрифт с кириллицей для PDF-конвертации
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . /app
RUN pip install --no-cache-dir . \
 && mkdir -p /data /library

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

VOLUME ["/data"]
EXPOSE 8095

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["serve"]
