root /usr/share/nginx/html;
index index.html;

client_max_body_size __CLIENT_MAX_BODY_SIZE__;
client_body_timeout 60s;
client_header_timeout 30s;
send_timeout 60s;

error_page 413 = @payload_too_large;

include /tmp/nginx/conf.d/csp-active.conf;
include /etc/nginx/snippets/security-headers.conf;

location = /nginx-health {
    access_log off;
    default_type text/plain;
    include /tmp/nginx/conf.d/csp-active.conf;
    include /etc/nginx/snippets/security-headers.conf;
    return 200 "ok\n";
}

location @payload_too_large {
    default_type application/json;
    include /tmp/nginx/conf.d/csp-active.conf;
    include /etc/nginx/snippets/security-headers.conf;
    return 413 '{"error":{"code":"payload_too_large","message":"Request body exceeds maximum allowed upload size."}}';
}

location /api/v1/ws/ {
    proxy_pass http://__BACKEND_UPSTREAM__;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For __FORWARDED_FOR_VALUE__;
    proxy_set_header X-Forwarded-Proto __FORWARDED_PROTO_VALUE__;
    proxy_set_header X-Forwarded-Host $http_host;
    proxy_read_timeout 300s;
    proxy_send_timeout 300s;
    proxy_connect_timeout 10s;
    proxy_buffering off;
    proxy_cache off;
    proxy_hide_header X-Content-Type-Options;
    proxy_hide_header X-Frame-Options;
    proxy_hide_header Referrer-Policy;
    add_header Cache-Control "no-store" always;
    include /tmp/nginx/conf.d/csp-active.conf;
    include /etc/nginx/snippets/security-headers.conf;
}

location /api/ {
    proxy_pass http://__BACKEND_UPSTREAM__;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For __FORWARDED_FOR_VALUE__;
    proxy_set_header X-Forwarded-Proto __FORWARDED_PROTO_VALUE__;
    proxy_set_header X-Forwarded-Host $http_host;
    proxy_request_buffering off;
    proxy_read_timeout 120s;
    proxy_send_timeout 120s;
    proxy_connect_timeout 10s;
    proxy_hide_header X-Content-Type-Options;
    proxy_hide_header X-Frame-Options;
    proxy_hide_header Referrer-Policy;
    add_header Cache-Control "no-store" always;
    include /tmp/nginx/conf.d/csp-active.conf;
    include /etc/nginx/snippets/security-headers.conf;
}

location /health/ {
    proxy_pass http://__BACKEND_UPSTREAM__;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For __FORWARDED_FOR_VALUE__;
    proxy_set_header X-Forwarded-Proto __FORWARDED_PROTO_VALUE__;
    proxy_set_header X-Forwarded-Host $http_host;
    proxy_hide_header X-Content-Type-Options;
    proxy_hide_header X-Frame-Options;
    proxy_hide_header Referrer-Policy;
    add_header Cache-Control "no-store" always;
    include /tmp/nginx/conf.d/csp-active.conf;
    include /etc/nginx/snippets/security-headers.conf;
}

location /assets/ {
    expires 1y;
    add_header Cache-Control "public, immutable" always;
    include /tmp/nginx/conf.d/csp-active.conf;
    include /etc/nginx/snippets/security-headers.conf;
    try_files $uri =404;
}

location / {
    add_header Cache-Control "no-cache" always;
    include /tmp/nginx/conf.d/csp-active.conf;
    include /etc/nginx/snippets/security-headers.conf;
    try_files $uri $uri/ /index.html;
}
