import base64
import json
import unittest

from scalingo_utils.api import Client, Request, Response, send, string_field
from scalingo_utils.config import Config
from scalingo_utils.errors import ApiError, ScalingoError, TransportError
from scalingo_utils import rules

TOKEN = "tk-us-0123456789abcdef"
BEARER = "eyJhbGciOiJIUzI1NiJ9.eyJ4Ijp0cnVlfQ.c2ln"
CONFIG = Config("osc-fr1", "https://api.test", "https://auth.test", TOKEN)


def json_response(status, data, headers=None):
    return Response(status, headers or {}, json.dumps(data).encode())


class ScriptedTransport:
    """Answers requests in order and records them."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.responses.pop(0)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class ClientTest(unittest.TestCase):
    def test_exchanges_token_once_and_sends_bearer(self):
        transport = ScriptedTransport(json_response(200, {"token": BEARER}),
                                      json_response(200, {"a": 1}),
                                      json_response(200, {"b": 2}))
        client = Client(CONFIG, transport)
        self.assertEqual(client.get_json("first", "/v1/x"), {"a": 1})
        self.assertEqual(client.get_json("second", "/v1/y"), {"b": 2})

        exchange, first, _ = transport.requests
        self.assertEqual((exchange.method, exchange.url),
                         ("POST", "https://auth.test/v1/tokens/exchange"))
        self.assertEqual(exchange.headers["Authorization"],
                         "Basic " + base64.b64encode(f":{TOKEN}".encode()).decode())
        self.assertEqual(exchange.body, b"")
        self.assertEqual(first.url, "https://api.test/v1/x")
        self.assertEqual(first.headers["Authorization"], f"Bearer {BEARER}")

    def test_renews_bearer_before_it_expires(self):
        clock = FakeClock()
        transport = ScriptedTransport(json_response(200, {"token": BEARER}),
                                      json_response(200, {}),
                                      json_response(200, {"token": BEARER}),
                                      json_response(200, {}))
        client = Client(CONFIG, transport, clock)
        client.get_json("first", "/v1/x")
        clock.now = 3400
        client.get_json("second", "/v1/x")
        self.assertEqual([r.url for r in transport.requests].count(
            "https://auth.test/v1/tokens/exchange"), 2)

    def test_post_sends_json(self):
        transport = ScriptedTransport(json_response(200, {"token": BEARER}),
                                      json_response(201, {"ok": True}))
        Client(CONFIG, transport).post_json("posting", "/v1/z", {"k": "v"})
        post = transport.requests[1]
        self.assertEqual(post.method, "POST")
        self.assertEqual(post.headers["Content-Type"], "application/json")
        self.assertEqual(json.loads(post.body), {"k": "v"})

    def test_error_explains_status(self):
        transport = ScriptedTransport(json_response(401, {"error": "invalid token"}))
        with self.assertRaises(ApiError) as caught:
            Client(CONFIG, transport).get_json("reading", "/v1/x")
        self.assertEqual(caught.exception.status, 401)
        self.assertIn("token was rejected", str(caught.exception))
        self.assertIn("invalid token", str(caught.exception))

    def test_error_keeps_retry_after(self):
        transport = ScriptedTransport(json_response(200, {"token": BEARER}),
                                      Response(429, {"retry-after": "7"}, b""))
        with self.assertRaises(ApiError) as caught:
            Client(CONFIG, transport).get_json("reading", "/v1/x")
        self.assertTrue(caught.exception.transient)
        self.assertEqual(caught.exception.retry_after, 7)

    def test_rejects_invalid_answers(self):
        for body in [b"not json", b"[1]", json.dumps({"token": "short"}).encode()]:
            transport = ScriptedTransport(Response(200, {}, body))
            with self.subTest(body=body), self.assertRaises(ScalingoError):
                Client(CONFIG, transport).get_json("reading", "/v1/x")

    def test_put_follows_https_redirect(self):
        transport = ScriptedTransport(
            Response(307, {"location": "https://store.test/b?sig=1"}, b""),
            Response(200, {}, b""))
        Client(CONFIG, transport).put_signed("uploading", "https://store.test/a",
                                             b"data", "application/x-gzip")
        self.assertEqual([(r.method, r.url, r.body) for r in transport.requests],
                         [("PUT", "https://store.test/a", b"data"),
                          ("PUT", "https://store.test/b?sig=1", b"data")])

    def test_put_refuses_redirect_off_https(self):
        transport = ScriptedTransport(
            Response(307, {"location": "http://store.test/b"}, b""))
        with self.assertRaisesRegex(ScalingoError, "non-HTTPS"):
            Client(CONFIG, transport).put_signed("uploading", "https://store.test/a",
                                                 b"data", "application/x-gzip")


class HelpersTest(unittest.TestCase):
    def test_string_field(self):
        data = {"source": {"upload_url": "https://s.test/u?t=1", "n": 1}}
        self.assertEqual(string_field(data, "source", "upload_url", rule=rules.SIGNED_URL),
                         "https://s.test/u?t=1")
        for keys in [("source", "n"), ("source", "missing"), ("nothing", "here")]:
            with self.subTest(keys=keys), self.assertRaises(ScalingoError):
                string_field(data, *keys, rule=rules.SIGNED_URL)

    def test_send_refuses_plain_http(self):
        with self.assertRaises(TransportError):
            send(Request("GET", "http://api.test/v1/x", {}))


if __name__ == "__main__":
    unittest.main()
