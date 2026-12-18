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
GITLAB_USER_VARIABLE = "GITLAB_DEPLOY_USER"
GITLAB_TOKEN_VARIABLE = "GITLAB_DEPLOY_TOKEN"


@dataclass(frozen=True)
class Config:
    region: str
    api_url: str
    auth_url: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class Setting:
    """A setting's value and where it came from."""
    value: str = field(repr=False)
    source: str


def load_config(environ: Mapping[str, str]) -> Config:
    """Read the configuration; an empty variable counts as unset."""
    region_ = region(environ).value
    return Config(region_, api_url(environ, region_).value, auth_url(environ).value,
                  api_token(environ).value)


def region(environ: Mapping[str, str]) -> Setting:
    setting = _variable(environ, "SCALINGO_REGION", DEFAULT_REGION)
    if not rules.REGION.accepts(setting.value):
        raise UsageError(f"invalid SCALINGO_REGION: {setting.value!r}")
    return setting


def api_url(environ: Mapping[str, str], region_: str) -> Setting:
    return _base_url(environ, "SCALINGO_API_URL", f"https://api.{region_}.scalingo.com")


def auth_url(environ: Mapping[str, str]) -> Setting:
    return _base_url(environ, "SCALINGO_AUTH_URL", DEFAULT_AUTH_URL)


def api_token(environ: Mapping[str, str]) -> Setting:
    """The token from SCALINGO_API_TOKEN if it is set, otherwise from the
    token file."""
    token = environ.get("SCALINGO_API_TOKEN")
    if token:
        if not rules.API_TOKEN.accepts(token):
            raise UsageError("SCALINGO_API_TOKEN must hold one API token")
        return Setting(token, "SCALINGO_API_TOKEN")
    token_file = Path(_variable(environ, "SCALINGO_API_TOKEN_FILE",
                                DEFAULT_TOKEN_FILE).value).expanduser()
    return Setting(read_token(token_file), f"file {token_file}")


def gitlab_user(environ: Mapping[str, str]) -> Setting:
    return _required(environ, GITLAB_USER_VARIABLE, rules.GITLAB_USER)


def gitlab_token(environ: Mapping[str, str]) -> Setting:
    return _required(environ, GITLAB_TOKEN_VARIABLE, rules.GITLAB_TOKEN)


def _required(environ: Mapping[str, str], name: str, rule: rules.Rule) -> Setting:
    """A variable without a default; its value is never echoed."""
    value = environ.get(name)
    if not value:
        raise UsageError(f"{name} is not set; deploy --gitlab needs it")
    if not rule.accepts(value):
        raise UsageError(f"{name} is not valid")
    return Setting(value, name)


def _variable(environ: Mapping[str, str], name: str, default: str) -> Setting:
    value = environ.get(name)
    return Setting(value, name) if value else Setting(default, "default")


def _base_url(environ: Mapping[str, str], name: str, default: str) -> Setting:
    setting = _variable(environ, name, default)
    if not rules.BASE_URL.accepts(setting.value):
        raise UsageError(f"{name} must be https://HOST[:PORT] without a path")
    return setting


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
