import uvicorn
from app.core.config import get_settings


def run() -> None:
    """Start Uvicorn with explicit trusted-proxy settings derived from validated Settings."""
    cfg = get_settings()
    kwargs: dict = {
        "host": "0.0.0.0",
        "port": 8000,
        "proxy_headers": bool(cfg.PROXY_HEADERS_ENABLED and cfg.trusted_proxy_ip_list),
    }
    if kwargs["proxy_headers"]:
        kwargs["forwarded_allow_ips"] = cfg.trusted_proxy_ip_list
    else:
        kwargs["forwarded_allow_ips"] = None
    uvicorn.run("app.main:app", **kwargs)


if __name__ == "__main__":
    run()
