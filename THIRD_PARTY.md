# Third-party components

- [Sunshine](https://github.com/LizardByte/Sunshine) — GPL-3.0. Installed on the
  VM by the bootstrap; not vendored.
- [Tailscale](https://tailscale.com/) — BSD-3-Clause client; service terms apply.
- Xorg, Openbox, PulseAudio, and Ubuntu packages keep their own licenses.
- [GPU Lease](https://github.com/ErielCruz/gpu-lease) — AGPL-3.0, installed as a
  Python dependency.

The desktop bootstrap installs these packages from upstream repositories; it
does not redistribute them. If you distribute a VM image containing them,
comply with their licenses.
