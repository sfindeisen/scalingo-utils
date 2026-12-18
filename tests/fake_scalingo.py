"""A fake Scalingo API and helpers shared by the command tests."""

import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from scalingo_utils.api import Request, Response
from scalingo_utils.config import Config
from scalingo_utils.errors import TransportError

API = "https://api.test.invalid"
AUTH = "https://auth.test.invalid"
TOKEN = "tk-us-0123456789abcdef"
BEARER = "eyJhbGciOiJIUzI1NiJ9.eyJ4Ijp0cnVlfQ.c2ln"
UPLOAD_URL = "https://storage.test.invalid/upload?token=up-1"
DOWNLOAD_URL = "https://api.test.invalid/v1/sources/src-1?token=down-1"
APP = "demo-app"
DEPLOYMENT = "dep-42"
BUILD_OUTPUT = b"-----> Building\n\x1b[1;31mboom\x1b[0m\n-----> Build failed\n"
LOGS_URL = "https://logs.test.invalid/apps/demo-app/logs?token=log-1"
LOG_LINES = b"2026-12-18 web-1 started\n2026-12-18 web-1 \x1b[31merror\x1b[0m\n"
CONFIG = Config("osc-fr1", API, AUTH, TOKEN)


def answer(status: int, data=None, headers=None) -> Response:
    body = b"" if data is None else json.dumps(data).encode()
    return Response(status, headers or {}, body)


class FakeScalingo:
    """Answers like the Scalingo API and records what it was sent.

    statuses: what each deployment status check answers, in order; the
    last one repeats. A string is a deployment status, an (HTTP status,
    Retry-After) pair an error, and TransportError a network failure.
    """

    def __init__(self, statuses=("success",)):
        self.statuses = list(statuses)
        self.requests: list[Request] = []
        self.sources_answer = {"source": {"upload_url": UPLOAD_URL,
                                          "download_url": DOWNLOAD_URL}}
        self.logs_answer = {"logs_url": LOGS_URL}
        self.uploaded = None
        self.deployment_request = None

    def urls(self, method: str) -> list[str]:
        return [r.url for r in self.requests if r.method == method]

    def __call__(self, request: Request) -> Response:
        self.requests.append(request)
        if request.url == f"{AUTH}/v1/tokens/exchange":
            return answer(200, {"token": BEARER})
        if request.url == UPLOAD_URL and request.method == "PUT":
            self.uploaded = request.body
            return answer(200)
        if request.url.startswith(LOGS_URL.partition("?")[0] + "?") and request.method == "GET":
            return Response(200, {}, LOG_LINES)
        if request.headers.get("Authorization") != f"Bearer {BEARER}":
            return answer(401, {"error": "unauthorized"})
        route = (request.method, request.url.removeprefix(API))
        if route == ("POST", "/v1/sources"):
            return answer(201, self.sources_answer)
        if route == ("POST", f"/v1/apps/{APP}/deployments"):
            self.deployment_request = json.loads(request.body)
            return answer(201, {"deployment": {"id": DEPLOYMENT, "status": "queued"}})
        if route == ("GET", f"/v1/apps/{APP}/deployments/{DEPLOYMENT}"):
            return self._status()
        if route == ("GET", f"/v1/apps/{APP}/deployments/{DEPLOYMENT}/output"):
            return Response(200, {}, BUILD_OUTPUT)
        if route == ("GET", f"/v1/apps/{APP}"):
            return answer(200, {"app": {"id": "app-1", "name": APP}})
        if route == ("GET", f"/v1/apps/{APP}/logs"):
            return answer(200, self.logs_answer)
        return answer(404, {"error": "not found"})

    def _status(self) -> Response:
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        if status is TransportError:
            raise TransportError("cannot reach api.test.invalid: timed out")
        if isinstance(status, tuple):
            code, retry_after = status
            headers = {} if retry_after is None else {"retry-after": str(retry_after)}
            return answer(code, {"error": "busy"}, headers)
        return answer(200, {"deployment": {"id": DEPLOYMENT, "status": status}})


class FakeClock:
    """A clock that moves on when slept on, instead of waiting."""

    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class GitRepoTestCase(unittest.TestCase):
    """Runs each test in a fresh repository with two commits, v1 (tagged)
    and v2, of a README file."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = directory.name
        environment = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.git("init", "-q", "-b", "master")
        self.write("README", "v1\n")
        self.git("add", "README")
        self.git("commit", "-q", "-m", "v1")
        self.git("tag", "v1")
        self.write("README", "v2\n")
        self.git("commit", "-q", "-a", "-m", "v2")
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", self.repo, *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, name: str, text: str) -> None:
        with open(os.path.join(self.repo, name), "w", encoding="utf-8") as file:
            file.write(text)
