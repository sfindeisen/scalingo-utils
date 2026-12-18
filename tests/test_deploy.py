import base64
import contextlib
import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock

from scalingo_utils import deploy
from scalingo_utils.api import Client
from scalingo_utils.errors import ApiError, ScalingoError, TransportError, UsageError

from .fake_scalingo import (APP, CONFIG, DEPLOYMENT, DOWNLOAD_URL, FakeClock,
                            FakeScalingo, GitRepoTestCase)


class DeployTest(GitRepoTestCase):
    def deploy(self, fake, ref="HEAD", **options):
        clock = FakeClock()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = deploy.run(Client(CONFIG, fake), APP, ref,
                                sleep=clock.sleep, clock=clock, **options)
        return status, out.getvalue(), err.getvalue(), clock

    def test_success(self):
        fake = FakeScalingo(["queued", "building", "success"])
        status, out, err, _ = self.deploy(fake)
        self.assertEqual(status, 0)
        self.assertEqual(out, f"{DEPLOYMENT}\n")
        self.assertIn("status: building", err)
        self.assertEqual(fake.deployment_request, {"deployment": {
            "source_url": DOWNLOAD_URL, "git_ref": self.git("rev-parse", "HEAD")}})
        with tarfile.open(fileobj=io.BytesIO(fake.uploaded), mode="r:gz") as archive:
            self.assertEqual(archive.extractfile("app/README").read(), b"v2\n")

    def test_deploys_the_given_ref(self):
        fake = FakeScalingo()
        self.deploy(fake, "v1")
        self.assertEqual(fake.deployment_request["deployment"]["git_ref"],
                         self.git("rev-parse", "v1^{commit}"))

    def test_failed_build_shows_clean_output(self):
        status, _, err, _ = self.deploy(FakeScalingo(["building", "build-error"]))
        self.assertEqual(status, deploy.EXIT_FAILED)
        self.assertIn("ended with status build-error", err)
        self.assertIn("boom", err)
        self.assertNotIn("\x1b", err)

    def test_timeout(self):
        status, out, err, _ = self.deploy(FakeScalingo(["building"]), timeout=60)
        self.assertEqual(status, deploy.EXIT_TIMEOUT)
        self.assertEqual(out, "")
        self.assertIn("may still finish", err)

    def test_no_wait(self):
        fake = FakeScalingo()
        status, out, _, _ = self.deploy(fake, wait=False)
        self.assertEqual((status, out), (0, f"{DEPLOYMENT}\n"))
        self.assertFalse([u for u in fake.urls("GET") if DEPLOYMENT in u])

    def test_dry_run_changes_nothing(self):
        fake = FakeScalingo()
        status, out, err, _ = self.deploy(fake, dry_run=True)
        self.assertEqual(status, 0)
        self.assertIn(f"would upload commit {self.git('rev-parse', 'HEAD')}: 1 file,", out)
        self.assertIn(f"to {APP}", out)
        self.assertIn("nothing was uploaded", err)
        self.assertEqual(fake.urls("PUT"), [])
        self.assertEqual([u for u in fake.urls("POST") if "/tokens/" not in u], [])

    def test_dry_run_checks_the_app(self):
        with (self.assertRaisesRegex(ApiError, "HTTP 404"),
              contextlib.redirect_stderr(io.StringIO())):
            deploy.run(Client(CONFIG, FakeScalingo()), "other-app", "HEAD", dry_run=True)

    def test_retries_transient_errors(self):
        fake = FakeScalingo([(503, None), (429, 7), TransportError, "success"])
        status, _, err, clock = self.deploy(fake)
        self.assertEqual(status, 0)
        self.assertIn("retrying in 5s", err)
        self.assertIn("retrying in 7s", err)
        self.assertIn("retrying in 20s", err)
        self.assertEqual(len(clock.sleeps), 3)

    def test_gives_up_after_many_transient_errors(self):
        with self.assertRaisesRegex(ScalingoError, "gave up"):
            self.deploy(FakeScalingo([(503, None)]))

    def test_does_not_retry_other_errors(self):
        with self.assertRaises(ApiError):
            self.deploy(FakeScalingo([(404, None)]))

    def test_refuses_an_invalid_upload_url(self):
        fake = FakeScalingo()
        fake.sources_answer = {"source": {"upload_url": "http://insecure.test/x",
                                          "download_url": DOWNLOAD_URL}}
        with self.assertRaisesRegex(ScalingoError, "source.upload_url"):
            self.deploy(fake)
        self.assertEqual(fake.urls("PUT"), [])

    def test_unknown_ref_sends_nothing(self):
        fake = FakeScalingo()
        with self.assertRaisesRegex(UsageError, "not a commit"):
            self.deploy(fake, "nosuchref")
        self.assertEqual(fake.requests, [])

    def test_warns_about_content_left_out(self):
        self.git("checkout", "-q", "-b", "lfs")
        self.write(".gitattributes", "*.bin filter=lfs diff=lfs merge=lfs -text\n")
        self.write(".gitmodules", '[submodule "x"]\n')
        self.git("add", ".gitattributes", ".gitmodules")
        self.git("commit", "-q", "-m", "lfs")
        self.write("README", "dirty\n")
        _, _, err, _ = self.deploy(FakeScalingo())
        self.assertIn("Git LFS", err)
        self.assertIn("submodules", err)
        self.assertIn("uncommitted changes", err)


