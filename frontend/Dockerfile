FROM node:22-alpine AS builder
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine

RUN addgroup -g 10001 -S taskflow \
    && adduser -u 10001 -G taskflow -S -H -s /sbin/nologin taskflow \
    && mkdir -p /etc/nginx/snippets /etc/nginx/templates /etc/nginx/certs /tmp/nginx/conf.d \
    && chown -R taskflow:taskflow /tmp/nginx

COPY nginx/nginx.conf /etc/nginx/nginx.conf
COPY nginx/snippets /etc/nginx/snippets
COPY nginx/templates /etc/nginx/templates
COPY docker-entrypoint.sh /docker-entrypoint.sh
COPY --from=builder /app/dist /usr/share/nginx/html

RUN sed -i 's/\r$//' /docker-entrypoint.sh \
    && chmod 0755 /docker-entrypoint.sh \
    && chmod -R a+rX /usr/share/nginx/html /etc/nginx

USER 10001:10001

EXPOSE 8080 8443

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/nginx-health || exit 1

ENTRYPOINT ["/docker-entrypoint.sh"]
