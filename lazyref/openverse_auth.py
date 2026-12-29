"""Use the local Openverse OAuth2 client only for the two fixed API endpoints."""

import re
import time

from . import openverse_credentials
from .access import SourceBlocked
from .models import check_cancel


IMAGES = "https://api.openverse.org/v1/images/"
TOKEN = "https://api.openverse.org/v1/auth_tokens/token/"
RATE_LIMIT = "https://api.openverse.org/v1/rate_limit/"

# The short-lived bearer stays in process memory. Discard it before expiry.
_token = None


class AuthenticationError(RuntimeError):
    """Deliberately omits credentials and the response from the token endpoint."""


def _headers(network):
    global _token
    headers = {"Accept": "application/json"}
    check_cancel(network.cancel)
    try:
        client = openverse_credentials.load_client()
    except (OSError, ValueError):
        _token = None
        raise AuthenticationError() from None
    if client is None:
        _token = None
        return headers

    now = time.monotonic()
    cached = _token
    if cached and cached[0] == client.client_id and now < cached[1]:
        token = cached[2]
    else:
        _token = None
        try:
            data = network.post_form(TOKEN, {"grant_type": "client_credentials",
                                             "client_id": client.client_id,
                                             "client_secret": client.client_secret})
        except SourceBlocked as exc:
            if "401" in exc.reason:
                raise AuthenticationError() from None
            raise
        except (OSError, RuntimeError, ValueError):
            check_cancel(network.cancel)
            raise AuthenticationError() from None
        token = data.get("access_token") if isinstance(data, dict) else None
        if (not isinstance(token, str) or len(token) > 4096
                or not re.fullmatch(r"[a-zA-Z0-9._~+/-]+=*", token)
                or str(data.get("token_type", "Bearer")).lower() != "bearer"):
            raise AuthenticationError()
        lifetime = data.get("expires_in")
        if type(lifetime) is int and lifetime > 60:
            _token = (client.client_id, now + min(lifetime - 60, 3600), token)
    headers["Authorization"] = "Bearer " + token
    return headers


def _query(network, url, headers, **options):
    global _token
    check_cancel(network.cancel)
    try:
        return network.json(url, headers=headers, **options)
    except SourceBlocked as exc:
        if "Authorization" in headers and "401" in exc.reason:
            _token = None
            raise AuthenticationError() from None
        raise


def search_images(network, params):
    return _query(network, IMAGES, _headers(network), params=params)


def check_access(network):
    """Read the verified status without spending an image search."""
    headers = _headers(network)
    if "Authorization" not in headers:
        return None
    data = _query(network, RATE_LIMIT, headers)
    if not isinstance(data, dict) or type(data.get("verified")) is not bool:
        raise AuthenticationError()
    tier = data.get("rate_limit_model")
    return {"verified": data["verified"], "rate_limit_model": tier if tier in ("standard", "enhanced") else "other"}
