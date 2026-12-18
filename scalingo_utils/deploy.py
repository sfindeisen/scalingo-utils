"""The deploy command: pack one commit with git archive, upload it to
Scalingo, start an archive deployment and wait for its result."""

import base64
import io
import os
import random
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import rules
from .api import MAX_TEXT_BYTES, Client, string_field
from .console import note, printable
from .errors import ApiError, ScalingoError, TransportError, UsageError

DEFAULT_TIMEOUT = 1800   # seconds
POLL_INTERVAL = 5        # seconds between status checks
MAX_BACKOFF = 60         # seconds, cap for retry delays and Retry-After
MAX_POLL_FAILURES = 8    # transient errors in a row before giving up
OUTPUT_TAIL_LINES = 40
FETCH_TIMEOUT = 600      # seconds for fetching a commit from GitLab
# Protocols git may use to fetch from GitLab; the tests use "file".
GITLAB_PROTOCOLS = "https"
# Variables that could change where git sends the deploy token, prompt for
# credentials, or log them.
_UNSAFE_GIT_VARIABLES = ("GIT_CONFIG", "GIT_TRACE", "GIT_CURL_VERBOSE",
                         "GIT_ASKPASS", "SSH_ASKPASS")

EXIT_FAILED = 1
EXIT_TIMEOUT = 3


@dataclass(frozen=True)
class GitLabSource:
    """A GitLab repository, and the deploy token that may read it."""
    url: str
    user: str
    token: str = field(repr=False)


def run(client: Client, app: str, ref: str, *, wait: bool = True,
        timeout: int = DEFAULT_TIMEOUT, dry_run: bool = False,
        gitlab: GitLabSource | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic) -> int:
    commit, archive = prepare(ref, gitlab)
    if dry_run:
        return simulate(client, app, commit, archive, wait, timeout)

    source = client.post_json("creating an upload URL", "/v1/sources")
    upload_url = string_field(source, "source", "upload_url", rule=rules.SIGNED_URL)
    download_url = string_field(source, "source", "download_url", rule=rules.SIGNED_URL)
    client.put_signed("uploading the archive", upload_url, archive, "application/x-gzip")

    started = client.post_json(
        "starting the deployment", f"/v1/apps/{app}/deployments",
        {"deployment": {"source_url": download_url, "git_ref": commit}})
    deployment = string_field(started, "deployment", "id", rule=rules.DEPLOYMENT_ID)
    note(f"deployment {deployment} of {commit[:12]} to {app} started")
    if not wait:
        print(deployment)
        return 0

    try:
        status = wait_for(client, app, deployment, timeout, sleep, clock)
    except KeyboardInterrupt:
        note(f"interrupted; deployment {deployment} continues on Scalingo")
        raise
    if status is None:
        note(f"error: no result after {timeout}s; deployment {deployment} may still finish")
        return EXIT_TIMEOUT
    if status != "success":
        note(f"error: deployment {deployment} ended with status {status}")
        print_output_tail(client, app, deployment)
        return EXIT_FAILED
    note(f"deployed {commit[:12]} to {app}")
    print(deployment)
    return 0


def simulate(client: Client, app: str, commit: str, archive: bytes,
             wait: bool, timeout: int) -> int:
    """Check what can be checked without changing anything on Scalingo,
    and print what a real run would do."""
    data = client.get_json("checking the app", f"/v1/apps/{app}")
    string_field(data, "app", "name", rule=rules.APP_NAME)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        files = sum(member.isfile() for member in tar)
    note("dry run: the API token works and the app exists; nothing was uploaded or deployed")
    print(f"would upload commit {commit}: {files} file{'' if files == 1 else 's'}, "
          f"{len(archive)} bytes")
    print(f"would start an archive deployment of it to {app}")
    if wait:
        print(f"would wait up to {timeout}s for the result")
    return 0


def prepare(ref: str, gitlab: GitLabSource | None) -> tuple[str, bytes]:
    """Resolve ref in the local repository, or fetch it from GitLab, and
    return the commit ID and the archive to deploy."""
    if gitlab is None:
        commit = resolve_commit(ref)
        warn_about_uncommitted_changes(commit)
        warn_about_content(commit)
        return commit, pack(commit)
    with tempfile.TemporaryDirectory(prefix="scalingo-utils-") as repo:
        commit = fetch_from_gitlab(gitlab, ref, repo)
        warn_about_content(commit, repo)
        return commit, pack(commit, repo)


def fetch_from_gitlab(source: GitLabSource, ref: str, repo: str) -> str:
    """Fetch only the commit at ref into a new bare repository."""
    if git("init", "--quiet", "--bare", repo).returncode != 0:
        raise ScalingoError(f"cannot create a git repository in {repo}")
    note(f"fetching {ref} from {source.url}")
    result = git("fetch", "--quiet", "--depth=1", "--no-tags", "--end-of-options",
                 source.url, ref, repo=repo, env=gitlab_environment(source),
                 timeout=FETCH_TIMEOUT)
    if result.returncode != 0:
        # A rejected token shows up as git failing to prompt for a username.
        raise ScalingoError(
            f"fetching {ref!r} from {source.url} failed; check the URL, the ref, "
            "and that the deploy token is valid and has the read_repository scope:\n"
            + printable(result.stderr.decode("utf-8", "replace")).strip())
    return resolve_commit("FETCH_HEAD", repo)


