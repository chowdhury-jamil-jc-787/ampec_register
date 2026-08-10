"""Client IP extraction with explicit trusted-proxy control."""

from fastapi import Request

from app.core.config import settings


def get_client_ip(request: Request) -> str | None:
    if settings.trust_proxy_headers:
        cloudflare_ip = request.headers.get("cf-connecting-ip")
        if cloudflare_ip:
            return cloudflare_ip.strip()
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",", maxsplit=1)[0].strip()
    return request.client.host if request.client else None
