"""HTTPS access to the Scalingo API. The only module that uses the network."""

import base64
import http.client
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import rules
from .config import Config
from .errors import ApiError, ScalingoError, TransportError

TIMEOUT = 60              # seconds, per network operation
UPLOAD_TIMEOUT = 600      # seconds; signed upload URLs expire after ~10 min
MAX_JSON_BYTES = 1 << 20
MAX_TEXT_BYTES = 64 << 20
BEARER_LIFETIME = 3300    # seconds; Scalingo issues bearer tokens for 3600
MAX_REDIRECTS = 3


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    headers: dict[str, str] = field(repr=False)
    body: bytes | None = field(default=None, repr=False)
    timeout: float = TIMEOUT
    max_bytes: int = MAX_JSON_BYTES


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]   # names in lower case
    body: bytes

    @property
    def retry_after(self) -> int | None:
        value = self.headers.get("retry-after", "")
        return int(value) if rules.RETRY_AFTER.accepts(value) else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hand redirects to the caller, which decides whether to follow."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    _NoRedirect,
)


def send(request: Request) -> Response:
    """Make one HTTPS request with certificate checks and a timeout. Any
    HTTP status is returned; only a missing answer raises."""
    host = urllib.parse.urlsplit(request.url).hostname
    if not request.url.startswith("https://"):
        raise TransportError(f"refusing a request to {host} without HTTPS")
    req = urllib.request.Request(request.url, data=request.body,
                                 headers=request.headers, method=request.method)
    try:
        try:
            reply = _OPENER.open(req, timeout=request.timeout)
        except urllib.error.HTTPError as err:
            reply = err
        with reply:
            body = reply.read(request.max_bytes + 1)
            headers = {name.lower(): value for name, value in reply.headers.items()}
            status = reply.status
    except (OSError, http.client.HTTPException) as err:
        raise TransportError(f"cannot reach {host}: {getattr(err, 'reason', err)}") from err
    if len(body) > request.max_bytes:
        raise ScalingoError(f"the answer from {host} exceeds {request.max_bytes} bytes")
    return Response(status, headers, body)


def string_field(data: Any, *keys: str, rule: rules.Rule) -> str:
    """Return data[key1][key2]..., which must be a string the rule accepts."""
    value = data
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    if not isinstance(value, str) or not rule.accepts(value):
        raise ScalingoError(f"unexpected answer from Scalingo: no valid {'.'.join(keys)}")
    return value


class Client:
    """The Scalingo API as one user, identified by an API token."""

    def __init__(self, config: Config,
                 transport: Callable[[Request], Response] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._config = config
        self._send = transport if transport is not None else send
        self._clock = clock
        self._bearer = ""
        self._bearer_expiry = 0.0

    def get_json(self, what: str, path: str) -> dict[str, Any]:
        return _json(self.call(what, "GET", path))

    def post_json(self, what: str, path: str,
                  payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """POST, which is never retried: it may have taken effect."""
        return _json(self.call(what, "POST", path, payload))

    def call(self, what: str, method: str, path: str,
             payload: dict[str, Any] | None = None,
             accept: str = "application/json",
             max_bytes: int = MAX_JSON_BYTES) -> Response:
        """Call the regional API; raise ApiError unless the answer is 2xx."""
        headers = {"Authorization": f"Bearer {self._bearer_token()}", "Accept": accept}
        body = None
        if method == "POST":
            headers["Content-Type"] = "application/json"
            body = b"" if payload is None else json.dumps(payload).encode()
        return self._checked(what, Request(method, self._config.api_url + path,
                                           headers, body, max_bytes=max_bytes))

    def get_signed(self, what: str, url: str, accept: str,
                   max_bytes: int = MAX_TEXT_BYTES) -> Response:
        """GET a signed URL; the signature in it replaces the bearer token."""
        return self._checked(what, Request("GET", url, {"Accept": accept},
                                           max_bytes=max_bytes))

    def put_signed(self, what: str, url: str, data: bytes, content_type: str) -> None:
        """PUT data to a signed URL, following redirects that stay on HTTPS
        and keep the method (307, 308)."""
        for _ in range(MAX_REDIRECTS + 1):
            request = Request("PUT", url, {"Content-Type": content_type}, data,
                              timeout=UPLOAD_TIMEOUT)
            response = self._send(request)
            if response.status not in (307, 308):
                self._check(what, response)
                return
            url = response.headers.get("location", "")
            if not rules.SIGNED_URL.accepts(url):
                raise ScalingoError(f"{what}: refusing a redirect to an invalid or non-HTTPS URL")
        raise ScalingoError(f"{what}: too many redirects")

    def _bearer_token(self) -> str:
        """Exchange the API token for a bearer token, again shortly before
        the previous one expires."""
        if self._clock() < self._bearer_expiry:
            return self._bearer
        basic = base64.b64encode(f":{self._config.token}".encode()).decode()
        headers = {"Authorization": f"Basic {basic}", "Accept": "application/json",
                   "Content-Type": "application/json"}
        response = self._checked("the token exchange", Request(
            "POST", f"{self._config.auth_url}/v1/tokens/exchange", headers, b""))
        self._bearer = string_field(_json(response), "token", rule=rules.BEARER_TOKEN)
        self._bearer_expiry = self._clock() + BEARER_LIFETIME
        return self._bearer

    def _checked(self, what: str, request: Request) -> Response:
        response = self._send(request)
        self._check(what, response)
        return response

    @staticmethod
    def _check(what: str, response: Response) -> None:
        if not 200 <= response.status < 300:
            raise ApiError(what, response.status, response.body, response.retry_after)


def _json(response: Response) -> dict[str, Any]:
    try:
        data = json.loads(response.body)
    except ValueError as err:
        raise ScalingoError("unexpected answer from Scalingo: not JSON") from err
    if not isinstance(data, dict):
        raise ScalingoError("unexpected answer from Scalingo: not a JSON object")
    return data
