"""The logs command: print the most recent log lines of an app."""

import sys
import urllib.parse

from . import rules
from .api import MAX_TEXT_BYTES, Client, string_field
from .console import printable

DEFAULT_LINES = 100
MAX_LINES = 100_000


def run(client: Client, app: str, lines: int, filter_: str | None = None) -> int:
    data = client.get_json("getting the logs URL", f"/v1/apps/{app}/logs")
    url = string_field(data, "logs_url", rule=rules.SIGNED_URL)
    params = {"n": str(lines)}
    if filter_ is not None:
        params["filter"] = filter_
    response = client.get_signed("reading the logs", with_query(url, params),
                                 accept="text/plain", max_bytes=MAX_TEXT_BYTES)
    sys.stdout.write(printable(response.body.decode("utf-8", "replace")))
    sys.stdout.flush()
    return 0


def with_query(url: str, params: dict[str, str]) -> str:
    """Set the given query parameters, keeping the others, such as the
    token that signs the URL."""
    parts = urllib.parse.urlsplit(url)
    query = [(name, value)
             for name, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if name not in params]
    query.extend(params.items())
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
