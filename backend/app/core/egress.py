"""Outbound HTTP to FOREIGN AI providers (Anthropic/Gemini/fashn), optionally via the KZ egress
proxy so RF-blocked hosts stay reachable (D-05/D-37).

The proxy is a CONNECT forward proxy: the backend sends `CONNECT api.anthropic.com:443` and the box
opens a raw TCP tunnel to the real provider. TLS is therefore END-TO-END between this backend and
the provider — the box tunnels bytes, it never terminates TLS, so the API key (Authorization header)
and the user photos never appear in the box's plaintext. A compromised box can drop / observe
metadata, not read the payload. Storage (Timeweb S3) / SMS / push are RF-resident — don't use this.
"""

from __future__ import annotations

import httpx

from app.core.config import get_settings


def foreign_client(timeout: float, *, follow_redirects: bool = True) -> httpx.AsyncClient:
    """An httpx client for a single call to a FOREIGN provider. Routes through
    `settings.egress_proxy_url` (the KZ CONNECT proxy) when set; goes direct otherwise (dev, or a
    provider already reachable from RF). Because it's a CONNECT proxy, the same client instance
    tunnels EVERY request it makes — including fashn's dynamically-returned output-image URL."""
    proxy = get_settings().egress_proxy_url or None
    return httpx.AsyncClient(timeout=timeout, follow_redirects=follow_redirects, proxy=proxy)
