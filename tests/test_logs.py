import contextlib
import io
import unittest
import urllib.parse

from scalingo_utils import logs
from scalingo_utils.api import Client
from scalingo_utils.errors import ScalingoError

from .fake_scalingo import APP, CONFIG, LOGS_URL, FakeScalingo


class LogsTest(unittest.TestCase):
    def logs(self, fake, lines=100, filter_=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = logs.run(Client(CONFIG, fake), APP, lines, filter_)
        return status, out.getvalue()

    def test_prints_clean_lines(self):
        status, out = self.logs(FakeScalingo())
        self.assertEqual(status, 0)
        self.assertEqual(out, "2026-12-18 web-1 started\n2026-12-18 web-1 error\n")

    def test_asks_for_lines_and_filter_with_the_signed_url(self):
        fake = FakeScalingo()
        self.logs(fake, 500, "web|worker")
        request = fake.requests[-1]
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.url).query)
        self.assertEqual(query, {"token": ["log-1"], "n": ["500"], "filter": ["web|worker"]})
        self.assertNotIn("Authorization", request.headers)

    def test_refuses_an_invalid_logs_url(self):
        fake = FakeScalingo()
        fake.logs_answer = {"logs_url": "http://logs.test.invalid/x?token=1"}
        with self.assertRaisesRegex(ScalingoError, "logs_url"):
            self.logs(fake)

    def test_with_query_replaces_and_keeps_parameters(self):
        url = logs.with_query(LOGS_URL + "&n=1", {"n": "20"})
        self.assertEqual(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query),
                         [("token", "log-1"), ("n", "20")])


if __name__ == "__main__":
    unittest.main()