def gitlab_environment(source: GitLabSource) -> dict[str, str]:
    """The environment for fetching from GitLab. The deploy token travels in
    an HTTP header set through the environment, which, unlike the command
    line, other users cannot read. Your git configuration, credential
    helpers, prompts, tracing and redirects are left out, so that the token
    goes to the given URL only."""
    env = {name: value for name, value in os.environ.items()
           if not name.startswith(_UNSAFE_GIT_VARIABLES)}
    basic = base64.b64encode(f"{source.user}:{source.token}".encode()).decode()
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": GITLAB_PROTOCOLS,
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "http.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
        "GIT_CONFIG_KEY_1": "http.followRedirects",
        "GIT_CONFIG_VALUE_1": "false",
    })
    return env


def git(*args: str, repo: str | None = None, env: dict[str, str] | None = None,
        timeout: float | None = None) -> subprocess.CompletedProcess[bytes]:
    """Run git in repo, or in the current directory."""
    location = [] if repo is None else ["-C", repo]
    try:
        return subprocess.run(["git", *location, *args], capture_output=True, check=False,
                              env=env, timeout=timeout)
    except FileNotFoundError as err:
        raise UsageError("git is not installed") from err
    except subprocess.TimeoutExpired as err:
        raise ScalingoError(f"git {args[0]} took longer than {timeout}s") from err


def resolve_commit(ref: str, repo: str | None = None) -> str:
    if git("rev-parse", "--git-dir", repo=repo).returncode != 0:
        raise UsageError("not inside a git repository")
    result = git("rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}",
                 repo=repo)
    commit = result.stdout.decode("ascii", "replace").strip()
    if result.returncode != 0:
        raise UsageError(f"not a commit: {ref!r}")
    if not rules.COMMIT_ID.accepts(commit):
        raise ScalingoError("git printed an unexpected commit ID")
    return commit


def warn_about_uncommitted_changes(commit: str) -> None:
    head = git("rev-parse", "--verify", "--quiet", "HEAD").stdout.decode("ascii", "replace")
    if (head.strip() == commit
            and git("status", "--porcelain", "--untracked-files=no").stdout.strip()):
        note("note: uncommitted changes are not deployed")


def warn_about_content(commit: str, repo: str | None = None) -> None:
    """Point out what the archive of the commit will lack."""
    if git("cat-file", "-e", f"{commit}:.gitmodules", repo=repo).returncode == 0:
        note("warning: git submodules are not included in the archive")
    attributes = git("cat-file", "-p", f"{commit}:.gitattributes", repo=repo)
    if (attributes.returncode == 0
            and rules.LFS_ATTRIBUTE.search(attributes.stdout.decode("utf-8", "replace"))):
        note("warning: Git LFS files are archived as pointer files")


def pack(commit: str, repo: str | None = None) -> bytes:
    """Scalingo wants a gzipped tarball with one top-level directory."""
    result = git("archive", "--format=tar.gz", "--prefix=app/", commit, repo=repo)
    if result.returncode != 0:
        raise ScalingoError("git archive failed: "
                            + printable(result.stderr.decode("utf-8", "replace")).strip())
    note(f"packed {commit[:12]} ({len(result.stdout)} bytes)")
    return result.stdout


def wait_for(client: Client, app: str, deployment: str, timeout: int,
             sleep: Callable[[float], None], clock: Callable[[], float]) -> str | None:
    """Return the final status, or None at the timeout. Transient errors
    are retried with capped exponential backoff, honoring Retry-After."""
    path = f"/v1/apps/{app}/deployments/{deployment}"
    deadline = clock() + timeout
    last = None
    failures = 0
    while clock() < deadline:
        try:
            data = client.get_json("checking the deployment", path)
        except (TransportError, ApiError) as err:
            if isinstance(err, ApiError) and not err.transient:
                raise
            failures += 1
            if failures > MAX_POLL_FAILURES:
                raise ScalingoError(f"gave up checking deployment {deployment}; "
                                    f"it may still finish: {err}") from err
            retry_after = err.retry_after if isinstance(err, ApiError) else None
            delay = min(retry_after if retry_after is not None
                        else POLL_INTERVAL * 2 ** (failures - 1), MAX_BACKOFF)
            reason = f"HTTP {err.status}" if isinstance(err, ApiError) else str(err)
            note(f"status check failed ({reason}); retrying in {delay}s")
            sleep(delay + random.uniform(0, 2))
            continue
        failures = 0
        status = string_field(data, "deployment", "status", rule=rules.DEPLOYMENT_STATUS)
        if status != last:
            note(f"status: {status}")
            last = status
        if status in ("success", "aborted") or status.endswith("-error"):
            return status
        sleep(POLL_INTERVAL)
    return None


def print_output_tail(client: Client, app: str, deployment: str) -> None:
    try:
        response = client.call("reading the build output", "GET",
                               f"/v1/apps/{app}/deployments/{deployment}/output",
                               accept="text/plain", max_bytes=MAX_TEXT_BYTES)
    except ScalingoError as err:
        note(f"the build output is not available: {err}")
        return
    lines = printable(response.body.decode("utf-8", "replace")).splitlines()
    tail = lines[-OUTPUT_TAIL_LINES:]
    note(f"last {len(tail)} lines of the build output:")
    for line in tail:
        print(line, file=sys.stderr)
