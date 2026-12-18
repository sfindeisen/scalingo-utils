import os
import tempfile
import unittest
from pathlib import Path

from scalingo_utils.config import gitlab_token, gitlab_user, load_config
from scalingo_utils.errors import UsageError

TOKEN = "tk-us-0123456789abcdef"


class ConfigTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.token_file = Path(directory.name, "api-token")
        self.token_file.write_text(TOKEN + "\n")
        self.token_file.chmod(0o600)
        self.env = {"SCALINGO_API_TOKEN_FILE": str(self.token_file)}

    def test_defaults(self):
        config = load_config(self.env)
        self.assertEqual(config.region, "osc-fr1")
        self.assertEqual(config.api_url, "https://api.osc-fr1.scalingo.com")
        self.assertEqual(config.auth_url, "https://auth.scalingo.com")
        self.assertEqual(config.token, TOKEN)
        self.assertNotIn(TOKEN, repr(config))

    def test_region_selects_api(self):
        config = load_config({**self.env, "SCALINGO_REGION": "osc-secnum-fr1"})
        self.assertEqual(config.api_url, "https://api.osc-secnum-fr1.scalingo.com")

    def test_rejects_invalid_environment(self):
        for name, value in [("SCALINGO_REGION", "Osc"),
                            ("SCALINGO_API_URL", "http://api.test"),
                            ("SCALINGO_AUTH_URL", "https://auth.test/v1")]:
            with self.subTest(name=name), self.assertRaises(UsageError):
                load_config({**self.env, name: value})

    def test_rejects_token_file_others_can_read(self):
        self.token_file.chmod(0o644)
        with self.assertRaisesRegex(UsageError, "chmod 600"):
            load_config(self.env)

    def test_rejects_missing_token_file(self):
        self.token_file.unlink()
        with self.assertRaisesRegex(UsageError, "cannot read"):
            load_config(self.env)

    def test_rejects_malformed_token(self):
        for content in ["", "tk-us-abc def\n", f"{TOKEN}\n{TOKEN}\n", f"{TOKEN}\r\n"]:
            self.token_file.write_text(content)
            with self.subTest(content=content), self.assertRaises(UsageError):
                load_config(self.env)

    def test_token_from_environment_takes_precedence(self):
        self.token_file.unlink()
        other = "tk-us-fromtheenvironment0"
        self.assertEqual(load_config({**self.env, "SCALINGO_API_TOKEN": other}).token, other)

    def test_rejects_malformed_token_in_environment(self):
        bad = "tk-us-not a token"
        with self.assertRaises(UsageError) as caught:
            load_config({**self.env, "SCALINGO_API_TOKEN": bad})
        self.assertNotIn(bad, str(caught.exception))

    def test_gitlab_credentials(self):
        env = {"GITLAB_DEPLOY_USER": "gitlab+deploy-token-42",
               "GITLAB_DEPLOY_TOKEN": "gldt-0123456789abcdefABCD"}
        self.assertEqual(gitlab_user(env).value, "gitlab+deploy-token-42")
        self.assertEqual(gitlab_token(env).value, "gldt-0123456789abcdefABCD")
        with self.assertRaisesRegex(UsageError, "GITLAB_DEPLOY_TOKEN is not set"):
            gitlab_token({})
        with self.assertRaises(UsageError) as caught:
            gitlab_token({"GITLAB_DEPLOY_TOKEN": "gldt-not a token"})
        self.assertNotIn("not a token", str(caught.exception))

    @unittest.skipIf(os.geteuid() != 0, "only root can give a file away")
    def test_rejects_token_file_of_another_user(self):
        os.chown(self.token_file, 65534, -1)
        with self.assertRaisesRegex(UsageError, "not owned by you"):
            load_config(self.env)


if __name__ == "__main__":
    unittest.main()
