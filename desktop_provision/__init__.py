"""Reusable desktop workload for GPU Lease."""

from .app import AppRecipe
from .settings import DesktopSettings, SunshineSettings, TailscaleSettings
from .workload import DesktopWorkload

__all__ = [
    "AppRecipe",
    "DesktopSettings",
    "DesktopWorkload",
    "SunshineSettings",
    "TailscaleSettings",
]
