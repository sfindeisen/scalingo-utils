"""Configuration from the environment, and the API token file."""

import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import rules
from .errors import UsageError

DEFAULT_REGION = "osc-fr1"
DEFAULT_AUTH_URL = "https://auth.scalingo.com"
DEFAULT_TOKEN_FILE = "~/.config/scalingo/api-token"
MAX_TOKEN_FILE_BYTES = 1024


@dataclass(frozen=True)
class Config:
    region: str
    api_url: str
    auth_url: str
    token: str = field(repr=False)


def load_config(environ: Mapping[str, str]) -> Config:
    """Read the configuration; an empty variable counts as unset."""
    region = environ.get("SCALINGO_REGION") or DEFAULT_REGION
    if not rules.REGION.accepts(region):
        raise UsageError(f"invalid SCALINGO_REGION: {region!r}")
    api_url = environ.get("SCALINGO_API_URL") or f"https://api.{region}.scalingo.com"
    auth_url = environ.get("SCALINGO_AUTH_URL") or DEFAULT_AUTH_URL
    for name, url in (("SCALINGO_API_URL", api_url), ("SCALINGO_AUTH_URL", auth_url)):
        if not rules.BASE_URL.accepts(url):
            raise UsageError(f"{name} must be https://HOST[:PORT] without a path")
    return Config(region, api_url, auth_url, api_token(environ))


def api_token(environ: Mapping[str, str]) -> str:
    """The token from SCALINGO_API_TOKEN if it is set, otherwise from the
    token file."""
    token = environ.get("SCALINGO_API_TOKEN")
    if token:
        if not rules.API_TOKEN.accepts(token):
            raise UsageError("SCALINGO_API_TOKEN must hold one API token")
        return token
    token_file = environ.get("SCALINGO_API_TOKEN_FILE") or DEFAULT_TOKEN_FILE
    return read_token(Path(token_file).expanduser())


def read_token(path: Path) -> str:
    """Read the API token, refusing a file that other users could read or
    replace, as ssh does for private keys."""
    shown = repr(str(path))
    try:
        info = path.stat()
    except OSError as err:
        raise UsageError(f"cannot read the token file {shown}: {err.strerror}") from err
    if not stat.S_ISREG(info.st_mode):
        raise UsageError(f"the token file {shown} is not a regular file")
    if info.st_uid != os.geteuid():
        raise UsageError(f"the token file {shown} is not owned by you")
    if info.st_mode & 0o077:
        raise UsageError(f"the token file {shown} is accessible to others "
                         f"(mode {stat.S_IMODE(info.st_mode):o}); run: chmod 600 {shown}")
    if info.st_size > MAX_TOKEN_FILE_BYTES:
        raise UsageError(f"the token file {shown} is too large to hold one token")
    try:
        # Bytes, not text, so that a stray "\r" is not translated away.
        token = path.read_bytes().decode("ascii").removesuffix("\n")
    except (OSError, UnicodeDecodeError) as err:
        raise UsageError(f"cannot read the token file {shown}: {err}") from err
    if not rules.API_TOKEN.accepts(token):
        raise UsageError(f"the token file {shown} must hold one API token on one line")
    return token
