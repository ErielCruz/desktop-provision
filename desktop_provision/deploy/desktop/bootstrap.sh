#!/usr/bin/env bash
# Host-native desktop bootstrap for a Hyperstack Ubuntu VM.
#
# The VM is single-tenant and Tailscale-only for Sunshine. SSH remains public
# key-only, restricted by the provider security group to the operator CIDR.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

DESKTOP_USER="${DESKTOP_USER:-ubuntu}"
DESKTOP_RESOLUTION="${DESKTOP_RESOLUTION:-1920x1080}"
DESKTOP_CONNECTOR="${DESKTOP_CONNECTOR:-DFP-0}"
TAILSCALE_HOSTNAME="${TAILSCALE_HOSTNAME:-gpu-lease-desktop}"
APP_ID="${APP_ID:-app}"
APP_NAME="${APP_NAME:-Application}"
APP_DIR="${APP_DIR:-/opt/gpu-lease/app}"
APP_INSTALL="${APP_INSTALL:-$APP_DIR/install.sh}"
APP_LAUNCH="${APP_LAUNCH:-$APP_DIR/launch.sh}"
APP_READY="${APP_READY:-$APP_DIR/ready.sh}"
SUNSHINE_DEB_URL="${SUNSHINE_DEB_URL:-}"
SUNSHINE_VERSION="${SUNSHINE_VERSION:-latest}"
SUNSHINE_USERNAME="${SUNSHINE_USERNAME:-}"
SUNSHINE_PASSWORD="${SUNSHINE_PASSWORD:-}"
SUNSHINE_CAPTURE="${SUNSHINE_CAPTURE:-x11}"
TAILSCALE_AUTH_KEY="${TAILSCALE_AUTH_KEY:-}"
TAILSCALE_TAG="${TAILSCALE_TAG:-tag:gpu-lease}"
SSH_CIDR="${SSH_CIDR:-}"
DESKTOP_NETWORK="${DESKTOP_NETWORK:-tailscale}"
ROOT="/opt/gpu-lease/desktop"

log() { printf '[gpu-lease] %s\n' "$*"; }
die() { printf '[gpu-lease] ERROR: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run as root (the workload uses sudo -n)"
id "$DESKTOP_USER" >/dev/null 2>&1 || die "desktop user $DESKTOP_USER does not exist"
case "$DESKTOP_NETWORK" in
  tailscale) [ -n "$TAILSCALE_AUTH_KEY" ] || die "TAILSCALE_AUTH_KEY is required" ;;
  loopback) ;;
  *) die "DESKTOP_NETWORK must be tailscale or loopback" ;;
esac
command -v nvidia-smi >/dev/null 2>&1 || die "nvidia-smi is missing"
nvidia-smi >/dev/null 2>&1 || die "NVIDIA driver is not working"

log "installing base packages"
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  ca-certificates curl jq xz-utils \
  xserver-xorg xserver-xorg-core xinit openbox x11-xserver-utils x11-utils xauth \
  dbus-x11 vulkan-tools libvulkan1 iproute2 procps \
  libwebkit2gtk-4.1-0 libgtk-3-0 libayatana-appindicator3-1 librsvg2-2 \
  libssl3 libasound2t64 pulseaudio-utils \
  ufw

log "preparing /workspace"
mkdir -p /workspace
chown "$DESKTOP_USER:$DESKTOP_USER" /workspace
chmod 0755 /workspace

log "configuring uinput"
modprobe uinput || true
printf 'uinput\n' > /etc/modules-load.d/gpu-lease-uinput.conf
cat > /etc/udev/rules.d/85-gpu-lease-uinput.rules <<'EOF'
KERNEL=="uinput", SUBSYSTEM=="misc", OPTIONS+="static_node=uinput", TAG+="uaccess", GROUP="input", MODE="0660"
EOF
udevadm control --reload-rules || true
udevadm trigger || true
for group in input video render; do
  if getent group "$group" >/dev/null 2>&1; then
    usermod -aG "$group" "$DESKTOP_USER" || true
  fi
done

