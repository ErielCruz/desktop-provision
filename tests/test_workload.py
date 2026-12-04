from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Mapping, Sequence

from gpu_lease.models import CommandResult, ProvisionContext, SessionContext
from desktop_provision.app import AppRecipe
from desktop_provision.settings import DesktopSettings, TailscaleSettings
from desktop_provision.workload import DesktopWorkload


class FakeTransport:
    def __init__(self) -> None:
        self.uploaded = 0
        self.scripts: list[str] = []
        self.env: dict[str, str] = {}

    def run(self, argv: Sequence[str], *, timeout: int = 300, input: bytes | None = None):
        if argv[:2] == ["cat", "/opt/gpu-lease/desktop/bind_ip"]:
            return CommandResult(0, "100.64.0.10\n")
        if argv[:2] == ["bash", "-lc"]:
            return CommandResult(0, "")
        return CommandResult(0, "")

    def run_script(self, script: str, *, timeout: int = 300, env: Mapping[str, str] | None = None):
        self.scripts.append(script)
        self.env.update(env or {})
        return CommandResult(0, "")

    def upload(self, local_path: str, remote_path: str) -> None:
        self.uploaded += 1

    def upload_bytes(self, data: bytes, remote_path: str) -> None:
        self.uploaded += 1
        assert data.startswith(b"\x1f\x8b")

    def download(self, remote_path: str, local_path: str) -> None:
        return None


def session() -> SessionContext:
    return SessionContext(
        id="11111111-1111-1111-1111-111111111111",
        provider_kind="hyperstack",
        remote_id="vm-1",
        workload="demo-desktop",
        purpose="test",
        state="running",
        hourly_rate=0.15,
        currency="USD",
        storage_size_gb=100,
        ttl_seconds=3600,
        connection=None,
        safe_to_delete_at=None,
        safe_to_delete_note=None,
    )


class DesktopWorkloadTests(unittest.TestCase):
    def recipe(self, root: Path) -> AppRecipe:
        (root / "app.toml").write_text(
            'id = "demo-desktop"\nname = "Demo"\nlicense = "AGPL-3.0"\n'
            'install = "install.sh"\nlaunch = "launch.sh"\nready = "ready.sh"\n',
            encoding="utf-8",
        )
        for name in ("install.sh", "launch.sh", "ready.sh"):
            (root / name).write_text("#!/bin/sh\n", encoding="utf-8")
        return AppRecipe.from_directory(root).with_env({"DEMO_TOKEN": "x"})

    def test_scope_and_volume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workload = DesktopWorkload(
                DesktopSettings(tailscale=TailscaleSettings(auth_key="key")), self.recipe(Path(tmp))
            )
            self.assertEqual(workload.name, "demo-desktop")
            self.assertEqual(workload.image_for("hyperstack"), DesktopSettings().image)
            self.assertIsNone(workload.image_for("runpod"))
            self.assertEqual(workload.normalize_volume("hyperstack", None), 100)
            with self.assertRaises(ValueError):
                workload.normalize_volume("hyperstack", 120)

    def test_provision_passes_app_env_and_returns_connection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workload = DesktopWorkload(
                DesktopSettings(tailscale=TailscaleSettings(auth_key="tskey")), self.recipe(Path(tmp))
            )
            transport = FakeTransport()
            result = workload.provision(
                ProvisionContext(session=session(), purpose="test"), transport
            )
            self.assertEqual(result["host"], "100.64.0.10")
            self.assertEqual(result["sunshine_port"], 47989)
            self.assertEqual(result["app"]["id"], "demo-desktop")
            self.assertEqual(transport.uploaded, 1)
            self.assertEqual(transport.env["APP_ID"], "demo-desktop")
            self.assertEqual(transport.env["APP_INSTALL"], "/opt/gpu-lease/app/install.sh")
            self.assertEqual(transport.env["DEMO_TOKEN"], "x")
            self.assertEqual(transport.env["TAILSCALE_AUTH_KEY"], "tskey")

    def test_safety_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workload = DesktopWorkload(
                DesktopSettings(tailscale=TailscaleSettings(auth_key="key")), self.recipe(Path(tmp))
            )
            self.assertFalse(workload.collect_before_shutdown(session(), force=False).ready)
            self.assertTrue(workload.collect_before_shutdown(session(), force=True).ready)
            safe = SessionContext(
                **{**session().__dict__, "safe_to_delete_at": "2026-12-04T00:00:00+00:00"}
            )
            self.assertTrue(workload.collect_before_shutdown(safe, force=False).ready)


if __name__ == "__main__":
    unittest.main()
