# Multi-stage PostgreSQL 16 + pinned WAL-G v3.0.10 (musl + libsodium)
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

FROM postgres:16-alpine@sha256:38fc304aa5b136f221507ef048367b45c83eb46f171b72bb944de128966a79d6

RUN apk add --no-cache libsodium ca-certificates tzdata bash supercronic jq

COPY --from=walg-builder /usr/local/bin/wal-g /usr/local/bin/wal-g
COPY postgresql.backup.conf /etc/postgresql/postgresql.backup.conf
COPY pg-wal-archive.sh /usr/local/bin/pg-wal-archive.sh
COPY pg-wal-restore.sh /usr/local/bin/pg-wal-restore.sh
COPY pg-physical-backup.sh /usr/local/bin/pg-physical-backup.sh
COPY pg-entrypoint-backup.sh /usr/local/bin/pg-entrypoint-backup.sh
COPY ensure-runtime-roles.sh /usr/local/bin/ensure-runtime-roles.sh
COPY ensure-backup-role.sh /usr/local/bin/ensure-backup-role.sh

RUN sed -i 's/\r$//' /usr/local/bin/pg-wal-archive.sh /usr/local/bin/pg-wal-restore.sh /usr/local/bin/pg-physical-backup.sh /usr/local/bin/pg-entrypoint-backup.sh /usr/local/bin/ensure-runtime-roles.sh /usr/local/bin/ensure-backup-role.sh \
    && chmod 0755 /usr/local/bin/pg-wal-archive.sh /usr/local/bin/pg-wal-restore.sh /usr/local/bin/pg-physical-backup.sh /usr/local/bin/pg-entrypoint-backup.sh /usr/local/bin/ensure-runtime-roles.sh /usr/local/bin/ensure-backup-role.sh \
    && cp /usr/local/bin/ensure-runtime-roles.sh /docker-entrypoint-initdb.d/01-init-roles.sh \
    && cp /usr/local/bin/ensure-backup-role.sh /docker-entrypoint-initdb.d/02-backup-role.sh \
    && mkdir -p /var/lib/postgresql/wal-status \
    && chown -R postgres:postgres /var/lib/postgresql/wal-status \
    && /usr/local/bin/wal-g --version \
    && supercronic -version

ENTRYPOINT ["/usr/local/bin/pg-entrypoint-backup.sh"]
CMD ["postgres"]
