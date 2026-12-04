"""Application recipe: the small app-specific contract the desktop base consumes."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

REMOTE_APP_DIR = "/opt/gpu-lease/app"


@dataclass(frozen=True)
class AppRecipe:
    id: str
    name: str
    license: str
    directory: Path
    install: str
    launch: str
    ready: str | None = None
    gpu_models: tuple[str, ...] = ("RTX A4000", "RTX A6000")
    env: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_directory(cls, directory: Path | str) -> "AppRecipe":
        directory = Path(directory)
        data = tomllib.loads((directory / "app.toml").read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("app.toml must be an object")
        for field_name in ("id", "name", "license", "install", "launch"):
            if not isinstance(data.get(field_name), str) or not data[field_name]:
                raise ValueError(f"app.toml field {field_name!r} must be a non-empty string")
        for field_name in ("install", "launch", "ready"):
            value = data.get(field_name)
            if value is None:
                continue
            path = directory / str(value)
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"app recipe script is missing: {value}")
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            license=str(data["license"]),
            directory=directory.resolve(),
            install=str(data["install"]),
            launch=str(data["launch"]),
            ready=str(data["ready"]) if data.get("ready") else None,
            gpu_models=tuple(str(item) for item in data.get("gpu_models", ()))
            or ("RTX A4000", "RTX A6000"),
        )

    def with_env(self, env: Mapping[str, str | None]) -> "AppRecipe":
        clean = {key: str(value) for key, value in env.items() if value is not None}
        return replace(self, env={**self.env, **clean})

    def script_path(self, name: str | None) -> str | None:
        if not name:
            return None
        return f"{REMOTE_APP_DIR}/{name}"

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "license": self.license,
            "gpu_models": list(self.gpu_models),
            "install": self.install,
            "launch": self.launch,
            "ready": self.ready,
        }
