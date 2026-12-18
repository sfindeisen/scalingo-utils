"""Errors reported to the user, grouped by exit status."""

from .console import printable

_EXCERPT_BYTES = 2000

_HINTS = {
    401: "the API token was rejected; is it valid and not revoked?",
    403: "the token's user may not do this; check its role on the app",
    404: "not found; check the app name and SCALINGO_REGION",
    429: "Scalingo is rate limiting; try again later",
}


class UsageError(Exception):
    """Wrong arguments or configuration; nothing was sent. Exit status 2."""


class ScalingoError(Exception):
    """A failure while talking to Scalingo or running git. Exit status 1."""


class TransportError(ScalingoError):
    """No HTTP answer at all: network, TLS or timeout."""


class ApiError(ScalingoError):
    """An HTTP answer other than 2xx."""

    def __init__(self, what: str, status: int, body: bytes,
                 retry_after: int | None = None) -> None:
        message = f"{what} failed with HTTP {status}"
        if status in _HINTS:
            message += f": {_HINTS[status]}"
        excerpt = printable(body[:_EXCERPT_BYTES].decode("utf-8", "replace")).strip()
        if excerpt:
            message += f"\n{excerpt}"
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after

    @property
    def transient(self) -> bool:
        return self.status == 429 or self.status >= 500