if [ "$DESKTOP_NETWORK" = "tailscale" ]; then
  log "configuring Tailscale"
  if ! command -v tailscale >/dev/null 2>&1; then
    curl -fsSL https://tailscale.com/install.sh | sh
  fi
  AUTHKEY_FILE="/run/gpu-lease-tailscale-authkey"
  (umask 077; printf '%s' "$TAILSCALE_AUTH_KEY" > "$AUTHKEY_FILE")
  tailscale up \
    --authkey="file:$AUTHKEY_FILE" \
    --hostname="$TAILSCALE_HOSTNAME" \
    --advertise-tags="$TAILSCALE_TAG" \
    --accept-routes=false \
    --ssh=false
  rm -f "$AUTHKEY_FILE"
  TS_IP="$(tailscale ip -4 | head -n 1)"
  [ -n "$TS_IP" ] || die "Tailscale did not report an IPv4 address"
else
  log "loopback desktop network selected; Sunshine will bind to 127.0.0.1"
  TS_IP="127.0.0.1"
fi
printf '%s\n' "$TS_IP" > "$ROOT/bind_ip"

log "detecting NVIDIA PCI bus"
BUS_RAW="$(nvidia-smi --query-gpu=pci.bus_id --format=csv,noheader | head -n 1)"
[ -n "$BUS_RAW" ] || die "could not read the NVIDIA PCI bus"
REST="${BUS_RAW#*:}"
BUS="${REST%%:*}"
DEVFN="${REST#*:}"
DEV="${DEVFN%%.*}"
FUNC="${DEVFN#*.}"
BUS=$((10#$BUS)); DEV=$((10#$DEV)); FUNC=$((10#$FUNC))
PCI_BUS="PCI:${BUS}:${DEV}:${FUNC}"

WIDTH="${DESKTOP_RESOLUTION%x*}"
HEIGHT="${DESKTOP_RESOLUTION#*x}"
[[ "$WIDTH" =~ ^[0-9]+$ && "$HEIGHT" =~ ^[0-9]+$ ]] || die "DESKTOP_RESOLUTION must look like 1920x1080"

log "writing xorg.conf (${PCI_BUS}, ${DESKTOP_CONNECTOR}, ${DESKTOP_RESOLUTION})"
cat > /etc/X11/xorg.conf <<EOF
Section "ServerLayout"
    Identifier "Layout0"
    Screen 0 "Screen0" 0 0
EndSection

Section "Device"
    Identifier "Device0"
    Driver "nvidia"
    BusID "${PCI_BUS}"
    Option "AllowEmptyInitialConfiguration" "True"
    Option "ConnectedMonitor" "${DESKTOP_CONNECTOR}"
    Option "ModeValidation" "AllowNonEdidModes, NoEdidMaxPClkCheck, NoMaxPClkCheck, NoHorizSyncCheck, NoVertRefreshCheck, NoVirtualSizeCheck, NoTotalSizeCheck, NoDFPNativeResolutionCheck, NoMaxSizeCheck, NoWidthAlignmentCheck"
    Option "MetaModes" "${DESKTOP_CONNECTOR}: ${DESKTOP_RESOLUTION} +0+0"
EndSection

Section "Monitor"
    Identifier "Monitor0"
    VendorName "Virtual"
    ModelName "Headless"
    HorizSync 28.0-160.0
    VertRefresh 24.0-120.0
    Option "DPMS" "false"
EndSection

Section "Screen"
    Identifier "Screen0"
    Device "Device0"
    Monitor "Monitor0"
    DefaultDepth 24
    Option "AllowEmptyInitialConfiguration" "True"
    SubSection "Display"
        Depth 24
        Virtual ${WIDTH} ${HEIGHT}
    EndSubSection
EndSection
EOF

log "installing Sunshine"
if [ -z "$SUNSHINE_DEB_URL" ]; then
  if [ "$SUNSHINE_VERSION" = "latest" ]; then
    SUNSHINE_API="https://api.github.com/repos/LizardByte/Sunshine/releases/latest"
  else
    SUNSHINE_API="https://api.github.com/repos/LizardByte/Sunshine/releases/tags/${SUNSHINE_VERSION}"
  fi
  SUNSHINE_DEB_URL="$(curl -fsSL "$SUNSHINE_API" \
    | jq -r '.assets[] | select(.name | test("sunshine.*ubuntu[-_]?24\\.04.*amd64\\.deb$")) | .browser_download_url' \
    | head -n 1)"
fi
[ -n "$SUNSHINE_DEB_URL" ] || die "no Sunshine Ubuntu 24.04 .deb asset found"
curl -fsSL "$SUNSHINE_DEB_URL" -o /tmp/sunshine.deb
apt-get install -y -qq /tmp/sunshine.deb

# GHSA-fp6g-27w5-489j: older Linux packages grant Sunshine CAP_SYS_ADMIN.
# NvFBC and X11 capture work without it; remove the file capability so a
# local user cannot use Sunshine's module loader as a privilege bridge.
SUNSHINE_BIN="$(readlink -f /usr/bin/sunshine 2>/dev/null || command -v sunshine || true)"
if [ -n "$SUNSHINE_BIN" ]; then
  setcap -r "$SUNSHINE_BIN" 2>/dev/null || true
fi

log "installing app ${APP_NAME} (${APP_ID})"
[ -x "$APP_INSTALL" ] || die "app install script is missing: $APP_INSTALL"
APP_ID="$APP_ID" APP_NAME="$APP_NAME" APP_DIR="$APP_DIR" ROOT="$ROOT" \
  DESKTOP_USER="$DESKTOP_USER" bash "$APP_INSTALL"

log "writing session scripts and Sunshine config"
install -d -m 0755 /etc/gpu-lease "$ROOT"
cat > "$ROOT/start-session.sh" <<EOF
#!/bin/sh
set -eu
export DISPLAY="\${DISPLAY:-:0}"
openbox >/tmp/gpu-lease-openbox.log 2>&1 &
exec "$APP_DIR/launch.sh"
EOF
chmod 0755 "$ROOT/start-session.sh"

install -d -m 0700 -o "$DESKTOP_USER" -g "$DESKTOP_USER" "$ROOT/credentials"
touch "$ROOT/sunshine.log"
chown "$DESKTOP_USER:$DESKTOP_USER" "$ROOT/sunshine.log"
cat > /etc/gpu-lease/sunshine.conf <<EOF
sunshine_name = ${TAILSCALE_HOSTNAME}
capture = ${SUNSHINE_CAPTURE}
encoder = nvenc
stream_audio = disabled
hevc_mode = 3
bind_address = ${TS_IP}
origin_web_ui_allowed = lan
csrf_allowed_origins = https://${TS_IP}:47990
min_log_level = info
log_path = ${ROOT}/sunshine.log
file_apps = /etc/gpu-lease/apps.json
credentials_file = ${ROOT}/sunshine_state.json
file_state = ${ROOT}/sunshine_state.json
pkey = ${ROOT}/credentials/cakey.pem
cert = ${ROOT}/credentials/cacert.pem
EOF

if [ -n "$SUNSHINE_USERNAME" ] && [ -n "$SUNSHINE_PASSWORD" ]; then
  log "setting Sunshine web UI credentials"
  if ! sudo -u "$DESKTOP_USER" /usr/bin/sunshine /etc/gpu-lease/sunshine.conf \
       --creds "$SUNSHINE_USERNAME" "$SUNSHINE_PASSWORD" >/tmp/gpu-lease-sunshine-creds.log 2>&1; then
    tail -20 /tmp/gpu-lease-sunshine-creds.log || true
    die "could not set Sunshine credentials"
  fi
  chown "$DESKTOP_USER:$DESKTOP_USER" "$ROOT/sunshine_state.json" 2>/dev/null || true
fi

cat > /etc/gpu-lease/apps.json <<'EOF'
{
  "env": [],
  "apps": [
    {
      "name": "Desktop",
      "image-path": "",
      "cmd": "",
      "working-dir": "",
      "output": "",
      "exclude-global-prep-cmd": false,
      "elevated": false,
      "auto-detach": true,
      "wait-all": true,
      "exit-timeout": 5
    }
  ]
}
EOF

UID_NUM="$(id -u "$DESKTOP_USER")"

cat > /etc/systemd/system/gpu-lease-x.service <<EOF
[Unit]
Description=GPU Lease Xorg on the NVIDIA GPU
After=systemd-modules-load.service
Before=gpu-lease-session.service gpu-lease-sunshine.service

[Service]
Type=simple
ExecStart=/usr/lib/xorg/Xorg :0 -noreset -ac -config /etc/X11/xorg.conf
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/gpu-lease-session.service <<EOF
[Unit]
Description=GPU Lease desktop session
After=gpu-lease-x.service
Requires=gpu-lease-x.service

[Service]
User=${DESKTOP_USER}
Environment=DISPLAY=:0
Environment=XDG_RUNTIME_DIR=/run/gpu-lease-session
RuntimeDirectory=gpu-lease-session
RuntimeDirectoryMode=0700
ExecStart=/usr/bin/dbus-run-session -- ${ROOT}/start-session.sh
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/gpu-lease-sunshine.service <<EOF
[Unit]
Description=GPU Lease Sunshine host
After=gpu-lease-x.service
Requires=gpu-lease-x.service

[Service]
User=${DESKTOP_USER}
Environment=DISPLAY=:0
Environment=XDG_RUNTIME_DIR=/run/gpu-lease-sunshine
RuntimeDirectory=gpu-lease-sunshine
RuntimeDirectoryMode=0700
ExecStart=/usr/bin/dbus-run-session -- /usr/bin/sunshine /etc/gpu-lease/sunshine.conf
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

log "configuring UFW (Sunshine only on tailscale0)"
ufw --force reset >/dev/null
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
if [ -n "$SSH_CIDR" ] && [ "$SSH_CIDR" != "0.0.0.0/0" ]; then
  ufw allow from "$SSH_CIDR" to any port 22 proto tcp >/dev/null
else
  ufw allow 22/tcp >/dev/null
fi
if [ "$DESKTOP_NETWORK" = "tailscale" ]; then
  ufw allow in on tailscale0 to any port 22 proto tcp >/dev/null
  ufw allow in on tailscale0 to any port 47984:48010 proto tcp >/dev/null
  ufw allow in on tailscale0 to any port 47984:48010 proto udp >/dev/null
  ufw allow in on tailscale0 to any port 47990 proto tcp >/dev/null
fi
ufw --force enable >/dev/null

log "starting services"
systemctl daemon-reload
systemctl enable --now gpu-lease-x.service
for _ in $(seq 1 30); do
  DISPLAY=:0 xdpyinfo >/dev/null 2>&1 && break
  sleep 1
done
DISPLAY=:0 xdpyinfo >/dev/null 2>&1 || die "Xorg did not start"

systemctl enable --now gpu-lease-session.service
systemctl enable --now gpu-lease-sunshine.service
sleep 4
if ! systemctl is-active --quiet gpu-lease-sunshine.service; then
  log "Sunshine failed to start; check $ROOT/sunshine.log"
  tail -20 "$ROOT/sunshine.log" || true
  die "Sunshine is not active"
fi

log "verifying Vulkan, app, and Sunshine"
for _ in $(seq 1 60); do
  if systemctl is-active --quiet gpu-lease-session.service \
     && ss -ltn 2>/dev/null | grep -q ':47990' \
     && { [ ! -x "$APP_READY" ] || bash "$APP_READY"; }; then
    break
  fi
  sleep 1
done
systemctl is-active --quiet gpu-lease-session.service || die "desktop session is not active"
[ ! -x "$APP_READY" ] || bash "$APP_READY" || die "app readiness check failed"
ss -ltn 2>/dev/null | grep -q ':47990' || die "Sunshine web UI is not listening"
VULKAN="$(DISPLAY=:0 vulkaninfo --summary 2>/dev/null || true)"
printf '%s\n' "$VULKAN" > "$ROOT/vulkaninfo.txt"
printf '%s\n' "$VULKAN" | grep -qi 'RTX A4000\|RTX A6000' || die "Vulkan did not report the NVIDIA GPU"
systemctl is-active --quiet gpu-lease-sunshine.service || die "Sunshine is not active"

date -u +'%Y-%m-%dT%H:%M:%SZ' > "$ROOT/ready"
log "ready on ${TS_IP}; Moonlight host ${TS_IP}; app ${APP_ID}"
