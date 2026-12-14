# Base image with python dependencies
# Django 6.1+ requires SQLite >= 3.37.0; trixie ships 3.46 (bullseye only 3.34).
FROM python:3.15-slim-trixie as base
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
RUN apt-get update && \
    apt-get -y upgrade && \
    apt-get -y --no-install-recommends install \
        git && \
    rm -rf /var/lib/apt/lists/*
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r /requirements.txt

# Fetch node modules
FROM node:26-trixie-slim as node
COPY package.json package-lock.json /
RUN npm ci --no-audit --no-fund

# Build staticfiles
FROM base as staticfiles
COPY bookmarks /app
COPY --from=node /node_modules /node_modules
RUN python /app/manage.py collectstatic --noinput

# Test image: the app plus node_modules, so the static file tests run in CI
# (.github/workflows/test.yml builds this with --target test).
FROM staticfiles as test
ENV REQUIRE_NODE_MODULES=1

# Runtime image
FROM base
ARG BUILD_VERSION=dev
ARG BUILD_DATE=N/A
ARG BUILD_COMMIT=N/A
ENV BUILD_VERSION=${BUILD_VERSION}
ENV BUILD_DATE=${BUILD_DATE}
ENV BUILD_COMMIT=${BUILD_COMMIT}
ENV SQLITE_DATABASE_PATH=/data/db.sqlite3
COPY --from=staticfiles /app /app
COPY entrypoint.sh /entrypoint.sh
# The FreshRSS extension isn't used by the app. FreshRSS mounts this folder from
# the image (a compose image volume with image.subpath), so the extension always
# matches the API of the same version. See integrations/freshrss.
COPY integrations/freshrss/xExtension-BookmarksSync /freshrss/xExtension-BookmarksSync
RUN chmod +x /entrypoint.sh && \
    mkdir /data
EXPOSE 8000
CMD ["/entrypoint.sh"]
