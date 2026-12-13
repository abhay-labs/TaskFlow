FROM alpine:3.21@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab

RUN apk add --no-cache tinyproxy ca-certificates \
    && addgroup -g 10001 -S taskflow \
    && adduser -u 10001 -G taskflow -S -H -s /sbin/nologin taskflow \
    && mkdir -p /tmp/tinyproxy /etc/tinyproxy \
    && chown -R taskflow:taskflow /tmp/tinyproxy /etc/tinyproxy

COPY entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod 0755 /entrypoint.sh

USER 10001:10001
EXPOSE 8888

ENTRYPOINT ["/entrypoint.sh"]
