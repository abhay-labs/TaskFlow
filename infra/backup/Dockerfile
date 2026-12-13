FROM golang:alpine AS walg-builder

ARG WALG_VERSION=v3.0.10
RUN apk add --no-cache git make build-base libsodium-dev bash

WORKDIR /src/wal-g
RUN git clone --depth 1 --branch "${WALG_VERSION}" https://github.com/wal-g/wal-g.git .
RUN export USE_LIBSODIUM=1 \
    && go mod vendor \
    && make pg_build \
    && cp main/pg/wal-g /usr/local/bin/wal-g \
    && chmod 0755 /usr/local/bin/wal-g

FROM pgsty/mc@sha256:a06865b0188e26e91e710f38ade6025c71de209a90035607822f1518f949e6b9 AS mc-bin

FROM alpine:3.21@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab

RUN apk add --no-cache \
    restic \
    age \
    supercronic \
    postgresql16-client \
    python3 \
    py3-boto3 \
    libsodium \
    ca-certificates \
    bash \
    tzdata \
    && addgroup -g 10001 -S taskflow \
    && adduser -u 10001 -G taskflow -S -H -s /sbin/nologin taskflow \
    && mkdir -p /opt/taskflow-backup/scripts /var/lib/taskflow-backup/metrics /var/lib/taskflow-backup/staging /tmp/backup \
    && chown -R taskflow:taskflow /var/lib/taskflow-backup /tmp/backup /opt/taskflow-backup

COPY --from=walg-builder /usr/local/bin/wal-g /usr/local/bin/wal-g
COPY --from=mc-bin /usr/bin/mc /usr/local/bin/mc
COPY scripts/ /opt/taskflow-backup/scripts/

RUN find /opt/taskflow-backup/scripts -type f -name "*.sh" -exec sed -i 's/\r$//' {} + \
    && find /opt/taskflow-backup/scripts -type f -name "*.py" -exec sed -i 's/\r$//' {} + \
    && chmod 0755 /opt/taskflow-backup/scripts/*.sh /opt/taskflow-backup/scripts/*.py \
    && chown -R taskflow:taskflow /opt/taskflow-backup \
    && restic version \
    && wal-g --version \
    && age --version

USER 10001:10001
WORKDIR /opt/taskflow-backup
