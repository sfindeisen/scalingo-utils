"""The show-config command: list each setting, where it comes from and what
is wrong with it. Nothing is sent over the network."""

import functools
from collections.abc import Callable, Mapping

from . import config
from .config import Setting
from .errors import UsageError

MASK_MIN_LENGTH = 24


def mask(secret: str) -> str:
    """Show only the ends of a secret: enough to tell tokens apart."""
    if len(secret) < MASK_MIN_LENGTH:
        return f"<{len(secret)} characters>"
    return f"{secret[:6]}...{secret[-4:]}"


def run(environ: Mapping[str, str]) -> int:
    """Print the settings; exit status 2 if any of them is unusable."""
    rows: list[tuple[str, str, str]] = []

    def show(name: str, resolve: Callable[[], Setting], secret: bool = False) -> Setting | None:
        try:
            setting = resolve()
        except UsageError as err:
            rows.append((name, "-", f"error: {err}"))
            return None
        rows.append((name, mask(setting.value) if secret else setting.value, setting.source))
        return setting

    region = show("region", lambda: config.region(environ))
    if region is not None:
        show("API URL", lambda: config.api_url(environ, region.value))
    else:
        rows.append(("API URL", "-", "error: needs a valid region"))
    show("auth URL", lambda: config.auth_url(environ))
    show("API token", lambda: config.api_token(environ), secret=True)
    for name, variable, resolve, secret in (
            ("GitLab user", config.GITLAB_USER_VARIABLE, config.gitlab_user, False),
            ("GitLab token", config.GITLAB_TOKEN_VARIABLE, config.gitlab_token, True)):
        if environ.get(variable):
            show(name, functools.partial(resolve, environ), secret)
        else:
            rows.append((name, "-", f"not set; only deploy --gitlab needs {variable}"))

    width = [max(len(row[i]) for row in rows) for i in (0, 1)]
    for name, value, source in rows:
        print(f"{name:<{width[0]}}  {value:<{width[1]}}  {source}")
    return 2 if any(source.startswith("error:") for _, _, source in rows) else 0
