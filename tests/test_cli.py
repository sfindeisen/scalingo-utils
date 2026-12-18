import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from scalingo_utils import __version__
from scalingo_utils.cli import EXIT_USAGE, main

from .fake_scalingo import API, APP, AUTH, DEPLOYMENT, TOKEN, FakeScalingo, GitRepoTestCase


def run(argv):
    """Run main; return (exit status, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = main(argv)
        except SystemExit as exit_:
            status = exit_.code
    return status, out.getvalue(), err.getvalue()


class ArgumentsTest(unittest.TestCase):
    def test_prints_version(self):
        self.assertEqual(run(["--version"])[:2], (0, f"scalingo-utils {__version__}\n"))

    def test_help_documents_environment(self):
        status, out, _ = run(["deploy", "--help"])
        self.assertEqual(status, 0)
        self.assertIn("SCALINGO_API_TOKEN_FILE", out)

    def test_rejects_bad_arguments(self):
        for argv in [[], ["deploy"], ["deploy", "My_App"], ["deploy", APP, "--", "-x"],
                     ["deploy", "--timeout", "59", APP], ["deploy", "--timeout", "1e3", APP],
                     ["deploy", APP, "a", "b"], ["bogus"], ["logs"],
                     ["logs", "-n", "0", APP], ["logs", "-n", "100001", APP],
                     ["logs", "--filter", "web worker", APP],
                     ["deploy", "--gitlab", "http://gitlab.test/g/p.git", APP],
                     ["deploy", "--gitlab", "https://u:p@gitlab.test/g/p.git", APP]]:
            with self.subTest(argv=argv):
                self.assertEqual(run(argv)[0], EXIT_USAGE)


class MainTest(GitRepoTestCase):
    def setUp(self):
        super().setUp()
        token_file = Path(self.repo, ".git", "api-token")
        token_file.write_text(TOKEN + "\n")
        token_file.chmod(0o600)
        environment = mock.patch.dict(os.environ, {
            "SCALINGO_API_TOKEN_FILE": str(token_file),
            "SCALINGO_API_URL": API, "SCALINGO_AUTH_URL": AUTH})
        environment.start()
        self.addCleanup(environment.stop)
        self.token_file = token_file

    def test_deploy(self):
        with mock.patch("scalingo_utils.api.send", FakeScalingo()):
            self.assertEqual(run(["deploy", "--no-wait", APP])[:2], (0, f"{DEPLOYMENT}\n"))

    def test_logs(self):
        with mock.patch("scalingo_utils.api.send", FakeScalingo()):
            status, out, _ = run(["logs", "-n", "5", APP])
        self.assertEqual(status, 0)
        self.assertIn("web-1 started", out)

    def test_show_config_needs_no_valid_configuration(self):
        self.token_file.chmod(0o644)
        status, out, _ = run(["show-config"])
        self.assertEqual(status, EXIT_USAGE)
        self.assertIn("chmod 600", out)

    def test_gitlab_needs_a_deploy_token(self):
        fake = FakeScalingo()
        with mock.patch("scalingo_utils.api.send", fake), mock.patch.dict(os.environ):
            os.environ.pop("GITLAB_DEPLOY_USER", None)
            status, _, err = run(["deploy", "--gitlab", "https://gitlab.test/g/p.git", APP])
        self.assertEqual(status, EXIT_USAGE)
        self.assertIn("GITLAB_DEPLOY_USER is not set", err)
        self.assertEqual(fake.requests, [])

    def test_configuration_error(self):
        self.token_file.chmod(0o644)
        fake = FakeScalingo()
        with mock.patch("scalingo_utils.api.send", fake):
            status, _, err = run(["deploy", APP])
        self.assertEqual(status, EXIT_USAGE)
        self.assertIn("chmod 600", err)
        self.assertEqual(fake.requests, [])

    def test_failure(self):
        with mock.patch("scalingo_utils.api.send", FakeScalingo()):
            status, _, err = run(["deploy", "other-app"])
        self.assertEqual(status, 1)
        self.assertIn("HTTP 404", err)


if __name__ == "__main__":
    unittest.main()
