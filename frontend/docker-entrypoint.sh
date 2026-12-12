#!/bin/sh
set -eu

APP_ENV="${APP_ENV:-development}"
EDGE_TLS_MODE="${EDGE_TLS_MODE:-disabled}"
BACKEND_UPSTREAM="${BACKEND_UPSTREAM:-backend:8000}"
NGINX_CLIENT_MAX_BODY_SIZE="${NGINX_CLIENT_MAX_BODY_SIZE:-12m}"
NGINX_TLS_CERT_FILE="${NGINX_TLS_CERT_FILE:-/etc/nginx/certs/tls.crt}"
NGINX_TLS_KEY_FILE="${NGINX_TLS_KEY_FILE:-/etc/nginx/certs/tls.key}"
NGINX_HTTPS_REDIRECT_PORT="${NGINX_HTTPS_REDIRECT_PORT:-}"

mkdir -p /tmp/nginx/conf.d \
         /tmp/nginx/client_temp \
         /tmp/nginx/proxy_temp \
         /tmp/nginx/fastcgi_temp \
         /tmp/nginx/uwsgi_temp \
         /tmp/nginx/scgi_temp

if ! echo "$NGINX_CLIENT_MAX_BODY_SIZE" | grep -Eq '^[1-9][0-9]*[kKmMgG]?$'; then
    echo "ERROR: Invalid NGINX_CLIENT_MAX_BODY_SIZE (must be bounded >0, e.g. 12m)" >&2
    exit 1
fi

case "$EDGE_TLS_MODE" in
    disabled|external_ingress|nginx_tls) ;;
    *)
        echo "ERROR: Invalid EDGE_TLS_MODE '$EDGE_TLS_MODE' (expected disabled, external_ingress, or nginx_tls)" >&2
        exit 1
        ;;
esac

if [ "$APP_ENV" = "production" ] && [ "$EDGE_TLS_MODE" = "disabled" ]; then
    echo "ERROR: APP_ENV=production requires EDGE_TLS_MODE=external_ingress or nginx_tls" >&2
    exit 1
fi

escape_sed() {
    printf '%s' "$1" | sed 's/[&|\\]/\\&/g'
}

ESC_UPSTREAM="$(escape_sed "$BACKEND_UPSTREAM")"
ESC_MAX_BODY="$(escape_sed "$NGINX_CLIENT_MAX_BODY_SIZE")"

render_locations() {
    forwarded_for="$1"
    forwarded_proto="$2"
    sed \
        -e "s|__BACKEND_UPSTREAM__|${ESC_UPSTREAM}|g" \
        -e "s|__CLIENT_MAX_BODY_SIZE__|${ESC_MAX_BODY}|g" \
        -e "s|__FORWARDED_FOR_VALUE__|$(escape_sed "$forwarded_for")|g" \
        -e "s|__FORWARDED_PROTO_VALUE__|$(escape_sed "$forwarded_proto")|g" \
        /etc/nginx/templates/app-locations.conf.tpl > /tmp/nginx/conf.d/app-locations.inc
}

if [ "$EDGE_TLS_MODE" = "nginx_tls" ]; then
    if [ ! -r "$NGINX_TLS_CERT_FILE" ] || [ ! -r "$NGINX_TLS_KEY_FILE" ]; then
        echo "ERROR: EDGE_TLS_MODE=nginx_tls requires readable certificate and private key files" >&2
        exit 1
    fi

    cp /etc/nginx/snippets/csp-https.conf /tmp/nginx/conf.d/csp-active.conf
    render_locations '$remote_addr' 'https'

    REDIRECT_SUFFIX=""
    if [ -n "$NGINX_HTTPS_REDIRECT_PORT" ]; then
        REDIRECT_SUFFIX=":${NGINX_HTTPS_REDIRECT_PORT}"
    fi

    cat > /tmp/nginx/conf.d/default.conf <<EOF
server {
    listen 8080;
    server_name _;

    include /tmp/nginx/conf.d/csp-active.conf;
    include /etc/nginx/snippets/security-headers.conf;

    location = /nginx-health {
        access_log off;
        default_type text/plain;
        include /tmp/nginx/conf.d/csp-active.conf;
        include /etc/nginx/snippets/security-headers.conf;
        return 200 "ok\n";
    }

    location / {
        return 301 https://\$host${REDIRECT_SUFFIX}\$request_uri;
    }
}

server {
    listen 8443 ssl;
    http2 on;
    server_name _;

    ssl_certificate ${NGINX_TLS_CERT_FILE};
    ssl_certificate_key ${NGINX_TLS_KEY_FILE};
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers on;
    ssl_ciphers 'ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305';
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 10m;
    ssl_session_tickets off;

    include /tmp/nginx/conf.d/app-locations.inc;
}
EOF

elif [ "$EDGE_TLS_MODE" = "external_ingress" ]; then
    cp /etc/nginx/snippets/csp-https.conf /tmp/nginx/conf.d/csp-active.conf
    render_locations '$proxy_add_x_forwarded_for' '$tf_forwarded_proto'

    cat > /tmp/nginx/conf.d/default.conf <<EOF
server {
    listen 8080;
    server_name _;

    include /tmp/nginx/conf.d/app-locations.inc;
}
EOF

else
    cp /etc/nginx/snippets/csp-http.conf /tmp/nginx/conf.d/csp-active.conf
    render_locations '$remote_addr' '$scheme'

    cat > /tmp/nginx/conf.d/default.conf <<EOF
server {
    listen 8080;
    server_name _;

    include /tmp/nginx/conf.d/app-locations.inc;
}
EOF
fi

nginx -t -c /etc/nginx/nginx.conf
exec nginx -c /etc/nginx/nginx.conf -g "daemon off;"
