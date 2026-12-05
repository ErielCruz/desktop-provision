# Desktop Provision

A reusable desktop appliance for GPU Lease. It installs Xorg, Sunshine,
Tailscale, a lightweight window manager, audio, and an application recipe on an
Ubuntu GPU VM.

It knows nothing about RapidRAW, ComfyUI, or any specific app. The app supplies:

- `app.toml` — id, name, license, GPU allowlist, script names;
- `install.sh` — install packages and binaries;
- `launch.sh` — exec the app inside the X session;
- `ready.sh` — return 0 when the app is ready.

## Dependency

This package implements the `gpu_lease.workloads.Workload` protocol and imports
`gpu_lease` models. Both packages are AGPL-3.0. Install them in the same
environment:

```sh
pip install -e ../gpu-lease
pip install -e .
```

The app catalog lives in a separate repository (`desktop-app-recipes`).

## Bootstrap contract

The desktop bootstrap receives:

| Variable | Meaning |
|---|---|
| `DESKTOP_USER`, `DESKTOP_RESOLUTION`, `DESKTOP_CONNECTOR` | X session |
| `DESKTOP_NETWORK` | `tailscale` or `loopback` |
| `TAILSCALE_AUTH_KEY`, `TAILSCALE_TAG`, `TAILSCALE_HOSTNAME` | Tailscale |
| `SUNSHINE_*` | Sunshine package and web credentials |
| `APP_ID`, `APP_NAME`, `APP_DIR` | App identity and remote directory |
| `APP_INSTALL`, `APP_LAUNCH`, `APP_READY` | Script paths |
| app-provided env | Passed through unchanged |

The archive is extracted to `/opt/gpu-lease/{desktop,app}`. The bootstrap runs
the app install script, writes a generic `start-session.sh`, starts the services,
and waits for the app readiness script before writing `/opt/gpu-lease/desktop/ready`.

## License

AGPL-3.0-only; see [LICENSE](LICENSE). This layer is part of the network service,
so modifications must be offered to users who interact with it.

## Client boundary

The proprietary studio manager must not import this package or `gpu_lease`. It
talks to the GPU Lease HTTP API only. See the manager's
`docs/LICENSING-BOUNDARY.md`.
