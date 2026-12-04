from __future__ import annotations

import json
import unittest
from urllib.parse import parse_qs

from desktop_provision.tailscale import TailscaleError, TailscaleKeyMinter


class FakeTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str], bytes]] = []

    def request(self, method, url, *, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body or b""))
        if url.endswith("/api/v2/oauth/token"):
            return 200, {}, json.dumps({"access_token": "tskey-token"}).encode()
        if "/api/v2/tailnet/" in url:
            return 200, {}, json.dumps({"key": "tskey-auth-minted"}).encode()
        return 404, {}, b"{}"


class TailscaleTests(unittest.TestCase):
    def test_mints_ephemeral_tagged_key(self) -> None:
        transport = FakeTransport()
        minter = TailscaleKeyMinter(
            client_id="id",
            client_secret="secret",
            tag="tag:gpu-lease",
            transport=transport,
        )
        key = minter.mint(description="gpu-lease-test")
        self.assertEqual(key, "tskey-auth-minted")
        token_call, key_call = transport.calls
        form = parse_qs(token_call[3].decode())
        self.assertEqual(form["tags"], ["tag:gpu-lease"])
        payload = json.loads(key_call[3])
        create = payload["capabilities"]["devices"]["create"]
        self.assertTrue(create["ephemeral"])
        self.assertTrue(create["preauthorized"])
        self.assertFalse(create["reusable"])
        self.assertEqual(create["tags"], ["tag:gpu-lease"])

    def test_rejects_missing_key(self) -> None:
        class NoKey(FakeTransport):
            def request(self, method, url, *, headers, body, timeout):
                if url.endswith("/api/v2/oauth/token"):
                    return 200, {}, b'{"access_token":"x"}'
                return 500, {}, b'{"message":"nope"}'

        minter = TailscaleKeyMinter(
            client_id="id", client_secret="secret", transport=NoKey()
        )
        with self.assertRaises(TailscaleError):
            minter.mint(description="test")


if __name__ == "__main__":
    unittest.main()
