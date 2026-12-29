"""Pexafy search. Only the fixed API host receives the Windows key or a reference."""

from io import BytesIO

from PIL import Image, ImageOps

from . import pexafy_credentials
from .access import SourceBlocked
from .generation import validate_reference
from .models import check_cancel


SEARCH = "https://api.pexafy.com/api/v1/search/photos"


class KeyUnavailable(RuntimeError):
    """Keep local credential errors and response bodies out of the search log."""


def reference_jpeg(path):
    """Re-encode only pixels, reducing the file to fit the bounded HTTP worker."""
    validate_reference(path, min_side=32)
    with Image.open(path) as original:
        original.draft("RGB", (768, 768))
        frame = ImageOps.exif_transpose(original)
        frame.thumbnail((768, 768), Image.Resampling.LANCZOS)
        if "A" in frame.getbands() or "transparency" in frame.info:
            frame = frame.convert("RGBA")
            opaque = Image.new("RGB", frame.size, "white")
            opaque.paste(frame, mask=frame.getchannel("A"))
            frame = opaque
        else:
            frame = frame.convert("RGB")
        frame.info.clear()
        output = BytesIO()
        frame.save(output, "JPEG", quality=84)
        data = output.getvalue()
    if len(data) > 600_000:
        raise ValueError("Reference too large")
    return data


def search(network, *, query="", reference=None, per_page=6):
    """Fetch one page by text, a selected reference or both."""
    check_cancel(network.cancel)
    if (type(per_page) is not int or not 1 <= per_page <= 12
            or not isinstance(query, str) or len(query) > 500
            or not query.strip() and reference is None):
        raise ValueError("Missing or invalid Pexafy search criteria")
    try:
        key = pexafy_credentials.load_key()
    except (OSError, ValueError):
        raise KeyUnavailable() from None
    if not key:
        raise KeyUnavailable()
    headers = {"Accept": "application/json", "X-API-Key": key}
    params = {"per_page": per_page, "license_type": "free"}
    if query.strip():
        params["q"] = query
    try:
        if reference is None:
            response = network.json(SEARCH, params=params, headers=headers)
        else:
            image = reference_jpeg(reference)
            check_cancel(network.cancel)
            response = network.post_jpeg(SEARCH, image, params=params, headers=headers)
    except SourceBlocked as exc:
        if "401" in exc.reason or "403" in exc.reason:
            raise KeyUnavailable() from None
        raise
    check_cancel(network.cancel)
    if not isinstance(response, dict) or response.get("success") is not True or not isinstance(response.get("data"), list):
        raise ValueError("Invalid Pexafy response")
    return [row for row in response["data"][:per_page] if isinstance(row, dict) and key not in str(row)]
