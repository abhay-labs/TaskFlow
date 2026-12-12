import pytest
from starlette.requests import Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
from app.core.config import get_settings
from app.core.middleware import get_client_ip


async def _run_proxy_scope(
    *,
    peer_ip: str,
    xff_header: str | None,
    trusted_hosts: list[str] | str,
    proxy_headers_enabled: bool = True,
) -> tuple[str | None, str]:
    captured: dict = {}

    async def inner_app(scope, receive, send):
        req = Request(scope)
        captured["ip"] = get_client_ip(req)
        captured["scheme"] = scope.get("scheme", "http")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    asgi_app = (
        ProxyHeadersMiddleware(inner_app, trusted_hosts=trusted_hosts)
        if proxy_headers_enabled
        else inner_app
    )
    headers = []
    if xff_header is not None:
        headers.append((b"x-forwarded-for", xff_header.encode("latin1")))
        headers.append((b"x-forwarded-proto", b"https"))

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/auth/login",
        "headers": headers,
        "client": (peer_ip, 44321),
        "scheme": "http",
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_msg):
        return None

    await asgi_app(scope, receive, send)
    return captured["ip"], captured["scheme"]


@pytest.mark.asyncio
async def test_proxy_headers_rejects_spoofed_xff_and_extracts_rightmost_untrusted_client():
    # 1. Direct untrusted peer spoofing X-Forwarded-For -> header ignored completely
    ip, scheme = await _run_proxy_scope(
        peer_ip="203.0.113.55",
        xff_header="10.0.0.1, 1.2.3.4",
        trusted_hosts=["172.28.10.0/24"],
    )
    assert ip == "203.0.113.55"
    assert scheme == "http"

    # 2. Directly exposed app (PROXY_HEADERS_ENABLED=false) -> ignores XFF even from proxy IP
    ip_direct, scheme_direct = await _run_proxy_scope(
        peer_ip="172.28.10.5",
        xff_header="198.51.100.77",
        trusted_hosts=["172.28.10.0/24"],
        proxy_headers_enabled=False,
    )
    assert ip_direct == "172.28.10.5"
    assert scheme_direct == "http"

    # 3. Trusted Nginx proxy forwards client who injected a spoofed left-hand XFF entry
    # Combined chain: "<spoofed>, <real_client>, <trusted_nginx>" -> extracts real_client
    ip_spoofed, scheme_https = await _run_proxy_scope(
        peer_ip="172.28.10.5",
        xff_header="1.1.1.1, 198.51.100.88",
        trusted_hosts=["172.28.10.0/24"],
    )
    assert ip_spoofed == "198.51.100.88"
    assert scheme_https == "https"

    # 4. External trusted ingress + internal Nginx hop: strips both trusted hops
    ip_double, _ = await _run_proxy_scope(
        peer_ip="172.28.10.5",
        xff_header="8.8.8.8, 198.51.100.99, 10.20.0.14",
        trusted_hosts=["172.28.10.0/24", "10.20.0.0/16"],
    )
    assert ip_double == "198.51.100.99"


@pytest.mark.asyncio
async def test_rate_limit_cannot_be_bypassed_by_spoofing_xff_through_untrusted_peer(
    pg_client, monkeypatch
):
    from app.main import create_app
    from httpx import ASGITransport, AsyncClient

    monkeypatch.setenv("PROXY_HEADERS_ENABLED", "true")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "172.28.10.0/24")
    monkeypatch.setenv("RATE_LIMIT_LOGIN_PER_MIN", "1")
    get_settings.cache_clear()

    # Create fresh app wired with ProxyHeadersMiddleware trusting ONLY 172.28.10.0/24
    app = create_app()
    try:
        async with AsyncClient(transport=ASGITransport(app=app, client=("203.0.113.90", 50000)), base_url="http://testserver") as ac:
            # Spoofing different X-Forwarded-For values from untrusted peer still hits same IP bucket
            for idx in range(3):
                r = await ac.post(
                    "/api/v1/auth/login",
                    json={"email": f"u{idx}@acme.io", "password": "WrongPassword123"},
                    headers={"X-Forwarded-For": f"198.51.100.{idx + 10}"},
                )
            # Limit for login_ip is RATE_LIMIT_LOGIN_PER_MIN * 3 -> 4th attempt returns 429
            r4 = await ac.post(
                "/api/v1/auth/login",
                json={"email": "u9@acme.io", "password": "WrongPassword123"},
                headers={"X-Forwarded-For": "198.51.100.99"},
            )
            assert r4.status_code == 429
    finally:
        get_settings.cache_clear()
