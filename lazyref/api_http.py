"""Small HTTPS transport for the Responses endpoint. No redirects, retries or billing APIs."""

import http.client
import json
import socket
from threading import Event, Thread
from time import monotonic

from .i18n import translate
from .models import check_cancel

_HOST = "api.openai.com"
_ENDPOINT = "/v1/responses"
_MAX_INPUT = 48 * 1024 * 1024
_MAX_REPLY = 32 * 1024 * 1024


class ApiUnavailable(Exception):
    """Only explicit pre-service rejections are safe to replay via Codex."""


class ApiError(RuntimeError):
    """Public error messages must never include response text or headers."""


def _decode(status, raw):
    if len(raw) > _MAX_REPLY:
        raise ApiError(translate("Відповідь API завелика."))
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        data = None
    if status == 401:
        raise ApiUnavailable("key")
    if status == 429:
        error = data.get("error") if isinstance(data, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        if code in ("credit_balance_exhausted", "insufficient_quota", "billing_hard_limit_reached"):
            raise ApiUnavailable("quota")
        raise ApiError(translate("Забагато запитів до API. Спробуй пізніше. Це не повідомлення про вичерпаний баланс."))
    if status != 200:
        raise ApiError(translate("Помилка OpenAI API (HTTP {code}). Повторного запиту не було.", code=status))
    if not isinstance(data, dict):
        raise ApiError(translate("Не вдалося прочитати відповідь API."))
    return data


def post(route, model, payload, cancel, timeout, *, long_wait=None, warn_at=240):
    """Stop promptly during DNS, connect, upload and reads, without retrying a request.

    A blocked connect cannot be interrupted on every platform. Check cancellation
    again after connect so a late worker cannot start a request after cancellation.
    """
    check_cancel(cancel)
    began = monotonic()
    deadline = began + timeout
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(body) > _MAX_INPUT:
        raise ApiError(translate("Вхідні зображення перевищують ліміт API. Зменш розмір зразка."))
    done, stopped = Event(), Event()
    result = []
    connected = []
    conn = http.client.HTTPSConnection(_HOST, timeout=max(.1, min(15., timeout)))
    conn.auto_open = False

    def send():
        try:
            if stopped.is_set() or cancel.is_set() or monotonic() >= deadline:
                return
            conn.connect()
            connected.append(conn.sock)
            left = deadline - monotonic()
            if stopped.is_set() or cancel.is_set() or left <= 0:
                return
            key = route.key_for(model)
            if not key:
                result.append(("disabled", None))
                return
            conn.sock.settimeout(left)
            if stopped.is_set() or cancel.is_set():
                return
            conn.request("POST", _ENDPOINT, body, {
                "Accept": "application/json", "Content-Type": "application/json",
                "Authorization": "Bearer " + key, "Connection": "close"})
            response = conn.getresponse()
            result.append((response.status, response.read(_MAX_REPLY + 1)))
        except TimeoutError:
            result.append(("timeout", None))
        except Exception:
            # Do not let a network exception, a server page or a key leak to the UI.
            result.append(("connection", None))
        finally:
            try:
                conn.close()
            finally:
                done.set()

    check_cancel(cancel)
    Thread(target=send, name="lazyref-responses", daemon=True).start()
    warned = False
    try:
        while not done.is_set():
            check_cancel(cancel)
            left = deadline - monotonic()
            if left <= 0:
                break
            if long_wait and not warned and monotonic()-began >= warn_at:
                warned = True
                long_wait(True)
            done.wait(min(.1, left))
        check_cancel(cancel)
        status, raw = result[0] if result and done.is_set() else ("timeout", None)
        if status == "disabled":
            raise ApiUnavailable(route.reason or "key")
        if status == "timeout":
            raise TimeoutError(translate("Час очікування OpenAI API минув. Відповідь не підтверджена."))
        if status == "connection":
            raise ApiError(translate("Зв’язок з OpenAI API перервано. Відповідь не підтверджена."))
        return _decode(status, raw)
    finally:
        stopped.set()
        if not done.is_set():
            sock = connected[0] if connected else conn.sock
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
