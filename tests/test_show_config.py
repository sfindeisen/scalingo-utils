import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from scalingo_utils import show_config

TOKEN = "tk-us-0123456789abcdefghijXy7Q"


class ShowConfigTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.token_file = Path(directory.name, "api-token")
        self.token_file.write_text(TOKEN + "\n")
        self.token_file.chmod(0o600)
        self.env = {"SCALINGO_API_TOKEN_FILE": str(self.token_file)}

    def show(self, env):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = show_config.run(env)
        return status, out.getvalue()

    def test_lists_settings_and_sources(self):
        status, out = self.show({**self.env, "SCALINGO_REGION": "osc-secnum-fr1"})
        self.assertEqual(status, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0].split(), ["region", "osc-secnum-fr1", "SCALINGO_REGION"])
        self.assertEqual(lines[1].split(),
                         ["API", "URL", "https://api.osc-secnum-fr1.scalingo.com", "default"])
        self.assertIn(f"file {self.token_file}", lines[3])

    def test_masks_the_token(self):
        _, out = self.show(self.env)
        self.assertIn("tk-us-...Xy7Q", out)
        self.assertNotIn(TOKEN, out)

    def test_names_the_token_variable(self):
        _, out = self.show({**self.env, "SCALINGO_API_TOKEN": "tk-us-fromtheenvironment0"})
        self.assertIn("SCALINGO_API_TOKEN", out)
        self.assertNotIn("fromtheenvironment", out)

    def test_gitlab_settings_are_optional(self):
        status, out = self.show(self.env)
        self.assertEqual(status, 0)
        self.assertIn("not set; only deploy --gitlab needs GITLAB_DEPLOY_TOKEN", out)
        status, out = self.show({**self.env, "GITLAB_DEPLOY_USER": "gitlab+deploy-token-42",
                                 "GITLAB_DEPLOY_TOKEN": "gldt-0123456789abcdefABCD"})
        self.assertEqual(status, 0)
        self.assertIn("gitlab+deploy-token-42", out)
        self.assertIn("gldt-0...ABCD", out)
        self.assertNotIn("0123456789", out)

    def test_reports_problems(self):
        self.token_file.chmod(0o644)
        status, out = self.show({**self.env, "SCALINGO_REGION": "Osc"})
        self.assertEqual(status, 2)
        self.assertIn("error: invalid SCALINGO_REGION", out)
        self.assertIn("error: needs a valid region", out)
        self.assertIn("chmod 600", out)

    def test_mask(self):
        self.assertEqual(show_config.mask("x" * 23), "<23 characters>")
        self.assertEqual(show_config.mask("abcdef" + "x" * 14 + "wxyz"), "abcdef...wxyz")


if __name__ == "__main__":
    unittest.main()
