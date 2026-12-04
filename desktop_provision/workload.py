"""Reusable desktop workload: X11, Sunshine, Tailscale, and an app recipe."""

from __future__ import annotations

import io
import shlex
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from gpu_lease.models import (
    ProvisionContext,
    RemoteTransport,
    SafetyDecision,
    SessionContext,
)
from gpu_lease.workloads.base import WorkloadError, require_ok

from .app import REMOTE_APP_DIR, AppRecipe
from .settings import DesktopSettings
from .tailscale import TailscaleKeyMinter

DEPLOY_ROOT = Path(__file__).resolve().parent / "deploy" / "desktop"
REMOTE_ROOT = "/opt/gpu-lease/desktop"


@dataclass
class DesktopWorkload:
    settings: DesktopSettings
    app: AppRecipe
    key_minter: TailscaleKeyMinter | None = None
    supported_providers: tuple[str, ...] = ("hyperstack",)

    @property
    def name(self) -> str:
        return self.app.id

    def gpu_models(self, provider_kind: str) -> tuple[str, ...]:
        if provider_kind != "hyperstack":
            return ()
        return tuple(self.app.gpu_models)

    def image_for(self, provider_kind: str) -> str | None:
        return self.settings.image if provider_kind == "hyperstack" else None

    def normalize_volume(self, provider_kind: str, requested: int | None) -> int:
        if provider_kind != "hyperstack":
            raise ValueError("desktop workloads are supported on Hyperstack only")
        if requested is not None and requested != self.settings.volume_gb:
            raise ValueError(
                f"Hyperstack desktop uses the fixed {self.settings.volume_gb} GB root disk"
            )
        return self.settings.volume_gb

    def _auth_key(self, ctx: ProvisionContext) -> str:
        key = self.settings.tailscale.auth_key
        if key:
            return key
        if self.settings.network != "tailscale":
            return ""
        if self.key_minter is None:
            raise WorkloadError(
                "Tailscale auth key is missing and no OAuth client is configured"
            )
        return self.key_minter.mint(description=f"gpu-lease {ctx.session.id[:8]}")

    def _env(self, ctx: ProvisionContext, auth_key: str) -> dict[str, str]:
        sunshine = self.settings.sunshine
        return {
            "DESKTOP_USER": self.settings.desktop_user,
            "DESKTOP_RESOLUTION": self.settings.resolution,
            "DESKTOP_CONNECTOR": self.settings.connector,
            "DESKTOP_NETWORK": self.settings.network,
            "TAILSCALE_HOSTNAME": f"{self.settings.hostname_prefix}-{ctx.session.id[:8]}",
            "TAILSCALE_AUTH_KEY": auth_key,
            "TAILSCALE_TAG": self.settings.tailscale.tag,
            "SSH_CIDR": self.settings.ssh_cidr,
            "SUNSHINE_DEB_URL": sunshine.deb_url or "",
            "SUNSHINE_VERSION": sunshine.version,
            "SUNSHINE_USERNAME": sunshine.username or "",
            "SUNSHINE_PASSWORD": sunshine.password or "",
            "SUNSHINE_CAPTURE": sunshine.capture,
            "APP_ID": self.app.id,
            "APP_NAME": self.app.name,
            "APP_DIR": REMOTE_APP_DIR,
            "APP_INSTALL": self.app.script_path(self.app.install) or "",
            "APP_LAUNCH": self.app.script_path(self.app.launch) or "",
            "APP_READY": self.app.script_path(self.app.ready) or "",
            **{str(key): str(value) for key, value in self.app.env.items()},
        }

    def provision(
        self,
        ctx: ProvisionContext,
        transport: RemoteTransport,
    ) -> dict[str, Any]:
        if self.settings.network not in {"tailscale", "loopback"}:
            raise WorkloadError("desktop network must be tailscale or loopback")
        if self.settings.network == "tailscale" and not (
            self.settings.tailscale.auth_key
            or (
                self.settings.tailscale.oauth_client_id
                and self.settings.tailscale.oauth_client_secret
            )
        ):
            raise WorkloadError(
                "tailscale mode needs GPU_LEASE_TAILSCALE_AUTH_KEY or an OAuth client"
            )
        if not DEPLOY_ROOT.is_dir():
            raise WorkloadError(f"missing desktop deployment directory: {DEPLOY_ROOT}")

        auth_key = self._auth_key(ctx)
        archive = _tar_bytes(DEPLOY_ROOT, self.app.directory)
        remote_archive = "/tmp/gpu-lease-desktop.tgz"
        transport.upload_bytes(archive, remote_archive)

        user = self.settings.desktop_user
        script = "\n".join(
            (
                "set -euo pipefail",
                "sudo -n mkdir -p /opt/gpu-lease",
                f"sudo -n tar -xzf {shlex.quote(remote_archive)} -C /opt/gpu-lease",
                f"sudo -n chmod +x /opt/gpu-lease/app/*.sh 2>/dev/null || true",
                f"sudo -n chown -R {shlex.quote(user)}:{shlex.quote(user)} /opt/gpu-lease/app",
                "sudo -n -E bash /opt/gpu-lease/desktop/bootstrap.sh",
                "",
            )
        )
        result = transport.run_script(script, timeout=1800, env=self._env(ctx, auth_key))
        try:
            require_ok(result, action="desktop bootstrap")
        except WorkloadError:
            Path("/tmp/gpu-lease-bootstrap-failure.log").write_text(
                result.stdout + "\n--- stderr ---\n" + result.stderr
            )
            raise

        host_result = require_ok(
            transport.run(["cat", f"{REMOTE_ROOT}/bind_ip"], timeout=30),
            action="read desktop bind address",
        )
        host = host_result.stdout.strip().splitlines()
        if not host:
            raise WorkloadError("desktop bootstrap did not report a bind address")
        address = host[0].strip()
        if not self.readiness(ctx, transport):
            raise WorkloadError("desktop did not become ready")
        return {
            "kind": "moonlight",
            "host": address,
            "sunshine_port": 47989,
            "web_ui": f"https://{address}:47990",
            "ssh": f"{user}@{address}",
            "workload": self.name,
            "app": self.app.summary(),
            "network": self.settings.network,
            "tunnel_required": self.settings.network == "loopback",
        }

    def readiness(
        self,
        ctx: SessionContext,
        transport: RemoteTransport,
    ) -> bool:
        checks = [
            f"test -f {shlex.quote(REMOTE_ROOT + '/ready')}",
            "systemctl is-active --quiet gpu-lease-x gpu-lease-session gpu-lease-sunshine",
        ]
        ready = self.app.script_path(self.app.ready)
        if ready:
            checks.append(f"bash {shlex.quote(ready)}")
        result = transport.run(["bash", "-lc", " && ".join(checks)], timeout=30)
        return result.returncode == 0

    def collect_before_shutdown(
        self,
        ctx: SessionContext,
        *,
        force: bool,
    ) -> SafetyDecision:
        if force:
            return SafetyDecision(True, "forced by owner")
        if ctx.safe_to_delete_at:
            return SafetyDecision(True, f"marked safe: {ctx.safe_to_delete_note or ''}".strip())
        return SafetyDecision(
            False,
            "desktop workspace has not been marked safe. Sync the files and call "
            "mark-safe, or repeat shutdown with force to destroy the VM and its root disk.",
        )

    def on_shutdown_complete(self, ctx: SessionContext) -> None:
        return None


def _tar_bytes(desktop_root: Path, app_root: Path) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(desktop_root.rglob("*")):
            if path.is_file() and not path.is_symlink():
                archive.add(path, arcname=f"desktop/{path.relative_to(desktop_root)}")
        for path in sorted(app_root.rglob("*")):
            if path.is_file() and not path.is_symlink():
                archive.add(path, arcname=f"app/{path.relative_to(app_root)}")
    return buffer.getvalue()
