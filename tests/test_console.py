"""Exercise the HTTP boundary against an ephemeral mock. Never calls the real bridge."""
import http.client
import access
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

from bridge import Console, AUTHORITY


class ConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Console)
        cls.server.keys = access.new_keys()
        cls.actions = []
        cls.server.bridge = SimpleNamespace(change=cls.actions.append, public=lambda: {"pairs": []})
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def req(self, method, path, data="", **headers):
        c = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            headers.setdefault("X-Aridge-Key", self.server.keys["web" if path == "/api/web" else "panel"])
            c.request(method, path, data, {"Host": AUTHORITY, "Content-Type": "application/json", **headers})
            r = c.getresponse()
            self.assertEqual(r.getheader("Cache-Control"), "no-store")
            self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
            return r.status, r.read()
        finally:
            c.close()

    def test_reject_cross_site_and_missing_headers(self):
        self.actions.clear()
        for headers in ({}, {"X-Bridge":"1", "Origin":"https://outside.invalid"},
                        {"X-Bridge":"1", "Host":"outside.invalid"},
                        {"X-Bridge":"1", "Sec-Fetch-Site":"cross-site"},
                        {"X-Bridge":"1", "Content-Type":"text/plain"}):
            self.assertEqual(self.req("POST", "/api/action", '{"action":"stop_all"}', **headers)[0], 400)
        self.assertFalse(self.actions)

    def test_web_origin_separate_from_console(self):
        from webrelay import EXTENSION
        self.server.bridge.pairs = []
        self.server.bridge.web_update = SimpleNamespace(poll=lambda bridge, ready: {})
        self.server.bridge.lock = threading.RLock()
        for origin in ("https://gemini.google.com", "http://"+AUTHORITY, "chrome-extension://other"):
            self.assertEqual(self.req("POST", "/api/web", '{"op":"poll"}',
                **{"X-ThreadDuet":"1", "Origin":origin})[0],400)
        self.assertEqual(self.req("POST", "/api/web", '{"op":"poll"}',
            **{"X-ThreadDuet":"1", "Origin":EXTENSION})[0],200)
        self.assertEqual(self.req("POST", "/api/action", '{"action":"stop_all"}',
            **{"X-Bridge":"1", "Origin":EXTENSION})[0],400)

    def test_request_size_and_type(self):
        for data in ("", "1234", "null", "[]", "{", "a" * 65537):
            self.assertEqual(self.req("POST", "/api/action", data, **{"X-Bridge": "1"})[0], 400)

    def test_same_origin(self):
        self.actions.clear()
        h = {"X-Bridge": "1", "Origin": "http://" + AUTHORITY}
        self.assertEqual(self.req("POST", "/api/action", '{"action":"stop_all"}', **h)[0], 200)
        self.assertEqual(self.actions, [{"action": "stop_all"}])
        self.assertEqual(json.loads(self.req("GET", "/api/state")[1]), {"pairs": []})

    def test_long_local_action_body(self):
        self.actions.clear()
        data = {"action":"start","task":"测🌊"*20000}
        headers = {"X-Bridge":"1","Origin":"http://"+AUTHORITY}
        self.assertEqual(self.req("POST", "/api/action", json.dumps(data), **headers)[0], 200)
        self.assertEqual(self.actions, [data])

    def test_language_resources(self):
        html = self.req("GET", "/")[1].decode()
        self.assertLess(html.index('/i18n.js'), html.index('/app.js'))
        for lang in ("en", "zh"):
            self.assertIn(f'data-lang="{lang}"', html)
        for url, title in (("/guide", "使用说明"), ("/guide/en", "User Guide")):
            self.assertIn(title, self.req("GET", url)[1].decode().splitlines()[0])

    def test_static_allowlist(self):
        for path in ("/", "/index.html", "/app.js", "/style.css", "/i18n.js", "/guide", "/guide/en"):
            self.assertEqual(self.req("GET", path)[0], 200)
        for path in ("/local.json", "/state.json", "/../host.py", "/%2e%2e/bridge.py"):
            self.assertEqual(self.req("GET", path)[0], 404)


if __name__ == "__main__":
    unittest.main()
