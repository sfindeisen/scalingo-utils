import unittest

from scalingo_utils import rules
from scalingo_utils.console import printable

# Matches and near misses for every rule.
CASES = {
    "APP_NAME": (
        ["my-app", "abc123", "a1-b2-c3", "a" * 48],
        ["My-app", "-myapp", "myapp-", "my--app", "my_app", "my app",
         "my-app\n", "short", "a" * 49],
    ),
    "REGION": (
        ["osc-fr1", "osc-secnum-fr1"],
        ["OSC-fr1", "osc_fr1", "-osc", "osc-", "osc fr1", ""],
    ),
    "BASE_URL": (
        ["https://api.osc-fr1.scalingo.com", "https://localhost:8443"],
        ["http://api.osc-fr1.scalingo.com", "https://api.test/",
         "https://api.test/v1", "https://api test", "https://api.test:123456",
         "https://", 'https://api.test"x', "https://api.test\n"],
    ),
    "API_TOKEN": (
        ["tk-us-0123456789abcdef", "tk-us-A_b-C"],
        ["tk-us-a", "tk-us-abc def", 'tk-us-"abc"', "tk-us-abcdef\r",
         "tk-us-abc=def", "tk-us-abcdef\n", "t" * 257],
    ),
    "BEARER_TOKEN": (
        ["eyJhbGciOiJIUzI1NiJ9.eyJ4Ijp0cnVlfQ.c2ln", "abcdefghijklmnop==",
         "a.b-c_d~e+f/ghijklmn"],
        ["abcdefghijklmno", "abcdefghij klmnop", 'abcdefghijklmnop"',
         "abcdefghij=klmnop", "abcdefghijklmnop\n"],
    ),
    "SIGNED_URL": (
        ["https://api.test/v1/sources/s1?token=x",
         "https://s.test/a/b?x=1&y=%2F;z=(c)*,'d'+e!"],
        ["http://s.test/a", "https://", "https://s.test/a b",
         'https://s.test/"a"', "https://s.test/a\\b", "https://s.test/a\nb",
         "https://s.test/<a>"],
    ),
    "RETRY_AFTER": (
        ["0", "7", "120"],
        ["", "-1", "1.5", "Wed, 21 Oct 2026 07:28:00 GMT", "123456"],
    ),
    "DECIMAL": (
        ["1", "60", "100000"],
        ["", "0", "060", "-1", "1e3", " 60", "1234567"],
    ),
    "GIT_REF": (
        ["HEAD", "v1.2.3", "feature/x", "HEAD~2", "master@{1}", "0123abc"],
        ["", "-x", "--output=x", "a b", "a\tb", "a\nb", "r" * 256],
    ),
    "COMMIT_ID": (
        ["0" * 40, "f" * 64],
        ["0" * 39, "0" * 41, "A" * 40, "g" * 40, "0" * 40 + "\n"],
    ),
    "DEPLOYMENT_ID": (
        ["dep-42", "123e4567-e89b-12d3-a456-426655440000"],
        ["", "../x", "a/b", "a b", "d" * 65],
    ),
    "GITLAB_REPO_URL": (
        ["https://gitlab.com/group/project.git", "https://git.example.com:8443/a/b/c",
         "https://gitlab.com/my_group/my.project"],
        ["http://gitlab.com/group/project.git", "https://gitlab.com",
         "https://gitlab.com/", "https://user:pw@gitlab.com/g/p.git",
         "https://gitlab.com/g/../p.git", "https://gitlab.com/g/./p",
         "https://gitlab.com/g/p.git?x=1", "https://gitlab.com/g p/x",
         "https://gitlab.com//g/p", "file:///srv/git/p.git"],
    ),
    "GITLAB_USER": (
        ["gitlab+deploy-token-42", "deployer", "my.deploy_user"],
        ["", "+x", "-x", "user name", "user:x", "user\n"],
    ),
    "GITLAB_TOKEN": (
        ["gldt-0123456789abcdefABCD", "abcdefgh12345678"],
        ["short", "gldt-0123 456789", "gldt-abc:def0", "gldt-0123456789\n"],
    ),
    "LOG_FILTER": (
        ["web", "web-1", "web|worker", "worker.*"],
        ["", "web worker", "web\tworker", "web\n", "caf\u00e9", "w" * 101],
    ),
    "DEPLOYMENT_STATUS": (
        ["success", "building", "build-error", "crashed-error"],
        ["Success", "build_error", "-error", "error-", "build error", ""],
    ),
}


class RulesTest(unittest.TestCase):
    def test_matches_and_near_misses(self):
        for name, (good, bad) in CASES.items():
            rule = getattr(rules, name)
            for value in good:
                with self.subTest(rule=name, value=value):
                    self.assertTrue(rule.accepts(value))
            for value in bad:
                with self.subTest(rule=name, value=value):
                    self.assertFalse(rule.accepts(value))

    def test_lfs_attribute(self):
        for line in ["*.psd filter=lfs diff=lfs merge=lfs -text", "big filter=lfs",
                     "a\nb filter=lfs\nc"]:
            with self.subTest(line=line):
                self.assertIsNotNone(rules.LFS_ATTRIBUTE.search(line))
        for line in ["a filter=lfsx", "a xfilter=lfs", "a filter=lfs-old", "a diff=lfs"]:
            with self.subTest(line=line):
                self.assertIsNone(rules.LFS_ATTRIBUTE.search(line))

    def test_printable_strips_escapes_and_controls(self):
        self.assertEqual(printable("\x1b[1;31mred\x1b[0m \x1b[?25l[plain]\r\n"),
                         "red [plain]\n")
        self.assertEqual(printable("tab\tand\nnewline stay\x07\x7f"),
                         "tab\tand\nnewline stay")


if __name__ == "__main__":
    unittest.main()