class GitLabDeployTest(GitRepoTestCase):
    """Deploys from the test repository as if it were on GitLab, fetching
    over file:// instead of HTTPS, from a directory outside any repository."""

    TOKEN = "gldt-secret0123456789abcd"

    def setUp(self):
        super().setUp()
        protocols = mock.patch.object(deploy, "GITLAB_PROTOCOLS", "file")
        protocols.start()
        self.addCleanup(protocols.stop)
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        os.chdir(elsewhere.name)
        self.source = deploy.GitLabSource(f"file://{self.repo}", "gitlab+deploy-token-42",
                                          self.TOKEN)

    def deploy(self, fake, ref="HEAD"):
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            return deploy.run(Client(CONFIG, fake), APP, ref, gitlab=self.source,
                              sleep=lambda _: None)

    def test_deploys_the_default_branch(self):
        fake = FakeScalingo()
        self.assertEqual(self.deploy(fake), 0)
        self.assertEqual(fake.deployment_request["deployment"]["git_ref"],
                         self.git("rev-parse", "HEAD"))
        with tarfile.open(fileobj=io.BytesIO(fake.uploaded), mode="r:gz") as archive:
            self.assertEqual(archive.extractfile("app/README").read(), b"v2\n")

    def test_deploys_a_tag(self):
        fake = FakeScalingo()
        self.deploy(fake, "v1")
        self.assertEqual(fake.deployment_request["deployment"]["git_ref"],
                         self.git("rev-parse", "v1^{commit}"))

    def test_unknown_ref(self):
        fake = FakeScalingo()
        with self.assertRaisesRegex(ScalingoError, "read_repository"):
            self.deploy(fake, "nosuchref")
        self.assertEqual(fake.requests, [])

    def test_token_is_not_on_any_command_line(self):
        with mock.patch("subprocess.run", wraps=subprocess.run) as run:
            self.deploy(FakeScalingo())
        header = base64.b64encode(f"gitlab+deploy-token-42:{self.TOKEN}".encode()).decode()
        for call in run.call_args_list:
            command = " ".join(call.args[0])
            self.assertNotIn(self.TOKEN, command)
            self.assertNotIn(header, command)


class GitLabEnvironmentTest(unittest.TestCase):
    def test_sends_the_token_to_the_url_only(self):
        source = deploy.GitLabSource("https://gitlab.test/g/p.git", "user", "gldt-secret0123")
        with mock.patch.dict(os.environ, {"GIT_TRACE_CURL": "1", "GIT_ASKPASS": "/bin/x",
                                          "GIT_CONFIG_PARAMETERS": "'http.proxy'='x'",
                                          "HOME": "/home/test"}):
            env = deploy.gitlab_environment(source)
        self.assertEqual(env["GIT_CONFIG_KEY_0"], "http.extraHeader")
        self.assertEqual(env["GIT_CONFIG_VALUE_0"], "Authorization: Basic "
                         + base64.b64encode(b"user:gldt-secret0123").decode())
        self.assertEqual((env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]),
                         ("http.followRedirects", "false"))
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        for name in ("GIT_TRACE_CURL", "GIT_ASKPASS", "GIT_CONFIG_PARAMETERS"):
            self.assertNotIn(name, env)
        self.assertEqual(env["HOME"], "/home/test")


if __name__ == "__main__":
    unittest.main()
