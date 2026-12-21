ARG BUILD_FROM=python:3.13-alpine
FROM ${BUILD_FROM}
# Chromium + Node only used when form_automation is enabled; keep in image so
# toggling needs no rebuild. Expect ~400MB image, ~300-600MB RAM while a form
# job runs (one at a time). Email-only mode uses <60MB RAM.
RUN apk add --no-cache nodejs npm chromium nss freetype harfbuzz ca-certificates
WORKDIR /app
COPY app/ /app/app/
COPY form-runner/ /app/form-runner/
RUN cd /app/form-runner && npm init -y >/dev/null && npm install --omit=dev playwright-core@1.49.1
ENV CHROMIUM_PATH=/usr/bin/chromium-browser DATA_DIR=/data OPTIONS_PATH=/data/options.json PORT=8099
COPY run.sh /run.sh
RUN chmod +x /run.sh
CMD ["/run.sh"]
