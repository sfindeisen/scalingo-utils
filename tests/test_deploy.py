import contextlib
import io
import tarfile
import unittest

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


if __name__ == "__main__":
    unittest.main()
