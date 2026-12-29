"""Map the existing LazyRef schema, images and tool evidence to OpenAI Responses."""

import base64
import binascii
from io import BytesIO
import json
from pathlib import Path

from PIL import Image

from . import api_http
from .api_http import ApiError
from .i18n import translate
from .models import check_cancel


def _images(paths, cancel):
    total = 0
    for path in paths or ():
        check_cancel(cancel)
        try:
            path = Path(path)
            remaining = 35 * 1024 * 1024 - total
            if not path.is_file() or not 0 < path.stat().st_size <= remaining:
                raise ValueError
            with path.open("rb") as stream:
                raw = stream.read(remaining+1)
            total += len(raw)
            if len(raw) > remaining:
                raise ValueError
            with Image.open(BytesIO(raw)) as im:
                fmt = {"PNG": "png", "WEBP": "webp", "JPEG": "jpeg"}[im.format]
                if im.width * im.height > 40_000_000 or getattr(im, "is_animated", False):
                    raise ValueError
                im.verify()
        except (OSError, KeyError, ValueError, Image.DecompressionBombError):
            raise ApiError(translate("Не вдалося підготувати зображення для API. Перевір формат і розмір.")) from None
        check_cancel(cancel)
        uri = "data:image/" + fmt + ";base64," + base64.b64encode(raw).decode("ascii")
        yield {"type": "input_image", "image_url": uri, "detail": "high"}


def payload(model, effort, prompt, schema, images, cancel, *, web, generation):
    check_cancel(cancel)
    content = [{"type": "input_text", "text": prompt}, *_images(images, cancel)]
    body = {"model": model, "store": False, "service_tier": "default",
            "input": [{"role": "user", "content": content}]}
    if effort:
        body["reasoning"] = {"effort": effort}
    if generation:
        if web or images:
            raise ValueError("Unexpected tools for an AI guide")
        body.update(tools=[{"type": "image_generation", "model": "gpt-image-2", "output_format": "png"}],
                    tool_choice={"type": "image_generation"}, max_tool_calls=1)
        return body
    body["text"] = {"format": {"type": "json_schema", "name": "lazyref",
                               "strict": True, "schema": schema}}
    if web:
        tool = {"type": "web_search"}
        if "candidates" in schema.get("properties", {}):
            # The image tool returns canonical URLs separately from the assistant's JSON.
            tool.update(search_content_types=["image", "text"],
                        image_settings={"max_results": 30, "caption": True})
            body["include"] = ["web_search_call.results"]
        body.update(tools=[tool], tool_choice="required")
    return body


def _text(x, n):
    return x[:n] if isinstance(x, str) else ""


def _web_evidence(output, trace, status):
    """Only real completed tool events count. Never synthesize an open from a citation."""
    hits = {}
    opened = set()
    for item in output:
        if item.get("type") != "web_search_call" or item.get("status") != "completed":
            continue
        action = item.get("action") or {}
        if not isinstance(action, dict):
            continue
        raw = item.get("results") or []
        found = False
        for row in raw if isinstance(raw, list) else ():
            if not isinstance(row, dict) or row.get("type") != "image_result":
                continue
            url = _text(row.get("image_url"), 8192)
            page = _text(row.get("source_website_url"), 8192)
            thumb = _text(row.get("thumbnail_url"), 8192)
            if url:
                found = True
                hit = (url, page, thumb)
                hits.setdefault(url, []).append(hit)
                if thumb:
                    hits.setdefault(thumb, []).append(hit)
        kind = _text(action.get("type"), 40) or ("search" if found else "")
        if kind not in {"search", "open_page", "find_in_page"}:
            continue
        query = _text(action.get("query"), 500)
        many = action.get("queries")
        if not query and isinstance(many, list):
            query = " · ".join(_text(q, 150) for q in many[:4])[:500]
        page = _text(action.get("url"), 2000)
        if kind == "open_page" and page:
            opened.add(page)
        if trace is not None:
            trace.append({"type": "web_search", "action": kind, "query": query, "url": page})
        if status and query:
            status(translate("API шукає зображення за запитом «{query}»", query=query))
    return hits, opened


