import io
import json
import sys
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


if __name__ == "__main__":
    unittest.main()
