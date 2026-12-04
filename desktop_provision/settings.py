"""Environment-backed settings for a reusable desktop workload."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping

DEFAULT_DESKTOP_IMAGE = "Ubuntu Server 24.04 LTS R570 CUDA 12.8 with Docker"


@dataclass(frozen=True)
class SunshineSettings:
    deb_url: str | None = None
    version: str = "v2025.924.154138"
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    capture: str = "x11"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "SunshineSettings":
        env = os.environ if environ is None else environ
        return cls(
            deb_url=env.get("GPU_LEASE_SUNSHINE_DEB_URL") or None,
            version=env.get("GPU_LEASE_SUNSHINE_VERSION", "v2025.924.154138"),
            username=env.get("GPU_LEASE_SUNSHINE_USERNAME") or None,
            password=env.get("GPU_LEASE_SUNSHINE_PASSWORD") or None,
            capture=env.get("GPU_LEASE_SUNSHINE_CAPTURE", "x11").strip().lower(),
        )


@dataclass(frozen=True)
class TailscaleSettings:
    auth_key: str | None = field(default=None, repr=False)
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = field(default=None, repr=False)
    tag: str = "tag:gpu-lease"
    tailnet: str = "-"
    api_base_url: str = "https://api.tailscale.com"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "TailscaleSettings":
        env = os.environ if environ is None else environ
        return cls(
            auth_key=env.get("GPU_LEASE_TAILSCALE_AUTH_KEY")
            or env.get("STUDIO_TAILSCALE_AUTH_KEY")
            or None,
            oauth_client_id=env.get("GPU_LEASE_TAILSCALE_OAUTH_CLIENT_ID") or None,
            oauth_client_secret=env.get("GPU_LEASE_TAILSCALE_OAUTH_CLIENT_SECRET") or None,
            tag=env.get("GPU_LEASE_TAILSCALE_TAG", "tag:gpu-lease"),
            tailnet=env.get("GPU_LEASE_TAILSCALE_TAILNET", "-"),
            api_base_url=env.get(
                "GPU_LEASE_TAILSCALE_API_BASE_URL", "https://api.tailscale.com"
            ),
        )


@dataclass(frozen=True)
class DesktopSettings:
    image: str = DEFAULT_DESKTOP_IMAGE
    network: str = "tailscale"
    desktop_user: str = "ubuntu"
    resolution: str = "1920x1080"
    connector: str = "DFP-0"
    hostname_prefix: str = "gpu-lease-desktop"
    ssh_cidr: str = ""
    volume_gb: int = 100
    sunshine: SunshineSettings = field(default_factory=SunshineSettings)
    tailscale: TailscaleSettings = field(default_factory=TailscaleSettings)

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "DesktopSettings":
        env = os.environ if environ is None else environ
        return cls(
            image=env.get("GPU_LEASE_DESKTOP_IMAGE")
            or env.get("GPU_LEASE_RAPIDRAW_IMAGE")
            or DEFAULT_DESKTOP_IMAGE,
            network=env.get("GPU_LEASE_DESKTOP_NETWORK", "tailscale").strip().lower(),
            desktop_user=env.get("GPU_LEASE_DESKTOP_USER", "ubuntu"),
            resolution=env.get("GPU_LEASE_DESKTOP_RESOLUTION", "1920x1080"),
            connector=env.get("GPU_LEASE_DESKTOP_CONNECTOR", "DFP-0"),
            hostname_prefix=env.get("GPU_LEASE_DESKTOP_HOSTNAME_PREFIX", "gpu-lease-desktop"),
            ssh_cidr=env.get("GPU_LEASE_HYPERSTACK_SSH_CIDR")
            or env.get("STUDIO_HYPERSTACK_SSH_CIDR")
            or "",
            volume_gb=int(env.get("GPU_LEASE_DESKTOP_VOLUME_GB", "100")),
            sunshine=SunshineSettings.from_environment(env),
            tailscale=TailscaleSettings.from_environment(env),
        )