def _ground(data, hits, opened):
    """Discard invented links. Preserve model order, use addresses from search itself."""
    if not isinstance(data.get("candidates"), list):
        raise ApiError(translate("API не надав списку знайдених фото."))
    kept = []
    for row in data["candidates"]:
        if not isinstance(row, dict):
            continue
        key = _text(row.get("image_url") or row.get("thumbnail_url"), 8192)
        choices = hits.get(key)
        if not choices:
            continue
        url, page, thumb = next((t for t in choices if t[1] == row.get("page_url")), choices[0])
        entry = dict(row, image_url=url, page_url=page, thumbnail_url=thumb)
        if "source_checked" in row and (page not in opened or page != row.get("page_url")):
            entry.update(source_checked=False, creator="", source_notes="", source_kind="unknown")
        kept.append(entry)
    if data["candidates"] and not kept:
        raise ApiError(translate("API не підтвердив адреси фото в результатах пошуку."))
    return dict(data, candidates=kept)


def _record(call, data):
    if call is None:
        return
    usage = data.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    def detail(key, name):
        values = usage.get(key)
        return values.get(name) if isinstance(values, dict) else None
    call.observe({"type": "turn.completed" if data.get("status") == "completed" else "turn.failed",
                  "usage": {"input_tokens": usage.get("input_tokens"),
                            "output_tokens": usage.get("output_tokens"),
                            "cached_input_tokens": detail("input_tokens_details", "cached_tokens"),
                            "reasoning_output_tokens": detail("output_tokens_details", "reasoning_tokens")}})


def _answer(data, schema, *, generation, web, status, trace):
    output = data.get("output")
    if (data.get("status") != "completed" or not isinstance(output, list)
            or not all(isinstance(item, dict) for item in output)):
        raise ApiError(translate("API не завершив запит. Повторного запиту не було."))
    parts = [part for item in output if item.get("type") == "message" and isinstance(item.get("content"), list)
             for part in item["content"] if isinstance(part, dict)]
    if any(part.get("type") == "refusal" for part in parts):
        raise ApiError(translate("OpenAI API відхилив запит. Зміни опис або зразок."))
    if generation:
        results = [v.get("result") for v in output if v.get("type") == "image_generation_call"
                   and v.get("status") == "completed"]
        try:
            if len(results) != 1 or not isinstance(results[0], str):
                raise ValueError
            raw = base64.b64decode(results[0], validate=True)
            if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError
        except (ValueError, binascii.Error):
            raise ApiError(translate("API не надав одного завершеного ШІ-зразка.")) from None
        return {"generation_available": True, "image_paths": [], "limitation": ""}, raw
    try:
        answer = json.loads("".join(p["text"] for p in parts
                            if p.get("type") == "output_text" and isinstance(p.get("text"), str)))
        if not isinstance(answer, dict):
            raise ValueError
    except (ValueError, RecursionError):
        raise ApiError(translate("Не вдалося прочитати відповідь API.")) from None
    if web:
        hits, opened = _web_evidence(output, trace, status)
        if "candidates" in schema.get("properties", {}):
            answer = _ground(answer, hits, opened)
    return answer, None


def request(client, route, prompt, schema, cancel, images, *, web, generation,
            trace, status, timeout, call, warn_at):
    body = payload(client.model, client.reasoning_effort, prompt, schema, images, cancel,
                   web=web, generation=generation)
    check_cancel(cancel)
    data = api_http.post(route, client.model, body, cancel, timeout,
                         long_wait=client.wait_changed if not generation else None, warn_at=warn_at)
    _record(call, data)
    check_cancel(cancel)
    value, image = _answer(data, schema, generation=generation, web=web, trace=trace, status=status)
    client.last_api_image = image
    return value
