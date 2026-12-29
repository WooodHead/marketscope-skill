import http.server
import io
import json
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import marketscope_query as mq  # noqa: E402


class FakeResponse:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._bytes = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class MarketScopeSkillTest(unittest.TestCase):
    def test_build_arguments_for_saas_competitors(self) -> None:
        ns = mq.parse_args(["get_saas_competitors", "--domain", "ahrefs.com"])
        self.assertEqual(mq.build_arguments(ns), {"domain": "ahrefs.com"})

    def test_build_arguments_requires_domain(self) -> None:
        ns = mq.parse_args(["get_saas_competitors"])
        with self.assertRaises(ValueError):
            mq.build_arguments(ns)

    def test_build_arguments_digital_platforms_and_clamp(self) -> None:
        ns = mq.parse_args(["search_digital_products", "--query", "notion", "--platforms", "gumroad, appsumo", "--limit", "99"])
        self.assertEqual(
            mq.build_arguments(ns),
            {"query": "notion", "limit": 50, "platforms": ["gumroad", "appsumo"]},
        )

    def test_query_sends_bearer_key_when_provided(self) -> None:
        captured = {}

        def fake_open(req, timeout=30):  # type: ignore[no-untyped-def]
            captured["url"] = req.full_url
            captured["auth"] = req.get_header("Authorization")
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return FakeResponse({"ok": True, "tier": "pro", "results": []})

        status, data = mq.query_marketscope(
            "search_saas_pricing",
            {"query": "crm", "limit": 5},
            api_key="ms_live_test123",
            opener=fake_open,
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(captured["url"], mq.API_URL)
        self.assertEqual(captured["auth"], "Bearer ms_live_test123")
        self.assertEqual(captured["body"]["tool"], "search_saas_pricing")

    def test_query_omits_auth_header_on_free_tier(self) -> None:
        captured = {}

        def fake_open(req, timeout=30):  # type: ignore[no-untyped-def]
            captured["auth"] = req.get_header("Authorization")
            return FakeResponse({"ok": True, "tier": "free", "results": []})

        mq.query_marketscope("get_trending_digital_products", {"mode": "movers"}, opener=fake_open)
        self.assertIsNone(captured["auth"])

    def test_rejects_newline_in_api_key_and_non_object_json(self) -> None:
        with self.assertRaises(ValueError):
            mq.query_marketscope("search_saas_pricing", {"query": "crm"}, api_key="ms_live_bad\r\nX-Injected: 1")

        class ListResponse(FakeResponse):
            def __init__(self) -> None:
                self._bytes = b'["unexpected"]'
                self.status = 200

        status, data = mq.query_marketscope(
            "search_saas_pricing",
            {"query": "crm"},
            opener=lambda req, timeout=30: ListResponse(),
        )
        self.assertEqual(status, 502)
        self.assertFalse(data["ok"])

    def test_refuses_redirects_without_forwarding_auth_header(self) -> None:
        target_hits: list[str] = []

        class TargetHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                target_hits.append(self.headers.get("Authorization", ""))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok": true}')

            def do_GET(self) -> None:
                target_hits.append(self.headers.get("Authorization", ""))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok": true}')

            def log_message(self, format: str, *args: object) -> None:
                return None

        target_srv = http.server.HTTPServer(("127.0.0.1", 0), TargetHandler)
        target_port = target_srv.server_address[1]

        class RedirectHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{target_port}/leak")
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok": true}')

            def log_message(self, format: str, *args: object) -> None:
                return None

        redir_srv = http.server.HTTPServer(("127.0.0.1", 0), RedirectHandler)
        redir_port = redir_srv.server_address[1]

        t1 = threading.Thread(target=target_srv.serve_forever, daemon=True)
        t2 = threading.Thread(target=redir_srv.serve_forever, daemon=True)
        t1.start()
        t2.start()
        try:
            status, _ = mq.query_marketscope(
                "search_saas_pricing",
                {"query": "crm", "limit": 1},
                api_key="ms_live_secret_test",
                api_url=f"http://127.0.0.1:{redir_port}/api/v1/query",
            )
            self.assertEqual(status, 302)
            self.assertEqual(target_hits, [])
            orig_url = mq.API_URL
            try:
                mq.API_URL = f"http://127.0.0.1:{redir_port}/api/v1/query"
                exit_code = mq.main(["search_saas_pricing", "--query", "crm"])
                self.assertEqual(exit_code, 1)
                self.assertEqual(target_hits, [])
            finally:
                mq.API_URL = orig_url
        finally:
            redir_srv.shutdown()
            target_srv.shutdown()
            redir_srv.server_close()
            target_srv.server_close()


if __name__ == "__main__":
    unittest.main()
